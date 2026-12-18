"""Token usage from a Claude Code session transcript.

The transcript format is internal to Claude Code and can change between versions, so
this parser only relies on a few fields, ignores anything it does not understand, and
reports `None` rather than a wrong number when it finds nothing usable.

Result shape (per Lisbon day, per model): {"2026-12-19": {"claude-opus-5-5": [in, out, cacheRead, cacheWrite]}}
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from pd_common import LISBON

Usage = dict[str, dict[str, list[int]]]


def _transcript_files(transcript_path: str) -> list[Path]:
    if not transcript_path:
        return []
    main = Path(transcript_path)
    if not main.is_file():
        return []
    files = [main]
    # Subagents write their own transcripts next to the main one.
    sub_dir = main.with_suffix("") / "subagents"
    if sub_dir.is_dir():
        files += sorted(sub_dir.glob("*.jsonl"))
    return files


def _day(ts: str | None) -> str | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(LISBON).strftime("%Y-%m-%d")


def collect(transcript_path: str) -> Usage | None:
    # One model response can be split over several transcript lines that repeat the
    # same message id and usage, so keep the last usage seen per id.
    per_message: dict[str, tuple[str, str, list[int]]] = {}
    for path in _transcript_files(transcript_path):
        try:
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            msg = entry.get("message") if isinstance(entry, dict) else None
            if not isinstance(msg, dict) or entry.get("type") != "assistant":
                continue
            u = msg.get("usage")
            day = _day(entry.get("timestamp"))
            if not isinstance(u, dict) or not day:
                continue
            counts = [
                int(u.get("input_tokens") or 0),
                int(u.get("output_tokens") or 0),
                int(u.get("cache_read_input_tokens") or 0),
                int(u.get("cache_creation_input_tokens") or 0),
            ]
            key = msg.get("id") or f"{path.name}:{i}"
            per_message[key] = (day, str(msg.get("model") or "unknown"), counts)
    if not per_message:
        return None
    out: Usage = {}
    for day, model, counts in per_message.values():
        slot = out.setdefault(day, {}).setdefault(model, [0, 0, 0, 0])
        for k in range(4):
            slot[k] += counts[k]
    return out


def total(usage: dict[str, Any] | None, since_day: str | None = None) -> int:
    """All four token kinds added up, optionally only for days on or after `since_day`."""
    if not usage:
        return 0
    n = 0
    for day, models in usage.items():
        if since_day and day < since_day:
            continue
        for counts in models.values():
            n += sum(int(c) for c in counts[:4])
    return n
