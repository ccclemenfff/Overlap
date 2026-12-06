"""Owner-confirmed weekly plans for an optional greeting at a shared campus gym."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from personal_agent.storage import Store as AgentStore
from .agent_host import report_reads
from .store import invalidate


CAMPUS_ZONE = timezone(timedelta(hours=8))
SECONDARY = "练完之后，原本的晚饭路线也有机会擦肩。"
Place = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Minute = Annotated[str, StringConstraints(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
Kind = Literal["gym", "meal"]


class Routine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_version: int = Field(strict=True, ge=0)
    evidence_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=96)]] = Field(min_length=1, max_length=24)
    campus: Place
    venue: Place
    weekday: int = Field(strict=True, ge=0, le=6)
    start: Minute
    end: Minute
    valid_from: date
    valid_through: date
    allow_match: Literal[True]
    allow_preview: StrictBool

    @model_validator(mode="after")
    def ordered(self):
        if self.start >= self.end or self.valid_from > self.valid_through:
            raise ValueError("请核对原有时段和日期。")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("重复的依据。")
        return self


class Gym(Routine):
    welcome: StrictBool
    own_reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    preview: Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)] = ""

    @model_validator(mode="after")
    def wording(self):
        if self.allow_preview and not self.preview:
            raise ValueError("请核对要向对方展示的原句。")
        return self


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS campus_routines(
        owner TEXT NOT NULL REFERENCES users(id),kind TEXT NOT NULL CHECK(kind IN ('gym','meal')),
        body TEXT NOT NULL, match_grant TEXT NOT NULL REFERENCES grants(id),
        preview_grant TEXT REFERENCES grants(id), PRIMARY KEY(owner,kind))""")
    db.execute("""CREATE INDEX IF NOT EXISTS campus_by_place ON campus_routines(
        kind,json_extract(body,'$.campus'),json_extract(body,'$.venue'),json_extract(body,'$.weekday'))""")


def retire(db, owner, kind, stamp):
    row = db.execute("SELECT match_grant,preview_grant FROM campus_routines WHERE owner=? AND kind=?",
                     (owner, kind)).fetchone()
    if row:
        for gid in row:
            if gid:
                db.execute("UPDATE grants SET status='revoked',revoked_at=? WHERE id=? AND status='active'",
                           (stamp, gid))
                invalidate(db, gid)
        db.execute("DELETE FROM campus_routines WHERE owner=? AND kind=?", (owner, kind))


def forget_item(db, owner, item_id, stamp):
    rows = db.execute("""SELECT kind FROM campus_routines WHERE owner=? AND EXISTS
        (SELECT 1 FROM json_each(body,'$.evidence_ids') WHERE value=?)""", (owner, item_id)).fetchall()
    for row in rows:
        retire(db, owner, row["kind"], stamp)


def issue(db, owner, kind, permission, purpose, audience, stamp):
    gid = uuid4().hex
    db.execute("""INSERT INTO grants(id,owner,source,field,permission,purpose,audience,granted_at,status)
        VALUES(?,?,'campus_routine',?,?,?,?,?,'active')""", (gid, owner, kind, permission, purpose, audience, stamp))
    return gid


def owner_routines(db, owner):
    result = {"gym": None, "meal": None}
    rows = db.execute("""SELECT r.*,p.status AS preview_status FROM campus_routines r
        JOIN grants m ON m.id=r.match_grant AND m.status='active'
        LEFT JOIN grants p ON p.id=r.preview_grant WHERE r.owner=?""", (owner,))
    for row in rows:
        body = json.loads(row["body"])
        body["allow_preview"] = row["preview_status"] == "active"
        result[row["kind"]] = body
    return result


def save(store, owner, kind, routine):
    with store.tx() as db:
        if routine.profile_version != AgentStore.version(db, owner):
            raise HTTPException(409, "画像已变化，请重新核对依据。")
        stamp = store.clock()
        if routine.valid_through < stamp.astimezone(CAMPUS_ZONE).date():
            raise HTTPException(422, "这段安排已过期。")
        approved = report_reads(db, owner)
        for key in routine.evidence_ids:
            enabled = db.execute("""SELECT 1 FROM items WHERE owner=? AND id=?
                AND json_extract(data,'$.confirmed')=1 AND json_extract(data,'$.match_allowed')=1""",
                                 (owner, key)).fetchone()
            if key not in approved or not enabled:
                raise HTTPException(422, "请选择本人已核对并获准匹配的报告条目。")
        body = routine.model_dump(mode="json")
        old = owner_routines(db, owner)[kind]
        if old and {**old, "profile_version": routine.profile_version} == body:
            return old
        retire(db, owner, kind, stamp.isoformat())
        match = issue(db, owner, kind, "matching", "discovery", "service", stamp.isoformat())
        preview = None
        if routine.allow_preview:
            preview = issue(db, owner, kind, "disclosure", "recommendation", "recommended_peer", stamp.isoformat())
        db.execute("INSERT INTO campus_routines VALUES(?,?,?,?,?)",
                   (owner, kind, json.dumps(body, ensure_ascii=False), match, preview))
        return body


def router_for(store, actor):
    router = APIRouter(prefix="/me/campus-routine")

    @router.get("")
    def mine(owner=Depends(actor)):
        with store.tx(write=False) as db:
            return owner_routines(db, owner)

    @router.put("/gym")
    def gym(body: Gym, owner=Depends(actor)):
        return save(store, owner, "gym", body)

    @router.put("/meal")
    def meal(body: Routine, owner=Depends(actor)):
        return save(store, owner, "meal", body)

    @router.delete("/{kind}", status_code=204)
    def remove(kind: Kind, owner=Depends(actor)):
        with store.tx() as db:
            retire(db, owner, kind, store.clock().isoformat())

    return router


