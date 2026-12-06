from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from fastapi.testclient import TestClient
from .api import create_app
from .store import Store


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "test.db")
        self.client = TestClient(create_app(self.store))
        self.addCleanup(self.client.close)
        self.a, self.b = [{"Authorization": "Bearer " + self.store.create_user()[1]} for _ in range(2)]

    def test_entry_is_public_and_records_are_private(self):
        self.assertEqual(self.client.get("/pilot/").status_code, 200)
        self.assertEqual(self.client.get("/pilot-config").json(), {"fictional_lan": False})
        self.assertEqual(self.client.get("/me/pilot-fields").status_code, 401)
        self.assertEqual(self.client.get("/me/opportunities").status_code, 401)
        self.assertIn("frame-ancestors 'none'", self.client.get("/pilot/pilot.js").headers["Content-Security-Policy"])

    def test_confirm_update_and_revoke_are_atomic_and_owned(self):
        path = "/me/pilot-fields/activity"
        self.assertEqual(self.client.put(path, headers=self.a, json={"value":"walking"}).status_code, 422)
        choice = {"value":"not-supported","allow_read":True,"allow_use":True}
        self.assertEqual(self.client.put(path, headers=self.a, json=choice).status_code, 422)
        self.assertEqual(self.client.get("/me/grants",headers=self.a).json(), [])
        choice["value"] = "walking"
        self.assertEqual(self.client.put(path, headers=self.a,json=choice).status_code, 204)
        before = self.client.get("/me/pilot-fields",headers=self.a).json()
        self.assertEqual(before["activity"]["value"], "walking")
        self.assertEqual(self.client.get("/me/pilot-fields",headers=self.b).json(), {})
        self.assertEqual(self.client.delete(path, headers=self.b).status_code,204)
        self.assertEqual(self.client.get("/me/pilot-fields",headers=self.a).json(), before)
        self.assertEqual(self.client.delete(path, headers=self.a).status_code,204)
        self.assertEqual(self.client.get("/me/pilot-fields",headers=self.a).json(), {})
