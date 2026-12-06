"""Owner-scoped report projection and explicit, revision-bound anonymous wording."""
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from personal_agent.context import Change
from personal_agent.storage import Store as AgentStore
from .store import invalidate


# Only reviewed public vocabulary can be proposed. Private fact.detail is never a fallback.
TOPICS = {"binaural-mix": "双耳混音", "plain-language": "易读文案",
          "correction-right": "让听众参与公共播报纠错",
          "reading": "阅读", "walking": "散步", "language_exchange": "语言交流"}
ROLES = {"need": "希望得到有关{}的帮助。", "skill": "愿意分享{}方面的经验。",
         "activity": "愿意一起参加{}活动。", "perspective": "想交流{}的做法和难点。"}


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=600)
    purpose: Literal["recommendation"]
    audience: Literal["recommended_peer"]


def live_previews(db, owner, snapshot, oid=None):
    query = """SELECT g.field,g.id,p.revision,p.text FROM grants g JOIN item_previews p
        ON p.grant_id=g.id WHERE g.owner=? AND g.source='agent_item' AND g.permission='disclosure'
        AND g.purpose='recommendation' AND g.audience='recommended_peer' AND g.status='active'"""
    args = [owner]
    if oid:
        query += " AND g.id IN (SELECT grant_id FROM dependencies WHERE opportunity=?)"
        args.append(oid)
    return {r["field"]: r for r in db.execute(query, args)
            if snapshot.fact_versions.get(r["field"]) == r["revision"]}


def report_reads(db, owner):
    return dict(db.execute("""SELECT i.id,g.id FROM items i JOIN grants g
        ON g.owner=i.owner AND g.source='agent_report' AND g.field=json_extract(i.data,'$.report_id')
        WHERE i.owner=? AND g.permission='data_access' AND g.purpose='import_context'
        AND g.audience='service' AND g.status='active'""", (owner,)))


def report_view(db, owner, snapshot, oid=None):
    reads = report_reads(db, owner)
    previews = live_previews(db, owner, snapshot, oid)
    view = snapshot.with_previews({key: r["text"] for key, r in previews.items()})
    view = view.model_copy(update={"facts": [f for f in view.facts if f.id in reads],
                                   "invitations": [i for i in view.invitations if i.id in reads]})
    return view, reads, previews


def proposal(db, owner, item_id):
    snapshot = AgentStore.discovery_snapshot_in(db, owner)
    fact = next((f for f in snapshot.view.facts if f.id == item_id), None)
    if not fact or item_id not in report_reads(db, owner):
        raise HTTPException(404, "No eligible fact")
    if fact.key not in TOPICS or fact.role not in ROLES:
        raise HTTPException(422, "No reviewed anonymous wording for this fact")
    return Approval(text=ROLES[fact.role].format(TOPICS[fact.key]), revision=snapshot.fact_versions[item_id],
                    purpose="recommendation", audience="recommended_peer")


def approve(store, db, owner, item_id, body):
    if proposal(db, owner, item_id) != body:
        raise HTTPException(409, "Review the current wording and revision")
    row = db.execute("""SELECT g.id,p.revision,p.text FROM grants g JOIN item_previews p ON p.grant_id=g.id
        WHERE g.owner=? AND g.source='agent_item' AND g.field=? AND g.status='active'""",
                     (owner, item_id)).fetchone()
    if row and (row["revision"], row["text"]) == (body.revision, body.text):
        return {"id": row["id"], **body.model_dump()}
    if row:
        store.revoke(db, owner, row["id"])
    gid = uuid4().hex
    db.execute("""INSERT INTO grants(id,owner,source,field,permission,purpose,audience,granted_at,status)
        VALUES(?,?,'agent_item',?,'disclosure',?,?,?,'active')""",
               (gid, owner, item_id, body.purpose, body.audience, store.clock().isoformat()))
    db.execute("INSERT INTO item_previews VALUES(?,?,?)", (gid, body.revision, body.text))
    return {"id": gid, **body.model_dump()}


class ParticipantAgent(AgentStore):
    def __init__(self, path, clock):
        super().__init__(path)
        self.clock = clock

    def engine_context(self, owner, approved_previews=None, *, expected_version=None):
        with self.transaction(False) as db:
            snapshot = self.discovery_snapshot_in(db, owner)
            if expected_version is not None and expected_version != snapshot.version:
                raise HTTPException(409, "Context changed")
            view, _, _ = report_view(db, owner, snapshot)
            return view

    def apply(self, db, owner, version, source, edits):
        super().apply(db, owner, version, source, edits)
        from .connections import current
        now = self.clock()
        if source == "report":
            # Agent commit stores the explicit per-upload receipt in this transaction.
            # Use the report's identity, never a blanket grant for imported reports.
            report_ids = {edit.after.report_id for edit in edits if edit.after and edit.after.report_id}
            db.executemany("""INSERT INTO grants(id,owner,source,field,permission,purpose,audience,granted_at,status)
                SELECT lower(hex(randomblob(16))),m.owner,'agent_report',m.id,'data_access','import_context',
                       'service',json_extract(m.data,'$.created_at'),'active' FROM report_metadata m
                WHERE m.owner=? AND m.id=? AND json_extract(m.data,'$.read_allowed')=1 AND NOT EXISTS
                (SELECT 1 FROM grants g WHERE g.owner=m.owner AND g.source='agent_report' AND g.field=m.id)
                """, [(owner, rid) for rid in report_ids])
        for edit in edits:
            from .campus import forget_item
            forget_item(db, owner, edit.item_id, now.isoformat())
            rows = db.execute("""UPDATE grants SET status='revoked',revoked_at=? WHERE owner=?
                AND source='agent_item' AND field=? AND status='active' RETURNING id""",
                              (now.isoformat(), owner, edit.item_id)).fetchall()
            for row in rows:
                invalidate(db, row["id"])
        ids = db.execute("""SELECT id FROM opportunities WHERE (a=? OR b=?)
            AND state NOT IN ('Rejected','Revoked','Expired')""", (owner, owner)).fetchall()
        for row in ids:
            current(db, owner, row["id"], now)

    def withdraw_report(self, db, owner, report_id):
        rows = db.execute("""SELECT id FROM items WHERE owner=? AND json_extract(data,'$.report_id')=?""",
                          (owner, report_id))
        removals = [Change(category="data_deletion", item_id=r["id"], after=None) for r in rows]
        if removals:
            self.apply(db, owner, self.version(db, owner) + 1, "report_withdrawal", removals)
