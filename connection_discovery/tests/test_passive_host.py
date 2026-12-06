from contextlib import closing, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

from connection_discovery.passive import watch
from qa.cohort import NOW, PEOPLE, WORK, fact
from qa.support import ProductCase


class StopPolling(Exception):
    pass


class PassiveHostTests(ProductCase):
    participant_host = True

    def test_poll_detects_grant_and_revocation_without_target_or_cards(self):
        approvals = {}
        for name, ids in (("lin", ("mix", "script")), ("qiao", ("audio", "words"))):
            self.import_report(name)
            invitation = next(i for i in PEOPLE[name]["invitations"] if i["scene"] == "collaboration")
            self.bind(name, WORK, {key: invitation[key] for key in ("scene", "topics", "window", "channel")})
            approvals[name] = []
            for fid in ids:
                row = fact(name, fid)
                profile = self.bind(name, row["detail"], {"role": row["role"], "key": row["key"]})
                path = "/me/items/" + self.item(profile, row["detail"])["id"] + "/preview"
                approvals[name].append((path, self.ok(self.me[name].get(path))))

        def approve(name):
            return [self.ok(self.me[name].put(path, json=preview))["id"] for path, preview in approvals[name]]

        grants = approve("lin")
        def mutations():
            approve("qiao")
            yield
            for gid in grants:
                self.assertEqual(self.me["lin"].delete("/me/grants/" + gid).status_code, 204)
            yield
            raise StopPolling

        changes = mutations()
        output = StringIO()
        uri = Path(self.consent.path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db, redirect_stdout(output):
            db.row_factory = sqlite3.Row
            with patch("connection_discovery.passive.time.sleep", side_effect=lambda _: next(changes)), \
                 patch("connection_discovery.passive.datetime") as clock, self.assertRaises(StopPolling):
                clock.now.return_value = NOW
                watch(db)
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([e["status"] for e in events], ["Recommend", "withdrawn"])
        self.assertEqual(events[0]["opportunity_id"], events[1]["opportunity_id"])
        self.assertEqual(self.cards("lin"), [])
        self.assertEqual(self.cards("qiao"), [])
