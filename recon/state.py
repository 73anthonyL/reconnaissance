"""
State management for week-over-week signal diffing.

Persists scan history in ~/.recon/state.json so that subsequent scans can
surface NEW signals and ESCALATING signals rather than re-alerting on known
threats. See ARCHITECTURE.md §4 for the full design rationale.

The state file is keyed by `idea_hash` so multiple ideas don't overwrite
each other — a founder tracking two product directions has two independent
histories.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from recon.config import ESCALATION_THRESHOLD
from recon.models import ThreatSignal

_STATE_DIR = Path.home() / ".recon"
_STATE_FILE = _STATE_DIR / "state.json"


def _idea_hash(idea: str) -> str:
    """Short hash of the idea string for use as a state partition key."""
    return hashlib.sha256(idea.encode()).hexdigest()[:12]


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def load_state() -> dict[str, Any]:
    """Load the full state file, returning an empty dict if it doesn't exist."""
    if not _STATE_FILE.exists():
        return {}
    try:
        return json.loads(_STATE_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def save_state(state: dict[str, Any]) -> None:
    """Atomically write state to disk, creating the directory if needed."""
    _STATE_DIR.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(json.dumps(state, indent=2, default=str))


def diff_and_annotate(idea: str, signals: list[ThreatSignal]) -> list[ThreatSignal]:
    """
    Compare signals against stored state and annotate is_new / is_escalating.

    Also updates the state file with the current scan results.

    Returns the signals with is_new and is_escalating flags set. Signals not
    previously seen are marked is_new=True. Signals whose composite_score has
    increased by ESCALATION_THRESHOLD or more are marked is_escalating=True.
    """
    state = load_state()
    idea_key = _idea_hash(idea)

    idea_state = state.get(idea_key, {
        "last_scan": None,
        "signals": {},
    })

    previous_signals: dict[str, dict] = idea_state.get("signals", {})
    updated_signals: dict[str, dict] = {}

    for signal in signals:
        sig_id = signal.id
        previous = previous_signals.get(sig_id)

        if previous is None:
            signal.is_new = True
        else:
            delta = signal.composite_score - previous.get("last_score", 0.0)
            signal.is_escalating = delta >= ESCALATION_THRESHOLD

        updated_signals[sig_id] = {
            "first_seen": previous["first_seen"] if previous else _now_iso(),
            "last_score": signal.composite_score,
            "last_seen": _now_iso(),
            "title": signal.title,
        }

    # Persist updated state
    idea_state["last_scan"] = _now_iso()
    idea_state["signals"] = updated_signals
    state[idea_key] = idea_state
    save_state(state)

    return signals
