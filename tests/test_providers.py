import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tokentrack import providers as p

FAKE_CODEX = r"""
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if m["method"] == "initialize":
        print(json.dumps({"method": "some/notification", "params": {}}), flush=True)
        print(json.dumps({"id": m["id"], "result": {}}), flush=True)
    elif m["method"] == "account/rateLimits/read":
        print(json.dumps({"id": m["id"], RESPONSE}), flush=True)
"""


class ClaudeTests(unittest.TestCase):
    def test_limits(self):
        usage = p.parse_claude(
            {
                "limits": [
                    {"kind": "session", "group": "session", "percent": 0, "percent_precise": 0.4,
                     "resets_at": "2026-12-27T06:50:00+00:00", "scope": None},
                    {"kind": "weekly_all", "group": "weekly", "percent": 3, "resets_at": None},
                    {"kind": "weekly_scoped", "group": "weekly", "percent": 9,
                     "scope": {"model": {"display_name": "Opus"}}},
                ]
            },
            "pro",
        )
        self.assertEqual(usage.plan, "Pro")
        self.assertEqual(
            [(x.label, x.percent) for x in usage.limits],
            [("5 小時", 0), ("每週", 3), ("每週 Opus", 9)],
        )
        self.assertEqual(usage.limits[0].resets_at.hour, 6)

    def test_uses_official_rounding(self):
        def percent(item):
            return p.parse_claude({"limits": [{"kind": "session", **item}]}).limits[0].percent

        self.assertEqual(percent({"percent": 13, "percent_precise": 12.5}), 13)
        self.assertEqual(percent({"percent_precise": 12.5}), 12.5)

    def test_legacy_shape(self):
        usage = p.parse_claude({"five_hour": {"utilization": 12, "resets_at": None}})
        self.assertEqual(usage.limits[0].percent, 12)

    def test_unknown_shape(self):
        for data in ({}, {"limits": ["x"]}):
            with self.assertRaises(p.ProviderError):
                p.parse_claude(data)

    def test_credentials(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "c.json"
            with self.assertRaises(p.NotConfigured):
                p.ClaudeProvider(path).fetch()
            path.write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "expiresAt": 1}}))
            with self.assertRaisesRegex(p.CredentialsExpired, "過期"):
                p.ClaudeProvider(path).fetch()


class CodexTests(unittest.TestCase):
    def fetch(self, response: str) -> p.Usage:
        """以假的 app-server 走完真正的 stdio 交握。"""
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "fake.py"
            script.write_text(FAKE_CODEX.replace("RESPONSE", response), "utf-8")
            cmd = Path(d) / "codex.cmd"
            cmd.write_text(f'@"{sys.executable}" "%~dp0fake.py"\n', "mbcs")
            with mock.patch.object(p.shutil, "which", return_value=str(cmd)):
                return p.CodexProvider().fetch()

    def test_fetch(self):
        usage = self.fetch(
            '"result": {"rateLimits": {"planType": "plus",'
            '"primary": {"usedPercent": 25, "windowDurationMins": 300, "resetsAt": 1798354200},'
            '"secondary": {"usedPercent": 80, "windowDurationMins": 10080, "resetsAt": None}}}'
        )
        self.assertEqual(usage.plan, "Plus")
        self.assertEqual(
            [(x.label, x.percent) for x in usage.limits], [("5 小時", 25), ("每週", 80)]
        )

    def test_error(self):
        with self.assertRaisesRegex(p.ProviderError, "登入 GPT"):
            self.fetch('"error": {"code": -32600, "message": "no auth"}')

    def test_not_installed(self):
        with mock.patch.object(p.shutil, "which", return_value=None):
            with self.assertRaises(p.NotConfigured):
                p.CodexProvider().fetch()


if __name__ == "__main__":
    unittest.main()
