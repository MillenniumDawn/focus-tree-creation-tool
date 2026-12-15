"""Keep pre-releases from publishing for a commit whose CI run did not pass."""

import os
import re
import shutil
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "pre-release.yml"


def _job(name: str) -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(rf"^  {name}:\n((?: {{4}}.*\n|\n)+)", text, re.MULTILINE)
    assert match is not None, f"pre-release.yml has no {name} job"
    return match.group(1)


def test_publish_needs_the_ci_gate() -> None:
    needs = re.search(r"^    needs: \[([^\]]*)\]$", _job("publish"), re.MULTILINE)

    assert needs is not None
    assert "gate" in [item.strip() for item in needs.group(1).split(",")]


_STEP = "Wait for CI to pass on this commit"
_COMMIT = "a" * 40
_RUN_ID = "4242"

# Stands in for gh. It only finds a run when asked for the CI push run on main
# for the exact commit, and, like the real gh, `run watch` only reports the
# run's conclusion through its exit status when given --exit-status.
_FAKE_GH = """#!/bin/bash
echo "$*" >> "$FAKE_LOG"
if [ "$1 $2" = "run list" ]; then
  shift 2
  while [ $# -gt 0 ]; do
    case "$1" in
      --workflow|--branch|--event|--commit) seen="$seen $1=$2"; shift ;;
    esac
    shift
  done
  want=" --workflow=ci.yml --branch=main --event=push --commit=$FAKE_COMMIT"
  [ "$seen" = "$want" ] || exit 0
  calls=$(cat "$FAKE_COUNT" 2>/dev/null || echo 0)
  echo $((calls + 1)) > "$FAKE_COUNT"
  [ "$calls" -ge "$FAKE_MISSES" ] && echo "$FAKE_RUN_ID"
  exit 0
fi
if [ "$1 $2 $3" = "run watch $FAKE_RUN_ID" ]; then
  case " $* " in
    *" --exit-status "*) [ "$FAKE_CONCLUSION" = success ] || exit 1 ;;
  esac
  exit 0
fi
exit 99
"""

# On Windows, "bash" may be the WSL launcher, which cannot see this PATH.
needs_bash = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None, reason="needs POSIX bash"
)


def _gate_script() -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(
        rf"- name: {_STEP}\n(?:        .*\n)*?        run: \|\n((?: {{10}}.*\n)+)",
        text,
    )
    assert match is not None, "the gate has no CI wait step"
    return textwrap.dedent(match.group(1))


@dataclass
class _Gate:
    result: subprocess.CompletedProcess[str]
    gh_calls: list[str]
    sleeps: list[str]


def _run_gate(
    tmp_path: Path,
    *,
    conclusion: str = "success",
    misses: int = 0,
    sha: str = _COMMIT,
    script: str | None = None,
) -> _Gate:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(_FAKE_GH, encoding="utf-8")
    sleep = bin_dir / "sleep"
    sleep.write_text('#!/bin/bash\necho "$*" >> "$SLEEP_LOG"\n', encoding="utf-8")
    gh.chmod(0o755)
    sleep.chmod(0o755)
    gate = tmp_path / "gate.sh"
    gate.write_text(script or _gate_script(), encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_SHA": sha,
        "FAKE_COMMIT": _COMMIT,
        "FAKE_RUN_ID": _RUN_ID,
        "FAKE_CONCLUSION": conclusion,
        "FAKE_MISSES": str(misses),
        "FAKE_COUNT": str(tmp_path / "count"),
        "FAKE_LOG": str(tmp_path / "gh.log"),
        "SLEEP_LOG": str(tmp_path / "sleep.log"),
    }
    result = subprocess.run(
        ["bash", str(gate)],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    gh_log = tmp_path / "gh.log"
    sleep_log = tmp_path / "sleep.log"
    return _Gate(
        result,
        gh_log.read_text(encoding="utf-8").splitlines() if gh_log.exists() else [],
        (
            sleep_log.read_text(encoding="utf-8").splitlines()
            if sleep_log.exists()
            else []
        ),
    )


@needs_bash
def test_gate_passes_for_a_successful_ci_run(tmp_path: Path) -> None:
    gate = _run_gate(tmp_path)

    assert gate.result.returncode == 0
    assert gate.sleeps == []
    assert gate.gh_calls[-1].startswith(f"run watch {_RUN_ID} ")
    assert "--exit-status" in gate.gh_calls[-1]


@needs_bash
@pytest.mark.parametrize("conclusion", ["failure", "cancelled"])
def test_gate_blocks_a_ci_run_that_did_not_succeed(
    tmp_path: Path, conclusion: str
) -> None:
    gate = _run_gate(tmp_path, conclusion=conclusion)

    assert gate.result.returncode != 0


@needs_bash
def test_gate_would_pass_a_failed_run_without_exit_status(tmp_path: Path) -> None:
    # Guards the guard: the fake only fails a watch that asks for --exit-status.
    script = _gate_script()
    assert " --exit-status" in script
    mutated = script.replace(" --exit-status", "")

    gate = _run_gate(tmp_path, conclusion="failure", script=mutated)

    assert gate.result.returncode == 0


@needs_bash
def test_gate_waits_for_a_ci_run_that_appears_late(tmp_path: Path) -> None:
    gate = _run_gate(tmp_path, misses=3)

    assert gate.result.returncode == 0
    assert gate.sleeps == ["10"] * 3


@needs_bash
def test_gate_fails_when_no_ci_run_appears(tmp_path: Path) -> None:
    gate = _run_gate(tmp_path, misses=10_000)

    assert gate.result.returncode == 1
    assert f"::error::No CI run for {_COMMIT}" in gate.result.stdout
    assert len(gate.sleeps) == 30
    assert not any(call.startswith("run watch") for call in gate.gh_calls)


@needs_bash
def test_gate_ignores_a_ci_run_for_another_commit(tmp_path: Path) -> None:
    gate = _run_gate(tmp_path, sha="b" * 40)

    assert gate.result.returncode == 1
    assert "::error::No CI run for" in gate.result.stdout
    assert not any(call.startswith("run watch") for call in gate.gh_calls)


def test_gate_is_read_only_and_bounded() -> None:
    gate = _job("gate")

    permissions = re.search(r"^    permissions:\n((?: {6}.*\n)+)", gate, re.MULTILINE)
    assert permissions is not None
    granted = re.findall(r"^ {6}(\w+): (\w+)$", permissions.group(1), re.MULTILINE)
    assert dict(granted) == {"actions": "read", "checks": "read"}
    assert re.search(r"^    timeout-minutes: \d+$", gate, re.MULTILINE)
    # The job checks nothing out, so gh needs both to reach the API.
    assert "GH_TOKEN: ${{ github.token }}" in gate
    assert "GH_REPO: ${{ github.repository }}" in gate


def test_build_stamps_prerelease_version_before_compiling() -> None:
    build = _job("build")
    stamp = "python scripts/versioning.py stamp-prerelease"

    assert stamp in build
    assert build.index(stamp) < build.index("python build/build.py")
