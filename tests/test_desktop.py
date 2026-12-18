"""External programs get the user's library path, not the frozen bundle's."""

import pytest

from hoi4cm.core import desktop


def test_external_env_restores_the_saved_library_path():
    env = desktop.external_env(
        {
            "HOME": "/home/u",
            "LD_LIBRARY_PATH": "/tmp/_MEI1:/opt/lib",
            "LD_LIBRARY_PATH_ORIG": "/opt/lib",
        },
        frozen=True,
    )

    assert env == {"HOME": "/home/u", "LD_LIBRARY_PATH": "/opt/lib"}


def test_external_env_drops_the_bundle_path_when_none_was_set():
    env = desktop.external_env({"LD_LIBRARY_PATH": "/tmp/_MEI1"}, frozen=True)

    assert "LD_LIBRARY_PATH" not in env


def test_external_env_leaves_a_source_run_alone():
    environ = {"LD_LIBRARY_PATH": "/opt/lib"}

    assert desktop.external_env(environ, frozen=False) == environ


@pytest.mark.parametrize(
    ("platform", "command"), [("linux", "xdg-open"), ("darwin", "open")]
)
def test_open_external_starts_the_handler_with_the_clean_env(
    monkeypatch, platform, command
):
    started = []
    monkeypatch.setattr(desktop.sys, "platform", platform)
    monkeypatch.setattr(desktop.sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI1")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    monkeypatch.setattr(
        desktop.subprocess, "Popen", lambda args, env: started.append((args, env))
    )

    desktop.open_external("https://example.invalid/")

    assert len(started) == 1
    args, env = started[0]
    assert args == [command, "https://example.invalid/"]
    assert "LD_LIBRARY_PATH" not in env


def test_open_external_uses_startfile_on_windows(monkeypatch):
    opened = []
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    monkeypatch.setattr(desktop.os, "startfile", opened.append, raising=False)

    desktop.open_external("C:/mods")

    assert opened == ["C:/mods"]


def test_open_external_raises_when_the_handler_is_missing(monkeypatch):
    def missing(args, env):
        raise FileNotFoundError(args[0])

    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop.subprocess, "Popen", missing)

    with pytest.raises(OSError):
        desktop.open_external("https://example.invalid/")
