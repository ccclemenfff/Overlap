"""Exercise the CLI host and independent CLI worker over real loopback HTTP."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

import httpx

from qa.cohort import PEOPLE, WORK, fact, report


class HostHTTPTests(unittest.TestCase):
    def test_two_reports_and_revision_bound_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            command = [sys.executable, "-B", "-m", "privacy_consent", "--db", str(Path(directory) / "host.db")]
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            server = subprocess.Popen([*command, "serve", "--port", str(port)], stdout=subprocess.DEVNULL)
            base = f"http://127.0.0.1:{port}"
            try:
                with httpx.Client(base_url=base, trust_env=False, timeout=5) as api:
                    for _ in range(100):
                        self.assertIsNone(server.poll(), "CLI host exited during startup")
                        try:
                            self.assertEqual(api.get("/api/personal-agent/profile").status_code, 401)
                            break
                        except httpx.ConnectError:
                            time.sleep(.05)
                    else:
                        self.fail("CLI host never listened")
                    self.exercise(api, command)
            finally:
                server.terminate()
                server.wait(timeout=10)

    def exercise(self, api, command):
        today = datetime.now(timezone.utc).date()
        headers, records, revisions = {}, {}, {}
        agent = "/api/personal-agent"
        for name in ("lin", "qiao"):
            identity = subprocess.check_output([*command, "create-user"], text=True)
            token = dict(line.split("=", 1) for line in identity.splitlines())["token"]
            headers[name] = auth = {"Authorization": f"Bearer {token}"}
            draft = api.post(agent + "/reports/preview", headers=auth, json={
                "text": report(name), "read_allowed": True, "version": 0}).raise_for_status().json()
            profile = api.post(agent + "/commit", headers=auth, json={
                "draft_id": draft["draft_id"], "selected": [c["item_id"] for c in draft["changes"]]
            }).raise_for_status().json()
            records[name] = []
            reviewed = [(f["detail"], {"role": f["role"], "key": f["key"]})
                        for f in PEOPLE[name]["facts"] if f["role"] in ("skill", "need")
                        and f["key"] in ("binaural-mix", "plain-language")]
            invite = next(i for i in PEOPLE[name]["invitations"] if i["scene"] == "collaboration")
            window = {"start": str(today), "end": str(today + timedelta(days=1))}
            reviewed.append((WORK, dict(scene="collaboration", topics=invite["topics"],
                                        channel=invite["channel"], window=window)))
            for text, binding in reviewed:
                item = next(i for i in profile["items"] if i["text"].rstrip("。") == text.rstrip("。"))
                path = f"{agent}/items/{item['id']}/review"
                profile = api.put(path, headers=auth, json={
                    "version": profile["version"], "confirmed": True, "match_allowed": True,
                    "binding": binding}).raise_for_status().json()
                if "role" in binding:
                    records[name].append((item["id"], binding))
            revisions[name] = profile["version"]

        def worker():
            return subprocess.check_output([*command, "discover"], text=True).strip()

        self.assertEqual(worker(), "created=0")
        item_id, binding = records["lin"][0]
        path = f"/me/items/{item_id}/preview"
        proposed = api.get(path, headers=headers["lin"]).raise_for_status().json()
        self.assertEqual(api.put(path, headers=headers["qiao"], json=proposed).status_code, 404)
        self.assertEqual(api.put(path, headers=headers["lin"], json={**proposed, "text": "private"}).status_code, 409)
        review = f"{agent}/items/{item_id}/review"
        for allowed in (False, True):
            profile = api.put(review, headers=headers["lin"], json={
                "version": revisions["lin"], "confirmed": True, "match_allowed": allowed, "binding": binding
            }).raise_for_status().json()
            revisions["lin"] = profile["version"]
        self.assertEqual(api.put(path, headers=headers["lin"], json=proposed).status_code, 409)

        for name, items in records.items():
            for item_id, _ in items:
                path = f"/me/items/{item_id}/preview"
                wording = api.get(path, headers=headers[name]).raise_for_status().json()
                api.put(path, headers=headers[name], json=wording).raise_for_status()
        self.assertEqual(worker(), "created=1")
        left, = api.get("/me/opportunities", headers=headers["lin"]).raise_for_status().json()
        path = f"/me/opportunities/{left['id']}"
        right = api.get(path, headers=headers["qiao"]).raise_for_status().json()
        self.assertEqual(left["explanation"]["scene"], "collaboration")
        self.assertNotIn(fact("lin", "mix")["detail"].rstrip("。"), str(right))
        for name in ("lin", "qiao"):
            card = api.post(path + "/decision", headers=headers[name], json={"action": "accept"}).raise_for_status().json()
            if name == "lin":
                self.assertNotIn("introduction", card)
        self.assertEqual((card["state"], card["introduction"]), ("Mutual Accepted", {}))
        # Withdrawing one source closes a mutually accepted opportunity, even
        # with the worker stopped, and removes that report's private material.
        report_grant, = [g for g in api.get("/me/grants", headers=headers["lin"]).raise_for_status().json()
                         if g["source"] == "agent_report" and g["permission"] == "data_access"]
        api.delete("/me/grants/" + report_grant["id"], headers=headers["lin"]).raise_for_status()
        own = api.get(agent + "/profile", headers=headers["lin"]).raise_for_status().json()
        self.assertEqual((own["items"], own["reports"]), ([], []))
        closed = api.get(path, headers=headers["qiao"]).raise_for_status().json()
        self.assertEqual(closed["state"], "Revoked")
        self.assertEqual(set(closed), {"id", "state", "your_side"})
