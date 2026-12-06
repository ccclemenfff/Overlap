"""Host-owned one-shot model review and operator publication for cross-topic report cards."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
import json
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from connection_discovery import llm_judge as llm
from connection_discovery.models import ConnectionOpportunity, DiscoveryRequest, EvidenceRef, Timing, Window
from connection_discovery.network_review import PARTNER, ReviewIndex, Unit, case_key, make_side, units
from personal_agent.storage import Store as AgentStore
from .agent_host import report_view
from .connections import Offer, insert_offer, offers
from .store import digest


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def require(condition, message):
    if not condition:
        raise ValueError(message)


@dataclass
class Sources:
    pair: list[Unit]
    grants: set[str]
    signature: str

    @property
    def subject(self):
        return "reviewed:" + fingerprint(sorted(
            [u.owner.user_id, u.fact.id, u.invitation.id] for u in self.pair))


def shortlist(store, trigger, encode):
    with store.tx(write=False) as db:
        day = store.clock().date()
        views = []
        for account in db.execute("SELECT id FROM users ORDER BY id"):
            uid = account["id"]
            snap = AgentStore.discovery_snapshot_in(db, uid)
            view, _, _ = report_view(db, uid, snap)
            views.append(view)
    require(trigger in {v.user_id for v in views}, "Unknown trigger account")
    if len(views) < 2:
        return {"trigger": trigger, "calls_attempted": 0, "candidates": []}
    return ReviewIndex(DiscoveryRequest(contexts=views, as_of=day)).run(trigger, uuid4().hex, encode)


def resolve(db, row, day, oid=None):
    """Reconstruct all evidence from the current host, including both owners' exact preview grants."""
    rows = json.loads(row["item_ids"])
    pair, grants = [], set()
    for owner, ids in zip((row["a"], row["b"]), rows, strict=True):
        snapshot = AgentStore.discovery_snapshot_in(db, owner)
        view, reads, previews = report_view(db, owner, snapshot, oid)
        unit = next((u for u in units(view, day) if [u.fact.id, u.invitation.id] == ids), None)
        require(unit and unit.fact.id in previews, "Missing current evidence, window or approved preview")
        grants.update((reads[unit.fact.id], reads[unit.invitation.id], previews[unit.fact.id]["id"]))
        pair.append(unit)
    left, right = pair
    require(left.fact.key != right.fact.key, "Use ordinary discovery for identical fact topics")
    scene = left.invitation.scene
    require(scene in {"discussion", "activity"} and right.invitation.scene == scene
            and left.invitation.channel == right.invitation.channel
            and PARTNER[scene].get(left.fact.role) == right.fact.role, "Incompatible role, channel or scene")
    require(len(left.topics | right.topics) <= 10 and case_key(left, right) == row["case_id"],
            "Stale or inconsistent candidate")
    for side, peer in ((left, right), (right, left)):
        require(peer.owner.user_id not in side.owner.policy.blocked_users
                and not peer.topics.intersection(side.owner.policy.excluded_topics), "Participant exclusion")
    signature = fingerprint([row["case_id"], sorted(grants)])
    require(not row.get("evidence_signature") or signature == row["evidence_signature"],
            "Permissions changed; this review is no longer valid")
    return Sources(pair, grants, signature)


def prepare_review(store, trigger, candidate, processor):
    processor = llm.Processor.model_validate(processor)
    require(urlsplit(processor.endpoint).hostname in {"127.0.0.1", "::1"}, "A loopback model endpoint is required")
    ids = candidate["evidence_ids"]
    require(isinstance(ids, list) and len(ids) == 2 and all(isinstance(i, list) and len(i) == 2 for i in ids),
            "Expected one fact and invitation per side")
    row = dict(a=trigger, b=candidate["peer"], item_ids=json.dumps(ids), case_id=candidate["case_id"])
    require(row["a"] != row["b"], "Expected distinct accounts")
    with store.tx() as db:
        day = store.clock().date()
        sources = resolve(db, row, day)
        require(not any(o.result.opportunity_type == sources.pair[0].invitation.scene
                        for o in offers(db, row["a"], row["b"], store.clock())),
                "An ordinary rule already covers this pair and scene")
        encoded = processor.model_dump_json()
        reverse_key = case_key(*reversed(sources.pair))
        old = db.execute("SELECT * FROM model_reviews WHERE day=? AND processor=? AND case_id IN (?,?)",
                         (day.isoformat(), encoded, row["case_id"], reverse_key)).fetchone()
        if old:
            resolve(db, dict(old), day)
            return old["id"]
        a, b = sorted((row["a"], row["b"]))
        require(not db.execute("SELECT 1 FROM opportunities WHERE a=? AND b=? AND subject=?",
                               (a, b, sources.subject)).fetchone(), "This opportunity has already been offered")
        rid = uuid4().hex
        db.execute("""INSERT INTO model_reviews(id,day,case_id,a,b,item_ids,processor,evidence_signature)
                   VALUES(?,?,?,?,?,?,?,?)""",
                   (rid, day.isoformat(), row["case_id"], row["a"], row["b"], row["item_ids"],
                    encoded, sources.signature))
        return rid


