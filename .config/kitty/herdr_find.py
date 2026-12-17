"""Route Kitty's find shortcut through a local Herdr session."""

import json
import os
from pathlib import Path
import shutil
import subprocess

from kittens.tui.handler import result_handler


def main(args):
    pass


def local_client_command(argv, environ):
    if any(arg in {"--remote", "--machine"} or arg.startswith(("--remote=", "--machine=")) for arg in argv):
        raise ValueError("Cmd+F routing currently supports local Herdr only.")
    command = [argv[0]]
    if "/" not in command[0]:
        executable = shutil.which(command[0], path=environ.get("PATH", os.defpath))
        if executable is None:
            candidates = (
                Path.home() / ".local/bin/herdr",
                Path("/opt/homebrew/bin/herdr"),
                Path("/usr/local/bin/herdr"),
            )
            executable = next(
                (str(path) for path in candidates if path.is_file() and os.access(path, os.X_OK)),
                None,
            )
        if executable is None:
            raise FileNotFoundError("Cannot locate Herdr in PATH or its standard installation directories.")
        command[0] = executable
    for index, arg in enumerate(argv[1:], 1):
        if arg == "--session":
            if index + 1 >= len(argv):
                raise ValueError("Herdr's session argument is missing.")
            command.extend(["--session", argv[index + 1]])
        elif arg.startswith("--session="):
            command.append(arg)
    return command


def focused_agent(command, environ):
    def query(arguments):
        result = subprocess.run(
            command + arguments, env=environ, capture_output=True, text=True,
            check=True, timeout=1,
        )
        return json.loads(result.stdout)

    machines = query(["machine", "list", "--json"])
    if not isinstance(machines, list) or any(
        not isinstance(machine, dict) or not isinstance(machine.get("selected"), bool)
        for machine in machines
    ):
        raise ValueError("Cannot identify Herdr's selected machine.")
    if any(machine["selected"] for machine in machines):
        raise ValueError("Cmd+F routing currently supports local Herdr only.")
    pane = query(["pane", "current"])["result"]["pane"]
    return pane.get("agent")


@result_handler(no_ui=True)
def handle_result(args, answer, target_window_id, boss):
    window = boss.window_id_map.get(target_window_id)
    if window is None:
        return
    try:
        clients = [
            process["cmdline"] for process in window.child.foreground_processes
            if process.get("cmdline") and Path(process["cmdline"][0]).name == "herdr"
        ]
        if not clients:
            boss.call_remote_control(window, ("action", f"--match=id:{window.id}", "search_scrollback"))
            return
        if len(clients) != 1:
            raise ValueError("Cannot identify a unique foreground Herdr client.")
        environ = dict(os.environ)
        environ.update(window.child.foreground_environ)
        # A Kitty client may itself have been launched from another Herdr pane.
        # Query the selected pane, never the inherited caller's pane.
        for name in tuple(environ):
            if name.startswith(("HERDR_PANE_", "HERDR_TAB_", "HERDR_WORKSPACE_", "HERDR_ACTIVE_")):
                environ.pop(name)
        agent = focused_agent(local_client_command(clients[0], environ), environ)
        key = {"claude": "ctrl+o", "codex": "f3"}.get(agent, "super+f")
        # send-key writes to this window's child without invoking Kitty mappings.
        boss.call_remote_control(window, ("send-key", f"--match=id:{window.id}", key))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        boss.show_error("Herdr find", str(error))
