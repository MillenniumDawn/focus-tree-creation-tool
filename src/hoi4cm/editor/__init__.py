"""Saving, reopening and recovering a project."""

from .autosave_writer import AutosaveWriter
from .extra_tree_undo import (
    DocumentState,
    ExtraTreeState,
    ExtraTreeUndoHistory,
    TreeFieldsState,
    fresh_document_state,
    recapture_like,
    restore_tree_state,
)
from .project_codec import (
    choose_project_save_path,
    decode_project,
    encode_project,
    project_relative_path,
    read_project,
    resolve_project_paths,
    validate_project_file_path,
    write_project,
)
from .recovery import (
    RecoveryCommitGate,
    RecoveryResult,
    RecoverySnapshot,
    capture_recovery_snapshot,
    write_recovery,
    write_recovery_bytes,
)
from .recovery_eligibility import RecoveryEligibilityError, RevokedRecoveryError
from .workspace_autosave import (
    AUTOSAVE_NAME,
    clear_workspace_autosave,
    sibling_autosave_path,
    workspace_autosave_path,
)

__all__ = [
    "AUTOSAVE_NAME",
    "AutosaveWriter",
    "DocumentState",
    "ExtraTreeState",
    "ExtraTreeUndoHistory",
    "RecoveryCommitGate",
    "RecoveryEligibilityError",
    "RecoveryResult",
    "RecoverySnapshot",
    "RevokedRecoveryError",
    "TreeFieldsState",
    "capture_recovery_snapshot",
    "write_recovery",
    "write_recovery_bytes",
    "clear_workspace_autosave",
    "choose_project_save_path",
    "decode_project",
    "encode_project",
    "fresh_document_state",
    "project_relative_path",
    "read_project",
    "recapture_like",
    "resolve_project_paths",
    "restore_tree_state",
    "sibling_autosave_path",
    "validate_project_file_path",
    "workspace_autosave_path",
    "write_project",
]
