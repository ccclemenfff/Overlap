"""Private personal-agent routes. Mount router with the host's owner/store dependencies."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import model, reports, screenshot_ocr
from .context import Change, InputIssue, MAX_BYTES, validate_text
from .feedback import Clarify, propose_feedback
from .projection import DiscoverySnapshot
from .storage import Conflict, Store

BASE = Path(__file__).resolve().parent
ImportSource = Literal["report", "conversation", "supplement"]


@lru_cache
def get_store():
    return Store(os.getenv("OVERLAP_AGENT_DB", str(BASE / ".state" / "agent.sqlite3")))


def get_owner():
    raise HTTPException(401, "需要宿主提供已认证的用户身份。")


Repository = Annotated[Store, Depends(get_store)]
Owner = Annotated[str, Depends(get_owner)]


def get_discovery_snapshot(repo: Repository, owner: Owner):
    return repo.discovery_snapshot(owner)


CurrentSnapshot = Annotated[DiscoverySnapshot, Depends(get_discovery_snapshot)]


def get_approved_previews(owner: Owner, snapshot: CurrentSnapshot) -> dict[str, str]:
    """The host can resolve disclosure for this owner, fact ID and fact revision."""
    return {}


router = APIRouter(prefix="/api/personal-agent")


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportForm(Form):
    version: int = Field(ge=0)
    source: ImportSource
    text: str = Field(max_length=MAX_BYTES)
    use_model: bool = False


class FeedbackForm(Form):
    version: int = Field(ge=0)
    text: str = Field(max_length=8000)
    target_id: str | None = None
    use_model: bool = False


class ReportForm(Form):
    version: int = Field(ge=0)
    text: str = Field(max_length=MAX_BYTES)
    filename: str | None = Field(default=None, max_length=255)
    source_label: str | None = Field(default=None, max_length=240)
    input_kind: Literal["report", "external_profile"] = "report"
    source_medium: Literal["text", "screenshot"] = "text"
    read_allowed: StrictBool
    use_model: bool = False


class DraftFeedback(Form):
    text: str = Field(max_length=8000)
    target_id: str | None = None
    use_model: bool = False


class CommitForm(Form):
    draft_id: str
    selected: list[str] = Field(min_length=1, max_length=300)


class ReviewForm(Form):
    version: int = Field(ge=0)
    confirmed: bool
    match_allowed: bool
    binding: dict | None = None


def current(repo, owner, version):
    actual, items = repo.read(owner)
    if version != actual:
        raise Conflict("上下文已更新，请刷新后重新核对。")
    return items


@router.get("/profile")
def profile(repo: Repository, owner: Owner):
    return {**repo.profile(owner), "model_available": model.enabled()}


def report_preview(repo, owner, form):
    if not form.read_allowed:
        raise InputIssue("请明确允许读取本次材料，再生成预览。")
    items = current(repo, owner, form.version)
    if form.input_kind == "external_profile":
        if form.use_model:
            raise InputIssue("外部画像采用本地逐句核对，请关闭模型处理。")
        report, parsed = reports.parse_external_profile(form.text, form.filename, form.source_label, form.source_medium)
    else:
        if form.source_medium != "text":
            raise InputIssue("请选择外部画像以核对截图中的文字。")
        report, parsed = reports.parse_report(form.text, form.filename, form.source_label, form.use_model)
    return repo.draft(owner, form.version, "report", reports.new_items(parsed, items), report=report)


@router.post("/reports/preview")
def preview_report(form: ReportForm, repo: Repository, owner: Owner):
    return report_preview(repo, owner, form)


def interpret(form, items):
    target = next((i for i in items if i.id == form.target_id), None)
    if form.target_id and not target:
        raise InputIssue("没有找到你选中的句子。")
    comment = validate_text(form.text, 8000)
    if target and target.external_quote:
        replacement = re.fullmatch(r"(?:请)?(?:改为|应改为|更正为|改成)[：:\s]*(.+)", comment, re.S)
        if replacement:
            wording = validate_text(replacement[1], 8000)
            if len(wording) > 1600:
                raise InputIssue("单句过长，请精简后修改。")
            revised = target.model_copy(update={"text": wording, "evidence": wording, "source": "sentence_comment",
                "source_hint": "本人对外部画像的修正", "confirmed": True, "match_allowed": False, "binding": None})
            return [Change(category="fact_correction", item_id=target.id, after=revised)]
    edits = (model.model_feedback if form.use_model else propose_feedback)(comment, items, target)
    originals = {i.id: i for i in items if i.external_quote}
    for edit in edits:
        if edit.after and edit.item_id in originals:
            original = originals[edit.item_id]
            edit.after.external_quote = original.external_quote
            edit.after.external_speaker = original.external_speaker
            edit.after.external_marker = original.external_marker
    return edits


@router.post("/reports/{draft_id}/feedback")
def revise_report(draft_id: str, form: DraftFeedback, repo: Repository, owner: Owner):
    version, report, changes = repo.report_draft(owner, draft_id)
    external = report.get("input_kind") == "external_profile"
    if external and form.use_model:
        raise InputIssue("外部画像采用本地逐句核对，请关闭模型处理。")
    try:
        edits = interpret(form, [c.after for c in changes if c.after])
    except Clarify as exc:
        return {"question": str(exc), "draft_id": draft_id, "version": version, "changes": [],
                "report": report}
    updated = reports.revise(changes, edits, report["id"])
    if external:
        for c in updated:
            if c.after:
                c.after.confirmed = c.after.match_allowed = False
                c.after.intent = "none"
                if c.after.external_quote:
                    c.after.kind = "inference"
    return repo.draft(owner, version, "report", updated, report=report, supersedes=draft_id)


@router.delete("/reports/{draft_id}", status_code=204)
def discard_report(draft_id: str, repo: Repository, owner: Owner):
    repo.discard_report(owner, draft_id)


def import_draft(repo, owner, form, filename=None):
    if form.source == "report":
        return report_preview(repo, owner, ReportForm(version=form.version, text=form.text,
            filename=filename, use_model=form.use_model, read_allowed=True))
    items = current(repo, owner, form.version)
    parsed = model.parse_import(form.text, form.source, form.use_model)
    return repo.draft(owner, form.version, form.source, reports.new_items(parsed, items))


@router.post("/imports/preview")
def preview(form: ImportForm, repo: Repository, owner: Owner):
    return import_draft(repo, owner, form)


@router.post("/imports/file")
async def preview_file(request: Request, repo: Repository, owner: Owner, source: ImportSource,
                       filename: str, version: Annotated[int, Query(ge=0)], use_model: bool = False):
    if Path(filename).suffix.lower() not in {".txt", ".md", ".markdown"}:
        raise InputIssue("请选择 .md、.markdown 或 .txt 文件。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise InputIssue("文件超过 256 KiB，请分段导入。")
        data.extend(chunk)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputIssue("无法读取文件，请另存为 UTF-8 编码。") from exc
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(import_draft, repo, owner, ImportForm(
        version=version, source=source, text=text, use_model=use_model), filename)


@router.post("/feedback/preview")
def feedback(form: FeedbackForm, repo: Repository, owner: Owner):
    if form.use_model:
        profile = repo.profile(owner)
        if profile["version"] != form.version:
            raise Conflict("上下文已更新，请刷新后重新核对。")
        external_reports = {r["id"] for r in profile["reports"] if r.get("input_kind") == "external_profile"}
        local_ids = {i.id for i in profile["items"] if i.report_id in external_reports or i.external_quote}
        if local_ids and (not form.target_id or form.target_id in local_ids):
            raise InputIssue("本次修正涉及仅在本地核对的外部画像，请关闭模型处理。")
        items = [i for i in profile["items"] if i.id not in local_ids]
    else:
        items = current(repo, owner, form.version)
    try:
        edits = interpret(form, items)
    except Clarify as exc:
        return {"question": str(exc), "version": form.version, "changes": []}
    return repo.draft(owner, form.version, "sentence_comment" if form.target_id else "overall_comment", edits)


@router.post("/commit")
def commit(form: CommitForm, repo: Repository, owner: Owner):
    return repo.commit(owner, form.draft_id, form.selected)


@router.put("/items/{item_id}/review")
def review(item_id: str, form: ReviewForm, repo: Repository, owner: Owner):
    return repo.review(owner, form.version, item_id, form.confirmed, form.match_allowed, form.binding)


@router.get("/versions")
def versions(repo: Repository, owner: Owner):
    return repo.history(owner)


@router.get("/discovery")
def discovery(repo: Repository, owner: Owner):
    return repo.discovery(owner)


@router.get("/discovery/context-view")
def context_view(repo: Repository, owner: Owner, snapshot: CurrentSnapshot,
                 previews: Annotated[dict, Depends(get_approved_previews)]):
    # The integrated store resolves live privacy grants inside its own transaction.
    return repo.engine_context(owner, previews, expected_version=snapshot.version)


@router.get("/discovery/changes")
def changes(repo: Repository, owner: Owner, after: Annotated[int, Query(ge=0)] = 0):
    return repo.changes_since(owner, after)


def register_errors(application):
    for cls, code in ((InputIssue, 422), (Conflict, 409), (model.ModelIssue, 502)):
        async def handle(request, exc, status=code):
            return JSONResponse(status_code=status, content={"detail": str(exc)})
        application.add_exception_handler(cls, handle)


app = FastAPI(title="Overlap · 个人 Agent")
# The standalone loopback app is a single-user demonstration.
app.dependency_overrides[get_owner] = lambda: "local"
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"])
register_errors(app)
app.include_router(router)
app.include_router(screenshot_ocr.router, prefix="/api/personal-agent", dependencies=[Depends(get_owner)])


@app.middleware("http")
async def same_origin(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse(status_code=403, content={"detail": "仅接受同源请求。"})
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


DIST = BASE / "web" / "dist"
app.mount("/assets", StaticFiles(directory=str(DIST / "assets"), check_dir=False), name="agent_assets")


@app.get("/", include_in_schema=False)
def index():
    if not (DIST / "index.html").exists():
        raise HTTPException(503, "请先在 personal_agent/web 运行 npm ci 和 npm run build。")
    return FileResponse(DIST / "index.html")

