"""Run the mobile consent client against two new accounts on a disposable HTTP host."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from threading import Thread
import unittest

import uvicorn

from privacy_consent.api import create_app
from privacy_consent.store import Store
from qa.cohort import PEOPLE, WORK, report


class MobileConsentTest(unittest.TestCase):
    def test_report_to_revoked_introduction(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory, socket.socket() as sock:
            db = Path(directory) / "consent.db"
            store = Store(db)
            today = datetime.now(timezone.utc).date()
            users = []
            for name in ("lin", "qiao"):
                uid, token = store.create_user()
                facts = [f for f in PEOPLE[name]["facts"] if f["role"] in {"skill", "need"}
                         and f["key"] in {"binaural-mix", "plain-language"}]
                invite = next(i for i in PEOPLE[name]["invitations"] if i["scene"] == "collaboration")
                reviews = [{"text": f["detail"], "binding": {"role": f["role"], "key": f["key"]}} for f in facts]
                reviews.append({"text": WORK, "binding": {"scene": invite["scene"], "topics": invite["topics"],
                                "channel": invite["channel"], "window": {"start": str(today), "end": str(today + timedelta(days=1))}}})
                users.append({"id": uid, "token": token, "report": report(name), "reviews": reviews})
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            server = uvicorn.Server(uvicorn.Config(create_app(store), log_level="error", access_log=False))
            thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                subprocess.run(["node", "qa/mobile_consent.cjs"], cwd=root, check=True, timeout=90,
                               input=json.dumps(users).encode(), env={**os.environ,
                                   "EXPO_PUBLIC_AGENT_URL": f"http://127.0.0.1:{sock.getsockname()[1]}",
                                   "EXPO_PUBLIC_DEMO_ONLY": "0", "QA_PYTHON": sys.executable, "QA_DB": str(db)})
            finally:
                server.should_exit = True
                thread.join(timeout=10)
