"""SQLite transactions serialize grants, projections, decisions and invalidations."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import secrets
import sqlite3
from uuid import uuid4

from fastapi import HTTPException

from .policy import Grant, validate_value
from . import participant_feedback, reevaluation


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS grants(
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id),
    source TEXT NOT NULL, field TEXT NOT NULL, permission TEXT NOT NULL,
    purpose TEXT NOT NULL, audience TEXT NOT NULL,
    granted_at TEXT NOT NULL, revoked_at TEXT,
    status TEXT NOT NULL CHECK(status IN ('active','revoked')),
    CHECK((status='active') = (revoked_at IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS active_scope ON grants(
    owner,source,field,permission,purpose,audience
) WHERE status='active';
CREATE TABLE IF NOT EXISTS data(
    owner TEXT NOT NULL REFERENCES users(id), source TEXT NOT NULL, field TEXT NOT NULL,
    value TEXT NOT NULL, confirmed_at TEXT NOT NULL, PRIMARY KEY(owner,source,field)
);
CREATE TABLE IF NOT EXISTS opportunities(
    id TEXT PRIMARY KEY, a TEXT NOT NULL REFERENCES users(id), b TEXT NOT NULL REFERENCES users(id),
    subject TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN
        ('Pending','Accepted by A','Accepted by B','Mutual Accepted','Deferred','Rejected','Expired','Revoked')),
    deferred_by TEXT, expires_at TEXT NOT NULL, UNIQUE(a,b,subject), CHECK(a<b)
);
CREATE TABLE IF NOT EXISTS dependencies(
    opportunity TEXT NOT NULL REFERENCES opportunities(id), grant_id TEXT NOT NULL REFERENCES grants(id),
    PRIMARY KEY(opportunity,grant_id)
);
CREATE INDEX IF NOT EXISTS by_grant ON dependencies(grant_id);
CREATE TABLE IF NOT EXISTS item_previews(
    grant_id TEXT PRIMARY KEY REFERENCES grants(id), revision INTEGER NOT NULL, text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS offer_evidence(
    opportunity TEXT PRIMARY KEY REFERENCES opportunities(id), signature TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_reviews(
    id TEXT PRIMARY KEY, day TEXT NOT NULL, case_id TEXT NOT NULL,
    a TEXT NOT NULL REFERENCES users(id), b TEXT NOT NULL REFERENCES users(id),
    item_ids TEXT NOT NULL, processor TEXT NOT NULL, evidence_signature TEXT NOT NULL,
    approved_a INTEGER NOT NULL DEFAULT 0, approved_b INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open', receipt TEXT,
    opportunity TEXT UNIQUE REFERENCES opportunities(id),
    UNIQUE(day,case_id,processor), CHECK(a<>b)
);
"""


def utcnow():
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, path, clock=utcnow):
        from .agent_host import ParticipantAgent
        from . import campus
        self.path = path
        self.clock = clock
        with self.tx() as db:
            db.executescript(SCHEMA)
        self.agent = ParticipantAgent(path, clock)
        with self.tx() as db:
            reevaluation.install(db)
            participant_feedback.install(db)
            campus.install(db)

    @contextmanager
    def tx(self, *, write=True):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()  # rolls back any uncommitted transaction

    def create_user(self):
        uid, token = uuid4().hex, secrets.token_urlsafe(32)
        with self.tx() as db:
            db.execute("INSERT INTO users VALUES(?,?)", (uid, digest(token)))
        return uid, token

    def grant(self, db, owner, grant: Grant):
        grant.check()
        scope = (owner, grant.source, grant.field, grant.permission, grant.purpose, grant.audience)
        existing = db.execute("""SELECT * FROM grants WHERE owner=? AND source=? AND field=?
            AND permission=? AND purpose=? AND audience=? AND status='active'""", scope).fetchone()
        if existing:
            return dict(existing)
        gid = uuid4().hex
        db.execute("""INSERT INTO grants(id,owner,source,field,permission,purpose,audience,granted_at,status)
            VALUES(?,?,?,?,?,?,?,?,'active')""", (gid, *scope, self.clock().isoformat()))
        return dict(db.execute("SELECT * FROM grants WHERE id=?", (gid,)).fetchone())

    def revoke(self, db, owner, gid):
        row = db.execute("SELECT * FROM grants WHERE owner=? AND id=?", (owner, gid)).fetchone()
        if not row:
            raise HTTPException(404, "Not found")
        if row["status"] == "active":
            db.execute("UPDATE grants SET status='revoked',revoked_at=? WHERE id=?",
                       (self.clock().isoformat(), gid))
            invalidate(db, gid)
            if row["source"] == "agent_report":
                self.agent.withdraw_report(db, owner, row["field"])
            elif row["source"] == "campus_routine" and row["permission"] == "matching":
                from .campus import retire
                retire(db, owner, row["field"], self.clock().isoformat())
            elif row["purpose"] == "import_context":
                db.execute("DELETE FROM data WHERE owner=? AND source=? AND field=?",
                           (owner, row["source"], row["field"]))

    def put(self, db, owner, source, field, value):
        access = require_access(db, owner, source, field)
        value = validate_value(source, field, value)
        key = (owner, source, field)
        old = db.execute("SELECT value FROM data WHERE owner=? AND source=? AND field=?", key).fetchone()
        if old and old["value"] == value:
            return
        if old:
            invalidate(db, access)
        db.execute("""INSERT INTO data(owner,source,field,value,confirmed_at) VALUES(?,?,?,?,?)
            ON CONFLICT(owner,source,field) DO UPDATE SET value=excluded.value,
            confirmed_at=excluded.confirmed_at""", (*key, value, self.clock().isoformat()))


def digest(token):
    return sha256(token.encode()).hexdigest()


def require_access(db, owner, source, field, purpose="import_context"):
    row = db.execute("""SELECT id FROM grants WHERE owner=? AND source=? AND field=?
        AND permission='data_access' AND purpose=? AND audience='service' AND status='active'""",
                     (owner, source, field, purpose)).fetchone()
    if not row:
        raise HTTPException(403, "Data access required")
    return row["id"]


def invalidate(db, gid):
    db.execute("""UPDATE opportunities SET state='Revoked',deferred_by=NULL
        WHERE id IN (SELECT opportunity FROM dependencies WHERE grant_id=?)
        AND state NOT IN ('Rejected','Revoked','Expired')""", (gid,))
