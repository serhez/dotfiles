"""Run with python3 -m unittest discover -s tests -p herdr_find.py."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


handler = ModuleType("kittens.tui.handler")
handler.result_handler = lambda **kwargs: lambda function: function
spec = importlib.util.spec_from_file_location(
    "herdr_find", Path(__file__).resolve().parents[1] / ".config/kitty/herdr_find.py"
)
find = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"kittens.tui.handler": handler}):
    spec.loader.exec_module(find)


class FindTests(unittest.TestCase):
    def setUp(self):
        self.window = SimpleNamespace(
            id=7,
            child=SimpleNamespace(
                foreground_processes=[{"cmdline": ["/usr/local/bin/herdr"]}],
                foreground_environ={"PATH": "/usr/local/bin", "HERDR_PANE_ID": "wrong"},
            ),
        )
        self.boss = Mock()
        self.boss.window_id_map = {7: self.window}

    def run_find(self, agent=None, selected=False):
        responses = [
            SimpleNamespace(stdout=json.dumps([{"selected": selected}])),
            SimpleNamespace(stdout=json.dumps({"result": {"pane": {"agent": agent}}})),
        ]
        with patch.object(find.subprocess, "run", side_effect=responses) as run:
            find.handle_result([], None, 7, self.boss)
        return run

    def assert_key(self, key):
        self.boss.call_remote_control.assert_called_once_with(
            self.window, ("send-key", "--match=id:7", key)
        )

    def test_claude_opens_transcript_without_typing_slash(self):
        self.run_find("claude")
        self.assert_key("ctrl+o")

    def test_codex_opens_native_find(self):
        self.run_find("codex")
        self.assert_key("f3")

    def test_bare_process_name_is_resolved_from_foreground_path(self):
        self.window.child.foreground_processes[0]["cmdline"] = ["herdr"]
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "herdr"
            executable.touch(mode=0o700)
            self.window.child.foreground_environ["PATH"] = directory
            run = self.run_find("claude")
        self.assertEqual(run.call_args.args[0][0], str(executable))
        self.assert_key("ctrl+o")

    def test_restricted_gui_path_finds_user_local_install(self):
        self.window.child.foreground_processes[0]["cmdline"] = ["herdr"]
        self.window.child.foreground_environ["PATH"] = "/usr/bin:/bin"
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / ".local/bin/herdr"
            executable.parent.mkdir(parents=True)
            executable.touch(mode=0o700)
            with patch.object(find.Path, "home", return_value=Path(directory)):
                run = self.run_find("codex")
        self.assertEqual(run.call_args.args[0][0], str(executable))
        self.assert_key("f3")

    def test_shell_and_other_agents_use_herdr_copy_mode(self):
        for agent in (None, "opencode"):
            with self.subTest(agent=agent):
                self.boss.reset_mock()
                self.run_find(agent)
                self.assert_key("super+f")

    def test_named_session_is_used_and_inherited_pane_context_is_removed(self):
        self.window.child.foreground_processes[0]["cmdline"] += ["--session", "review"]
        run = self.run_find("claude")
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["/usr/local/bin/herdr", "--session", "review", "pane", "current"],
        )
        self.assertNotIn("HERDR_PANE_ID", run.call_args.kwargs["env"])
        self.assertEqual(run.call_args.kwargs["env"]["PATH"], "/usr/local/bin")

    def test_selected_remote_machine_is_not_queried_as_local(self):
        run = self.run_find("claude", selected=True)
        self.assertEqual(run.call_count, 1)
        self.boss.call_remote_control.assert_not_called()
        self.boss.show_error.assert_called_once()

    def test_direct_remote_client_is_not_queried_as_local(self):
        self.window.child.foreground_processes[0]["cmdline"] += ["--remote", "vps"]
        with patch.object(find.subprocess, "run") as run:
            find.handle_result([], None, 7, self.boss)
        run.assert_not_called()
        self.boss.call_remote_control.assert_not_called()
        self.boss.show_error.assert_called_once()

    def test_failed_lookup_never_sends_keys_to_an_unidentified_program(self):
        failures = (
            subprocess.TimeoutExpired("herdr", 1),
            subprocess.CalledProcessError(1, "herdr"),
            OSError("missing executable"),
        )
        for failure in failures:
            with self.subTest(failure=failure):
                self.boss.reset_mock()
                with patch.object(find.subprocess, "run", side_effect=failure):
                    find.handle_result([], None, 7, self.boss)
                self.boss.call_remote_control.assert_not_called()
                self.boss.show_error.assert_called_once()

    def test_malformed_response_does_not_inject_keys(self):
        with patch.object(find.subprocess, "run", return_value=SimpleNamespace(stdout="{}")):
            find.handle_result([], None, 7, self.boss)
        self.boss.call_remote_control.assert_not_called()
        self.boss.show_error.assert_called_once()

    def test_outside_herdr_uses_kitty_search(self):
        self.window.child.foreground_processes = [{"cmdline": ["/bin/zsh"]}]
        with patch.object(find.subprocess, "run") as run:
            find.handle_result([], None, 7, self.boss)
        run.assert_not_called()
        self.boss.call_remote_control.assert_called_once_with(
            self.window, ("action", "--match=id:7", "search_scrollback")
        )

    def test_closed_target_window_does_nothing(self):
        find.handle_result([], None, 8, self.boss)
        self.boss.call_remote_control.assert_not_called()


if __name__ == "__main__":
    unittest.main()
