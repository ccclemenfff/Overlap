from collections import Counter
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

from personal_agent.context import InputIssue, MAX_BYTES, extract
from .connections import current, decide, project
from .policy import Grant
from .store import Store, digest, require_access


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accept", "reject", "defer", "resume", "revoke"]


def create_app(store: Store):
    app = FastAPI(title="Overlap Privacy & Consent")
    bearer = HTTPBearer(auto_error=False)

    @app.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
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
            return project(db, decide(db, op, owner, body.action), owner)

    return app
