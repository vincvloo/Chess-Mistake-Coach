"""Finishes an in-app update after the app has closed, then starts it again.

Started by the Update button (updater.start_relauncher) as its own
process, because the app can't reinstall or restart itself while it runs:

1. wait until the app's port is free (the app has closed);
2. if the update changed the app's dependencies (--reinstall), refresh the
   installed package (`pip install -e <repo>[web]`), now that nothing holds
   its files open -- a few tries, since Windows can take a moment to let go
   of them;
3. start the app again with the command it was given.

The app is started again even if step 2 fails: the new code is already in
place, and only a dependency change would need the reinstall. Everything is
written to a log file so a failure can be looked at afterwards.

Usage: python -m chess_mistake_coach.web.relaunch --port P --repo DIR --log FILE
                                                 [--reinstall] -- <command...>
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import time
from datetime import datetime

WAIT_FOR_CLOSE = 60.0     # seconds to wait for the app to close
REINSTALL_TRIES = 3
REINSTALL_TIMEOUT = 300   # seconds per try


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def wait_until_closed(port: int, timeout: float = WAIT_FOR_CLOSE, poll: float = 0.25) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not port_in_use(port):
            return True
        time.sleep(poll)
    return False


def reinstall(repo: str, log, tries: int = REINSTALL_TRIES, pause: float = 2.0) -> bool:
    command = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
               "-q", "-e", f"{repo}[web]"]
    for attempt in range(1, tries + 1):
        try:
            done = subprocess.run(command, capture_output=True, text=True,
                                  timeout=REINSTALL_TIMEOUT)
        except (subprocess.TimeoutExpired, OSError) as exc:
            log(f"reinstall try {attempt} failed: {exc}")
        else:
            if done.returncode == 0:
                log("reinstalled")
                return True
            log(f"reinstall try {attempt} failed: {(done.stderr or done.stdout).strip()[-800:]}")
        if attempt < tries:
            time.sleep(pause)
    return False


def start_app(command: list[str], repo: str, log_file) -> None:
    options: dict = {"stdin": subprocess.DEVNULL, "stdout": log_file, "stderr": log_file,
                     "cwd": repo, "close_fds": True}
    if sys.platform == "win32":
        options["creationflags"] = (subprocess.DETACHED_PROCESS
                                    | subprocess.CREATE_NEW_PROCESS_GROUP
                                    | subprocess.CREATE_NO_WINDOW)
    else:
        options["start_new_session"] = True
    subprocess.Popen(command, **options)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="relaunch")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--log", required=True)
    p.add_argument("--reinstall", action="store_true")
    p.add_argument("command", nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        p.error("no command to start the app with")

    with open(args.log, "a", encoding="utf-8") as log_file:
        def log(message: str) -> None:
            log_file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
            log_file.flush()

        log(f"update: waiting for the app on port {args.port} to close")
        if not wait_until_closed(args.port):
            # Starting a second copy would only find the port taken.
            log("the app didn't close; not restarting it")
            return 1
        if args.reinstall:
            reinstall(args.repo, log)
        log("starting the app again: " + " ".join(command))
        start_app(command, args.repo, log_file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
