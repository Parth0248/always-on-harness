from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from harness.http import Server
from harness.model import Conflict, Export, Invalid, Plan, validate_plan
from harness.runners import DemoRunner
from harness.service import Service
from harness.store import MAX_ATTEMPTS, Store


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.clock = Clock()
        self.db = Path(temp.name) / "state.sqlite3"
        self.store = Store(self.db, self.clock)

    def test_timer_catches_up_once_and_survives_restart(self):
        timer = self.store.add_timer("repeating", "request", 5, 10)
        self.store.add_timer("single", "request", 3, None)
        self.clock.now = 137
        store = Store(self.db, self.clock)
        with ThreadPoolExecutor(max_workers=2) as pool:
            fired = list(pool.map(lambda _: store.fire_timers(), range(2)))
        self.assertEqual(sorted(fired), [0, 2])
        state = store.snapshot()
        event = next(event for event in state["inbox"] if event["timer_id"] == timer)
        self.assertEqual(event["scheduled_at"], 135)
        self.assertEqual(state["timers"][0]["next_at"], 145)
        self.assertEqual(state["timers"][1]["active"], 0)
        self.assertTrue(store.cancel_timer(timer))
        self.clock.now = 171
        self.assertEqual(store.fire_timers(), 0)

    def test_expired_worker_cannot_publish(self):
        self.store.enqueue("request")
        first = self.store.claim("demo", 5)
        self.assertIsNone(self.store.claim("demo", 5))
        self.clock.now += 5
        self.assertFalse(self.store.finish(first, Plan("expired")))
        replacement = Store(self.db, self.clock).claim("demo", 5)
        self.assertFalse(self.store.finish(first, Plan("stale")))
        self.assertTrue(self.store.finish(replacement, Plan("valid")))
        self.assertFalse(self.store.finish(replacement, Plan("duplicate")))
        self.assertEqual([row["text"] for row in self.store.snapshot()["outbox"]], ["valid"])

    def test_exhausted_lease_is_terminal_with_one_notice(self):
        self.store.enqueue("request")
        for _ in range(MAX_ATTEMPTS):
            self.assertIsNotNone(self.store.claim("demo", 5))
            self.clock.now += 5
        self.assertIsNone(self.store.claim("demo", 5))
        self.assertIsNone(self.store.claim("demo", 5))
        snapshot = self.store.snapshot()
        self.assertEqual(snapshot["inbox"][0]["status"], "failed")
        self.assertEqual([row["kind"] for row in snapshot["outbox"]], ["error"])

    def test_approval_is_atomic_and_idempotent(self):
        self.store.enqueue("request")
        event = self.store.claim("demo", 5)
        self.store.finish(event, Plan("ready", Export("handoff.md", "Original content")))
        approval = self.store.snapshot()["approvals"][0]["id"]
        self.assertIsNone(self.store.artifact(approval))
        with ThreadPoolExecutor(max_workers=2) as pool:
            decisions = list(pool.map(lambda _: self.store.decide(approval, "approved"), range(2)))
        self.assertTrue(all(row["status"] == "approved" for row in decisions))
        self.assertEqual(self.store.artifact(approval)["content"], "Original content")
        with self.assertRaises(Conflict):
            self.store.decide(approval, "denied")
        kinds = [row["kind"] for row in self.store.snapshot()["outbox"]]
        self.assertEqual(kinds.count("receipt"), 1)

    def test_plan_rejects_unknown_actions_paths_and_invalid_unicode(self):
        bad = [
            {"reply": "yes", "export": None, "shell": "whoami"},
            {"reply": "yes", "export": {"filename": "../x.md", "content": "x"}},
            {"reply": "yes", "export": {"filename": "x.md", "content": chr(0xd800)}},
        ]
        for candidate in bad:
            with self.subTest(candidate=candidate), self.assertRaises(Invalid):
                validate_plan(candidate)


class HttpTests(unittest.TestCase):
    token = "test-only-token_000000000000000"

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "state.sqlite3")
        self.service = Service(self.store, DemoRunner())
        self.server = Server(("127.0.0.1", 0), self.store, self.service, self.token)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)

    def call(self, path, payload=None, auth=True):
        headers = {"Authorization": "Bearer " + self.token} if auth else {}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        request = Request(f"http://127.0.0.1:{self.server.server_port}" + path, body, headers)
        try:
            with urlopen(request, timeout=3) as response:
                return response.status, response.read()
        except HTTPError as error:
            with error:
                return error.code, error.read()

    def test_owner_api_and_deny(self):
        self.assertEqual(self.call("/api/state", auth=False)[0], 401)
        self.assertEqual(self.call("/api/memory", {"key": "project", "value": "Named project"}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/timers", {"label": "x", "prompt": "x", "delay": True})[0], 400)
        self.assertEqual(self.call("/api/memory", {"key": "project", "value": "Named project"})[0], 200)
        self.assertEqual(self.call("/api/inbox", {"prompt": "Draft a handoff for feature flags"})[0], 201)
        self.service.work_once()
        approval = json.loads(self.call("/api/state")[1])["approvals"][0]
        self.assertIn("Named project", approval["content"])
        artifact = f"/api/artifacts/{approval['id']}"
        decision = f"/api/approvals/{approval['id']}/decision"
        self.assertEqual(self.call(artifact)[0], 404)
        self.assertEqual(self.call(decision, {"decision": "approved"}, auth=False)[0], 401)
        self.assertEqual(self.call(decision, {"decision": "denied"})[0], 200)
        self.assertEqual(self.call(decision, {"decision": "approved"})[0], 409)
        self.assertEqual(self.call(artifact)[0], 404)
        self.assertEqual(self.call("/api/memory/delete", {"key": "project"})[0], 200)
        self.assertEqual(json.loads(self.call("/api/state")[1])["memory"], [])
