"""Private participant answers and whole-database counts for a local researcher."""
from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Literal, get_args

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict


Willing = Literal["yes", "no", "unsure"]
Burden = Literal["none", "some", "too_much", "unsure"]


class Answers(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    willing: Willing | None = None
    burden: Burden | None = None


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS participant_feedback(
        opportunity TEXT NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
        owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        willing TEXT CHECK(willing IN ('yes','no','unsure')),
        burden TEXT CHECK(burden IN ('none','some','too_much','unsure')),
        PRIMARY KEY(opportunity,owner), CHECK(willing IS NOT NULL OR burden IS NOT NULL)
    ) WITHOUT ROWID""")


def require_participant(db, owner, oid):
    # All eight states retain a private history card for each member. A feedback
    # request needs only that membership, never a peer profile or a state update.
    if not db.execute("SELECT 1 FROM opportunities WHERE id=? AND (a=? OR b=?)",
                      (oid, owner, owner)).fetchone():
        raise HTTPException(404, "Not found")


def forget(db, owner, oid):
    db.execute("DELETE FROM participant_feedback WHERE opportunity=? AND owner=?", (oid, owner))


def router_for(store, actor):
    router = APIRouter(prefix="/me/opportunities/{oid}/feedback")

    @router.get("", response_model=Answers)
    def read(oid: str, owner=Depends(actor)):
        with store.tx(write=False) as db:
            require_participant(db, owner, oid)
            row = db.execute("""SELECT willing,burden FROM participant_feedback
                WHERE opportunity=? AND owner=?""", (oid, owner)).fetchone()
            return Answers(**dict(row)) if row else Answers()

    @router.put("", response_model=Answers)
    def replace(oid: str, body: Answers, owner=Depends(actor)):
        with store.tx() as db:
            require_participant(db, owner, oid)
            if body.willing is None and body.burden is None:
                forget(db, owner, oid)
            else:
                db.execute("""INSERT INTO participant_feedback(opportunity,owner,willing,burden)
                    VALUES(?,?,?,?) ON CONFLICT(opportunity,owner) DO UPDATE SET
                    willing=excluded.willing,burden=excluded.burden""", (oid, owner, body.willing, body.burden))
        return body

    @router.delete("", status_code=204)
    def withdraw(oid: str, owner=Depends(actor)):
        with store.tx() as db:
            require_participant(db, owner, oid)
            forget(db, owner, oid)
        return Response(status_code=204)

    return router


def summary(path: Path):
    """A read-only snapshot. Legacy opportunities are eligible, with zero answers."""
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        opportunities = db.execute("SELECT count(*) FROM opportunities").fetchone()[0]
        eligible = opportunities * 2
        exists = db.execute("""SELECT 1 FROM sqlite_schema
            WHERE type='table' AND name='participant_feedback'""").fetchone()
        result = {"opportunities": opportunities, "eligible_responses": eligible,
                  "responses": db.execute("SELECT count(*) FROM participant_feedback").fetchone()[0] if exists else 0}
        for field, options in (("willing", get_args(Willing)), ("burden", get_args(Burden))):
            counts = dict.fromkeys(options, 0)
            if exists:
                # field is one of the two fixed names above, never a CLI argument.
                counts.update(db.execute(f"""SELECT {field},count(*) FROM participant_feedback
                    WHERE {field} IS NOT NULL GROUP BY {field}"""))
            answered = sum(counts.values())
            result[field] = {"answered": answered, "unanswered": eligible - answered, "counts": counts}
    return result