def review_row(db, rid, owner=None):
    row = db.execute("SELECT * FROM model_reviews WHERE id=?", (rid,)).fetchone()
    if not row or (owner and owner not in (row["a"], row["b"])):
        raise HTTPException(404, "Not found")
    return dict(row)


def review_scope(row, sources, owner):
    unit = next(u for u in sources.pair if u.owner.user_id == owner)
    scope = {"review_id": row["id"], "processor": json.loads(row["processor"]), "valid_day": row["day"],
             "purpose": "connection_judge", "scene": unit.invitation.scene,
             "usage": "仅限今天的一次本地模型判断。内测审核员会核对双方选定的原句、建议行动及参与成本。另一位参与者只可看到另行批准的匿名措辞。",
             "approved_preview": unit.fact.preview,
             "evidence": [{"id": item.id, "text": item.detail} for item in (unit.fact, unit.invitation)]}
    scope["scope"] = fingerprint([scope, row["evidence_signature"]])
    return scope


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: str = Field(pattern=r"^[0-9a-f]{64}$")


def router_for(store, actor):
    router = APIRouter(prefix="/me/model-reviews/{rid}")

    def check(db, row):
        try:
            day = store.clock().date()
            require(row["status"] == "open" and row["day"] == day.isoformat(), "Review closed")
            return resolve(db, row, day)
        except ValueError as exc:
            raise HTTPException(409, "Review is no longer available") from exc

    @router.get("")
    def read(rid: str, owner=Depends(actor)):
        with store.tx(write=False) as db:
            row = review_row(db, rid, owner)
            side = "a" if row["a"] == owner else "b"
            return {**review_scope(row, check(db, row), owner), "approved": bool(row["approved_" + side])}

    @router.put("")
    def approve(rid: str, body: Approval, owner=Depends(actor)):
        with store.tx() as db:
            row = review_row(db, rid, owner)
            scope = review_scope(row, check(db, row), owner)
            if scope["scope"] != body.scope:
                raise HTTPException(409, "Read the current review scope")
            column = "approved_a" if owner == row["a"] else "approved_b"
            db.execute(f"UPDATE model_reviews SET {column}=1 WHERE id=?", (rid,))
            return {"approved": True}

    @router.delete("", status_code=204)
    def revoke(rid: str, owner=Depends(actor)):
        with store.tx() as db:
            row = review_row(db, rid, owner)
            column = "approved_a" if owner == row["a"] else "approved_b"
            db.execute(f"UPDATE model_reviews SET status='revoked', {column}=0 WHERE id=?", (rid,))
            db.execute("""UPDATE opportunities SET state='Revoked',deferred_by=NULL WHERE id=?
                          AND state NOT IN ('Rejected','Revoked','Expired')""", (row["opportunity"],))
        return Response(status_code=204)
    return router


def live(db, row, day):
    require(row["day"] == day.isoformat() and row["approved_a"] and row["approved_b"],
            "This run needs both current individual approvals")
    return resolve(db, row, day)


