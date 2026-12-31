"""Ask: conversations, the answer stream, explain, chat attachments, suggestions and
reference texts. Owner: brain."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, File, Request, Response, UploadFile

from medika.api.deps import ERROR_RESPONSES, SSE_RESPONSE, brain, vault
from medika.contracts import (
    Conversation,
    ConversationCreate,
    ConversationDetail,
    QuestionScreen,
    ExplainRequest,
    MessageCreate,
    LookupQuestion,
    QuickLookup,
    Reference,
    Suggestion,
    UploadResult,
)
from medika.errors import BadRequest, MemberLocked, NotFound
from medika.sse import sse_response

router = APIRouter(prefix="/api", tags=["ask"], responses=ERROR_RESPONSES)

MAX_UPLOAD_BYTES = 40 * 1024 * 1024


def _check_member(request: Request, member_id: str | None) -> None:
    """404 for an unknown member, 423 for a locked one (L5)."""
    if member_id is None:
        return
    v = vault(request)
    member = v.get_member(member_id)
    if v.is_locked(member_id):
        raise MemberLocked(f"{member.name}'s profile is locked. Enter the passcode to open it.")


@router.get("/conversations", response_model=list[Conversation])
def list_conversations(request: Request, member_id: str | None = None) -> list[Conversation]:
    v = vault(request)
    _check_member(request, member_id)
    return [c for c in v.list_conversations(member_id=member_id)
            if c.member_id is None or not v.is_locked(c.member_id)]


@router.post("/conversations", response_model=Conversation, status_code=201)
def create_conversation(body: ConversationCreate, request: Request) -> Conversation:
    _check_member(request, body.member_id)
    return vault(request).create_conversation(body)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: str, request: Request) -> ConversationDetail:
    detail = vault(request).get_conversation(conversation_id)
    _check_member(request, detail.conversation.member_id)
    return detail


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, request: Request) -> Response:
    v = vault(request)
    detail = v.get_conversation(conversation_id)
    _check_member(request, detail.conversation.member_id)
    v.delete_conversation(conversation_id)
    return Response(status_code=204)


@router.post("/conversations/{conversation_id}/messages", responses=SSE_RESPONSE)
async def send_message(conversation_id: str, body: MessageCreate, request: Request):
    """SSE: emergency? (screen), context?, status*, emergency? (model check, before any token;
    may upgrade an urgent card), token*, summary?, second_look?, done | error."""
    b = brain(request)
    v = vault(request)
    # 404 before the stream starts. A locked profile is NOT refused here: the emergency check
    # must still run on the words, so the brain streams the card (if any) then a locked notice.
    try:
        v.get_conversation(conversation_id)
    except MemberLocked:
        pass
    if body.member_id:
        v.get_member(body.member_id)
    for fid in body.attachments:
        v.get_file(fid)
    options = {"keep_member": body.keep_member}
    if body.lab_ids:
        options["lab_ids"] = body.lab_ids
    if not body.import_ids:
        return sse_response(b.answer(conversation_id, body.content, body.attachments, body.member_id,
                                     **options), vault=v)
    # Imports started with this question (vault): staged for the user message the brain is
    # about to save; unknown or locked ids are dropped; cleared however the stream ends.
    v.stage_message_imports(conversation_id, body.import_ids)

    async def with_imports():
        try:
            async for event in b.answer(conversation_id, body.content, body.attachments, body.member_id,
                                         **options):
                yield event
        finally:
            v.clear_staged_imports(conversation_id)

    return sse_response(with_imports(), vault=v)


@router.post("/ask/lookup", response_model=QuickLookup)
def quick_lookup(body: LookupQuestion, request: Request) -> QuickLookup:
    """Read general topics. Never open a conversation, profile, attachment or model."""
    from medika.brain import redflags
    from medika.knowledge.lookup import lookup

    settings = vault(request).get_settings()
    alert = redflags.screen(body.content, country=settings.country, emergency_number=settings.emergency_number)
    if alert:
        return QuickLookup(emergency=alert)
    return QuickLookup(topics=lookup(body.content, home=request.app.state.services.home))


@router.post("/ask/screen", response_model=QuestionScreen)
def screen_before_wait(body: MessageCreate, request: Request) -> QuestionScreen:
    """Screen a question before the interface waits for an attached page to finish reading."""
    return brain(request).screen_before_wait(body.content, body.member_id, keep_member=body.keep_member)


@router.post("/explain", responses=SSE_RESPONSE)
async def explain(body: ExplainRequest, request: Request):
    """Same SSE stream as a message; a plain-words explanation of one result."""
    b = brain(request)
    record = vault(request).get_record(body.record_id)
    _check_member(request, record.member_id)
    if record.held:
        raise BadRequest("Confirm this result in Add a record before asking about it.")
    return sse_response(b.explain(body.record_id), vault=vault(request))


@router.get("/suggestions", response_model=list[Suggestion])
async def suggestions(request: Request, member_id: str | None = None) -> list[Suggestion]:
    """Suggested questions for Today, from the family's real records (Brain.suggestions)."""
    _check_member(request, member_id)
    return await brain(request).suggestions(member_id)


