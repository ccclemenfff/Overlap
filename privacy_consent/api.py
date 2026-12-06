from collections import Counter
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from personal_agent.context import InputIssue, MAX_BYTES, extract
from personal_agent import api as personal
from personal_agent import screenshot_ocr
from .agent_host import Approval, approve, proposal
from . import participant_feedback, reviewed
from .connections import TERMINAL, current, decide, project
from .policy import Grant
from . import pilot_fields
from .store import Store, digest, require_access


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accept", "reject", "defer", "resume", "revoke"]


def create_app(store: Store, *, fictional_lan=False):
    app = FastAPI(title="Overlap Privacy & Consent")
    bearer = HTTPBearer(auto_error=False)

    @app.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        if request.url.path == "/pilot" or request.url.path.startswith("/pilot/"):
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; "
                "form-action 'none'; base-uri 'none'; object-src 'none'")
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    def actor(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if credentials:
            with store.tx() as db:
                user = db.execute("SELECT id FROM users WHERE token_hash=?",
                                  (digest(credentials.credentials),)).fetchone()
                if user:
                    return user["id"]
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})

    # Publish the reviewed-report workflow only. The standalone legacy import routes
    # do not require a per-upload read_allowed flag.
    from . import campus
    app.include_router(campus.router_for(store, actor))
    app.include_router(reviewed.router_for(store, actor))
    routes = {personal.profile, personal.preview_report, personal.revise_report, personal.discard_report,
              personal.feedback, personal.commit, personal.review, personal.versions, personal.changes}
    app.include_router(APIRouter(routes=[r for r in personal.router.routes if r.endpoint in routes]))
    app.include_router(screenshot_ocr.router, prefix="/api/personal-agent", dependencies=[Depends(actor)])
    app.dependency_overrides[personal.get_owner] = actor
    app.dependency_overrides[personal.get_store] = lambda: store.agent
    personal.register_errors(app)

    @app.get("/api/personal-agent/discovery/context-view")
    def owner_projection(owner=Depends(actor)):
        return store.agent.engine_context(owner)

    @app.get("/me/items/{item_id}/preview")
    def preview_proposal(item_id: str, owner=Depends(actor)):
        with store.tx() as db:
            return proposal(db, owner, item_id)

    @app.put("/me/items/{item_id}/preview")
    def approve_preview(item_id: str, body: Approval, owner=Depends(actor)):
        with store.tx() as db:
            return approve(store, db, owner, item_id, body)

    @app.get("/me")
    def me(owner=Depends(actor)):
        return {"id": owner}

    @app.get("/me/grants")
    def grants(owner=Depends(actor)):
        with store.tx() as db:
            return [dict(r) for r in db.execute("SELECT * FROM grants WHERE owner=? ORDER BY rowid", (owner,))]

    @app.post("/me/grants")
    def authorize(grant: Grant, owner=Depends(actor)):
        with store.tx() as db:
            return store.grant(db, owner, grant)

    @app.delete("/me/grants/{gid}", status_code=204)
    def revoke(gid: str, owner=Depends(actor)):
        with store.tx() as db:
            store.revoke(db, owner, gid)
        return Response(status_code=204)

    @app.put("/me/data/{source}/{field}", status_code=204)
    async def import_field(source: str, field: str, request: Request, owner=Depends(actor)):
        # Inspect permission before consuming incoming personal content.
        with store.tx() as db:
            original = require_access(db, owner, source, field)
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "Field too large")
            data.extend(chunk)
        try:
            value = data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(422, "Invalid UTF-8")
        with store.tx() as db:
            if require_access(db, owner, source, field) != original:
                raise HTTPException(409, "Access changed during import")
            store.put(db, owner, source, field, value)
        return Response(status_code=204)

    @app.get("/me/understanding/{source}")
    def understand(source: Literal["report", "conversation"], owner=Depends(actor)):
        field = "raw" if source == "conversation" else "text"
        with store.tx() as db:
            require_access(db, owner, source, field)
            require_access(db, owner, source, field, "understand")
            row = db.execute("SELECT value FROM data WHERE owner=? AND source=? AND field=?",
                             (owner, source, field)).fetchone()
            if not row:
                raise HTTPException(404, "Not found")
            try:
                items = extract(row["value"], source)
            except InputIssue:
                raise HTTPException(422, "No usable context")
            return {"kinds": Counter(i.kind for i in items), "intents": Counter(i.intent for i in items)}

    @app.get("/me/opportunities")
    def opportunities(owner=Depends(actor)):
        with store.tx() as db:
            ids = db.execute("SELECT id FROM opportunities WHERE a=? OR b=? ORDER BY rowid", (owner, owner))
            now = store.clock()
            return [project(db, current(db, owner, row["id"], now), owner) for row in ids]

    @app.get("/me/opportunities/{oid}")
    def opportunity(oid: str, owner=Depends(actor)):
        with store.tx() as db:
            return project(db, current(db, owner, oid, store.clock()), owner)

    @app.post("/me/opportunities/{oid}/decision")
    def decision(oid: str, body: Decision, owner=Depends(actor)):
        with store.tx() as db:
            op = current(db, owner, oid, store.clock())
            if op["state"] not in TERMINAL:
                return project(db, decide(db, op, owner, body.action), owner)
        # Commit expiry or policy invalidation discovered on this very request.
        raise HTTPException(409, "Connection closed")

    app.include_router(participant_feedback.router_for(store, actor))
    app.include_router(pilot_fields.router_for(store, actor))
    @app.get("/pilot-config", include_in_schema=False)
    def pilot_config():
        return {"fictional_lan": fictional_lan}

    app.mount("/pilot", StaticFiles(directory=Path(__file__).with_name("pilot_web"), html=True),
              name="participant-pilot")
    return app
