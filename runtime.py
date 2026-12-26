"""Keep the Python and portable distributions on the same entry points."""

import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
ROOT = Path(__file__).resolve().parent
APP = Path(sys.executable).resolve().parent if FROZEN else ROOT


def command(module, *args, console=False):
    if FROZEN:
        return [
            str(APP / ("ServerVPNWorker.exe" if console else "ServerVPN.exe")),
            module,
            *args,
        ]
    python = Path(sys.executable).with_name("python.exe" if console else "pythonw.exe")
    return [str(python), "-I", "-B", str(ROOT / (module + ".py")), *args]
