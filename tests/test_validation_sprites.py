from types import MethodType, SimpleNamespace
from typing import cast

import hoi4cm.app as m
from hoi4cm.core.app_config import AppConfig
from hoi4cm.core.paths import read_file
from hoi4cm.focus_tree.validate import validate_document
from hoi4cm.mod.graphics_catalog import GraphicsScanConfig
from hoi4cm.mod.index import ModIndex
from hoi4cm.models import Focus, FocusDocument
from hoi4cm.ui import validation as validation_ui
from hoi4cm.ui.lifecycle import ApplicationLifecycle


def _host(root=None) -> SimpleNamespace:
    """An app with the graphics of the mod at ``root``, or with no mod."""
    index = ModIndex()
    if root is not None:
        index.loaded = True
        config = GraphicsScanConfig("gfx/interface/goals", "gfx/interface/ideas")
        index.graphics_catalog.refresh(
            str(root), config, read_text=read_file, use_cache=False
        )
    return SimpleNamespace(index=index, edit_loc_file="")


def _mod(root):
    """A mod with one declared sprite and one icon that is only a file."""
    icons = root / "gfx" / "interface" / "goals"
    icons.mkdir(parents=True)
    (icons / "file_only.dds").write_bytes(b"icon")
    gfx = root / "interface" / "icons.gfx"
    gfx.parent.mkdir()
    gfx.write_text(
        'spriteTypes = { spriteType = { name = "GFX_foo" '
        'texturefile = "gfx/flags/foo.dds" } }\n'
    )
    return gfx


def _sprites(host):
    return m.App._validation_sprites(cast(m.App, host))


def _focus(fid: int, gfx: str) -> Focus:
    f = Focus(id=1, x=0, y=0)
    f.id = fid
    f.name = f"focus_{fid}"
    f.gfx = gfx
    f.effects = [{"type": "dummy", "fields": {}}]
    return f


def test_no_sprite_check_without_a_mod():
    assert _sprites(_host()) is None


def test_no_sprite_check_when_the_mod_declares_none(tmp_path):
    assert _sprites(_host(tmp_path)) is None


def test_only_icons_the_mod_declares_pass_the_sprite_check(tmp_path):
    _mod(tmp_path)
    focuses = {1: _focus(1, "GFX_foo"), 2: _focus(2, "GFX_focus_file_only")}

    issues = validate_document(focuses, sprites=_sprites(_host(tmp_path)))

    # The game has no sprite for a picture that no .gfx file declares.
    assert [it.focus_id for it in issues if it.code == "gfx_missing"] == [2]


def test_run_validation_snapshots_sprites_before_worker(monkeypatch, tmp_path):
    gfx = _mod(tmp_path)
    captured: list[object] = []

    def fake_validate(_focuses, sprites=None, **_kwargs):
        captured.append(sprites)
        return []

    monkeypatch.setattr(validation_ui, "validate_document", fake_validate)

    host = _host(tmp_path)

    def fake_run_bg(_widget, work, _on_done, **_kwargs):
        gfx.unlink()
        host.index.note_file_deleted(str(gfx))
        work()

    monkeypatch.setattr(validation_ui, "run_bg", fake_run_bg)

    host.focuses = FocusDocument([_focus(1, "GFX_foo")])
    host.app_config = AppConfig()
    host._lifecycle = ApplicationLifecycle(None)
    host._validation = validation_ui.ValidationController(host)
    host._apply_validation_result = lambda _issues: None
    host._validation_sprites = MethodType(m.App._validation_sprites, host)
    host._run_validation = MethodType(m.App._run_validation, host)

    host._run_validation()

    assert captured == [{"GFX_foo"}]
    assert _sprites(host) is None
