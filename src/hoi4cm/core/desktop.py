"""Open URLs and folders with the desktop's own handler.

A PyInstaller build on Linux puts its bundled library folder first on
``LD_LIBRARY_PATH``. A browser or file manager that inherits that value can
load the bundled libraries instead of its own and fail to start, so external
programs get the value the user had before the app launched.
"""

import os
import subprocess
import sys
from collections.abc import Mapping

__all__ = ["external_env", "open_external"]


def external_env(environ: Mapping[str, str], frozen: bool) -> dict[str, str]:
    """Return *environ* with PyInstaller's library path change undone."""
    env = dict(environ)
    original = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is not None:
        env["LD_LIBRARY_PATH"] = original
    elif frozen:
        # PyInstaller saves no _ORIG copy when the variable was unset.
        env.pop("LD_LIBRARY_PATH", None)
    return env


def open_external(target: str) -> None:
    """Open a URL or path with the platform handler. Raises OSError on failure."""
    if sys.platform == "win32":
        os.startfile(target)
        return
    command = "open" if sys.platform == "darwin" else "xdg-open"
    # The handler owns its lifetime; never wait on the Tk thread.
    subprocess.Popen(  # pylint: disable=consider-using-with
        [command, target],
        env=external_env(os.environ, getattr(sys, "frozen", False)),
    )
