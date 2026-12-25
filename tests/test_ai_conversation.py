import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SETUP_SCRIPT = REPO_ROOT / "scripts" / "setup_conversation.py"
SAMPLE = REPO_ROOT / "examples" / "sample-conversation"


def run_py(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,  # a watcher that never returns must fail the test, not hang the run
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
            cfg["created"] = "2026-01-01T00:00:00"
            (conv / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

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
            self.assertEqual(updated_cfg["created"], "2026-01-01T00:00:00")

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

    def test_new_only_archives_a_conversation_inside_the_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "project"
            (root / "docs").mkdir(parents=True)
            (root / "docs" / "guide.md").write_text("mine", encoding="utf-8")
            (root / "config.json").write_text("{}", encoding="utf-8")  # the project's own file

            for name in (".", "", "..", "../other", str(Path(tmp).resolve())):
                with self.subTest(folder_name=name):
                    res = run_py(SETUP_SCRIPT, "--root", str(root), "--goal", "g", "--new", "--folder-name", name)
                    self.assertEqual(res.returncode, 2, res.stdout)
            self.assertEqual([d.name for d in Path(tmp).iterdir()], ["project"])
            self.assertEqual(sorted(f.name for f in root.iterdir()), ["config.json", "docs"])

            run_py(SETUP_SCRIPT, "--root", str(root), "--goal", "g", "--new", "--folder-name", "docs")
            self.assertTrue((root / "docs" / "guide.md").is_file())

    def test_rejects_a_missing_root_and_numbers_below_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in (
                ("--root", str(Path(tmp) / "typo")),
                ("--root", tmp, "--interval", "0"),
                ("--root", tmp, "--max-rounds", "0"),
                ("--root", tmp, "--max-wait", "-5"),
            ):
                with self.subTest(args=args):
                    self.assertEqual(run_py(SETUP_SCRIPT, "--goal", "g", *args).returncode, 2)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_force_uses_defaults_for_settings_missing_from_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            conv = Path(tmp).resolve() / "AI-conversation"
            conv.mkdir()
            (conv / "config.json").write_text('{"goal": "Old goal", "reviewer": "codex"}', encoding="utf-8")
            res = run_py(SETUP_SCRIPT, "--root", tmp, "--force")
            self.assertEqual(res.returncode, 0, res.stderr)
            cfg = json.loads((conv / "config.json").read_text(encoding="utf-8"))
            self.assertEqual((cfg["goal"], cfg["reviewer"], cfg["max_rounds"]), ("Old goal", "codex", 5))

    def test_template_syntax_in_the_goal_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            goal = "Render {{TASK}} and {{INTERVAL}}"
            self.assertEqual(run_py(SETUP_SCRIPT, "--root", tmp, "--goal", goal, "--task", "x").returncode, 0)
            self.assertIn(goal, (Path(tmp) / "AI-conversation" / "PROTOCOL.md").read_text(encoding="utf-8"))

    def test_sample_protocol_matches_what_setup_creates(self):
        cfg = json.loads((SAMPLE / "config.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            run_py(SETUP_SCRIPT, "--root", str(root), "--goal", cfg["goal"], "--task", cfg["extra_task"])
            conv = root / "AI-conversation"
            demo = r"C:\Users\demo\projects\rate-limiter"
            text = (conv / "PROTOCOL.md").read_text(encoding="utf-8")
            text = text.replace(str(conv / "bridge" / "wait_for_turn.py"),
                                demo + r"\AI-conversation\bridge\wait_for_turn.py").replace(str(root), demo)
            self.assertEqual((SAMPLE / "PROTOCOL.md").read_text(encoding="utf-8").strip(), text.strip())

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

    def check(self, role: str) -> subprocess.CompletedProcess:
        """One quick look by role's watcher."""
        return run_py(self.wait_script, "--role", role, "--max-wait", "0.001")

    def write(self, name: str, text: str = "x") -> Path:
        path = self.messages / f"{name}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def setup_again(self, *args: str) -> None:
        res = run_py(SETUP_SCRIPT, "--root", str(self.project), *args)
        self.assertEqual(res.returncode, 0, res.stderr)

    def watch(self, role: str, *meanwhile) -> str:
        """Output of role's watcher if meanwhile[0] happens during its first pause, [1] during the next, ...

        It runs in this process, so that each change comes at an exact moment and not by luck.
        """
        spec = importlib.util.spec_from_file_location("wait_for_turn", self.wait_script)
        watcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(watcher)
        steps = [*meanwhile, *[lambda: None] * 5]

        def pause(_seconds):
            self.assertTrue(steps, "the watcher is still waiting")
            steps.pop(0)()

        watcher.time = types.SimpleNamespace(time=time.time, sleep=pause)
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(sys, "argv", ["wait_for_turn.py", "--role", role]), contextlib.redirect_stdout(out):
            watcher.main()
        out.seek(0)
        return out.read()

    def start_new_conversation(self) -> None:
        time.sleep(1)  # config.json has the creation time in seconds, and it tells the two conversations apart
        self.setup_again("--new", "--goal", "Second goal")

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
            "0001-claude-to-claude-review_request.md",  # addressed to its own writer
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

    def test_reply_that_reuses_a_number_is_reported_to_its_writer(self):
        self.write("0001-claude-to-gemini-review_request")
        self.write("0002-gemini-to-claude-audit")
        reply = self.write("0002-claude-to-gemini-review_request")

        writer = self.check("claude")
        self.assertEqual(writer.returncode, 5, writer.stdout)
        self.assertIn(reply.name, writer.stdout)
        self.assertNotIn("0002-gemini-to-claude-audit", writer.stdout)
        self.assertIn(reply.name, run_py(self.wait_script, "--status").stdout)

        reply.rename(self.messages / "0003-claude-to-gemini-review_request.md")
        self.assertEqual(self.check("claude").returncode, 2)
        self.assertTrue(self.check("gemini").stdout.startswith("YOUR_TURN"))

    def test_empty_message_is_reported_to_its_writer(self):
        for name in ("0001-claude-to-gemini-review_request", "0001-antigravity-to-gemini-review_request"):
            with self.subTest(name=name):
                msg = self.write(name, "")
                writer = self.check("claude")
                self.assertEqual(writer.returncode, 5, writer.stdout)
                self.assertIn(msg.name, writer.stdout)
                self.assertEqual(self.check("gemini").returncode, 2)
                msg.unlink()

    def test_another_ai_can_take_over_mid_conversation(self):
        msg = self.write("0001-claude-to-gemini-review_request")
        self.setup_again("--force", "--reviewer", "codex")
        self.assertEqual(self.check("gemini").returncode, 5)
        self.assertIn(msg.name, self.check("claude").stdout)
        msg.rename(self.messages / "0001-claude-to-codex-review_request.md")
        self.assertTrue(self.check("codex").stdout.startswith("YOUR_TURN"))

    def test_waiting_watcher_picks_up_changed_settings(self):
        self.setup_again("--force", "--max-rounds", "1")
        self.write("0001-claude-to-gemini-review_request")

        def raise_the_limit():
            self.setup_again("--force", "--max-rounds", "2")
            self.write("0002-gemini-to-claude-audit")

        out = self.watch("claude", raise_the_limit)
        self.assertTrue(out.startswith("YOUR_TURN"), out)

    def test_waiting_watcher_stops_when_a_new_conversation_starts(self):
        self.write("0001-claude-to-gemini-review_request")
        out = self.watch("claude", self.start_new_conversation)
        self.assertTrue(out.startswith("STOP"), out)

    def test_half_written_config_is_read_again(self):
        self.write("0001-claude-to-gemini-review_request")
        config = self.conv / "config.json"
        text = config.read_text(encoding="utf-8")
        config.write_text("", encoding="utf-8")
        out = self.watch("gemini", lambda: config.write_text(text, encoding="utf-8"))
        self.assertTrue(out.startswith("YOUR_TURN"), out)

    def test_check_while_setup_has_moved_the_old_folder_away(self):
        self.write("0001-claude-to-gemini-review_request")
        out = self.watch("claude", lambda: self.conv.rename(self.project / "old"), self.start_new_conversation)
        self.assertTrue(out.startswith("STOP"), out)

    def test_folder_replaced_right_after_config_was_read(self):
        def replace_folder(text):
            read.stop()
            self.start_new_conversation()
            return json.loads(text)

        self.write("0001-claude-to-gemini-review_request")
        read = mock.patch("json.loads", side_effect=replace_folder)
        self.addCleanup(mock.patch.stopall)
        out = self.watch("claude", read.start)
        self.assertTrue(out.startswith("STOP"), out)

    def test_max_wait_is_not_stretched_by_the_interval(self):
        start = time.time()
        res = run_py(self.wait_script, "--role", "gemini", "--interval", "30", "--max-wait", "0.001")
        self.assertEqual(res.returncode, 2)
        self.assertLess(time.time() - start, 15)

    def test_unknown_role_is_an_error(self):
        res = run_py(self.wait_script, "--role", "gemni", "--interval", "0", "--max-wait", "0.001")
        self.assertEqual(res.returncode, 5, res.stdout)
        self.assertTrue(res.stdout.startswith("ERROR"))
        self.assertIn("gemini", res.stdout)
        self.assertEqual(run_py(self.wait_script).returncode, 5)  # no --role: must not look like TIMEOUT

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

        for broken in ("[]", '{"goal": "g"}', text.replace('"max_rounds": 2', '"max_rounds": "two"')):
            with self.subTest(config=broken):
                config.write_text(broken, encoding="utf-8")
                self.assertTrue(self.check("claude").stdout.startswith("ERROR"))

        config.write_text(text.replace('"builder": "claude"', '"builder": "Claude"'), encoding="utf-8")
        self.assertEqual(self.check("claude").returncode, 0)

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

    def test_continue_after_limit(self):
        # max_rounds = 2, so four messages without approval end in LIMIT; the builder writes DONE.md
        for name in ("0001-claude-to-gemini-review_request", "0002-gemini-to-claude-audit",
                     "0003-claude-to-gemini-review_request", "0004-gemini-to-claude-audit"):
            self.write(name)
        done = self.conv / "DONE.md"
        done.write_text("Goal not fully reached", encoding="utf-8")

        done.unlink()
        self.setup_again("--force", "--max-rounds", "3")
        self.assertIn("Verify turn watcher", (self.conv / "PROTOCOL.md").read_text(encoding="utf-8"))

        self.assertIn("YOUR_TURN", self.check("claude").stdout)  # picks up the last audit
        self.assertEqual(self.check("gemini").returncode, 2)
        self.write("0005-claude-to-gemini-review_request")
        self.assertIn("YOUR_TURN", self.check("gemini").stdout)
        self.write("0006-gemini-to-claude-audit")
        self.assertTrue(self.check("claude").stdout.startswith("LIMIT 3 "))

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

        # What Windows Explorer creates when it hides file extensions
        (self.conv / "STOP").rename(self.conv / "STOP.txt")
        self.assertEqual(self.check("claude").returncode, 3)


if __name__ == "__main__":
    unittest.main()
