"""Persistent user config for the HOI4 Content Maker.

Stored as a JSON dict at ``~/.hoi4_focus_maker.json``. The path is unchanged
from the original monolith so existing user configs keep loading.
"""

import json
import os

from .logger import get_logger

_log = get_logger("config")

CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".hoi4_focus_maker.json")


def cfg_load():
    """Load saved config dict, return {} on any error."""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        _log.debug("config load failed: %s", exc, exc_info=True)
        return {}


def cfg_save(data) -> bool:
    """Merge data into existing config and write it atomically.

    Return whether the write completed. Persistence is best-effort so a
    read-only or otherwise unavailable config location cannot break a UI event
    callback; callers that can notify the user should check the result.
    """
    # Imported here: workspace_files imports hoi4cm.core, which imports this.
    from hoi4cm.mod.workspace_files import WorkspaceFiles

    try:
        existing = cfg_load()
        existing.update(data)
        payload = json.dumps(existing, indent=2).encode()
        # The config may hold private paths, so only its owner can read it.
        with WorkspaceFiles().stage_bytes(CONFIG_PATH, payload, mode=0o600) as commit:
            commit()
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        _log.debug("save failed: %s", exc, exc_info=True)
        return False
    return True
