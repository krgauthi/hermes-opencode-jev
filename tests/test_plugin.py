from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_NAME = "opencode_jev_test_pkg"


def load_package():
    if PACKAGE_NAME in sys.modules:
        return sys.modules[PACKAGE_NAME]
    spec = importlib.util.spec_from_file_location(
        PACKAGE_NAME,
        ROOT / "__init__.py",
        submodule_search_locations=[str(ROOT)],
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE_NAME] = module
    spec.loader.exec_module(module)
    return module


class ClientValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pkg = load_package()
        cls.client = cls.pkg.client
        cls.presets = cls.pkg.PRESETS

    def test_presets_are_valid(self):
        for name, questions in self.presets.items():
            normalized = self.client.normalize_questions(questions)
            self.assertEqual(set(normalized), set(questions), name)
            self.assertTrue(normalized)

    def test_normalizes_aliases(self):
        normalized = self.client.normalize_questions(
            {
                "route": {
                    "type": "choice",
                    "instructions": "Which queue?",
                    "options": ["billing", "technical"],
                },
                "severity": {
                    "type": "score",
                    "instructions": "How bad?",
                    "levels": ["Low", "High"],
                },
            }
        )
        self.assertEqual(normalized["route"]["criteria"], {"billing": "billing", "technical": "technical"})
        self.assertEqual(normalized["severity"]["criteria"], ["Low", "High"])

    def test_rejects_bad_questions(self):
        bad = [
            {"box": {"type": "box", "instructions": "locate it"}},
            {"q": {"type": "noul", "instructions": "ok", "criteria": {"a": "b"}}},
            {"q": {"type": "choice", "instructions": "pick"}},
            {"q": {"type": "score", "instructions": "rate", "levels": ["only one"]}},
            {"q": {"type": "noul", "instructions": "ok", "unknown": 1}},
        ]
        for questions in bad:
            with self.assertRaises(self.client.JevError):
                self.client.normalize_questions(questions)

    def test_too_many_questions(self):
        questions = {
            f"q{i}": {"type": "noul", "instructions": f"Is it {i}?"} for i in range(3)
        }
        with self.assertRaises(self.client.JevError):
            self.client.normalize_questions(questions, max_questions=2)

    def test_state_and_payload(self):
        self.assertEqual(self.client.normalize_state("  hello  "), "hello")
        with self.assertRaises(self.client.JevError):
            self.client.normalize_state("")
        payload = self.client.build_payload(
            "jev-1.16",
            {"x": 1},
            {"q": {"type": "noul", "instructions": "Is x one?"}},
        )
        body = self.client.encode_payload(payload)
        self.assertEqual(json.loads(body)["model"], "jev-1.16")
        with self.assertRaises(self.client.JevError):
            self.client.build_payload("other-model", "x", {})

    def test_call_api_success_and_error(self):
        class FakeResponse:
            status = 200

            def read(self, _n):
                return json.dumps(
                    {
                        "model": "jev-1.16",
                        "answers": {"q": {"type": "noul", "noul": 0.9}},
                        "usage": {"input_tokens": 10},
                    }
                ).encode()

        class FakeConnection:
            def __init__(self, *args, **kwargs):
                self.sent = None

            def request(self, method, path, body=None, headers=None):
                self.sent = (method, path, body, headers)

            def getresponse(self):
                return FakeResponse()

            def close(self):
                pass

        with mock.patch.object(self.client.http.client, "HTTPSConnection", FakeConnection):
            parsed, latency = self.client.call_api(b"{}", api_key="secret-key", timeout_s=5)
        self.assertEqual(parsed["answers"]["q"]["noul"], 0.9)
        self.assertIsInstance(latency, int)

        class ErrorResponse:
            status = 400

            def read(self, _n):
                return b'{"error":{"type":"BadRequest","message":"bad question"}}'

        class ErrorConnection(FakeConnection):
            def getresponse(self):
                return ErrorResponse()

        with mock.patch.object(self.client.http.client, "HTTPSConnection", ErrorConnection):
            with self.assertRaises(self.client.JevError) as ctx:
                self.client.call_api(b"{}", api_key="secret-key", timeout_s=5)
        self.assertIn("HTTP 400", str(ctx.exception))
        self.assertNotIn("secret-key", str(ctx.exception))


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pkg = load_package()
        from hermes_sdk.testing import FakeServices, TestHost

        cls.FakeServices = FakeServices
        cls.TestHost = TestHost

    def _services(self, **kwargs):
        return self.FakeServices(
            secrets=kwargs.pop("secrets", {"OPENCODE_GO_API_KEY": "test-key"}),
            settings=kwargs.pop("settings", {"model_name": "jev-1.16"}),
            **kwargs,
        )

    def test_available_depends_on_key(self):
        with self.TestHost(self.pkg.plugin, plugin_id="opencode-jev", services=self._services()) as host:
            self.assertTrue(host.is_tool_available("jev_evaluate"))
        with self.TestHost(
            self.pkg.plugin,
            plugin_id="opencode-jev",
            services=self._services(secrets={}),
        ) as host:
            self.assertFalse(host.is_tool_available("jev_evaluate"))

    def test_tool_roundtrip_and_billing(self):
        response = {
            "model": "jev-1.16",
            "answers": {"q": {"type": "noul", "noul": 0.92}},
            "usage": {
                "input_tokens": 100,
                "opencode": {
                    "billing_source": "go",
                    "list_cost": 0.000012,
                    "allowance": 0.00003,
                },
            },
        }
        with mock.patch.object(self.pkg.client, "call_api", return_value=(response, 123)) as call:
            with self.TestHost(
                self.pkg.plugin, plugin_id="opencode-jev", services=self._services()
            ) as host:
                result = host.call_tool(
                    "jev_evaluate",
                    {
                        "state": "Please remind me to call the marina.",
                        "questions": {
                            "q": {"type": "noul", "instructions": "Does this ask for a reminder?"}
                        },
                    },
                )
        self.assertTrue(result["ok"])
        self.assertEqual(result["latency_ms"], 123)
        self.assertEqual(result["answers"]["q"]["noul"], 0.92)
        self.assertEqual(result["billing"], {"source": "go", "list_cost_usd": 0.000012, "allowance_usd": 0.00003})
        call.assert_called_once()
        sent = json.loads(call.call_args[0][0])
        self.assertEqual(sent["model"], "jev-1.16")
        self.assertEqual(call.call_args[1]["api_key"], "test-key")

    def test_preset_and_missing_key(self):
        response = {"model": "jev-1.16", "answers": {"actionable": {"type": "noul", "noul": 0.8}}}
        with mock.patch.object(self.pkg.client, "call_api", return_value=(response, 10)):
            with self.TestHost(
                self.pkg.plugin, plugin_id="opencode-jev", services=self._services()
            ) as host:
                result = host.call_tool(
                    "jev_evaluate", {"state": "Do something", "preset": "task_triage"}
                )
        self.assertTrue(result["ok"])
        self.assertIn("actionable", result["answers"])

        with self.TestHost(
            self.pkg.plugin,
            plugin_id="opencode-jev",
            services=self._services(secrets={}),
        ) as host:
            result = host.call_tool("jev_evaluate", {"state": "x", "preset": "relevance"})
        from hermes_sdk import ToolError

        self.assertIsInstance(result, ToolError)
        self.assertEqual(result.details.get("reason"), "missing_key")

    def test_invalid_arguments_return_tool_error(self):
        from hermes_sdk.tools import ArgumentError

        with self.TestHost(
            self.pkg.plugin, plugin_id="opencode-jev", services=self._services()
        ) as host:
            result = host.call_tool("jev_evaluate", {"state": "x", "questions": {}})
            self.assertIsInstance(result, self.pkg.ToolError)
            self.assertEqual(result.details.get("reason"), "invalid_argument")
            with self.assertRaises(ArgumentError):
                host.call_tool(
                    "jev_evaluate",
                    {
                        "state": "x",
                        "questions": {"q": {"type": "noul", "instructions": "ok"}},
                        "preset": "relevance",
                    },
                )

    def test_decision_log_has_no_state(self):
        response = {
            "model": "jev-1.16",
            "answers": {"q": {"type": "noul", "noul": 0.7}},
            "usage": {"opencode": {"billing_source": "go"}},
        }
        services = self._services(settings={"model_name": "jev-1.16", "log_decisions": True})
        with mock.patch.object(self.pkg.client, "call_api", return_value=(response, 50)):
            with self.TestHost(self.pkg.plugin, plugin_id="opencode-jev", services=services) as host:
                result = host.call_tool(
                    "jev_evaluate",
                    {
                        "state": "SECRET STATE TEXT",
                        "questions": {"q": {"type": "noul", "instructions": "Is it ok?"}},
                    },
                )
                log_path = Path(host.services.data_dir) / "decisions.jsonl"
                self.assertTrue(log_path.exists())
                text = log_path.read_text(encoding="utf-8")
                self.assertNotIn("SECRET STATE TEXT", text)
                record = json.loads(text.strip().splitlines()[-1])
                self.assertEqual(record["answers"]["q"]["noul"], 0.7)
                self.assertEqual(record["model"], "jev-1.16")
        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
