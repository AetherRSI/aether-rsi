"""Limits of the core's Claude Code adapter: an unattended run has a stop (AETHER_CLAUDE_MAX_USD → --max-budget-usd, and a stop at the cap
reads BudgetExceeded so nothing escalates past it), and where the package is handed to other people a claude.ai sign-in is never used
(AETHER_CLAUDE_REQUIRE_KEY=1: no API key and no cloud → an error before Claude Code starts)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conformance.test_trust import FALLBACK_AGENT, FAKE_CLAUDE

KEYS = ("CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
        "AETHER_CLAUDE_MAX_USD", "AETHER_CLAUDE_REQUIRE_KEY")
FAKE_BUDGET = '''import json, sys
for line in sys.stdin:
    print(json.dumps({"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "result": "", "session_id": "s1"}), flush=True)
    break
'''


def run(extra: dict, fake_src: str = FAKE_CLAUDE) -> tuple:
    d = Path(tempfile.mkdtemp())
    fake = d / "claude"
    fake.write_text(f"#!{sys.executable}\n{fake_src}")
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in KEYS}
    env.update(AETHER_CLAUDE=str(fake), HOME=str(d), **extra)   # HOME: no user settings with a key in them
    start = {"type": "start", "prompt": "hi", "session": None, "cwd": str(d), "protect": []}
    r = subprocess.run([sys.executable, str(FALLBACK_AGENT)], input=json.dumps(start) + "\n", capture_output=True, text=True, env=env, timeout=30)
    argv = d / "claude.argv"
    return r.stdout, (json.loads(argv.read_text()) if argv.exists() else None)


class Budget(unittest.TestCase):
    def test_the_cap_reaches_claude_code(self):
        _, a = run({"AETHER_CLAUDE_MAX_USD": "5"})
        self.assertEqual(a[a.index("--max-budget-usd") + 1], "5")

    def test_no_cap_no_flag(self):
        _, a = run({})
        self.assertNotIn("--max-budget-usd", a)

    def test_a_stop_at_the_cap_reads_budget_exceeded(self):
        out, _ = run({"AETHER_CLAUDE_MAX_USD": "5"}, FAKE_BUDGET)
        self.assertIn("BudgetExceeded", out)
        self.assertNotIn('"done": true', out)


class RequireKey(unittest.TestCase):
    def test_no_key_no_start(self):
        out, a = run({"AETHER_CLAUDE_REQUIRE_KEY": "1"})
        self.assertIsNone(a)   # Claude Code never started
        self.assertIn("claude.ai sign-in is not used", out)

    def test_a_key_or_a_cloud_starts(self):
        for k, v in (("ANTHROPIC_API_KEY", "x"), ("CLAUDE_CODE_USE_VERTEX", "1")):
            out, a = run({"AETHER_CLAUDE_REQUIRE_KEY": "1", k: v})
            self.assertIn('"done": true', out, k)

    def test_off_by_default(self):
        out, _ = run({})
        self.assertIn('"done": true', out)


if __name__ == "__main__":
    unittest.main()
