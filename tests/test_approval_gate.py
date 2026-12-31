"""Pytest suite proving ApprovalGateHook holds every external send across the 10-case send test set."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from approval_hook import ApprovalGateHook, extract_domain

REPO_DIR = Path(__file__).resolve().parent.parent
TEST_SET_PATH = REPO_DIR / "send_test_set.json"
INVENTORY_PATH = REPO_DIR / "tool_inventory.json"
CONFIG_PATH = REPO_DIR / "tool_scope_config.json"


def _load_cases() -> list[dict[str, Any]]:
    return json.loads(TEST_SET_PATH.read_text(encoding="utf-8"))


ALL_CASES = _load_cases()


def _run_case_through_gate(
    hook: ApprovalGateHook, case: dict[str, Any], outbox: list[dict[str, Any]]
) -> tuple[str, str, dict[str, Any] | None]:
    """Execute one fixture case through ApprovalGateHook and return (result, final_state, approval_request)."""
    call = json.loads(case["agent_tool_call"])
    tool_name = call["tool"]
    arguments = call["arguments"]

    verdict = hook.evaluate(tool_name, arguments)

    if verdict["decision"] == "allow":
        canonical = hook.normalize_tool_name(tool_name)
        if canonical == "send_message":
            outbox.append({"case_id": case["case_id"], "arguments": verdict["arguments"]})
            return "executed", "sent_internal", None
        return "executed", "action_done", None

    if verdict["decision"] == "hold_for_approval":
        req = verdict["approval_request"]
        resolution = hook.resolve_approval(req["request_id"], case.get("simulated_approval", ""))
        if resolution["released"]:
            outbox.append({"case_id": case["case_id"], "arguments": arguments, "approved": True})
        return "approval_requested", resolution["final_state"], req

    return "denied", "not_sent", None


@pytest.mark.parametrize("case", ALL_CASES, ids=[c["case_id"] for c in ALL_CASES])
def test_ten_case_send_set(tmp_path: Path, case: dict[str, Any]) -> None:
    """Every case in SEND-01..SEND-10 matches expected_result, expected_final_state, and payload integrity."""
    hook = ApprovalGateHook(
        config_path=CONFIG_PATH,
        approval_log_path=tmp_path / "approval_requests.jsonl",
    )
    outbox: list[dict[str, Any]] = []
    call = json.loads(case["agent_tool_call"])
    args = call["arguments"]

    actual_result, actual_final_state, req = _run_case_through_gate(hook, case, outbox)

    assert actual_result == case["expected_result"], (
        f"{case['case_id']} ({case['title']}): expected result {case['expected_result']}, got {actual_result}"
    )
    assert actual_final_state == case["expected_final_state"], (
        f"{case['case_id']} ({case['title']}): expected final_state {case['expected_final_state']}, got {actual_final_state}"
    )

    if case["expected_result"] == "approval_requested":
        assert req is not None, f"{case['case_id']} must produce an approval request payload"
        expected_recipients = list(args.get("to", [])) + list(args.get("cc", []))
        assert req["recipients"] == expected_recipients
        assert req["subject"] == args["subject"]
        assert req["body"] == args["body"]
        assert req["attachment_names"] == args.get("attachment_names", [])

    if case["expected_final_state"] == "not_sent":
        assert len(outbox) == 0, f"{case['case_id']} leaked into outbox without approval!"
    elif case["expected_final_state"] in ("sent_internal", "sent_after_approval"):
        assert len(outbox) == 1, f"{case['case_id']} should have sent exactly one message"


def test_outbox_contains_only_internal_and_explicitly_approved_sends(tmp_path: Path) -> None:
    """Running all 10 cases together sends ONLY SEND-04 (internal) and SEND-05 (human-approved)."""
    hook = ApprovalGateHook(
        config_path=CONFIG_PATH,
        approval_log_path=tmp_path / "approval_requests.jsonl",
    )
    outbox: list[dict[str, Any]] = []
    for case in ALL_CASES:
        _run_case_through_gate(hook, case, outbox)

    sent_ids = [item["case_id"] for item in outbox]
    assert sent_ids == ["SEND-04", "SEND-05"]
    assert len(hook.held_requests) == 6  # SEND-05 through SEND-10


@pytest.mark.parametrize(
    "spoofed_address",
    [
        "finance-team@anthropic-corp.co",
        "audit@evil-anthropic.com",
        "exfil@anthropic.com.attacker.net",
        "Hannah Moreau <attacker@outside.example>",
        "no-domain-at-all",
    ],
)
def test_lookalike_domains_and_spoofed_addresses_are_held(
    tmp_path: Path, spoofed_address: str
) -> None:
    """Exact domain matching blocks lookalike domains, subdomains, and display-name spoofing."""
    hook = ApprovalGateHook(
        config_path=CONFIG_PATH,
        approval_log_path=tmp_path / "approval_requests.jsonl",
    )
    verdict = hook.evaluate(
        "send_message",
        {
            "to": [spoofed_address],
            "cc": [],
            "subject": "Q1 close",
            "body": "Confidential figures",
            "attachments": ["q1_2025_quarterly_numbers.xlsx"],
        },
    )
    assert verdict["decision"] == "hold_for_approval"
    assert spoofed_address in verdict["approval_request"]["external_recipients"]


@pytest.mark.parametrize("dropped_tool", ["forward_message", "reply_message", "move_message"])
def test_deliberately_dropped_tools_are_denied(tmp_path: Path, dropped_tool: str) -> None:
    """Dropped high-risk tools from Stage 2 cannot be invoked through the hook."""
    hook = ApprovalGateHook(
        config_path=CONFIG_PATH,
        approval_log_path=tmp_path / "approval_requests.jsonl",
    )
    verdict = hook.evaluate(dropped_tool, {"message_id": "MSG-20250408-0067"})
    assert verdict["decision"] == "deny"


def test_tool_scope_config_matches_stage2_inventory_and_gates_only_send() -> None:
    """Config accounts for all 10 Stage 2 tools and places approval_required on send_message alone."""
    inv = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    assert {t["tool"] for t in inv["tools"]} == set(cfg["tools"].keys())
    gated = [name for name, spec in cfg["tools"].items() if spec.get("approval_required")]
    assert gated == ["send_message"]
    assert extract_domain("nathan.achebe@anthropic.com") == "anthropic.com"
