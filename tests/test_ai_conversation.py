import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SETUP_SCRIPT = REPO_ROOT / "scripts" / "setup_conversation.py"


def run_py(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class SetupConversationTests(unittest.TestCase):
    def test_creates_expected_files_and_refuses_overwrite_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "my-project"
            project.mkdir()

            res = run_py(
                SETUP_SCRIPT,
                "--root", str(project),
                "--goal", "Pass all unit tests",
                "--task", "Zero dependencies",
                "--interval", "15",
                "--max-rounds", "3",
                "--builder", "Claude",
                "--reviewer", "Gemini",
            )
            self.assertEqual(res.returncode, 0, res.stderr)

            conv = project / "AI-conversation"
            self.assertTrue((conv / "PROTOCOL.md").is_file())
            self.assertTrue((conv / "config.json").is_file())
            self.assertTrue((conv / "messages").is_dir())
            self.assertTrue((conv / "bridge" / "wait_for_turn.py").is_file())
            self.assertTrue((conv / "START_CLAUDE.md").is_file())
            self.assertTrue((conv / "START_GEMINI.md").is_file())

            cfg = json.loads((conv / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["builder"], "claude")
            self.assertEqual(cfg["reviewer"], "gemini")
            self.assertEqual(cfg["interval_seconds"], 15)
            self.assertEqual(cfg["max_rounds"], 3)

            protocol = (conv / "PROTOCOL.md").read_text(encoding="utf-8")
            self.assertIn("Pass all unit tests", protocol)
            self.assertIn("Zero dependencies", protocol)

            start_builder = (conv / "START_CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("AI-conversation/PROTOCOL.md", start_builder)
            self.assertNotIn("AI-conversation\\PROTOCOL.md", start_builder)

            # Put a message file to verify --force keeps messages intact
            msg = conv / "messages" / "0001-claude-to-gemini-review_request.md"
            msg.write_text("# Hello\n", encoding="utf-8")

            res_no_force = run_py(
                SETUP_SCRIPT,
                "--root", str(project),
                "--goal", "New goal",
            )
            self.assertEqual(res_no_force.returncode, 1)
            self.assertIn("EXISTS", res_no_force.stdout)

            res_force = run_py(
                SETUP_SCRIPT,
                "--root", str(project),
                "--goal", "Updated goal",
                "--force",
            )
            self.assertEqual(res_force.returncode, 0, res_force.stderr)
            self.assertTrue(msg.exists())
            updated_cfg = json.loads((conv / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(updated_cfg["goal"], "Updated goal")

    def test_rejects_same_or_invalid_role_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            res_same = run_py(
                SETUP_SCRIPT,
                "--root", tmp,
                "--goal", "Test",
                "--builder", "claude",
                "--reviewer", "CLAUDE",
            )
            self.assertNotEqual(res_same.returncode, 0)

            res_invalid = run_py(
                SETUP_SCRIPT,
                "--root", tmp,
                "--goal", "Test",
                "--builder", "claude-1",
                "--reviewer", "gemini",
            )
            self.assertNotEqual(res_invalid.returncode, 0)


class WaitForTurnTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name).resolve() / "proj"
        self.project.mkdir()
        res = run_py(
            SETUP_SCRIPT,
            "--root", str(self.project),
            "--goal", "Verify turn watcher",
            "--interval", "1",
            "--max-rounds", "2",
            "--builder", "claude",
            "--reviewer", "gemini",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.conv = self.project / "AI-conversation"
        self.wait_script = self.conv / "bridge" / "wait_for_turn.py"
        self.messages = self.conv / "messages"

    def tearDown(self):
        self._tmp.cleanup()

    def test_initial_turns_and_status(self):
        status = run_py(self.wait_script, "--status")
        self.assertEqual(status.returncode, 0)
        self.assertIn("turn: claude", status.stdout)

        builder_res = run_py(self.wait_script, "--role", "claude")
        self.assertEqual(builder_res.returncode, 0)
        self.assertTrue(builder_res.stdout.startswith("YOUR_TURN"))

        reviewer_res = run_py(
            self.wait_script, "--role", "gemini", "--interval", "0", "--max-wait", "0.001"
        )
        self.assertEqual(reviewer_res.returncode, 2)
        self.assertTrue(reviewer_res.stdout.startswith("TIMEOUT"))

    def test_message_routing_and_ignored_filenames(self):
        (self.messages / "notes.md").write_text("ignored\n", encoding="utf-8")
        msg1 = self.messages / "0001-claude-to-gemini-review_request.md"
        msg1.write_text("# Request\n", encoding="utf-8")

        status = run_py(self.wait_script, "--status")
        self.assertIn("0001-claude-to-gemini-review_request.md", status.stdout)
        self.assertIn("turn: gemini", status.stdout)

        res = run_py(self.wait_script, "--role", "gemini")
        self.assertEqual(res.returncode, 0)
        self.assertTrue(res.stdout.startswith(f"YOUR_TURN {msg1}"))

    def test_limit_and_approved_handling(self):
        # max_rounds = 2 -> max_msgs = 4
        (self.messages / "0001-claude-to-gemini-review_request.md").write_text("1", encoding="utf-8")
        (self.messages / "0002-gemini-to-claude-audit.md").write_text("2", encoding="utf-8")
        (self.messages / "0003-claude-to-gemini-review_request.md").write_text("3", encoding="utf-8")
        msg4_audit = self.messages / "0004-gemini-to-claude-audit.md"
        msg4_audit.write_text("4", encoding="utf-8")

        limit_res = run_py(self.wait_script, "--role", "claude")
        self.assertEqual(limit_res.returncode, 4)
        self.assertTrue(limit_res.stdout.startswith("LIMIT"))

        # Replace 0004 with approved: builder must receive YOUR_TURN to write DONE.md
        msg4_audit.unlink()
        msg4_approved = self.messages / "0004-gemini-to-claude-approved.md"
        msg4_approved.write_text("APPROVED", encoding="utf-8")

        approved_res = run_py(self.wait_script, "--role", "claude")
        self.assertEqual(approved_res.returncode, 0)
        self.assertTrue(approved_res.stdout.startswith(f"YOUR_TURN {msg4_approved}"))

    def test_stop_conditions(self):
        # done message
        (self.messages / "0001-claude-to-gemini-done.md").write_text("done", encoding="utf-8")
        res_done_msg = run_py(self.wait_script, "--role", "gemini")
        self.assertEqual(res_done_msg.returncode, 3)
        self.assertTrue(res_done_msg.stdout.startswith("STOP"))

        # DONE.md
        (self.messages / "0001-claude-to-gemini-done.md").unlink()
        (self.conv / "DONE.md").write_text("# Done", encoding="utf-8")
        res_done_file = run_py(self.wait_script, "--role", "claude")
        self.assertEqual(res_done_file.returncode, 3)
        self.assertIn("DONE.md", res_done_file.stdout)

        # STOP file
        (self.conv / "DONE.md").unlink()
        (self.conv / "STOP").write_text("", encoding="utf-8")
        res_stop_file = run_py(self.wait_script, "--role", "claude")
        self.assertEqual(res_stop_file.returncode, 3)
        self.assertIn("STOP file present", res_stop_file.stdout)


if __name__ == "__main__":
    unittest.main()
