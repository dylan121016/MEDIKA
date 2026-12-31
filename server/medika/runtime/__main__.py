"""Runtime commands for the installer (``python -m medika.runtime ...``). Not for people.

    plan [--lite] [--small] [--quality q4|q8|best] [--memory-gb N]   JSON install plan
    install-models [same flags] [--qwen-dir DIR] [--dry-run]           plan, link, download
    fetch MODEL_ID...                                                  download with a bar
    link-qwen DIR                                                      symlink a Qwen4 copy
    find-llama                                                         print llama-server path

All paths follow MEDIKA_HOME / MEDIKA_MODELS_DIR like the app. Progress goes to stderr.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import time
from pathlib import Path

from medika import config
from medika.errors import MEDIKAError
from medika.runtime import catalog
from medika.runtime.download import Downloader, Progress
from medika.runtime.server import find_llama_server


def _bar(label: str, p: Progress, width: int = 28) -> str:
    filled = int(width * p.fraction)
    bar = "#" * filled + "-" * (width - filled)
    rate = f"  {p.rate / 1e6:5.1f} MB/s" if p.rate and p.phase == "downloading" else ""
    return f"\r  {label:<22} [{bar}] {p.fraction * 100:5.1f}%  {p.message()}{rate}\033[K"


async def _fetch(model_ids: list[str], labels: dict[str, str]) -> int:
    tty = sys.stderr.isatty()
    for i, mid in enumerate(model_ids, 1):
        spec = config.model_spec(mid)
        label = labels.get(mid) or f"Part {i} of {len(model_ids)}"
        last = [0.0]

        def show(p: Progress, label=label, last=last) -> None:
            now = time.monotonic()
            if tty:
                sys.stderr.write(_bar(label, p))
                sys.stderr.flush()
            elif now - last[0] > 15 and p.phase == "downloading":
                last[0] = now
                print(f"  {label}: {p.message()}", file=sys.stderr, flush=True)

        try:
            await Downloader(spec, on_progress=show).run()
        except MEDIKAError as exc:
            print(f"\n  {label}: {exc.message}", file=sys.stderr, flush=True)
            return 1
        if tty:
            sys.stderr.write("\n")
        print(f"  {label}: done", file=sys.stderr, flush=True)
    return 0


def _size(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{max(1, round(n / 1e6))} MB"


def _offer_optional(tier, lite: bool) -> None:
    """L9: optional downloads are offered, never fetched by the installer."""
    offers = []
    for mid in catalog.followups(tier, lite=lite):
        spec = config.model_spec(mid)
        if catalog.is_installed(spec):
            continue
        what = "the document reader" if spec.role == "clerk" else \
            "a lighter backup version, used when memory is tight"
        offers.append(f"{what} ({_size(catalog.missing_bytes(spec))})")
    if offers:
        print("  Optional, not downloaded: " + "; ".join(offers) + ".", file=sys.stderr)
        print("  Add them any time in Settings → Advanced.", file=sys.stderr)


def _plan(args) -> catalog.Plan:
    mem = args.memory_gb if args.memory_gb is not None else config.system_memory_gb()
    models = config.models_dir()
    models.mkdir(parents=True, exist_ok=True)
    qwen = Path(args.qwen_dir).expanduser() if getattr(args, "qwen_dir", None) else None
    return catalog.plan_install(
        memory_gb=mem, free_bytes=shutil.disk_usage(models).free, lite=args.lite,
        small=args.small, quality=args.quality, qwen_dir=qwen,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m medika.runtime")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def plan_flags(p):
        p.add_argument("--lite", action="store_true")
        p.add_argument("--small", action="store_true")
        p.add_argument("--quality", choices=sorted(catalog.QUALITY_FLAGS))
        p.add_argument("--memory-gb", type=float)
        p.add_argument("--qwen-dir", default=os.environ.get(config.ENV_QWEN_DIR))

    plan_flags(sub.add_parser("plan"))
    p_inst = sub.add_parser("install-models")
    plan_flags(p_inst)
    p_inst.add_argument("--dry-run", action="store_true")
    p_inst.add_argument("--record-only", action="store_true",
                        help="remember the flags for the app, download nothing")
    p_fetch = sub.add_parser("fetch")
    p_fetch.add_argument("model_ids", nargs="+")
    p_link = sub.add_parser("link-qwen")
    p_link.add_argument("dir")
    sub.add_parser("find-llama")
    args = ap.parse_args(argv)

    if args.cmd == "find-llama":
        found = find_llama_server(config.vault_dir())
        if not found:
            return 1
        print(found)
        return 0
    if args.cmd == "plan":
        plan = _plan(args)
        print(json.dumps({
            "tier": plan.tier, "models": plan.models, "dropped": plan.dropped,
            "need_gb": round(plan.need_bytes / 1e9, 1), "free_gb": round(plan.free_bytes / 1e9, 1),
            "note": plan.note,
        }))
        return 0
    if args.cmd == "link-qwen":
        tier = catalog.current_tier()
        clerk = tier.clerk or "qwen4-35b-a3b-q4_k_m"
        try:
            for link in catalog.link_qwen(Path(args.dir).expanduser(), clerk):
                print(link)
        except FileNotFoundError as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if args.cmd == "fetch":
        return asyncio.run(_fetch(args.model_ids, {}))
    if args.cmd == "install-models":
        mem = args.memory_gb if args.memory_gb is not None else config.system_memory_gb()
        qwen = Path(args.qwen_dir).expanduser().resolve() if args.qwen_dir else None
        if qwen is None:  # an update without MEDIKA_QWEN_DIR keeps the remembered copy
            remembered = catalog.read_install_choice(config.vault_dir()).qwen_dir
            qwen = Path(remembered) if remembered else None
        if not args.dry_run:
            catalog.write_install_choice(config.ensure_vault_dir(), catalog.InstallChoice(
                lite=args.lite, small=args.small, quality=args.quality,
                qwen_dir=str(qwen) if qwen else None))
        tier = catalog.effective_tier(mem, lite=args.lite, small=args.small, quality=args.quality)
        if tier.clerk and qwen and not args.dry_run:
            try:
                catalog.link_qwen(qwen, tier.clerk)
                print("  Using the copy you already have for reading documents.", file=sys.stderr)
            except FileNotFoundError:
                print(f"  {qwen} is incomplete, so MEDIKA will not use it.", file=sys.stderr)
        if args.record_only:
            _offer_optional(tier, args.lite)
            return 0
        plan = _plan(args)
        if plan.note and plan.models:
            print(f"  {plan.note}", file=sys.stderr)
        if not plan.models:
            print(f"  MEDIKA needs about {plan.need_bytes / 1e9:.0f} GB of free disk space to "
                  "get ready. Free up some space and run the installer again.", file=sys.stderr)
            return 3
        labels = {}
        for i, m in enumerate(plan.models):
            spec = config.model_spec(m)
            if spec.role == "clerk":
                labels[m] = "Document reader"
            elif spec.role == "specialist":
                labels[m] = "Helper " + str(sum(
                    1 for x in plan.models[: i + 1] if config.model_spec(x).role == "specialist"))
            else:
                labels[m] = "MEDIKA"
        # Sizes first (L9): say exactly what will be downloaded before anything starts.
        seen: set[str] = set()
        items = []
        for m in plan.models:
            spec = config.model_spec(m)
            need = catalog.missing_bytes(spec, skip=seen)
            seen.update(catalog.file_keys(spec))
            if need:
                items.append((labels[m], need))
        total = sum(n for _, n in items)
        if total == 0:
            print("  Everything MEDIKA needs is already here.", file=sys.stderr)
            if not args.dry_run:
                _offer_optional(tier, args.lite)
                return 0
        else:
            print("  MEDIKA will download:", file=sys.stderr)
            for label, n in items:
                print(f"    {label:<16} {_size(n)}", file=sys.stderr)
            print(f"  In all about {_size(total)} ({plan.free_bytes / 1e9:.0f} GB free).",
                  file=sys.stderr)
        if args.dry_run:
            print(json.dumps(plan.models))
            return 0
        rc = asyncio.run(_fetch(list(plan.models), labels))
        if rc == 0:
            _offer_optional(tier, args.lite)
        return rc
    return 2


if __name__ == "__main__":
    sys.exit(main())
