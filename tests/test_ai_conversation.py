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
            project = Path(tmp).resolve() / "my-project"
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
            self.assertIn(str(conv / "PROTOCOL.md"), start_builder)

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
            # settings that are not passed keep their current value
            self.assertEqual(updated_cfg["extra_task"], "Zero dependencies")
            self.assertEqual(updated_cfg["interval_seconds"], 15)
            self.assertEqual(updated_cfg["max_rounds"], 3)

    def test_new_archives_the_old_conversation_and_starts_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            conv = root / "AI-conversation"
            self.assertEqual(run_py(SETUP_SCRIPT, "--root", str(root), "--goal", "First goal").returncode, 0)
            (conv / "messages" / "0001-claude-to-gemini-done.md").write_text("done", encoding="utf-8")
            (conv / "DONE.md").write_text("# Done", encoding="utf-8")

            res = run_py(
                SETUP_SCRIPT,
                "--root", str(root),
                "--goal", "Second goal",
                "--builder", "codex",
                "--reviewer", "claude",
                "--new",
            )
            self.assertEqual(res.returncode, 0, res.stderr)

            archived = [d for d in root.iterdir() if d != conv]
            self.assertEqual(len(archived), 1)
            self.assertIn(f"ARCHIVED {archived[0]}", res.stdout)
            self.assertTrue((archived[0] / "DONE.md").is_file())
            self.assertTrue((archived[0] / "messages" / "0001-claude-to-gemini-done.md").is_file())

            turn = run_py(conv / "bridge" / "wait_for_turn.py", "--role", "codex")
            self.assertEqual(turn.returncode, 0, turn.stdout)
            self.assertIn("no messages yet", turn.stdout)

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

            for name in ("claude-1", "việt"):
                with self.subTest(name=name):
                    res_invalid = run_py(
                        SETUP_SCRIPT,
                        "--root", tmp,
                        "--goal", "Test",
                        "--builder", name,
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

    def test_misnamed_message_is_reported_to_its_writer_only(self):
        for name in (
            "0001-claude-to-gemini-review-request.md",  # "-" instead of "_" in the type
            "001-claude-to-gemini-review_request.md",  # three digits
            "0001-claude-to-antigravity-review_request.md",  # recipient not in config.json
        ):
            with self.subTest(name=name):
                msg = self.messages / name
                msg.write_text("# Request\n", encoding="utf-8")

                writer = run_py(self.wait_script, "--role", "claude", "--interval", "0", "--max-wait", "0.001")
                self.assertEqual(writer.returncode, 5, writer.stdout)
                self.assertTrue(writer.stdout.startswith("ERROR"))
                self.assertIn(name, writer.stdout)

                reader = run_py(self.wait_script, "--role", "gemini", "--interval", "0", "--max-wait", "0.001")
                self.assertEqual(reader.returncode, 2, reader.stdout)

                self.assertIn(name, run_py(self.wait_script, "--status").stdout)
                msg.unlink()

    def test_misnamed_file_already_replaced_by_a_valid_one_is_ignored(self):
        (self.messages / "0001-claude-to-gemini-review-request.md").write_text("bad name", encoding="utf-8")
        good = self.messages / "0001-claude-to-gemini-review_request.md"
        good.write_text("# Request\n", encoding="utf-8")

        res = run_py(self.wait_script, "--role", "gemini")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(res.stdout.startswith(f"YOUR_TURN {good}"))

    def test_unknown_role_is_an_error(self):
        res = run_py(self.wait_script, "--role", "gemni", "--interval", "0", "--max-wait", "0.001")
        self.assertEqual(res.returncode, 5, res.stdout)
        self.assertTrue(res.stdout.startswith("ERROR"))
        self.assertIn("gemini", res.stdout)

    def test_unreadable_config_is_an_error_but_a_bom_is_not(self):
        config = self.conv / "config.json"
        text = config.read_text(encoding="utf-8")

        config.write_text(text, encoding="utf-8-sig")  # what Windows PowerShell 5.1 writes for UTF8
        res_bom = run_py(self.wait_script, "--role", "claude", "--interval", "0", "--max-wait", "0.001")
        self.assertEqual(res_bom.returncode, 0, res_bom.stdout)

        config.write_text(text.replace("\n}", ",\n}"), encoding="utf-8")  # trailing comma
        for args in (("--role", "claude", "--interval", "0", "--max-wait", "0.001"), ("--status",)):
            with self.subTest(args=args):
                res = run_py(self.wait_script, *args)
                self.assertEqual(res.returncode, 5, res.stdout)
                self.assertTrue(res.stdout.startswith("ERROR"))
                self.assertIn("config.json", res.stdout)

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

    def test_continue_after_limit_as_described_in_skill_md(self):
        # max_rounds = 2, so four messages without approval end in LIMIT, then the builder closes
        for name in ("0001-claude-to-gemini-review_request", "0002-gemini-to-claude-audit",
                     "0003-claude-to-gemini-review_request", "0004-gemini-to-claude-audit",
                     "0005-claude-to-gemini-done"):
            (self.messages / f"{name}.md").write_text(name, encoding="utf-8")
        done = self.conv / "DONE.md"
        done.write_text("Goal not fully reached", encoding="utf-8")

        done.unlink()
        res = run_py(SETUP_SCRIPT, "--root", str(self.project), "--force", "--max-rounds", "4")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Verify turn watcher", (self.conv / "PROTOCOL.md").read_text(encoding="utf-8"))

        (self.messages / "0006-claude-to-gemini-review_request.md").write_text("6", encoding="utf-8")
        reviewer = run_py(self.wait_script, "--role", "gemini")
        self.assertTrue(reviewer.stdout.startswith("YOUR_TURN"), reviewer.stdout)
        (self.messages / "0007-gemini-to-claude-audit.md").write_text("7", encoding="utf-8")
        builder = run_py(self.wait_script, "--role", "claude")
        self.assertTrue(builder.stdout.startswith("YOUR_TURN"), builder.stdout)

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
        self.assertNotIn("goal reached", res_done_file.stdout)  # DONE.md also closes a LIMIT

        # STOP file
        (self.conv / "DONE.md").unlink()
        (self.conv / "STOP").write_text("", encoding="utf-8")
        res_stop_file = run_py(self.wait_script, "--role", "claude")
        self.assertEqual(res_stop_file.returncode, 3)
        self.assertIn("STOP file present", res_stop_file.stdout)


if __name__ == "__main__":
    unittest.main()
