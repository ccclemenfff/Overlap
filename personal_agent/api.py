"""Private personal-agent routes. Mount router with the host's owner/store dependencies."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import model
from .context import Change, InputIssue, MAX_BYTES, validate_text
from .feedback import Clarify, propose_feedback
from .storage import Conflict, Store

BASE = Path(__file__).resolve().parent
ImportSource = Literal["report", "conversation", "supplement"]


@lru_cache
def get_store():
    return Store(os.getenv("OVERLAP_AGENT_DB", str(BASE / ".state" / "agent.sqlite3")))


def get_owner():
    # For the loopback demo only. The integrated backend overrides this dependency.
    return "local"


Repository = Annotated[Store, Depends(get_store)]
Owner = Annotated[str, Depends(get_owner)]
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


def import_draft(repo, owner, form):
    items = current(repo, owner, form.version)
    parsed = model.parse_import(form.text, form.source, form.use_model)
    seen = {i.text.strip().rstrip("。.!！") for i in items}
    edits = []
    for item in parsed:
        key = item.text.strip().rstrip("。.!！")
        if key not in seen:
            edits.append(Change(item_id=item.id, after=item, category="import"))
            seen.add(key)
    if not edits:
        raise InputIssue("这些内容已存在，没有新的线索。")
    return repo.draft(owner, form.version, form.source, edits)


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
        version=version, source=source, text=text, use_model=use_model))


@router.post("/feedback/preview")
def feedback(form: FeedbackForm, repo: Repository, owner: Owner):
    items = current(repo, owner, form.version)
    target = next((i for i in items if i.id == form.target_id), None)
    if form.target_id and not target:
        raise InputIssue("没有找到你选中的句子。")
    comment = validate_text(form.text, 8000)
    try:
        edits = (model.model_feedback if form.use_model else propose_feedback)(comment, items, target)
    except Clarify as exc:
        return {"question": str(exc), "version": form.version, "changes": []}
    return repo.draft(owner, form.version, "sentence_comment" if target else "overall_comment", edits)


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
def context_view(repo: Repository, owner: Owner):
    return repo.engine_context(owner)


@router.get("/discovery/changes")
def changes(repo: Repository, owner: Owner, after: Annotated[int, Query(ge=0)] = 0):
    return repo.changes_since(owner, after)


def register_errors(application):
    for cls, code in ((InputIssue, 422), (Conflict, 409), (model.ModelIssue, 502)):
        async def handle(request, exc, status=code):
            return JSONResponse(status_code=status, content={"detail": str(exc)})
        application.add_exception_handler(cls, handle)


app = FastAPI(title="Overlap · 个人 Agent")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"])
register_errors(app)
app.include_router(router)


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

