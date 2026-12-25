"""Focus-tree script parsing — text in, structured data out.

Pure functions: no tkinter, no globals, no file I/O. The caller reads the file
and hands the raw text to :func:`parse_focus_tree`, which returns a
:class:`ParsedFocusTree`. Building :class:`~hoi4cm.models.Focus` objects from
that data lives in :mod:`hoi4cm.focus_tree.build`.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from hoi4cm.script.syntax import (
    mask_comments,
    match_brace,
    parse_block,
    serialize_block,
    strip_comments,
    tokenize,
)

from .constants import FILE_CONSTANTS_KEY, file_constants

# Keep malformed nested files from repeatedly rescanning the same suffix.
MAX_RAW_BLOCK_RESCANS = 4_096
MAX_RAW_BLOCK_RESCAN_CHARS = 8_000_000

# Conditional/effect/AI blocks preserved verbatim from a focus block.
_COND_KEYS = (
    "available",
    "bypass",
    "cancel",
    "will_lead_to_war_with",
    "complete_tooltip",
    "select_effect",
    "bypass_effect",
    "allow_branch",
    "ai_will_do",
)

# focus_tree = { ... } wrapper keys already captured by named ParsedFocusTree
# fields. Anything else (default, reset_on_civilwar, initial_show_position,
# ...) is preserved verbatim in tree_extras so it survives a round-trip.
_KNOWN_TREE_FIELDS = frozenset(
    {
        "id",
        "continuous_focus_position",
        "country",
        "focus",
        "shared_focus",
        "joint_focus",
    }
)


# tree_extras (and a focus's _script_extras) key holding the comments written
# outside focus blocks (inside one, for a focus). ``#`` cannot start a script
# key, so it never collides with a real key.
TREE_COMMENTS_KEY = "#comments"
# tree_extras key set when the source focus_tree had no continuous_focus_position,
# so export leaves it out instead of inventing one (#569).
NO_CONTINUOUS_POSITION_KEY = "#no_continuous_focus_position"
# Key of a focus written as a shared_focus or joint_focus block outside the
# focus_tree wrapper; the value is that keyword, so export writes it back.
FOCUS_BLOCK_KEY = "#block"


class EmptyFocusTreeError(ValueError):
    """Raised when a focus-tree file holds no recognizable focus data.

    Subclasses ``ValueError`` so existing ``except ValueError`` / ``except
    Exception`` callers keep working. The message carries the detailed
    "blocks found" diagnostic.
    """


class FocusTreeParseCancelled(Exception):
    """Raised when parsing is cancelled before a complete model is built."""


class FocusTreeParseBudgetExceeded(ValueError):
    """Raised when bounded raw-block rescanning reaches its limit."""


@dataclass
class ParsedFocusTree:
    """Structured result of parsing one focus-tree file."""

    tree_id: str
    cfp_x: int | None
    cfp_y: int | None
    country_tag: str
    shared_refs: list
    joint_refs: list
    had_wrapper: bool
    focuses_data: list
    raw_rewards: dict
    country_raw: str = ""
    tree_extras: dict = field(default_factory=dict)


# Every raw block pulled verbatim off a single focus block, in one alternation
# so the scan happens once instead of once per key. Deliberately unanchored,
# matching what the per-key ``re.search`` below does: a key preceded by other
# identifier characters still counts, and the regex backtracks into the longer
# alternatives, so ``bypass_effect = {`` matches as itself and not as
# ``bypass``.
_RAW_KEYS = ("completion_reward", *_COND_KEYS, "joint_trigger")
_RAW_KEY_RE = re.compile(rf"(?P<key>{'|'.join(_RAW_KEYS)})\s*=\s*\{{")
_QUOTED_RE = re.compile(r'"[^"]*"?')


def _mask_quoted(source: str) -> str:
    """Keep offsets and prevent whitespace matches from spanning a string."""
    if '"' not in source:
        return source
    return _QUOTED_RE.sub(lambda match: "!" * len(match.group()), source)


def _dedent_raw_block(source, start, end, measure_source=None):
    """Return the block contents with their common tab indent removed."""
    lines = source[start + 1 : end].split("\n")
    measure = (
        lines if measure_source is None else measure_source[start + 1 : end].split("\n")
    )
    if not any(ln.strip() for ln in measure):
        measure = lines
    min_indent = min(
        (len(ln) - len(ln.lstrip("\t")) for ln in measure if ln and not ln.isspace()),
        default=0,
    )
    if min_indent:
        dedented = []
        for ln in lines:
            cut = min_indent
            if ln.lstrip("\t ").startswith("#"):
                cut = min(len(ln) - len(ln.lstrip("\t")), min_indent)
            dedented.append(ln[cut:] if len(ln) >= cut else ln)
        lines = dedented
    return "\n".join(lines).strip("\n")


def _check_cancelled(cancelled):
    if cancelled is None:
        return
    requested = cancelled() if callable(cancelled) else cancelled.is_set()
    if requested:
        raise FocusTreeParseCancelled


@dataclass
class _RawRescanBudget:
    scans: int = 0
    chars: int = 0
    exhausted: bool = False

    def match(self, source, start):
        if self.exhausted:
            return None
        if (
            self.scans >= MAX_RAW_BLOCK_RESCANS
            or self.chars >= MAX_RAW_BLOCK_RESCAN_CHARS
        ):
            self.exhausted = True
            return None
        remaining = MAX_RAW_BLOCK_RESCAN_CHARS - self.chars
        if len(source) - start > remaining + 1:
            end = match_brace(source, start, start + remaining + 1)
        else:
            end = match_brace(source, start)
        cost = max(0, end - start)
        self.scans += 1
        self.chars += cost
        if self.chars > MAX_RAW_BLOCK_RESCAN_CHARS:
            self.exhausted = True
            return None
        return end


def _scan_brace(source, start, cancelled=None, budget=None):
    _check_cancelled(cancelled)
    end = match_brace(source, start) if budget is None else budget.match(source, start)
    _check_cancelled(cancelled)
    return end


def extract_raw_block(source, key, cancelled=None, budget=None, raw_source=None):
    """Return the dedented inner text of ``key = { ... }`` in ``source``.

    ``raw_source``, when given, is an aligned comment-bearing text the block
    content is sliced from; scanning stays on ``source`` so comments cannot
    match the key. It defaults to ``source``.
    """
    raw_source = source if raw_source is None else raw_source
    scan_source = _mask_quoted(source)
    m = re.search(key + r"\s*=\s*\{", scan_source)
    if not m:
        return ""
    start = m.end() - 1
    end = _scan_brace(scan_source, start, cancelled, budget)
    if end is None or end >= len(source):
        return ""
    return _dedent_raw_block(raw_source, start, end, measure_source=source)


def _extract_raw_key_blocks(scan_source, source, raw_source, cancelled, budget):
    """Return ``{key: dedented inner}`` for the first hit of each raw key.

    One pass over the focus block replaces eleven independent
    :func:`extract_raw_block` calls, most of which find nothing and pay a full
    scan of the block to say so.

    Match on the quote mask, measure indent on the comment mask and slice
    blocks from the original text.
    """
    found = {}
    for match in _RAW_KEY_RE.finditer(scan_source):
        key = match.group("key")
        if key in found:  # first hit wins, as a per-key ``re.search`` would
            continue
        start = match.end() - 1
        end = _scan_brace(scan_source, start, cancelled, budget)
        if end is None:
            break
        found[key] = (
            ""
            if end >= len(source)
            else _dedent_raw_block(raw_source, start, end, measure_source=source)
        )
        if len(found) == len(_RAW_KEYS):
            break
    return {key: text for key, text in found.items() if text}


_BLOCK_KEYWORD_RE = re.compile(r"\b(shared_focus|joint_focus)\s*=\s*$")
_FOCUS_BLOCK_RE = re.compile(r"\b(?:shared_focus|joint_focus|focus)\s*=\s*\{")


def focus_block_starts(txt):
    """Return the ``{`` index of every ``focus``/``shared_focus`` block."""
    return [m.end() - 1 for m in _FOCUS_BLOCK_RE.finditer(_mask_quoted(txt))]


def _mark_outer_blocks(txt, starts, focuses):
    """Store the keyword of each shared or joint block outside ``focus_tree``.

    ``starts`` and ``focuses`` run in step: the ``{`` index and its parsed block.
    """
    scan = None
    wrapper_open = wrapper_close = -1
    for start, focus in zip(starts, focuses, strict=True):
        keyword = _BLOCK_KEYWORD_RE.search(txt, max(0, start - 200), start)
        if keyword is None:
            continue
        if scan is None:
            scan = _mask_quoted(txt)
            wrapper = _WRAPPER_RE.search(scan)
            if wrapper:
                wrapper_open = wrapper.end() - 1
                wrapper_close = match_brace(scan, wrapper_open)
        if not wrapper_open < start < wrapper_close:
            focus[FOCUS_BLOCK_KEY] = keyword.group(1)


def block_to_str(block, depth=1):
    """Convert a parsed block dict back to HOI4 script text.

    Handles nested dicts, repeated keys (lists), and bools (True->yes).
    """
    if not block:
        return ""
    return serialize_block(block, indent="\t" * depth, strip_strings=True)


_RAW_ID_TOKEN = re.compile(r'"[^"]*"?|[{}=]|[^\s{}="\#]+')


def _top_level_focus_id(source: str) -> str | None:
    """Find the focus's own ID, ignoring nested blocks and quoted text."""
    tokens = [match.group() for match in _RAW_ID_TOKEN.finditer(source)]
    depth = 0
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "{":
            depth += 1
        elif token == "}":
            depth -= 1
        elif depth == 0 and index + 2 < len(tokens) and tokens[index + 1] == "=":
            value = tokens[index + 2]
            if tokenize(token) == ["id"] and value not in ("{", "}", "="):
                return tokenize(value)[0]
            if value != "{":
                index += 2
        index += 1
    return None


def _extract_raw_rewards(
    source, block_starts=None, cancelled=None, budget=None, raw_source=None
):
    """Pull verbatim reward/condition/offset blocks keyed by focus id.

    ``source`` is the text the scan runs on (in practice the comment mask of
    the normalized file, so block keys inside comments cannot match);
    ``raw_source`` is the aligned comment-bearing text the blocks are sliced
    from, so imported rewards keep their comments. ``block_starts`` are the
    ``{`` indices of every focus block in ``source``, from
    :data:`_FOCUS_BLOCK_RE`; :func:`parse_focus_tree` scans for them once per
    text so its own passes and this one agree on content.
    """
    raw_source = source if raw_source is None else raw_source
    raw_rewards: dict[str | tuple[str, str], Any] = {}
    if block_starts is None:
        block_starts = focus_block_starts(source)
    if budget is None:
        budget = _RawRescanBudget()
    for fs in block_starts:
        _check_cancelled(cancelled)
        block_end = _scan_brace(source, fs, cancelled, budget)
        if block_end is None:
            break
        mask_block = source[fs + 1 : block_end]
        fblock = raw_source[fs + 1 : block_end]
        fid = _top_level_focus_id(mask_block)
        if fid is None:
            continue
        scan_block = _mask_quoted(mask_block)
        blocks = _extract_raw_key_blocks(
            scan_block, mask_block, fblock, cancelled, budget
        )
        reward = blocks.get("completion_reward")
        if reward:
            raw_rewards[fid] = reward
        comments = _block_comments(fblock, mask_block)
        if comments:
            raw_rewards[(fid, "_comments")] = comments
        for ck in _COND_KEYS:
            cv = blocks.get(ck)
            if cv:
                raw_rewards[(fid, ck)] = cv
        # offset = { x = N y = M trigger = { ... } } blocks as structured data
        offsets = []
        for om in re.finditer(r"\boffset\s*=\s*\{", scan_block):
            _check_cancelled(cancelled)
            os_ = om.end() - 1
            offset_end = _scan_brace(scan_block, os_, cancelled, budget)
            if offset_end is None:
                break
            oinner = fblock[os_ + 1 : offset_end]
            oxm = re.search(r"\bx\s*=\s*(-?\d+)", scan_block[os_ + 1 : offset_end])
            oym = re.search(r"\by\s*=\s*(-?\d+)", scan_block[os_ + 1 : offset_end])
            ox = int(oxm.group(1)) if oxm else 0
            oy = int(oym.group(1)) if oym else 0
            otrig = extract_raw_block(
                mask_block[os_ + 1 : offset_end],
                "trigger",
                cancelled,
                budget,
                raw_source=oinner,
            )
            offsets.append({"x": ox, "y": oy, "trigger": otrig})
        if offsets:
            raw_rewards[(fid, "_offsets")] = offsets
        # joint_trigger preserved as extra raw text (offset stored separately)
        jt = blocks.get("joint_trigger")
        if jt:
            raw_rewards[(fid, "_joint_extra")] = f"joint_trigger = {{\n{jt}\n}}"
        _check_cancelled(cancelled)
    return raw_rewards


# Quoted strings are matched first so a key inside one is skipped. The value
# stops at the same token boundaries as `tokenize`; a `{` value is a block
# definition and matches neither alternative.
_FOCUS_REF_RE = re.compile(
    r'"[^"]*"?|(?<!\w)(?P<key>shared_focus|joint_focus)\s*='
    r'\s*(?:"(?P<quoted>[^"]*)"?|(?P<bare>[^\s{}="#]+))'
)


def _scalar_focus_refs(txt):
    """Return ``(shared, joint)`` scalar reference IDs in script order."""
    shared: list[str] = []
    joint: list[str] = []
    for match in _FOCUS_REF_RE.finditer(txt):
        key = match.group("key")
        value = match.group("bare") or match.group("quoted")
        if key and value:
            (shared if key == "shared_focus" else joint).append(value)
    return shared, joint


_OUTER_TOKEN_RE = re.compile(r"[{}]|[^\s{}=]+")
_OPENS_BLOCK_RE = re.compile(r"\s*=\s*\{")
_WRAPPER_RE = re.compile(r"(?<![\w.])focus_tree\s*=\s*\{")
_NON_SPACE_RE = re.compile(r"\S")
_FOCUS_KEYS = frozenset({"focus", "shared_focus", "joint_focus"})


def _comment_starts(raw, comment_mask):
    """Return the index of the ``#`` that opens each comment."""
    starts = []
    line_end = -1
    for match in re.finditer("#", raw):
        start = match.start()
        if start > line_end and comment_mask[start] == " ":
            starts.append(start)
            line_end = raw.find("\n", start)
            if line_end < 0:
                break
    return starts


def _outer_comments(raw, comment_mask):
    """Return the comments outside focus blocks, keyed by where they belong.

    Only comments at file level or directly inside ``focus_tree`` count. A
    comment after code on its line belongs to the key that starts the line;
    any other one to the next element at its level: ``focus:<id>`` for a
    focus block, ``key:<name>`` for another wrapper key, ``head`` for the
    ``focus_tree`` line, ``end`` for its closing brace and ``tail`` for the
    end of the file. Export writes each group in front of that element
    (issue #534).

    Brace depth is counted with ``str.count`` between comments rather than
    token by token, because a large tree has hundreds of thousands of tokens
    and only a few hundred comments.
    """
    starts = _comment_starts(raw, comment_mask)
    if not starts:
        return {}
    scan = _mask_quoted(comment_mask)
    wrapper = _WRAPPER_RE.search(scan)
    wrapper_open = wrapper.end() - 1 if wrapper else -1
    wrapper_close = match_brace(scan, wrapper_open) if wrapper else -1
    comments: dict[str, list[str]] = {}
    anchors: dict[int, str] = {}
    depth = 0
    counted = 0

    def next_anchor(after):
        found = _NON_SPACE_RE.search(scan, after)
        if found is None:
            return "tail" if depth == 0 else "end"
        position = found.start()
        if position not in anchors:
            anchors[position] = _anchor_at(scan, comment_mask, position, depth)
        return anchors[position]

    for start in starts:
        depth += scan.count("{", counted, start) - scan.count("}", counted, start)
        counted = start
        if depth != 0 and not (depth == 1 and wrapper_open < start < wrapper_close):
            continue
        end = raw.find("\n", start)
        end = len(raw) if end < 0 else end
        line_start = raw.rfind("\n", 0, start) + 1
        before = scan[line_start:start]
        key = _OUTER_TOKEN_RE.search(before)
        if key and before.count("{") == before.count("}") and key.group() != "}":
            anchor = _anchor_at(scan, comment_mask, line_start + key.start(), depth)
        else:
            anchor = next_anchor(end)
        comments.setdefault(anchor, []).append(raw[start:end].rstrip())
    return comments


def _block_comments(raw, comment_mask):
    """Return the comments directly inside one block, keyed like tree comments.

    ``raw`` and ``comment_mask`` are the block's contents without its braces.
    A comment belongs to the key that starts its line when it follows code,
    otherwise to the next key (``key:<name>``), or to ``end`` when no key
    follows. Comments in nested blocks are left to whoever keeps that block
    (issue #546).
    """
    starts = _comment_starts(raw, comment_mask)
    if not starts:
        return {}
    scan = _mask_quoted(comment_mask)
    comments: dict[str, list[str]] = {}
    depth = 0
    counted = 0
    for start in starts:
        depth += scan.count("{", counted, start) - scan.count("}", counted, start)
        counted = start
        if depth:
            continue
        end = raw.find("\n", start)
        end = len(raw) if end < 0 else end
        line_start = raw.rfind("\n", 0, start) + 1
        before = scan[line_start:start]
        key = _OUTER_TOKEN_RE.search(before)
        if key and before.count("{") == before.count("}") and key.group() != "}":
            anchor = f"key:{key.group()}"
        else:
            found = _NON_SPACE_RE.search(scan, end)
            name = _OUTER_TOKEN_RE.match(scan, found.start()) if found else None
            anchor = f"key:{name.group()}" if name and name.group() != "}" else "end"
        comments.setdefault(anchor, []).append(raw[start:end].rstrip())
    return comments


def _anchor_at(scan, comment_mask, position, depth):
    """Name the element that starts at ``position`` for :func:`_outer_comments`."""
    if scan[position] == "=":
        # A comment can split a declaration between its name and the equals sign.
        while position and scan[position - 1].isspace():
            position -= 1
        while (
            position
            and scan[position - 1] not in "{}="
            and not scan[position - 1].isspace()
        ):
            position -= 1
    token = _OUTER_TOKEN_RE.match(scan, position)
    if token is None or token.group() == "}":
        return "end" if depth else "tail"
    name = token.group()
    if name == "focus_tree":
        return "head"
    opens = _OPENS_BLOCK_RE.match(scan, position + len(name))
    if name in _FOCUS_KEYS and opens:
        brace = opens.end() - 1
        fid = _top_level_focus_id(comment_mask[brace + 1 : match_brace(scan, brace)])
        return f"focus:{fid}" if fid else "end"
    return f"key:{name}"


def _raise_if_budget_exhausted(path, budget, block_count=None):
    if budget.exhausted or (
        block_count is not None and block_count > MAX_RAW_BLOCK_RESCANS
    ):
        raise FocusTreeParseBudgetExceeded(
            f"Focus tree parse budget exhausted in {os.path.basename(path)} "
            f"(limit: {MAX_RAW_BLOCK_RESCANS:,} block scans or "
            f"{MAX_RAW_BLOCK_RESCAN_CHARS:,} characters)"
        )


def parse_focus_tree(raw, path, cancelled=None):
    """Parse focus-tree script text into a :class:`ParsedFocusTree`.

    ``path`` is used only to derive the default tree name and for diagnostics.
    Raises :class:`EmptyFocusTreeError` when no focus blocks are found and
    :class:`FocusTreeParseBudgetExceeded` when bounded rescanning is exhausted.
    """
    _check_cancelled(cancelled)
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    raw = "\n".join(raw.splitlines())
    txt = strip_comments(raw)
    # The raw-block scan runs on the aligned comment mask so commented-out
    # keys cannot match, then slices this comment-bearing text so imported
    # rewards keep their comments (issue #372).
    comment_mask = mask_comments(raw)
    _check_cancelled(cancelled)
    shared_refs, joint_refs = _scalar_focus_refs(txt)

    block_starts = focus_block_starts(txt)
    rescan_budget = _RawRescanBudget()
    _raise_if_budget_exhausted(path, rescan_budget, len(block_starts))
    raw_rewards = _extract_raw_rewards(
        comment_mask,
        focus_block_starts(comment_mask),
        cancelled,
        rescan_budget,
        raw_source=raw,
    )
    _check_cancelled(cancelled)
    _raise_if_budget_exhausted(path, rescan_budget)

    tokens = tokenize(txt)
    _check_cancelled(cancelled)
    focuses_data = []
    tree_name = os.path.splitext(os.path.basename(path))[0]
    cfp_x = cfp_y = None
    country_tag = "TAG"
    country_raw = ""
    tree_extras: dict = {}
    wrapper_seen = False

    def parse_or_reject(block_tokens, position):
        _check_cancelled(cancelled)
        try:
            block, next_position = parse_block(block_tokens, position)
        except RecursionError as exc:
            raise EmptyFocusTreeError(
                f"Focus tree nesting too deep in {os.path.basename(path)}"
            ) from exc
        _check_cancelled(cancelled)
        return block, next_position

    i = 0
    while i < len(tokens):
        _check_cancelled(cancelled)
        if tokens[i] == "focus_tree" and i + 1 < len(tokens) and tokens[i + 1] == "=":
            wrapper_seen = True
            block, i = parse_or_reject(tokens, i + 2)
            _id_val = block.get("id")
            if isinstance(_id_val, str):
                tree_name = _id_val
            cfp_blk = block.get("continuous_focus_position", {})
            if isinstance(cfp_blk, dict):
                try:
                    cfp_x = int(cfp_blk.get("x", ""))
                except ValueError, TypeError:
                    cfp_x = None
                try:
                    cfp_y = int(cfp_blk.get("y", ""))
                except ValueError, TypeError:
                    cfp_y = None
            country_blk = block.get("country", {})
            if isinstance(country_blk, dict):
                mod_blk = country_blk.get("modifier", {})
                if isinstance(mod_blk, dict):
                    tag = (
                        (mod_blk.get("original_tag") or mod_blk.get("tag") or "")
                        .upper()
                        .strip()
                    )
                    if tag and len(tag) >= 2:
                        country_tag = tag
            # Preserve the full country block verbatim so it can be written
            # back unchanged on export.
            country_raw = extract_raw_block(
                comment_mask, "country", cancelled, rescan_budget, raw_source=raw
            )
            _raise_if_budget_exhausted(path, rescan_budget)
            tree_extras = {
                key: value
                for key, value in block.items()
                if key not in _KNOWN_TREE_FIELDS
            }
            if "continuous_focus_position" not in block:
                tree_extras[NO_CONTINUOUS_POSITION_KEY] = True
            _raw_focuses = block.get("focus", [])
            if isinstance(_raw_focuses, dict):
                raw_focuses: list[object] = [_raw_focuses]
            elif isinstance(_raw_focuses, list):
                raw_focuses = _raw_focuses
            else:
                raw_focuses = []
            for rf in raw_focuses:
                if isinstance(rf, dict):
                    focuses_data.append(rf)
        else:
            i += 1

    had_wrapper = wrapper_seen  # True if a focus_tree = { } wrapper was parsed

    # Fallback: top-level focus/shared_focus/joint_focus blocks (no wrapper).
    if not focuses_data:
        i = 0
        while i < len(tokens):
            if (
                tokens[i] in ("focus", "shared_focus", "joint_focus")
                and i + 1 < len(tokens)
                and tokens[i + 1] == "="
                and i + 2 < len(tokens)
                and tokens[i + 2] == "{"
            ):
                blk, i = parse_or_reject(tokens, i + 2)
                if isinstance(blk, dict) and "id" in blk:
                    focuses_data.append(blk)
            else:
                i += 1

    # Robust per-focus fallback: HOI4's own parser tolerates structural quirks
    # (an unbalanced brace, malformed `key=val={...}` patterns, etc.) that the
    # structured/bare passes above can choke on. Walk the raw text, brace-match
    # each `focus = { ... }` / `shared_focus = { ... }` block, and parse each
    # one independently. If this finds more focuses than already collected,
    # prefer it.
    #
    # The fallback can find at most one focus per `focus = {` block, so when
    # the passes above already produced that many it can never win — skip the
    # brace-walk entirely on well-formed files (the common case).
    if len(focuses_data) < len(block_starts) and not rescan_budget.exhausted:
        per_block_focuses = []
        per_block_starts = []
        fallback_complete = True
        for bs in block_starts:  # each is the index of a block's '{'
            _check_cancelled(cancelled)
            bi = _scan_brace(txt, bs, cancelled, rescan_budget)
            _raise_if_budget_exhausted(path, rescan_budget)
            if bi is None:
                fallback_complete = False
                break
            if bi >= len(txt):
                continue
            btxt = txt[bs : bi + 1]
            _check_cancelled(cancelled)
            btoks = tokenize(btxt)
            if not btoks or btoks[0] != "{":
                continue
            bdict, _ = parse_or_reject(btoks, 0)
            _check_cancelled(cancelled)
            if isinstance(bdict, dict) and "id" in bdict:
                per_block_focuses.append(bdict)
                per_block_starts.append(bs)
        if fallback_complete and len(per_block_focuses) > len(focuses_data):
            focuses_data = per_block_focuses
            _mark_outer_blocks(txt, per_block_starts, focuses_data)
    elif len(focuses_data) == len(block_starts):
        _mark_outer_blocks(txt, block_starts, focuses_data)

    _raise_if_budget_exhausted(path, rescan_budget)

    if not focuses_data:
        found = [
            kw
            for kw in ("focus_tree", "focus", "shared_focus", "joint_focus")
            if re.search(rf"\b{kw}\s*=\s*\{{", txt)
        ]
        detail = (
            f"Blocks found: {', '.join(found)} — none had valid focus IDs."
            if found
            else "No recognized block types found."
        )
        raise EmptyFocusTreeError(
            f"No focus data found in {os.path.basename(path)}\n\n{detail}"
        )

    if "@" in comment_mask:
        constants = file_constants(comment_mask, _mask_quoted(comment_mask))
        if constants:
            tree_extras[FILE_CONSTANTS_KEY] = constants
    comments = _outer_comments(raw, comment_mask)
    if comments:
        tree_extras = {**tree_extras, TREE_COMMENTS_KEY: comments}

    return ParsedFocusTree(
        tree_id=tree_name,
        cfp_x=cfp_x,
        cfp_y=cfp_y,
        country_tag=country_tag,
        shared_refs=shared_refs,
        joint_refs=joint_refs,
        had_wrapper=had_wrapper,
        focuses_data=focuses_data,
        raw_rewards=raw_rewards,
        country_raw=country_raw,
        tree_extras=tree_extras,
    )
