"""The one place that writes files in a mod.

A write is atomic, and a failed group write puts the earlier files back. See
"Writing mod files" in ``docs/dev/architecture.md``.
"""

from __future__ import annotations

import os
import secrets
import stat
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from hoi4cm.core.logger import get_logger
from hoi4cm.core.paths import convert_newlines

_log = get_logger("workspace_files")

# (path, text, encoding) — one file in a grouped write.
WriteEntry = tuple[str | Path, str, str]


def _open_temporary_file(target: Path, mode: int = 0o666) -> tuple[Path, int]:
    for _ in range(100):
        path = target.parent / f".{target.name}.{secrets.token_hex(8)}.tmp"
        try:
            return path, os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        except FileExistsError:
            continue
    raise FileExistsError(f"could not create a temporary file for {target}")


def _unlink(path: Path) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _read_bytes(target: Path) -> bytes | None:
    """Snapshot ``target`` for rollback, or ``None`` if it does not exist yet."""
    try:
        return target.read_bytes()
    except FileNotFoundError:
        return None


def _existing_newline(target: Path) -> str:
    """Return the first line-ending style in an existing file."""
    pending_cr = False
    with target.open("rb") as stream:
        while chunk := stream.read(8192):
            for byte in chunk:
                if pending_cr:
                    return "\r\n" if byte == 10 else "\r"
                if byte == 13:
                    pending_cr = True
                elif byte == 10:
                    return "\n"
    return "\r" if pending_cr else "\n"


def _encode_text(text: str, encoding: str) -> bytes:
    """Encode text without turning a leading Unicode BOM into file content.

    ``read_file_with_encoding`` removes a UTF-8 BOM from returned text and
    reports ``utf-8-sig`` separately.  Keep that contract at the write seam as
    well: a caller that still has the marker in its buffer must get exactly one
    BOM for ``utf-8-sig`` and none for plain ``utf-8``.
    """
    if encoding in ("utf-8", "utf-8-sig"):
        text = text.lstrip("\ufeff")
    return text.encode(encoding)


def _stage(target: Path, text: str, encoding: str) -> Path:
    """Write ``text`` to a sibling temp file, fully flushed to disk.

    Everything that can reasonably fail — a missing parent, an unwritable
    directory, a bad encoding, a full disk — fails here, before the target
    itself is touched.
    """
    return _stage_bytes(target, _encode_text(text, encoding))


def _stage_bytes(target: Path, content: bytes, mode: int | None = None) -> Path:
    """Write ``content`` to a sibling temp file, fully flushed to disk.

    The file keeps the permissions of ``target``, unless ``mode`` sets them.

    Everything that can reasonably fail — a missing parent, an unwritable
    directory, a full disk — fails here, before the target itself is touched.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    target_mode: int | None
    try:
        target_mode = stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        target_mode = None
    temporary_path, descriptor = _open_temporary_file(
        target, 0o666 if mode is None else mode
    )
    try:
        if mode is None and target_mode is not None:
            os.chmod(temporary_path, target_mode)
        with os.fdopen(descriptor, "wb") as temporary:
            descriptor = -1
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
    except BaseException:
        if descriptor != -1:
            os.close(descriptor)
        _unlink(temporary_path)
        raise
    return temporary_path


def _restore(committed: list[tuple[Path, bytes | None]]) -> None:
    """Best-effort undo of the swaps a failed group write already made."""
    for target, backup in reversed(committed):
        try:
            if backup is None:
                _unlink(target)
            else:
                target.write_bytes(backup)
        except OSError:
            _log.error("could not roll back %s after a failed group write", target)


class WorkspaceFiles:
    def __init__(self, *, on_written: Callable[[str], None] | None = None) -> None:
        self._on_written = on_written

    @contextmanager
    def stage_bytes(
        self, path: str | Path, content: bytes, *, mode: int | None = None
    ) -> Iterator[Callable[[], None]]:
        """Stage and fsync outside a caller's commit lock; always remove the temp."""
        target = Path(path)
        temporary = _stage_bytes(target, content, mode)

        def commit() -> None:
            os.replace(temporary, target)
            self._notify(target)

        try:
            yield commit
        finally:
            _unlink(temporary)

    def write_text(self, path: str | Path, text: str, *, encoding: str) -> None:
        """Replace ``path`` with ``text`` atomically (temp file + ``os.replace``)."""
        self.write_texts([(path, text, encoding)])

    def write_texts(self, entries: Iterable[WriteEntry]) -> None:
        """Replace several files as one all-or-nothing group.

        Every temp file is written and fsynced before the first one is swapped
        in, so the usual failures abort while all targets still hold their old
        contents. If a swap fails part-way through anyway, the targets already
        swapped are restored from the snapshots taken just before the swap.
        """
        pending = [(Path(path), text, encoding) for path, text, encoding in entries]
        if not pending:
            return
        # A lone target has nothing to roll back to: os.replace either happened
        # or it did not. Skipping the snapshot keeps single writes as cheap as
        # they were before grouping existed.
        keep_backups = len(pending) > 1
        staged: list[tuple[Path, Path]] = []
        committed: list[tuple[Path, bytes | None]] = []
        try:
            for target, text, encoding in pending:
                staged.append((_stage(target, text, encoding), target))
            for temporary, target in staged:
                backup = _read_bytes(target) if keep_backups else None
                os.replace(temporary, target)
                committed.append((target, backup))
        except BaseException:
            if keep_backups:
                _restore(committed)
            raise
        finally:
            for temporary, _target in staged:
                _unlink(temporary)
        for _temporary, target in staged:
            self._notify(target)

    def append_text(self, path: str | Path, text: str, *, encoding: str) -> None:
        """Append ``text`` to ``path`` atomically (temp file + ``os.replace``)."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        original = _read_bytes(target) or b""
        if original:
            text = convert_newlines(text, _existing_newline(target))
        payload_encoding = (
            "utf-8" if (original and encoding == "utf-8-sig") else encoding
        )
        temporary = _stage_bytes(
            target, original + _encode_text(text, payload_encoding)
        )
        try:
            os.replace(temporary, target)
        finally:
            _unlink(temporary)
        self._notify(target)

    def _notify(self, path: Path) -> None:
        if self._on_written is not None:
            self._on_written(str(path))


def notifying_workspace_files(index, mod_root, on_written=None) -> WorkspaceFiles:
    """A ``WorkspaceFiles`` that tells the index what it writes.

    The callback fires only when the save target is inside the loaded mod, so
    writing into some other folder never pokes the live catalog. Pass the App
    method that also evicts cached images; the index callback only updates
    sprite maps.
    """
    callback = None
    root = getattr(index, "root", "") or ""
    if getattr(index, "loaded", False) and root and mod_root:
        same_mod = os.path.normcase(os.path.abspath(root)) == os.path.normcase(
            os.path.abspath(str(mod_root))
        )
        if same_mod:
            callback = on_written or index.note_file_written
    return WorkspaceFiles(on_written=callback)


__all__ = ["WorkspaceFiles", "WriteEntry", "notifying_workspace_files"]
