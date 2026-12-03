"""Keep a local history of verification and scope findings."""

from __future__ import annotations

from datetime import datetime, timezone
from os import PathLike
from pathlib import Path

from . import state
from .hookio import log_error


KINDS = frozenset({"red_gate", "cannot_fail", "out_of_scope", "survived_mutant"})


def journal_path(root: str | PathLike) -> Path:
    return state.state_dir(root) / "failures.jsonl"


def valid_detail(detail: object) -> bool:
    """Check the format of the path and test identifiers."""
    return isinstance(detail, list) and all(
        isinstance(item, str) and item and "\0" not in item for item in detail
    )


def record(root: str | PathLike, kind: str, detail: list[str]) -> None:
    """Append an event whose detail contains only paths or test names."""
    if kind not in KINDS or not valid_detail(detail):
        raise ValueError("Invalid journal kind or detail")
    try:
        state.append_jsonl(journal_path(root), {
            "date": datetime.now(timezone.utc).date().isoformat(),
            "kind": kind,
            "detail": detail,
        }, rotate=False, blocking=True)
    except OSError as error:
        log_error("journal", error, root)
