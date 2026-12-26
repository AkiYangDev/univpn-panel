"""Windows entry point for the GUI and its pipe-based helpers."""

import sys, runpy
import profiles as cfg

if __name__ == "__main__":
    mode = (
        sys.argv.pop(1)
        if len(sys.argv) > 1
        else ("watch" if cfg.CONFIG.exists() else "configure")
    )
    if mode not in (
        "configure",
        "watch",
        "panel",
        "official",
        "idle_worker",
        "sshbridge",
        "session",
    ):
        sys.exit(2)
    runpy.run_module(mode, run_name="__main__")
