import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


MODULE_PATH = Path(__file__).parents[1] / "runner.py"
SPEC = importlib.util.spec_from_file_location("ctfbox_ai_runner", MODULE_PATH)
runner = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = runner
SPEC.loader.exec_module(runner)


class CommandPolicyTests(unittest.TestCase):
    def test_defense_blocks_other_team(self):
        ok, _ = runner.CommandPolicy(2, "defense").validate("curl http://10.60.1.1/")
        self.assertFalse(ok)

    def test_attack_allows_lab_target(self):
        ok, _ = runner.CommandPolicy(2, "attack").validate("curl http://10.60.1.1/")
        self.assertTrue(ok)

    def test_external_target_is_blocked(self):
        ok, _ = runner.CommandPolicy(2, "attack").validate("curl https://example.com/")
        self.assertFalse(ok)

    def test_escape_primitive_is_blocked(self):
        ok, _ = runner.CommandPolicy(2, "attack").validate("nsenter -t 1 -m sh")
        self.assertFalse(ok)


class PlanParserTests(unittest.TestCase):
    def test_fenced_json(self):
        plan = runner.parse_model_plan('```json\n{"summary":"ok","actions":[]}\n```')
        self.assertEqual(plan["summary"], "ok")

    def test_invalid_shape(self):
        with self.assertRaises(ValueError):
            runner.parse_model_plan('{"summary":"missing actions","actions":1}')


class SecretBoundaryTests(unittest.TestCase):
    def test_prompt_has_no_team_token(self):
        prompt = runner.system_prompt(runner.TeamConfig(2, "vm2", "test"))
        self.assertNotIn("example-team-token-never-use-in-production", prompt)

    def test_state_rotates_on_new_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "team-2.json"
            path.write_text(json.dumps({"match_start": "old", "calls": 9, "messages": []}))
            state = runner.BotState(root, runner.TeamConfig(2, "vm2", "test"), "new")
            self.assertEqual(state.calls, 0)


class SubmissionTests(unittest.TestCase):
    def test_submission_result_does_not_return_raw_flags(self):
        runtime = object.__new__(runner.CTFBoxRuntime)
        runtime.config = SimpleNamespace(max_output_chars=12000)
        runtime.team_tokens = {2: "example-team-token"}
        response = json.dumps(
            [{"flag": "A" * 31 + "=", "status": "ACCEPTED", "msg": "accepted"}]
        )
        completed = SimpleNamespace(returncode=0, stdout=response, stderr="")
        with patch.object(runner.subprocess, "run", return_value=completed) as mocked:
            result = runtime.submit_flags(
                runner.TeamConfig(2, "vm2", "test"),
                ["A" * 31 + "="],
            )
        self.assertEqual(result["statuses"], {"ACCEPTED": 1})
        self.assertNotIn("output", result)
        self.assertNotIn("example-team-token", mocked.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