@dataclass
class Choice:
    body: dict
    grants: set


def choice(db, owner, kind):
    row = db.execute("""SELECT r.* FROM campus_routines r
        JOIN grants m ON m.id=r.match_grant AND m.status='active'
        JOIN grants p ON p.id=r.preview_grant AND p.status='active'
        WHERE r.owner=? AND r.kind=?""", (owner, kind)).fetchone()
    if not row:
        return None
    body = json.loads(row["body"])
    reads = report_reads(db, owner)
    if not all(key in reads for key in body["evidence_ids"]):
        return None
    return Choice(body, {row["match_grant"], row["preview_grant"], *(reads[key] for key in body["evidence_ids"])})


def last_overlap(left, right, now, lower=None, upper=None):
    if any(left[key] != right[key] for key in ("campus", "venue", "weekday")):
        return None
    begin = max(left["start"], right["start"])
    end = min(left["end"], right["end"])
    if begin >= end:
        return None
    first = max(date.fromisoformat(max(left["valid_from"], right["valid_from"])), lower or date.min)
    until = min(date.fromisoformat(min(left["valid_through"], right["valid_through"])), upper or date.max)
    last = until - timedelta(days=(until.weekday() - left["weekday"]) % 7)
    ends_at = datetime.combine(last, time.fromisoformat(end), CAMPUS_ZONE)
    return ends_at if last >= first and now < ends_at else None


def blocked(snapshot, peer, day, topics):
    p = snapshot.view.policy
    return (snapshot.unresolved_restriction or peer in p.blocked_users or "activity" in p.excluded_scenes
            or bool(topics.intersection(p.excluded_topics)) or p.pause_new_until_resume or p.pause_all_until_resume
            or any(end and end >= day for end in (p.pause_all_through, p.pause_new_through)))


@dataclass
class CampusOffer:
    subject: str
    grants: set
    signature: str
    expires: datetime
    people: dict
    secondary: bool

    def summary(self, owner):
        return next(plan["preview"] for uid, plan in self.people.items() if uid != owner)

    def explanation(self, owner):
        data = self.people[owner]
        explanation = {"scene": "activity", "action": "哪天自然碰见，点个头就好。也可以照旧练自己的。",
                       "own_reason": data["own_reason"], "own_invitation": data["own_reason"],
                       "own_evidence": [{"id": key, "role": "activity", "topic": "本人核对的日常安排"}
                                        for key in data["evidence_ids"]],
                       "own_window": {"start": data["valid_from"], "end": data["valid_through"]},
                       "why_now": "两人原有的训练安排有交集，也都愿意在碰巧照面时打个招呼。",
                       "disclosure": "只展示获准的匿名措辞。双方接受后才展示已授权的介绍字段。"}
        if self.secondary:
            explanation["secondary_overlap"] = SECONDARY
        return explanation


def offer(db, a, b, now):
    left, right = choice(db, a, "gym"), choice(db, b, "gym")
    if not left or not right or not left.body["welcome"] or not right.body["welcome"]:
        return None
    x, y = left.body, right.body
    cutoff = last_overlap(x, y, now)
    if cutoff is None:
        return None
    day = now.astimezone(CAMPUS_ZONE).date()
    topics = {"campus", "gym", "campus_gym", "greeting", x["campus"], x["venue"]}
    snapshots = {u: AgentStore.discovery_snapshot_in(db, u) for u in (a,b)}
    if blocked(snapshots[a], b, day, topics) or blocked(snapshots[b], a, day, topics):
        return None
    start, end = max(x["valid_from"], y["valid_from"]), min(x["valid_through"], y["valid_through"])
    meals = [choice(db, u, "meal") for u in (a,b)]
    secondary = False
    if all(meals):
        m, n = (row.body for row in meals)
        meal_topics = {"meal", "campus_meal", m["venue"], n["venue"]}
        if (m["weekday"] == x["weekday"] and m["campus"] == x["campus"] and m["start"] >= x["end"]
                and n["start"] >= y["end"] and not blocked(snapshots[a], b, day, meal_topics)
                and not blocked(snapshots[b], a, day, meal_topics)):
            secondary = bool(last_overlap(m, n, now, date.fromisoformat(start), date.fromisoformat(end)))
    grants = left.grants | right.grants
    return CampusOffer("campus-gym:" + start + "/" + end, grants, json.dumps(sorted(grants)),
                       cutoff, {a:x, b:y}, secondary)


def generate(store, db, now):
    from .connections import insert_offer
    # Join indexed owner-attested venue/day buckets before looking up protected evidence.
    rows = db.execute("""SELECT a.owner,b.owner FROM campus_routines a JOIN campus_routines b
        ON a.kind='gym' AND b.kind='gym' AND a.owner < b.owner
        AND json_extract(a.body,'$.campus')=json_extract(b.body,'$.campus')
        AND json_extract(a.body,'$.venue')=json_extract(b.body,'$.venue')
        AND json_extract(a.body,'$.weekday')=json_extract(b.body,'$.weekday')""")
    count = 0
    for a,b in rows:
        found = offer(db, a, b, now)
        if found:
            count += int(insert_offer(db, a, b, found) is not None)
    return count
