"""A single same-user supervisor for the local panel, never for VPN clients."""

import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runtime

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ["LOCALAPPDATA"]) / "UniVPNPanel"


def supervise(
    command, silent, sleep=time.sleep, launch=subprocess.run, clock=time.monotonic
):
    delay = 3
    while True:
        started = clock()
        try:
            result = launch(
                command + (["--silent"] if silent else []),
                cwd=ROOT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            result = None
        if getattr(result, "returncode", 0) == 43:
            return
        silent = getattr(result, "returncode", 0) != 42
        if not silent:
            delay = 3
            continue
        if clock() - started >= 120:
            delay = 3
        sleep(delay)
        delay = min(delay * 2, 120)


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    command = runtime.command("panel")
    silent = "--silent" in sys.argv
    with open(DATA / "watch.lock", "a+b") as file:
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if not silent:
                subprocess.run(
                    command + ["--show"],
                    cwd=ROOT,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            return
        (DATA / "watch.pid").write_text(str(os.getpid()))
        supervise(command, silent)


if __name__ == "__main__":
    main()