def evaluate_review(store, rid, *, send=llm.chat_completion):
    with store.tx() as db:
        row = review_row(db, rid)
        day = store.clock().date()
        require(row["status"] == "open", "This review has already been claimed or withdrawn")
        sources = live(db, row, day)
        processor = llm.Processor.model_validate_json(row["processor"])
        sides = []
        for unit, peer in zip(sources.pair, reversed(sources.pair)):
            grant = llm.ModelGrant(purpose="connection_judge", run_id=rid, case_id=row["case_id"],
                owner=unit.owner.user_id, peer=peer.owner.user_id, version=unit.owner.version,
                processor=processor, valid=Window(start=day, end=day), active=True,
                permitted={i.id: digest(i.detail.strip()) for i in (unit.fact, unit.invitation)})
            sides.append(make_side(unit, grant))
        left, right = sources.pair
        case = llm.Case(id=row["case_id"], scene=left.invitation.scene, topics=sorted(left.topics | right.topics),
                        a=sides[0], b=sides[1])
        db.execute("UPDATE model_reviews SET status='claimed' WHERE id=?", (rid,))

    # An in-flight call consumes this run. A failure/crash never retries the same consent.
    result = llm.judge(llm.Batch(run_id=rid, as_of=day, cases=[case]), processor, send=send)["cases"][0]
    with store.tx() as db:
        row = review_row(db, rid)
        require(row["status"] == "claimed", "Review withdrawn while evaluating")
        live(db, row, store.clock().date())
        result["scope"] = [review_scope(row, sources, u.owner.user_id) for u in sources.pair]
        receipt = fingerprint(result) if result["status"] == "propose" else None
        db.execute("UPDATE model_reviews SET status=?, receipt=? WHERE id=?", (result["status"], receipt, rid))
        return {**result, "receipt": receipt}


def build_offer(row, sources, day):
    left, right = sources.pair
    views = {u.owner.user_id: u.owner for u in sources.pair}
    approved = {left.owner.user_id: [right.fact.preview], right.owner.user_id: [left.fact.preview]}
    evidence = [EvidenceRef(user_id=u.owner.user_id, version=u.owner.version, id=i.id, source_ref=i.source_ref,
                            role=role) for u in sources.pair for i, role in ((u.fact, u.fact.role),
                                                                               (u.invitation, "invitation"))]
    end = min(d for u in sources.pair for d in (u.invitation.window.end, u.fact.expires) if d)
    subject = sources.subject
    result = ConnectionOpportunity(opportunity_id=subject.replace(":", "-"), users=tuple(views),
              opportunity_type=left.invitation.scene, intersection=[], reasons={}, value=None,
              timing=Timing(evaluated_on=day, explanation="共同窗口内", window=Window(start=day, end=end)),
              intent_basis={}, preview_for=approved, cannot_disclose=[], decision="Recommend",
              reason_code="operator_reviewed", uncertainty=[], evidence=evidence)
    expires = (datetime.combine(end + timedelta(days=1), time.min, timezone.utc)
               if end < datetime.max.date() else datetime.max.replace(tzinfo=timezone.utc))
    return Offer(subject, result, views, sources.grants, sources.signature, expires)


def publish_review(store, rid, receipt):
    """Only called by the trusted operator after reviewing each person's verbs and original intent."""
    with store.tx() as db:
        row = review_row(db, rid)
        require(bool(receipt) and row["receipt"] == receipt and row["status"] in ("propose", "published"),
                "No matching reviewed model proposal")
        if row["opportunity"]:
            from .connections import current, TERMINAL
            op = current(db, row["a"], row["opportunity"], store.clock())
            require(op["state"] not in TERMINAL, "The previously published opportunity has closed")
            return row["opportunity"]
        now = store.clock()
        sources = live(db, row, now.date())
        offer = build_offer(row, sources, now.date())
        a, b = sorted([row["a"], row["b"]])
        require(not any(o.result.opportunity_type == offer.result.opportunity_type for o in offers(db, a, b, now)),
                "An ordinary rule already covers this pair and scene")
        oid = insert_offer(db, a, b, offer)
        require(oid, "This opportunity has already been offered")
        db.execute("UPDATE model_reviews SET status='published',opportunity=? WHERE id=?", (oid, rid))
        return oid


def restore_offer(db, oid, now):
    row = db.execute("SELECT * FROM model_reviews WHERE opportunity=? AND status='published'", (oid,)).fetchone()
    if row and row["approved_a"] and row["approved_b"]:
        try:
            sources = resolve(db, dict(row), now.date(), oid)
            return build_offer(row, sources, now.date())
        except ValueError:
            return None
