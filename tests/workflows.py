"""Read jobs and shell steps out of the workflow files, for tests that run them."""

from __future__ import annotations

import re
import shutil
import sys
import textwrap
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"

# On Windows, "bash" may be the WSL launcher, which cannot see this PATH.
needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None, reason="needs POSIX bash"
)


def job(workflow: str, name: str) -> str:
    """The lines of one job, without its name."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    match = re.search(rf"^  {name}:\n((?: {{4}}.*\n|\n)+)", text, re.MULTILINE)
    assert match is not None, f"{workflow} has no {name} job"
    return match.group(1)


def step_script(workflow: str, step: str) -> str:
    """The shell script of the step with this name."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    match = re.search(
        rf"- name: {step}\n(?:        .*\n)*?        run: \|\n((?: {{10}}.*\n)+)", text
    )
    assert match is not None, f"{workflow} has no step {step!r} with a script"
    return textwrap.dedent(match.group(1))
