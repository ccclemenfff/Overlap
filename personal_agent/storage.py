"""Transactional, owner-scoped storage. Host identity is supplied by the caller."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .context import Change, InputIssue, Item, sentence


class Conflict(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS items (
                    owner TEXT, id TEXT, data TEXT NOT NULL, PRIMARY KEY(owner,id));
                CREATE TABLE IF NOT EXISTS history (
                    owner TEXT, version INTEGER, item_id TEXT, category TEXT, source TEXT,
                    timestamp TEXT, confirmed INTEGER, previous TEXT, current TEXT,
                    redacted INTEGER DEFAULT 0, PRIMARY KEY(owner,version,item_id));
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY, owner TEXT, version INTEGER, source TEXT, data TEXT,
                    created INTEGER DEFAULT (unixepoch()));
                CREATE TABLE IF NOT EXISTS report_metadata (
                    owner TEXT, id TEXT, data TEXT NOT NULL, PRIMARY KEY(owner,id));
            """)
            if "report" not in {r["name"] for r in db.execute("PRAGMA table_info(drafts)")}:
                db.execute("ALTER TABLE drafts ADD COLUMN report TEXT")

    @contextmanager
    def transaction(self, write=True):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def version(db, owner):
        return db.execute("SELECT coalesce(max(version),0) FROM history WHERE owner=?", (owner,)).fetchone()[0]

    def read(self, owner) -> tuple[int, list[Item]]:
        with self.transaction(False) as db:
            rows = db.execute("SELECT data FROM items WHERE owner=? ORDER BY rowid", (owner,))
            return self.version(db, owner), [Item.model_validate_json(r[0]) for r in rows]

    def profile(self, owner):
        with self.transaction(False) as db:
            version = self.version(db, owner)
            items = [Item.model_validate_json(r[0]) for r in db.execute(
                "SELECT data FROM items WHERE owner=? ORDER BY rowid", (owner,))]
            reports = [json.loads(r[0]) for r in db.execute(
                "SELECT data FROM report_metadata WHERE owner=? ORDER BY rowid", (owner,))]
        sentences = [{"item_id": i.id, "text": sentence(i)} for i in items]
        return {"version": version, "items": items, "reports": reports, "sentences": sentences,
                "description": "".join(s["text"] for s in sentences)}

    def draft(self, owner, version, source, edits, *, report=None, supersedes=None):
        with self.transaction() as db:
            if self.version(db, owner) != version:
                raise Conflict("上下文已更新，请刷新后重新核对。")
            db.execute("DELETE FROM drafts WHERE created <= unixepoch()-1800")
            if supersedes and not db.execute("DELETE FROM drafts WHERE owner=? AND id=?",
                                              (owner, supersedes)).rowcount:
                raise Conflict("草稿已变化，请重新预览。")
            key = uuid4().hex
            db.execute("INSERT INTO drafts(id,owner,version,source,data,report) VALUES(?,?,?,?,?,?)",
                       (key, owner, version, source, json.dumps([c.model_dump() for c in edits], ensure_ascii=False),
                        json.dumps(report, ensure_ascii=False) if report else None))
        result = {"draft_id": key, "version": version, "changes": edits}
        if report:
            result["report"] = report
            result["sentences"] = [{"item_id": c.item_id, "text": sentence(c.after)} for c in edits if c.after]
        return result

    def report_draft(self, owner, draft_id):
        with self.transaction(False) as db:
            row = db.execute("""SELECT * FROM drafts WHERE owner=? AND id=? AND report IS NOT NULL
                                AND created > unixepoch()-1800""", (owner, draft_id)).fetchone()
            if not row or row["version"] != self.version(db, owner):
                raise Conflict("草稿已过期或上下文已更新，请重新预览。")
            return row["version"], json.loads(row["report"]), [Change.model_validate(c) for c in json.loads(row["data"])]

    def discard_report(self, owner, draft_id):
        with self.transaction() as db:
            db.execute("DELETE FROM drafts WHERE owner=? AND id=? AND report IS NOT NULL", (owner, draft_id))

    def commit(self, owner, draft_id, selected):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM drafts WHERE id=? AND owner=? AND created > unixepoch()-1800",
                             (draft_id, owner)).fetchone()
            if not row or row["version"] != self.version(db, owner):
                raise Conflict("预览已过期或上下文已更新，请重新预览。")
            edits = [Change.model_validate(c) for c in json.loads(row["data"])]
            if not selected or not set(selected) <= {e.item_id for e in edits}:
                raise InputIssue("请选择预览中需要应用的修改。")
            edits = [e for e in edits if e.item_id in selected]
            if row["report"]:
                report = json.loads(row["report"])
                if report.get("input_kind") == "external_profile":
                    # For this import, selecting a line explicitly acknowledges its wording as a self-description.
                    for edit in edits:
                        if edit.after:
                            if edit.after.quoted_context_only:
                                raise InputIssue("这是他人的引文。若要描述自己，请先改写为本人的表述。")
                            edit.after.confirmed = True
                db.execute("INSERT INTO report_metadata VALUES(?,?,?)", (owner, report["id"], row["report"]))
            self.apply(db, owner, row["version"] + 1, row["source"], edits)
        return self.profile(owner)

    def apply(self, db, owner, version, source, edits):
        stamp = now()
        for edit in edits:
            prior = db.execute("SELECT data FROM items WHERE owner=? AND id=?", (owner, edit.item_id)).fetchone()
            before = prior[0] if prior else None
            if before and edit.after and not edit.after.report_id:
                edit.after.report_id = Item.model_validate_json(before).report_id
            after = edit.after.model_dump_json() if edit.after else None
            deleted = after is None
            if deleted:
                if not before:
                    raise Conflict("此条目已被移除。")
                db.execute("DELETE FROM items WHERE owner=? AND id=?", (owner, edit.item_id))
                db.execute("UPDATE history SET previous=NULL,current=NULL,redacted=1 WHERE owner=? AND item_id=?",
                           (owner, edit.item_id))
                before = None
            else:
                db.execute("""INSERT INTO items VALUES(?,?,?) ON CONFLICT(owner,id)
                              DO UPDATE SET data=excluded.data""", (owner, edit.item_id, after))
            # For imports this records confirmation of the claim, separately from accepting an import.
            change_source = edit.after.source if source == "report" and edit.after else source
            confirmed = change_source not in ("report", "external_profile", "conversation", "supplement") or bool(edit.after and edit.after.confirmed)
            db.execute("""INSERT INTO history(owner,version,item_id,category,source,timestamp,confirmed,
                          previous,current,redacted) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                       (owner, version, edit.item_id, edit.category, change_source, stamp, confirmed, before, after, deleted))
        db.execute("""DELETE FROM report_metadata WHERE owner=? AND id NOT IN
                      (SELECT json_extract(data, '$.report_id') FROM items WHERE owner=?
                       AND json_extract(data, '$.report_id') IS NOT NULL)""", (owner, owner))
        db.execute("DELETE FROM drafts WHERE owner=?", (owner,))

    def review(self, owner, version, item_id, confirmed, match_allowed, binding=None):
        if match_allowed and not confirmed:
            raise InputIssue("请先确认这条理解，再授权用于匹配。")
        with self.transaction() as db:
            if self.version(db, owner) != version:
                raise Conflict("上下文已更新，请重新核对。")
            row = db.execute("SELECT data FROM items WHERE owner=? AND id=?", (owner, item_id)).fetchone()
            if not row:
                raise InputIssue("未找到所选条目。")
            item = Item.model_validate_json(row[0])
            if binding:
                from .projection import validate_binding
                validate_binding(item, binding)
            category = "permission" if item.match_allowed != match_allowed or item.binding != binding else "confirmation"
            if (item.confirmed, item.match_allowed, item.binding) != (confirmed, match_allowed, binding):
                item.confirmed, item.match_allowed, item.binding = confirmed, match_allowed, binding
                self.apply(db, owner, version + 1, "item_review", [Change(category=category, item_id=item.id, after=item)])
        return self.profile(owner)

    def history(self, owner):
        with self.transaction(False) as db:
            rows = db.execute("SELECT * FROM history WHERE owner=? ORDER BY version DESC,rowid", (owner,))
            return [dict(version=r["version"], item_id=r["item_id"], category=r["category"], source=r["source"],
                         timestamp=r["timestamp"], confirmed=bool(r["confirmed"]), redacted=bool(r["redacted"]),
                         before=json.loads(r["previous"]) if r["previous"] else None,
                         after=json.loads(r["current"]) if r["current"] else None) for r in rows]

    def changes_since(self, owner, version):
        with self.transaction(False) as db:
            rows = db.execute("SELECT version,item_id FROM history WHERE owner=? AND version>? ORDER BY version,rowid",
                              (owner, version))
            events = {}
            for r in rows:
                events.setdefault(r["version"], []).append(r["item_id"])
            return [{"version": v, "item_ids": ids, "reevaluate_user": True} for v, ids in events.items()]

    def discovery(self, owner):
        version, items = self.read(owner)
        blocked = any(i.intent in ("exclude", "only") and not (i.confirmed and i.match_allowed) for i in items)
        available = [i for i in items if i.confirmed and i.match_allowed and not blocked]
        def entry(i):
            return {"id": i.id, "text": i.text, "kind": i.kind, "horizon": i.horizon,
                    "time_hint": i.time_hint, "intent": i.intent}
        return {"user_id": owner, "version": version, "matching_ready": bool(available),
                "context": [entry(i) for i in available if i.intent == "none"],
                "social_intent": [entry(i) for i in available if i.intent != "none"]}

    def discovery_snapshot(self, owner):
        """Read evidence revisions, policies and eligible records in the same transaction."""
        with self.transaction(False) as db:
            return self.discovery_snapshot_in(db, owner)

    @classmethod
    def discovery_snapshot_in(cls, db, owner):
        """Also used by the host inside its consent or Agent-write transaction."""
        from .projection import build_snapshot
        items = [Item.model_validate_json(r[0]) for r in
                 db.execute("SELECT data FROM items WHERE owner=? ORDER BY rowid", (owner,))]
        rows = db.execute("""SELECT item_id, max(version) AS revision,
                             substr(max(CASE WHEN confirmed=1 THEN timestamp END),1,10) AS confirmed_on
                             FROM history WHERE owner=? GROUP BY item_id""", (owner,))
        dates, revisions = {}, {}
        for row in rows:
            revisions[row["item_id"]] = row["revision"]
            dates[row["item_id"]] = row["confirmed_on"]
        return build_snapshot(owner, cls.version(db, owner), items, dates, revisions)

    def engine_context(self, owner, approved_previews=None, *, expected_version=None):
        snapshot = self.discovery_snapshot(owner)
        if expected_version is not None and expected_version != snapshot.version:
            raise Conflict("上下文版本已变化，请重新核对条目授权。")
        return snapshot.with_previews(approved_previews)

