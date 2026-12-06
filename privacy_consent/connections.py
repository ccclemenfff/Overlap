"""Internal discovery adapter and the only participant projection."""
from datetime import datetime, timedelta
from itertools import combinations
from uuid import uuid4

from fastapi import HTTPException

from connection_discovery.engine import discover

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
    # Bind already approved contact fields without reading their values into discovery.
    contact_refs = db.execute("SELECT d.field,r.id,g.id" + ELIGIBLE + """
        AND g.permission='disclosure' AND g.purpose='introduction'
        AND g.audience='mutually_accepted_peer'""", (owner,))
    for field, read_id, disclosure_id in contact_refs:
        if field in CONTACTS:
            refs.update((read_id, disclosure_id))
    return view, refs, end


def generate(store):
    """Trusted worker. Participants cannot select a target for discovery."""
    created = 0
    with store.tx() as db:
        now = store.clock()
        users = db.execute("SELECT id FROM users ORDER BY id")
        candidates = [c for user in users if (c := candidate(db, user["id"], now))]
        for left, right in combinations(candidates, 2):
            result = discover({"contexts": [left[0], right[0]], "as_of": now.date()})
            if not any(op.decision == "Recommend" for op in result.opportunities):
                continue
            oid = uuid4().hex
            a, b = left[0]["user_id"], right[0]["user_id"]
            expires = min(left[2], right[2]).isoformat()
            subject = left[0]["facts"][0]["key"]
            inserted = db.execute("""INSERT INTO opportunities(id,a,b,subject,state,expires_at)
                VALUES(?,?,?,?,'Pending',?) ON CONFLICT(a,b,subject) DO NOTHING""",
                                  (oid, a, b, subject, expires))
            if inserted.rowcount:
                db.executemany("INSERT INTO dependencies VALUES(?,?)",
                               [(oid, gid) for gid in left[1] | right[1]])
                created += 1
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
    preview = db.execute("SELECT d.value" + ELIGIBLE + uses + """ AND d.field='summary'
        AND g.purpose='recommendation' AND g.audience='recommended_peer'""", args).fetchone()
    if preview:
        response["summary"] = SUMMARIES[preview["value"]]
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