@router.get("/references/{reference_id}", response_model=Reference)
def get_reference(reference_id: str, request: Request) -> Reference:
    """A bundled reference text (medika/knowledge), shown behind a source chip."""
    from medika.knowledge import care, guides, references

    if note := care.BY_ID.get(reference_id):
        return Reference(id=note.id, title=note.title,
                         source=f"MEDIKA’s summary of {note.source} guidance", updated=guides.CHECKED,
                         summary_md=note.text, url=note.url)
    if guide := guides.BY_ID.get(reference_id):
        summary = (f"{guide.insight}\n\n{guide.detail}\n\n**A question for your clinician**\n\n"
                   f"{guide.question}\n\n_Based on MedlinePlus, National Library of Medicine._")
        return Reference(id=guide.id, title=guide.title, source="MEDIKA’s reading guides",
                         summary_md=summary, url=guide.url, updated=guides.CHECKED)
    services_home = request.app.state.services.home
    ref = references.get(reference_id, home=services_home)
    if ref is None:
        raise NotFound("That reference is not in MEDIKA.")
    updated = references.seed_data().get("xml_date") if hasattr(references, "seed_data") else None
    paragraphs = [p.strip() for p in ref.text.split("\n") if p.strip()]
    summary = "\n\n".join(paragraphs)
    if ref.also_called:
        summary += "\n\nAlso called: " + ", ".join(ref.also_called) + "."
    summary += f"\n\n_{references.ATTRIBUTION}_"
    return Reference(id=ref.id, title=ref.title, source=ref.source, summary_md=summary,
                     url=ref.url, updated=updated)


