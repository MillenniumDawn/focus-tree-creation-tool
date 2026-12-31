"""A pre-release whose macOS build found no runner is built again by itself."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from workflows import WORKFLOWS, job, needs_bash, step_script

ASK = ("pre-release.yml", "Ask for a macOS runner again")
RERUN = ("retry-pre-release.yml", "Re-run the failed jobs once the run has ended")

needs_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq")

# Stands in for gh: writes down each call and answers `gh api` from ANSWERS, a
# JSON object by path. Like the real one, it puts the answer through --jq.
_FAKE_GH = r"""#!/bin/bash
echo "${*//$'\n'/ }" >> "$GH_LOG"
[ "$1" = api ] || exit 0
path=$2
while [ "$1" != --jq ]; do shift; done
jq --arg path "$path" '.[$path]' <<< "$ANSWERS" | jq -r "$2"
"""


def _calls(
    tmp_path: Path, step: tuple[str, str], answers: dict[str, Any], **env: str
) -> list[str]:
    """Run the step's script and return what it asked gh for."""
    gh = tmp_path / "gh"
    gh.write_text(_FAKE_GH, encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh.log"
    subprocess.run(
        ["bash", "-e", "-c", step_script(*step)],
        env={
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "GH_LOG": str(log),
            "GH_REPO": "o/r",
            "ANSWERS": json.dumps(answers),
            **env,
        },
        timeout=30,
        check=True,
    )
    return log.read_text(encoding="utf-8").splitlines()


@needs_bash
@needs_jq
@pytest.mark.parametrize(
    ("windows", "macos", "retries"),
    [
        # How the API described the five pre-releases that never came out.
        ("success", "cancelled", True),
        ("cancelled", "cancelled", True),
        ("success", "failure", False),
        ("failure", "cancelled", False),
        ("timed_out", "cancelled", False),
        ("success", "timed_out", False),
        ("success", "success", False),
    ],
)
def test_only_a_build_without_a_runner_is_retried(
    tmp_path: Path, windows: str, macos: str, retries: bool
) -> None:
    jobs = {
        "version": "success",
        "gate": "success",
        "build (windows-latest, HOI4ContentMaker.exe)": windows,
        "build (macos-latest, HOI4ContentMaker-mac)": macos,
        "publish": "cancelled",
        "retry": None,
    }
    path = "repos/o/r/actions/runs/7/attempts/2/jobs?per_page=100"
    listing = [{"name": name, "conclusion": result} for name, result in jobs.items()]

    calls = _calls(
        tmp_path,
        ASK,
        {path: {"jobs": listing}},
        GITHUB_RUN_ID="7",
        GITHUB_RUN_ATTEMPT="2",
    )

    start = "workflow run retry-pre-release.yml --ref main -f run_id=7 -f attempt=2"
    assert calls[1:] == ([start] if retries else [])


@needs_bash
@needs_jq
@pytest.mark.parametrize(
    ("status", "attempt", "newest", "reruns"),
    [
        ("completed", 2, "abc", True),
        # Someone re-ran it by hand first.
        ("in_progress", 3, "abc", False),
        ("completed", 3, "abc", False),
        # A newer commit has a pre-release of its own.
        ("completed", 2, "def", False),
    ],
)
def test_the_run_is_repeated_only_while_nothing_newer_is_there(
    tmp_path: Path, status: str, attempt: int, newest: str, reruns: bool
) -> None:
    answers = {
        "repos/o/r/actions/runs/7": {
            "path": ".github/workflows/pre-release.yml",
            "head_branch": "main",
            "status": status,
            "run_attempt": attempt,
            "head_sha": "abc",
        },
        "repos/o/r/commits/main": {"sha": newest},
    }

    calls = _calls(tmp_path, RERUN, answers, RUN="7", ATTEMPT="2")

    assert calls[0].startswith("run watch 7")
    assert calls[3:] == (["run rerun 7 --failed"] if reruns else [])


def test_the_retry_runs_only_for_a_build_that_is_worth_repeating() -> None:
    retry = job("pre-release.yml", "retry")
    condition = " ".join(retry.split("    runs-on:", maxsplit=1)[0].split())

    # In `needs`, a build without a runner is neither 'cancelled' nor 'failure'.
    assert "needs.build.result != 'success'" in condition
    assert "needs.build.result ==" not in condition
    # True when a newer commit stopped the whole run.
    assert "!cancelled()" in condition
    assert "needs.gate.result == 'success'" in condition
    assert "fromJSON(github.run_attempt) < 8" in condition


def test_the_retry_finds_the_builds_and_sends_what_the_other_workflow_takes() -> None:
    # A matrix job without a name of its own is listed as "build (...)".
    build = job("pre-release.yml", "build")
    assert "      matrix:\n" in build and "\n    name:" not in build
    text = (WORKFLOWS / "retry-pre-release.yml").read_text(encoding="utf-8")
    inputs = re.findall(r"^      (\w+):$", text.split("\npermissions:")[0], re.M)
    sent = re.findall(r"-f (\w+)=", step_script(*ASK))
    assert sent == inputs == ["run_id", "attempt"]


@needs_bash
@needs_jq
def test_manual_retry_cannot_repeat_a_different_workflow(tmp_path: Path) -> None:
    answers = {
        "repos/o/r/actions/runs/7": {
            "path": ".github/workflows/ci.yml",
            "head_branch": "main",
            "status": "completed",
            "run_attempt": 2,
            "head_sha": "abc",
        },
        "repos/o/r/commits/main": {"sha": "abc"},
    }
    calls = _calls(tmp_path, RERUN, answers, RUN="7", ATTEMPT="2")
    assert not any("run rerun" in call for call in calls)


@needs_bash
def test_manual_retry_stops_at_the_same_limit(tmp_path: Path) -> None:
    with pytest.raises(subprocess.CalledProcessError):
        _calls(tmp_path, RERUN, {}, RUN="7", ATTEMPT="8")
    assert not (tmp_path / "gh.log").exists()
