"""Internal discovery adapter and the only participant projection."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
from itertools import combinations
from uuid import uuid4

from fastapi import HTTPException

from connection_discovery.engine import ACTIONS, discover
from connection_discovery.models import ConnectionOpportunity, ContextView
from personal_agent.storage import Store as AgentStore
from .agent_host import TOPICS, report_view

from .policy import CONTACTS, SUMMARIES


# Each use needs BOTH an active read grant and the independently granted use.
ELIGIBLE = """ FROM data d
    JOIN grants r ON (r.owner,r.source,r.field)=(d.owner,d.source,d.field)
        AND r.permission='data_access' AND r.purpose='import_context'
        AND r.audience='service' AND r.status='active'
    JOIN grants g ON (g.owner,g.source,g.field)=(d.owner,d.source,d.field)
        AND g.status='active'
    WHERE d.owner=? AND d.source='manual' """


def candidate(db, owner, now):
    rows = db.execute("""SELECT d.field,d.value,d.confirmed_at,r.id AS access,g.id AS use_id"""
                      + ELIGIBLE + """ AND (
        (d.field IN ('activity','invitation') AND g.permission='matching'
          AND g.purpose='discovery' AND g.audience='service') OR
        (d.field='summary' AND g.permission='disclosure' AND g.purpose='recommendation'
          AND g.audience='recommended_peer'))""", (owner,))
    fields = {r["field"]: r for r in rows}
    if fields.keys() != {"activity", "invitation", "summary"}:
        return None
    activity, invite = fields["activity"], fields["invitation"]
    start = datetime.fromisoformat(invite["confirmed_at"])
    end = start + timedelta(days=7)
    if not start <= now < end:
        return None
    evidence = dict(source_ref="manual", confirmed=True, read=True, match=True)
    fact = dict(**evidence, id="activity", role="activity", key=activity["value"],
                confirmed_on=activity["confirmed_at"][:10], detail=activity["value"],
                preview=SUMMARIES[fields["summary"]["value"]])
    invitation = dict(**evidence, id="invitation", scene="activity", channel="overlap",
                      topics=[invite["value"]], confirmed_on=start.date(), detail=invite["value"],
                      window={"start": start.date(), "end": end.date()})
    view = dict(user_id=owner, version="current", facts=[fact], invitations=[invitation],
                policy=dict(source_ref="manual", enabled=True, excluded_scenes=[],
                            excluded_topics=[], blocked_users=[]))
    refs = {r[col] for r in fields.values() for col in ("access", "use_id")}
    return ContextView.model_validate(view), refs, end


def contact_grants(db, owner):
    # Bind already approved contact fields without reading their values into discovery.
    refs = set()
    contact_refs = db.execute("SELECT d.field,r.id,g.id" + ELIGIBLE + """
        AND g.permission='disclosure' AND g.purpose='introduction'
        AND g.audience='mutually_accepted_peer'""", (owner,))
    for field, read_id, disclosure_id in contact_refs:
        if field in CONTACTS:
            refs.update((read_id, disclosure_id))
    return refs


@dataclass
class Offer:
    subject: str
    result: ConnectionOpportunity
    views: dict[str, ContextView]
    grants: set[str]
    signature: str
    expires: datetime

    def summary(self, owner):
        return " ".join(self.result.preview_for[owner])

    def explanation(self, owner):
        result = self.result
        view = self.views[owner]
        ids = {ref.id for ref in result.evidence if ref.user_id == owner}
        invite = next(i for i in view.invitations if i.id in ids)
        return {"scene": result.opportunity_type, "action": ACTIONS[result.opportunity_type],
                **({"own_invitation": invite.detail} if self.subject.startswith("reviewed:") else {}),
                "own_evidence": [{"id": f.id, "role": f.role, "topic": TOPICS.get(f.key, "本人确认的主题")}
                                 for f in view.facts if f.id in ids],
                "own_window": invite.window.model_dump(mode="json"),
                "why_now": "双方确认的邀请均在有效期内。",
                "disclosure": "对方仅可看到你批准的预览。双方接受后才展示已授权的介绍字段。"}


def offers(db, a, b, now, *, oid=None, subject=None):
    if subject and subject.startswith("campus-gym:"):
        from .campus import offer as campus_offer
        found = campus_offer(db, a, b, now)
        if found and found.subject == subject:
            yield found
        return
    if subject and subject.startswith("reviewed:"):
        from .reviewed import restore_offer
        offer = restore_offer(db, oid, now)
        if offer is not None and offer.subject == subject:
            yield offer
        return
    snapshots = {u: AgentStore.discovery_snapshot_in(db, u) for u in (a, b)}
    if any(s.unresolved_restriction for s in snapshots.values()):
        return
    # Evaluate manual activities and reviewed reports separately. Manual summary grants
    # cannot satisfy the engine's per-fact preview requirement on a report opportunity.
    modes = ("agent", "manual")
    if subject is not None:
        modes = ("agent",) if subject.startswith("agent:") else ("manual",)
    for mode in modes:
        views, used, previews, reads = {}, set(), {}, {}
        cutoff = datetime.max.replace(tzinfo=timezone.utc)
        for uid, snap in snapshots.items():
            if mode == "manual":
                manual = candidate(db, uid, now)
                if not manual:
                    break
                view, refs, end = manual
                policy = snap.view.policy.model_copy(update={"enabled": True})
                views[uid] = view.model_copy(update={"policy": policy})
                used.update(refs)
                cutoff = min(cutoff, end)
            else:
                if not snap.view.policy.enabled:
                    break
                views[uid], item_reads, rows = report_view(db, uid, snap, oid)
                reads.update({(uid, key): gid for key, gid in item_reads.items()})
                previews.update({(uid, key): r["id"] for key, r in rows.items()})
        if len(views) != 2:
            continue
        result = discover({"contexts": list(views.values()), "as_of": now.date()})
        for op in result.opportunities:
            if op.decision != "Recommend":
                continue
            key = "agent:" + op.opportunity_id if mode == "agent" else views[a].facts[0].key
            if subject is not None and key != subject:
                continue
            refs = used.copy()
            revisions = []
            if mode == "agent":
                for e in op.evidence:
                    if e.role == "policy":
                        continue
                    refs.add(reads[e.user_id, e.id])
                    if (e.user_id, e.id) in previews:
                        refs.add(previews[e.user_id, e.id])
                    revision = db.execute("SELECT max(version) FROM history WHERE owner=? AND item_id=?",
                                          (e.user_id, e.id)).fetchone()[0]
                    revisions.append((e.user_id, e.id, revision))
            end = op.timing.window.end
            if end < date.max:
                cutoff_day = datetime.combine(end + timedelta(days=1), time.min, timezone.utc)
            else:
                cutoff_day = datetime.max.replace(tzinfo=timezone.utc)
            yield Offer(key, op, views, refs, json.dumps(sorted(revisions)), min(cutoff, cutoff_day))


def insert_offer(db, a, b, offer):
    oid = uuid4().hex
    inserted = db.execute("""INSERT INTO opportunities(id,a,b,subject,state,expires_at)
        VALUES(?,?,?,?,'Pending',?) ON CONFLICT(a,b,subject) DO NOTHING""",
                          (oid, a, b, offer.subject, offer.expires.isoformat()))
    if not inserted.rowcount:
        return None
    grants = offer.grants | contact_grants(db, a) | contact_grants(db, b)
    db.executemany("INSERT INTO dependencies VALUES(?,?)", [(oid, gid) for gid in grants])
    db.execute("INSERT INTO offer_evidence VALUES(?,?)", (oid, offer.signature))
    return oid


def generate(store):
    """Trusted worker. Participants cannot select a target for discovery."""
    created = 0
    with store.tx() as db:
        now = store.clock()
        users = [r["id"] for r in db.execute("SELECT id FROM users ORDER BY id")]
        for a, b in combinations(users, 2):
            for offer in offers(db, a, b, now):
                created += int(insert_offer(db, a, b, offer) is not None)
        from . import campus
        created += campus.generate(store, db, now)
    return created


TERMINAL = {"Expired", "Rejected", "Revoked"}
HIDDEN = TERMINAL | {"Deferred"}


def current(db, owner, oid, now):
    row = db.execute("SELECT * FROM opportunities WHERE id=? AND (a=? OR b=?)",
                     (oid, owner, owner)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    op = dict(row)
    if op["state"] not in TERMINAL:
        missing = db.execute("""SELECT 1 FROM dependencies x JOIN grants g ON x.grant_id=g.id
            WHERE x.opportunity=? AND g.status!='active' LIMIT 1""", (oid,)).fetchone()
        if missing:
            op["state"] = "Revoked"
        elif now >= datetime.fromisoformat(op["expires_at"]):
            op["state"] = "Expired"
        else:
            offer = next(offers(db, op["a"], op["b"], now, oid=oid, subject=op["subject"]), None)
            bound = db.execute("SELECT signature FROM offer_evidence WHERE opportunity=?", (oid,)).fetchone()
            grants = {r[0] for r in db.execute("SELECT grant_id FROM dependencies WHERE opportunity=?", (oid,))}
            # Old manual cards already bound their data through dependencies, before
            # report revision signatures existed. Report cards always need a signature.
            signature = bound["signature"] if bound else "[]"
            if not offer or signature != offer.signature or not offer.grants.issubset(grants):
                op["state"] = "Revoked"
            else:
                op["_offer"] = offer
        if op["state"] != row["state"]:
            db.execute("UPDATE opportunities SET state=?,deferred_by=NULL WHERE id=?", (op["state"], oid))
    return op


def project(db, op, owner):
    side = "A" if op["a"] == owner else "B"
    peer = op["b"] if side == "A" else op["a"]
    response = {"id": op["id"], "state": op["state"], "your_side": side}
    if op["state"] in HIDDEN:
        return response
    uses = """ AND g.permission='disclosure'
        AND r.id IN (SELECT grant_id FROM dependencies WHERE opportunity=?)
        AND g.id IN (SELECT grant_id FROM dependencies WHERE opportunity=?) """
    args = (peer, op["id"], op["id"])
    offer = op["_offer"]
    response["summary"] = offer.summary(owner)
    response["explanation"] = offer.explanation(owner)
    if op["state"] == "Mutual Accepted":
        rows = db.execute("SELECT d.field,d.value" + ELIGIBLE + uses + """
            AND g.purpose='introduction' AND g.audience='mutually_accepted_peer'
            AND d.field IN ('phone','email','display_name')""", args)
        response["introduction"] = {r["field"]: r["value"] for r in rows}
    return response


def decide(db, op, owner, action):
    state = op["state"]
    side = "A" if owner == op["a"] else "B"
    mine = "Accepted by " + side
    if state in TERMINAL:
        raise HTTPException(409, "Connection closed")
    deferred_by = None
    if action == "revoke":
        state = "Revoked"
    elif action == "reject":
        state = "Rejected"
    elif state == "Deferred":
        if action != "resume" or op["deferred_by"] != owner:
            raise HTTPException(409, "Connection paused")
        state = "Pending"
    elif action == "accept":
        if state == "Pending" or state == mine:
            state = mine
        else:
            state = "Mutual Accepted"
    elif action == "defer" and state != "Mutual Accepted":
        state, deferred_by = "Deferred", owner
    else:
        raise HTTPException(409, "Unavailable transition")
    db.execute("UPDATE opportunities SET state=?,deferred_by=? WHERE id=?", (state, deferred_by, op["id"]))
    return dict(op, state=state, deferred_by=deferred_by)