@router.post("/upload", response_model=UploadResult, status_code=201)
async def upload(request: Request, file: UploadFile = File(...)) -> UploadResult:
    """One file for a chat attachment; stored in the vault, not imported as records."""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise BadRequest("That file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise BadRequest("That file is too large to attach. Try a photo or a smaller file.")
    ref = await asyncio.to_thread(
        vault(request).add_file, data, original_name=file.filename, mime=file.content_type,
    )
    return UploadResult(file_id=ref.id)


# ---------------------------------------------------------------- medicine labels (Medicines screen)
# Computed in code from the specialists' FDA-label reference; no model call. Always "what the
# label says", never "safe together" (docs/specialists.md §7). Shapes mirrored to foundation
# for contracts.py / types.ts.

from pydantic import BaseModel  # noqa: E402

from medika.contracts import (  # noqa: E402
    MEDICINE_NOTE,
    CheckedMedicine,
    LabelPassage,
    LabelSectionOut,
    MedicineCheck,
    MedicineLookup,
)

NOT_INSTALLED = "The medicine label reference is not installed on this Mac yet."


def _clean_passage(text: str) -> str | None:
    """Label text as people read it: whitespace tidied, table rows dropped. None when what
    is left is a table fragment rather than a sentence."""
    import re

    lines = []
    for line in re.split(r"\n+", text or ""):
        line = re.sub(r"\s+", " ", line).strip(" |")
        if not line:
            continue
        tokens = line.split()
        numeric = sum(1 for t in tokens if re.fullmatch(r"[\d.,%()±<>=/-]+|n=?\d+", t))
        if "|" in line or (len(tokens) >= 4 and numeric / len(tokens) > 0.4):
            continue  # a table row
        lines.append(line)
    out = " ".join(lines).strip()
    if len(out) < 20 or not re.search(r"[a-z]{3,}\s[a-z]{3,}", out):
        return None
    return out


def _medicine_reference(request: Request):
    from medika.specialists import find

    return find(request.app.state.services.specialists, "medicines")


def _date(yyyymmdd: str | None) -> str:
    d = yyyymmdd or ""
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else d


@router.get("/members/{member_id}/medicine-check", response_model=MedicineCheck)
async def medicine_check(member_id: str, request: Request) -> MedicineCheck:
    """What the labels of this person's current medicines say about each other."""
    from medika.contracts import RecordQuery

    _check_member(request, member_id)
    ref = _medicine_reference(request)
    if ref is None:
        return MedicineCheck(available=False, note=NOT_INSTALLED)
    page = vault(request).list_records(
        RecordQuery(member_id=member_id, kinds=["medication"], status="active", limit=100))
    records = page.items
    if not records:
        return MedicineCheck(available=True, note=MEDICINE_NOTE)
    names = [r.title for r in records]
    report = await asyncio.to_thread(ref.interactions, names)
    by_ingredient: dict[str, str] = {}
    meds: list[CheckedMedicine] = []
    missing = set(report.not_in_reference)
    for r, (written, ingredient) in zip(records, report.medicines):
        if ingredient:
            by_ingredient.setdefault(ingredient, r.title)
        meds.append(CheckedMedicine(record_id=r.id, name=r.title, normalized=ingredient,
                                    found=bool(ingredient) and written not in missing
                                    and ingredient not in missing))
    passages: list[LabelPassage] = []
    for pair in report.pairs:
        between = [by_ingredient.get(pair.a, pair.a), by_ingredient.get(pair.b, pair.b)]
        for p in pair.passages:
            text = _clean_passage(p.text)
            if text is None:
                continue  # a fragment of a table: no readable sentence to show
            passages.append(LabelPassage(
                between=between, says_no_change=p.says_no_change, section=p.section,
                heading=p.heading, text=text,
                source=f"FDA label for {p.about}" + (f" ({_date(p.effective)})" if p.effective else ""),
                url=f"https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid={p.set_id}" if p.set_id else None,
            ))
    return MedicineCheck(available=True, medicines=meds, passages=passages, note=MEDICINE_NOTE)


@router.get("/medicines/lookup", response_model=MedicineLookup)
async def medicine_lookup(request: Request, name: str) -> MedicineLookup:
    """Label sections for one medicine (what it is for, warnings, side effects…)."""
    if not name.strip():
        raise BadRequest("Please give a medicine name.")
    ref = _medicine_reference(request)
    if ref is None:
        return MedicineLookup(available=False, name=name, note=NOT_INSTALLED)
    info = await asyncio.to_thread(ref.lookup, name)
    if not info.labels:
        # The reference may know the medicine but have no label for this form (an
        # auto-injector, a cream): say that, and offer the full label search, never the
        # label of another form.
        form_note = getattr(info, "note", None)
        return MedicineLookup(available=True, name=name, normalized=info.ingredient, found=False,
                              url=getattr(info, "search_url", None) if form_note else None,
                              note=form_note or ("MEDIKA's label reference does not have this "
                                                 "medicine. Ask your pharmacist."))
    label = info.labels[0]
    return MedicineLookup(
        available=True, name=name, normalized=info.ingredient, found=True,
        label_title=label.title,
        sections=[LabelSectionOut(title=s.title, text=s.text) for s in label.sections],
        source=f"FDA label ({_date(label.effective)})", url=label.url,
        note="This is what the medicine's label says. Ask your pharmacist before starting, "
             "stopping or combining medicines.",
    )


# ---------------------------------------------------------------- emergency numbers (Settings picker)


class EmergencyNumbers(BaseModel):
    country: str  # ISO 3166-1 alpha-2, or "other"
    name: str
    emergency: str | None  # None: MEDIKA does not know it; the person types it in Settings
    crisis: str | None = None
    crisis_name: str | None = None


_COUNTRY_NAMES = {"US": "United States", "CA": "Canada", "GB": "United Kingdom",
                  "IE": "Ireland", "AU": "Australia", "NZ": "New Zealand", "IN": "India",
                  "CN": "China"}


@router.get("/emergency-numbers", response_model=list[EmergencyNumbers])
def emergency_numbers() -> list[EmergencyNumbers]:
    """Only numbers checked on official pages (docs/sources.md). Elsewhere the number is not
    guessed: the person enters it in Settings."""
    from medika.brain.redflags import COUNTRY_NUMBERS

    out = [EmergencyNumbers(country=code, name=_COUNTRY_NAMES[code], emergency=e, crisis=c,
                            crisis_name=n)
           for code, (e, c, n) in COUNTRY_NUMBERS.items() if code in _COUNTRY_NAMES]
    out.append(EmergencyNumbers(country="other", name="Somewhere else", emergency=None))
    return out
