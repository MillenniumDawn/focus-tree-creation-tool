"""Each way to start the application reaches ``hoi4cm.app.main``."""

import runpy
import sys
import tomllib
from pathlib import Path

import hoi4cm.app as app_module
from hoi4cm.core import i18n
from hoi4cm.ui import startup_check

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_module_and_root_launcher_run_main(monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "main", lambda: calls.append("main"))
    monkeypatch.setattr(sys, "path", sys.path.copy())

    runpy.run_module("hoi4cm", run_name="__main__")
    runpy.run_path(str(ROOT / "hoi4_content_maker.py"), run_name="__main__")

    assert calls == ["main", "main"]


def test_root_launcher_still_exposes_app():
    import hoi4_content_maker

    assert hoi4_content_maker.App is app_module.App


def test_installed_command_points_at_main():
    assert PYPROJECT["project"]["gui-scripts"] == {
        "hoi4-content-maker": "hoi4cm.app:main"
    }


def _patch_startup(monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "log_startup", lambda: calls.append("log"))
    monkeypatch.setattr(
        app_module, "_enable_windows_dpi_awareness", lambda: calls.append("dpi")
    )
    monkeypatch.setattr(
        app_module.theme, "apply_theme", lambda _theme: calls.append("theme")
    )
    monkeypatch.setattr(
        app_module, "show_splash", lambda *_args, **_kwargs: calls.append("splash")
    )
    monkeypatch.setattr(
        startup_check, "check_tk_startup", lambda: calls.append("check")
    )
    return calls


def test_main_sets_dpi_awareness_before_the_first_window(monkeypatch):
    calls = _patch_startup(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["hoi4-content-maker"])

    app_module.main()

    assert calls == ["log", "dpi", "theme", "splash"]


def test_smoke_test_flag_only_checks_tk(monkeypatch):
    calls = _patch_startup(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["hoi4-content-maker", "--smoke-test"])

    app_module.main()

    assert calls == ["log", "dpi", "check"]


def test_wheel_ships_the_locales_where_i18n_looks(tmp_path, monkeypatch):
    wheel = PYPROJECT["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert wheel["force-include"] == {"locales": "hoi4cm/locales"}

    package = tmp_path / "hoi4cm"
    (package / "core").mkdir(parents=True)
    monkeypatch.setattr(i18n, "__file__", str(package / "core" / "i18n.py"))
    assert Path(i18n._locales_dir()) != package / "locales"
    (package / "locales").mkdir()
    assert Path(i18n._locales_dir()) == package / "locales"
