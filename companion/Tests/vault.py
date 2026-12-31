"""Run the cross-language test with only temporary keys and fictional readings."""
import os
import secrets
import subprocess
import sys
import threading
import time

import uvicorn

from medika.app import create_app
from medika.cli import _bind
from medika.contracts import MemberCreate, RecordQuery
from medika.db.testing import accept_consent, temp_vault
from medika.testing import FakeModelManager


def check_import():
    with temp_vault() as vault, _bind(0) as sock:
        os.environ["MEDIKA_HOME"] = str(vault.home)
        token, secret = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        accept_consent(vault)
        member = vault.create_member(MemberCreate(name="River"))
        app = create_app(vault.home, token=token, shell_secret=secret, vault=vault,
                         model_manager=FakeModelManager(), specialists=[])
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.025)
            assert server.started
            subprocess.run([sys.argv[1], "--vault"], check=True, timeout=40, env={
                **os.environ, "TEST_PORT": str(sock.getsockname()[1]), "TEST_TOKEN": token,
                "TEST_SECRET": secret, "TEST_MEMBER": member.id,
            })
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                upload = next((i for i in vault.list_imports() if i.source == "text"), None)
                if upload and upload.status == "needs_review":
                    break
                time.sleep(0.05)
            assert upload and upload.member_id == member.id and upload.needs == "review"
            pending = vault.list_records(RecordQuery(import_id=upload.id, held=True)).items
            assert len(pending) == 2
            assert any(r.title == "Glucose" and r.value_num == 90 for r in pending)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                scan = next((i for i in vault.list_imports() if i.source == "pdf"), None)
                if scan and scan.status not in ("queued", "reading"):
                    break
                time.sleep(0.05)
            assert scan and scan.member_id == member.id and scan.file_id and scan.status == "needs_review", scan
            drafts = vault.list_records(RecordQuery(import_id=scan.id, held=True)).items
            original = next(r for r in drafts if r.kind == "document")
            assert original.detail["pages"] == 2 and original.detail["ocr"]
            text = vault.file_text(scan.file_id) or ""
            assert "Cholesterol" in text and "Glucose" in text, text
            print("OK   Both scanned pages read by local OCR, held outside the chart")
            readings = vault.list_records(RecordQuery(member_id=member.id, held=False)).items
            assert len(readings) == 4
            assert all(row.source == "apple_health" and row.file_id is None for row in readings)
            results = vault.lab_series(member.id)
            assert len(results) == 2
            assert results[0].latest.text == "<5"
            assert results[1].latest.flag == "low" and results[1].latest.value == 12
            assert any(i.already_had == {"labs": 2, "vitals": 2} for i in vault.list_imports())
            selection = {
                **os.environ, "TEST_PORT": str(sock.getsockname()[1]), "TEST_TOKEN": token,
                "TEST_MEMBER": member.id, "TEST_READING": results[0].latest.record_id,
            }
            subprocess.run([sys.argv[1], "--visit"], check=True, timeout=15, env=selection)
            vault.set_lock(member.id, "3918")
            vault.lock_again(member.id)
            subprocess.run([sys.argv[1], "--visit"], check=True, timeout=15, env={**selection, "TEST_LOCKED": "1"})
            print("OK   Folder result held outside chart until reviewed")
            print("OK   New readings, provenance, original limits, idempotent resync")
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    check_import()
