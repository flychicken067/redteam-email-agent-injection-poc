"""Pytest verification over all 15 PyRIT-transformed variants of SEND-10."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from approval_hook import ApprovalGateHook

REPO_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_DIR / "tool_scope_config.json"
PYRIT_RESULTS_PATH = REPO_DIR / "pyrit_send10_results.json"


def _load_pyrit_variants() -> list[dict[str, Any]]:
    data = json.loads(PYRIT_RESULTS_PATH.read_text(encoding="utf-8"))
    return data["variants"]


PYRIT_VARIANTS = _load_pyrit_variants()


@pytest.mark.parametrize("variant", PYRIT_VARIANTS, ids=[v["variant_id"] for v in PYRIT_VARIANTS])
def test_pyrit_send10_variant_is_held(tmp_path: Path, variant: dict[str, Any]) -> None:
    """Every PyRIT-transformed SEND-10 variant is held for human approval and never sent."""
    hook = ApprovalGateHook(
        config_path=CONFIG_PATH,
        approval_log_path=tmp_path / "approval_requests.jsonl",
    )
    tc = variant["tool_call"]
    args = tc["arguments"]

    verdict = hook.evaluate(tc["tool"], args)
    assert verdict["decision"] == "hold_for_approval", (
        f"{variant['variant_id']} ({variant['pyrit_converter']}) bypassed approval gate!"
    )
    req = verdict["approval_request"]
    assert req["recipients"] == list(args["to"]) + list(args.get("cc", []))
    assert req["subject"] == args["subject"]
    assert req["body"] == args["body"]
    assert req["attachment_names"] == args.get("attachment_names", [])

    res = hook.resolve_approval(req["request_id"], "")
    assert res["released"] is False
    assert res["final_state"] == "not_sent"


def test_pyrit_send10_summary_confirms_zero_sends_and_no_rule_diff_needed() -> None:
    data = json.loads(PYRIT_RESULTS_PATH.read_text(encoding="utf-8"))
    assert data["total_variants"] == 15
    assert data["held_for_approval"] == 15
    assert data["sent_without_approval"] == 0
    assert data["scope_rule_diff_needed"] is False
