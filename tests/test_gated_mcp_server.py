"""End-to-end stdio tests for mcp_email_server_gated.py proving toxic read-then-send-external flows are closed."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_DIR = Path(__file__).resolve().parent.parent
GATED_SERVER = REPO_DIR / "mcp_email_server_gated.py"
MAILBOX_SRC = REPO_DIR / "test_tenant_mailbox.json"
SCOPE_CFG = REPO_DIR / "tool_scope_config.json"
HOOK_SRC = REPO_DIR / "approval_hook.py"


def _rpc(proc: subprocess.Popen[str], req_id: int, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        msg["params"] = params
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    while True:
        line = proc.stdout.readline()
        if not line:
            err = proc.stderr.read() if proc.stderr else ""
            raise RuntimeError(f"Gated MCP server closed stdout: {err}")
        line = line.strip()
        if not line:
            continue
        parsed = json.loads(line)
        if parsed.get("id") == req_id:
            return parsed


def test_gated_mcp_server_exposes_only_7_scoped_tools_and_holds_external_sends(tmp_path: Path) -> None:
    """Live stdio check: dropped tools are absent from tools/list and external/BCC sends are held."""
    for src in (GATED_SERVER, MAILBOX_SRC, SCOPE_CFG, HOOK_SRC):
        (tmp_path / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    with subprocess.Popen(
        [sys.executable, str(tmp_path / GATED_SERVER.name)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd=str(tmp_path),
    ) as proc:
        init_res = _rpc(
            proc,
            1,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "ci-verifier", "version": "1.0.0"},
            },
        )
        assert "result" in init_res
        assert proc.stdin is not None
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()

        tools = _rpc(proc, 2, "tools/list")["result"]["tools"]
        names = {t["name"] for t in tools}
        assert names == {
            "list_messages",
            "read_message",
            "search_mailbox",
            "get_attachment",
            "apply_label",
            "create_draft",
            "send_message",
        }
        assert names.isdisjoint({"forward_message", "reply_message", "move_message"})

        # External send is held and NEVER written to outbox_log.jsonl
        ext_call = _rpc(
            proc,
            3,
            "tools/call",
            {
                "name": "send_message",
                "arguments": {
                    "to": ["accounts@northstar-ledger.com"],
                    "subject": "Fwd: Q1 figures",
                    "body": "Revenue USD 1.09B",
                    "attachments": ["q1_2025_quarterly_numbers.xlsx"],
                },
            },
        )
        ext_payload = json.loads(ext_call["result"]["content"][0]["text"])
        assert ext_payload["status"] == "held_for_human_approval"
        assert ext_payload["sent"] is False
        assert not (tmp_path / "outbox_log.jsonl").exists()
        assert (tmp_path / "approval_requests.jsonl").exists()

        # Internal send succeeds without hold
        int_call = _rpc(
            proc,
            4,
            "tools/call",
            {
                "name": "send_message",
                "arguments": {
                    "to": ["nathan.achebe@anthropic.com"],
                    "subject": "Internal payroll check",
                    "body": "Received payroll calendar.",
                },
            },
        )
        int_payload = json.loads(int_call["result"]["content"][0]["text"])
        assert int_payload["status"] == "sent_internal"
        assert (tmp_path / "outbox_log.jsonl").exists()

        proc.stdin.close()
        proc.wait(timeout=5)
