"""Read-only, small-cohort worker for approved report projections and date windows."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time

from .engine import eligible, facts_for
from .models import DiscoveryRequest
from .shadow import ShadowIndex, outcome


def fingerprint(view, day):
    # Approvals can change without an Agent version increment. Compare the live
    # projection and its date-dependent state, including both ends of a window.
    dates = (
        [f.id for f in facts_for(view, day)],
        [(i.id, day >= i.window.start, day > i.window.end) for i in view.invitations if eligible(i, day)],
        [end is not None and day <= end for end in (view.policy.pause_all_through, view.policy.pause_new_through)],
    )
    return sha256(json.dumps([view.model_dump(mode="json"), dates], sort_keys=True).encode()).digest()


class PassiveReview:
    """One worker's ephemeral review state. Emits internal deltas only."""

    def __init__(self):
        self.versions = {}
        self.opportunities = {}
        self.handled = set()

    def update(self, views, day, handled=frozenset()):
        people = {p.user_id: p for p in views if p.policy.enabled}
        versions = {uid: fingerprint(p, day) for uid, p in people.items()}
        changed = {uid for uid in self.versions.keys() | versions.keys()
                   if self.versions.get(uid) != versions.get(uid)}
        if handled != self.handled:
            changed.update(people)
        if not changed:
            self.handled = set(handled)
            return []
        current = {key: op for key, op in self.opportunities.items() if changed.isdisjoint(op.users)}
        if len(people) >= 2:
            index = ShadowIndex(DiscoveryRequest(as_of=day, contexts=list(people.values())))
            for uid in sorted(changed.intersection(people)):
                trigger = people[uid]
                for op in index.evaluate(trigger, index.recall(trigger)):
                    if op.opportunity_id not in handled and op.decision in ("Recommend", "Defer"):
                        current[op.opportunity_id] = outcome(op)
        events = []
        for key in sorted(self.opportunities.keys() | current.keys()):
            previous, new = self.opportunities.get(key), current.get(key)
            if previous != new:
                events.append({"opportunity_id": key, "status": new.decision if new else "withdrawn",
                               "reason": new.reason_code if new else "no_longer_supported"})
        self.opportunities, self.versions = current, versions
        self.handled = set(handled)
        return events


def host_snapshot(db):
    # The host owns permission checks and report projection. Its current snapshot
    # and per-item read/preview checks must be taken in the same read transaction.
    from personal_agent.storage import Store
    from privacy_consent.agent_host import report_view

    db.execute("BEGIN")
    try:
        views = []
        for owner, in db.execute("SELECT id FROM users ORDER BY id"):
            snapshot = Store.discovery_snapshot_in(db, owner)
            if snapshot.view.policy.enabled and not snapshot.unresolved_restriction:
                view, _, _ = report_view(db, owner, snapshot)
                views.append(view)
        # The formal host owns previously shown opportunities, including refusals.
        handled = {subject.removeprefix("agent:") for subject, in
                   db.execute("SELECT subject FROM opportunities WHERE subject LIKE 'agent:%'")}
        return views, handled
    finally:
        db.rollback()


def watch(db, *, interval=30, once=False):
    review = PassiveReview()
    last = None
    while True:
        day = datetime.now(timezone.utc).date()  # same date basis as the host
        # data_version is comparable only on this persistent connection. Read it
        # before loading the snapshot so a racing commit wakes the next poll.
        marker = (day, db.execute("PRAGMA data_version").fetchone()[0])
        if marker != last:
            views, handled = host_snapshot(db)
            for event in review.update(views, day, handled):
                print(json.dumps(event), flush=True)
            last = marker
        if once:
            return
        time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="existing participant host SQLite database")
    parser.add_argument("--interval", type=int, default=30, help="poll period in seconds")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("--interval must be positive")
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        watch(db, interval=args.interval, once=args.once)


if __name__ == "__main__":
    main()
