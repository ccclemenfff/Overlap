"""Explicit choices for the existing manual activity pilot, stored atomically."""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from .policy import Grant

FieldName = Literal["activity", "invitation", "summary", "email"]
PURPOSE = {
    "activity": ("matching", "discovery", "service"),
    "invitation": ("matching", "discovery", "service"),
    "summary": ("disclosure", "recommendation", "recommended_peer"),
    "email": ("disclosure", "introduction", "mutually_accepted_peer"),
}


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    value: str = Field(min_length=1, max_length=254)
    allow_read: Literal[True]
    allow_use: Literal[True]


def router_for(store, actor):
    router = APIRouter(prefix="/me/pilot-fields")

    @router.get("")
    def mine(owner=Depends(actor)):
        with store.tx(write=False) as db:
            rows = db.execute("""SELECT d.field, d.value, d.confirmed_at, g.permission
                FROM data d JOIN grants g ON (g.owner,g.source,g.field)=(d.owner,d.source,d.field)
                WHERE d.owner=? AND d.source='manual' AND g.status='active' AND
                    g.permission IN ('matching','disclosure') AND EXISTS (
                        SELECT 1 FROM grants r WHERE (r.owner,r.source,r.field)=(d.owner,d.source,d.field)
                        AND r.status='active' AND r.purpose='import_context')""", (owner,))
            return {r["field"]: dict(r) for r in rows if r["field"] in PURPOSE}

    @router.put("/{field}", status_code=204)
    def select(field: FieldName, choice: Selection, owner=Depends(actor)):
        with store.tx() as db:
            scope = {"source": "manual", "field": field}
            store.grant(db, owner, Grant(**scope, permission="data_access", purpose="import_context", audience="service"))
            store.put(db, owner, "manual", field, choice.value)
            permission, purpose, audience = PURPOSE[field]
            store.grant(db, owner, Grant(**scope, permission=permission, purpose=purpose, audience=audience))

    @router.delete("/{field}", status_code=204)
    def withdraw(field: FieldName, owner=Depends(actor)):
        with store.tx() as db:
            active = db.execute("""SELECT id FROM grants WHERE owner=? AND source='manual'
                AND field=? AND status='active'""", (owner, field)).fetchall()
            for row in active:
                store.revoke(db, owner, row["id"])

    return router
