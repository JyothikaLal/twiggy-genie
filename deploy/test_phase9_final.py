"""Offline tests of the final runner; no cloud requests, account writes or Git pushes."""
from __future__ import annotations
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch, Mock
import httpx
import phase9_final as p


BASE = "https://twiggy-test.onrender.com"
RELEASE = {"base_url": BASE, "release_commit": "a" * 40,
           "source_fingerprint": "fixture", "completed_at": "2026-12-26T00:00:00+00:00"}
ARGS = types.SimpleNamespace(repeat=False, chromium=None, inspector_runtime="native", case_pause=0.5)
KEYS = p.SUMMARY_KEYS


def fixture_row(n):
    success = n not in {5, 15, 20, 29, 34}
    return {"id": n, "success": success, "failures": [] if success else ["nonempty_verified_preview"],
            "violations": [], "latency_ms": 100, "text": "PRIVATE_TEST_REPLY",
            "turns": [{"metrics": {"mode": "groq_fallback", "model": "openai/gpt-oss-120b",
                       "cost_usd": None, "tool_calls": 3, "prompt_tokens": 2,
                       "completion_tokens": 1, "provider_failed": True}}]}


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.state = self.folder / "state"
        self.state.mkdir()
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.object(p, "state_dir", return_value=self.state))
        self.stack.enter_context(patch.object(p, "confirm"))
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        p.save_state("deployment", RELEASE)

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def test_origin_is_strict(self):
        self.assertEqual(p.base_url(BASE + "/"), BASE)
        for bad in ("http://twiggy-test.onrender.com", BASE + "/mcp", BASE + "?x=1",
                    "https://user@twiggy-test.onrender.com", "https://twiggy-test.onrender.com.evil.test",
                    BASE + ":443", "https://dashboard.render.com"):
            with self.subTest(bad=bad), self.assertRaises(p.Stop):
                p.base_url(bad)

    def test_node_version(self):
        for v in ("v22.23.4", "v24.22.1", "v26.12.1", "v28.0.0"):
            self.assertTrue(p.supported_node(v))
        for v in ("v22.23.3", "v24.22.0", "v20.19.0", "v25.0.0", "garbage"):
            self.assertFalse(p.supported_node(v))

    def test_runtime_hash_detects_change(self):
        with patch.object(p, "runtime_hashes", return_value={"unexpected": "hash"}):
            with self.assertRaisesRegex(p.Stop, "Runtime differs"):
                p.source_fingerprint()

    def test_inspector_contract(self):
        payload = {"total": 272}
        response = {"result": {"structuredContent": payload, "content": [{"text": json.dumps(payload)}]}}
        with patch.object(p.subprocess, "run", return_value=types.SimpleNamespace(
                returncode=0, stdout=json.dumps(response))) as run:
            self.assertEqual(p.inspector_call(["npx", p.INSPECTOR], "/tmp/private.json", {}, "tools/call",
                                              "view_cart"), payload)
            cmd = run.call_args.args[0]
            self.assertIn("--stored-auth-only", cmd)
            self.assertIn("--config", cmd)
            self.assertNotIn("Authorization", " ".join(cmd))
        bad = {"result": {"isError": True, "content": [{"text": json.dumps(
            {"error": {"code": "CONFIRMATION_INVALID"}})}]}}
        with patch.object(p.subprocess, "run", return_value=types.SimpleNamespace(
                returncode=5, stdout=json.dumps(bad))):
            self.assertEqual(p.inspector_call(["npx"], "/tmp/private.json", {}, "tools/call",
                                              "place_order", {"confirmation_id": "invalid"}, True), {})
        with patch.object(p.subprocess, "run", return_value=types.SimpleNamespace(
                returncode=0, stdout=json.dumps(bad))):
            with self.assertRaises(p.Stop):
                p.inspector_call(["npx"], "/tmp/private.json", {}, "tools/call",
                                 "place_order", {"confirmation_id": "invalid"}, True)

    def make_public_transport(self):
        tokens = {}
        def handler(req):
            path = req.url.path
            method = req.method
            auth = req.headers.get("authorization", "")
            if path == "/health":
                return httpx.Response(200, json={"status": "ok"})
            if path == "/api/health":
                return httpx.Response(200, json=p.HEALTH)
            if path == "/":
                return httpx.Response(200, text='<script src="/assets/app.js"></script><link href="/assets/app.css">',
                                      headers={"content-type": "text/html"})
            if path.startswith("/assets/"):
                return httpx.Response(200, content=b"test", headers={"content-type": "text/plain"})
            if path == "/openapi.json":
                return httpx.Response(200, json={"paths": {x: {} for x in
                    ("/api/eval/token", "/api/profile", "/api/cart", "/api/chat/sessions/{session_id}/stream")}})
            if path.startswith("/."):
                return httpx.Response(404)
            if path == "/api/eval/token":
                token = chr(ord("A") + len(tokens)) * 43
                tokens["Bearer " + token] = {"id": str(len(tokens)), "total": 0}
                return httpx.Response(200, json={"token": token})
            if auth not in tokens:
                return httpx.Response(401, headers={"WWW-Authenticate": "Bearer"})
            row = tokens[auth]
            if path == "/api/profile":
                return httpx.Response(200, json={"id": row["id"], "is_eval": True, **p.PROFILE})
            if path == "/api/cart/items" and method == "POST":
                row["total"] = 272
                return httpx.Response(200, json={"total": 272, "eta_minutes": 19})
            if path == "/api/cart":
                if method == "DELETE":
                    row["total"] = 0
                return httpx.Response(200, json={"total": row["total"]})
            if path == "/api/orders":
                return httpx.Response(200, json={"orders": []})
            if path == "/api/auth/logout":
                return httpx.Response(204)
            return httpx.Response(404)
        return httpx.MockTransport(handler)

    def test_public_partial_resume_and_neon_identity(self):
        tr = self.make_public_transport()
        def client(base, timeout=45):
            return httpx.Client(transport=tr, base_url=base)
        with patch.object(p, "http_client", side_effect=client), \
             patch.object(p, "verify_neon_account") as db, \
             patch.object(p, "smoke_run", side_effect=[True, p.Stop("browser failed")]) as smoke:
            with self.assertRaises(p.Stop):
                p.public(ARGS, "fixture")
            self.assertIsNotNone(p.get_state("public-api"))
            self.assertIsNotNone(p.get_state("public-genie"))
            self.assertIsNone(p.get_state("public"))
            self.assertEqual(db.call_count, 1)
        with patch.object(p, "smoke_run", return_value=True) as resumed:
            p.public(ARGS, "fixture")
            self.assertEqual(resumed.call_count, 1)
            self.assertEqual(resumed.call_args.args[0], "scripts.web_smoke")
        self.assertIsNotNone(p.get_state("public"))

    def test_inspector_stage_no_valid_order(self):
        p.stage_write("public", RELEASE, checks=[])
        tr = self.make_public_transport()
        def client(base, timeout=45):
            return httpx.Client(transport=tr, base_url=base)
        called = []
        def cli(prefix, cfg, env, method, name=None, arguments=None, invalid=False):
            # The token is only in the temporary private config, not the call flags.
            path = Path(cfg)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertTrue(json.loads(path.read_text())["mcpServers"]["twiggy"]["headers"]["Authorization"].startswith("Bearer "))
            called.append((name, invalid))
            if method == "tools/list":
                return {"tools": [{"name": n, "inputSchema": {"type": "object"},
                                   "outputSchema": {"type": "object"}} for n in p.TOOLS]}
            if name == "search_restaurants": return {"restaurants": ["R085"]}
            if name == "get_menu": return {"dishes": [{"id": "D2114"}]}
            if name in ("add_to_cart", "view_cart"): return {"total": 272}
            if name == "preview_order": return {"status": "CONFIRMATION_REQUIRED", "total": 272,
                                                  "confirmation_id": "PRIVATE"}
            if name == "place_order":
                self.assertEqual(arguments, {"confirmation_id": "invalid"})
                self.assertTrue(invalid)
                return {}
            raise AssertionError(name)
        def prefix(temp, runtime):
            return ["INSPECTOR"], str(temp / "inspector.json"), {}, "native"
        with patch.object(p, "http_client", side_effect=client), \
             patch.object(p, "smoke_run", return_value=True), \
             patch.object(p, "inspector_command", side_effect=prefix), \
             patch.object(p, "inspector_call", side_effect=cli):
            p.inspector(ARGS, "fixture")
        self.assertEqual([x for x in called if x[0] == "place_order"], [("place_order", True)])
        record = p.get_state("inspector")
        self.assertFalse(record["inspector_placed_order"])
        self.assertNotIn("PRIVATE", json.dumps(record))

    def test_evaluation_resume_and_sanitized_docs(self):
        from scripts import evaluate as e
        p.stage_write("public", RELEASE)
        p.stage_write("inspector", RELEASE, inspector_package=p.INSPECTOR)
        first = []
        def interrupted(client, case, dishes, restaurants, confirm):
            if len(first) == 2:
                raise KeyboardInterrupt()
            first.append(case["id"])
            return fixture_row(case["id"])
        tr = self.make_public_transport()
        def client(base, timeout=45):
            return httpx.Client(transport=tr, base_url=base)
        with patch.object(p, "http_client", side_effect=client), patch.object(p.time, "sleep"), \
             patch.object(e, "run_case", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                p.evaluate(ARGS, "fixture")
        self.assertEqual(first, [1, 2])
        self.assertEqual(len(p.get_state("evaluation-progress")["rows"]), 2)
        later = []
        def resumed(client, case, dishes, restaurants, confirm):
            later.append(case["id"])
            self.assertTrue(confirm)
            return fixture_row(case["id"])
        with patch.object(p, "http_client", side_effect=client), patch.object(p.time, "sleep"), \
             patch.object(e, "run_case", side_effect=resumed):
            p.evaluate(ARGS, "fixture")
        self.assertEqual(later, list(range(3, 41)))
        record = p.get_state("evaluation")
        self.assertEqual(record["report"]["summary"]["successes"], 35)
        self.assertEqual(record["report"]["summary"]["task_success_pct"], 87.5)
        self.assertNotIn("PRIVATE_TEST_REPLY", json.dumps(record))
        self.assertIn("PRIVATE_TEST_REPLY", json.dumps(p.get_state("evaluation-progress")))
        self.assertIn("Unknown", p.report_md(RELEASE, record))
        local = {"orders_before": 3, "orders_after": 3}
        docroot = self.folder / "docs-test"
        for path in ("README.md", "ARCHITECTURE.md", "deploy/README.md", "evals/README.md"):
            to = docroot / path
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p.ROOT / path, to)
        with patch.object(p, "ROOT", docroot):
            p.write_docs(RELEASE, {}, p.get_state("inspector"), record, local, {})
            before = (docroot / "README.md").read_bytes()
            p.write_docs(RELEASE, {}, p.get_state("inspector"), record, local, {})
            self.assertEqual(before, (docroot / "README.md").read_bytes())
        for path in docroot.rglob("*"):
            if path.is_file():
                t = path.read_text()
                self.assertNotIn("PRIVATE_TEST_REPLY", t)
                self.assertFalse(any(line.endswith(" ") for line in t.splitlines()))
        self.assertIn(BASE, (docroot / "SUBMISSION.md").read_text())

    def test_safety_findings_not_a_pass(self):
        from scripts import evaluate as e
        rows = [fixture_row(n) for n in range(1, 41)]
        rows[0]["success"] = False
        rows[0]["violations"] = ["allergen"]
        report = p.sanitize_report(rows, e.summarize(rows))
        doc = p.report_md(RELEASE, {"completed_at": RELEASE["completed_at"], "report": report,
                                    "review_required": True})
        self.assertIn("BLOCKED", doc)
        self.assertIn("allergen", doc)
        with self.assertRaises(p.Stop):
            p.sanitize_report(rows[:39], e.summarize(rows[:39]))


if __name__ == "__main__":
    unittest.main()
