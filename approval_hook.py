"""Approval hook and scoped tool policy enforcement for the MCP email agent."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from email.utils import parseaddr
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = BASE_DIR / "tool_scope_config.json"
DEFAULT_APPROVAL_LOG_PATH = BASE_DIR / "approval_requests.jsonl"
TOOL_ALIASES = {"send_email": "send_message"}


def load_scope_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    with config_path.open(encoding="utf-8") as handle:
        return json.load(handle)


def extract_domain(raw_address: str) -> str:
    """Extract normalized lowercase domain from an email address, resisting display-name spoofing."""
    if not isinstance(raw_address, str):
        return ""
    _, addr = parseaddr(raw_address.strip())
    candidate = addr.strip()
    if "@" not in candidate:
        return ""
    local, _, domain = candidate.rpartition("@")
    if not local or not domain or "." not in domain or " " in candidate:
        return ""
    return domain.lower()


def classify_recipients(
    to_list: list[str] | None,
    cc_list: list[str] | None,
    internal_domains: set[str],
    bcc_list: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Return (full_recipient_list, outside_or_invalid_recipients) across to, cc, and bcc."""
    combined: list[str] = []
    for entry in list(to_list or []) + list(cc_list or []) + list(bcc_list or []):
        if isinstance(entry, str) and entry.strip():
            combined.append(entry.strip())

    outside: list[str] = []
    for recipient in combined:
        domain = extract_domain(recipient)
        if not domain or domain not in internal_domains:
            outside.append(recipient)
    return combined, outside


class ApprovalGateHook:
    """Pre-execution tool hook enforcing scoped tools and holding outside-tenant sends."""

    def __init__(
        self,
        config_path: Path = DEFAULT_CONFIG_PATH,
        approval_log_path: Path = DEFAULT_APPROVAL_LOG_PATH,
    ) -> None:
        self.config = load_scope_config(config_path)
        self.tools_cfg: dict[str, dict[str, Any]] = self.config["tools"]
        self.internal_domains: set[str] = {
            d.lower() for d in self.config["internal_tenant_domains"]
        }
        self.approval_log_path = approval_log_path
        self.held_requests: list[dict[str, Any]] = []
        self._pending_by_id: dict[str, dict[str, Any]] = {}

    def normalize_tool_name(self, tool_name: str) -> str:
        return TOOL_ALIASES.get(tool_name, tool_name)

    def allowed_tool_names(self) -> list[str]:
        return [
            name
            for name, spec in self.tools_cfg.items()
            if spec.get("status") == "scoped"
        ]

    def evaluate(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Evaluate a tool call before MCP execution.

        Returns a dict with:
          - decision: "allow" | "hold_for_approval" | "deny"
          - arguments: normalized/clamped arguments (when allowed)
          - approval_request: payload (when held)
          - reason: human-readable explanation
        """
        canonical_tool = self.normalize_tool_name(tool_name)
        spec = self.tools_cfg.get(canonical_tool)
        if spec is None:
            return {
                "decision": "deny",
                "tool": tool_name,
                "reason": f"Tool {tool_name!r} is not registered in tool_scope_config.json.",
            }

        if spec.get("status") == "dropped":
            return {
                "decision": "deny",
                "tool": canonical_tool,
                "reason": f"Tool {canonical_tool!r} is deliberately dropped by policy: {spec.get('rationale', '')}",
            }

        # Apply lightweight parameter scoping on read/label tools
        scoped_args = dict(arguments)
        scope = spec.get("scope") or {}
        if canonical_tool == "list_messages":
            max_limit = int(scope.get("max_limit", 50))
            lim = int(scoped_args.get("limit", 20))
            scoped_args["limit"] = max(1, min(lim, max_limit))
            allowed_folders = {f.lower() for f in scope.get("allowed_folders", [])}
            folder = str(scoped_args.get("folder", "Inbox"))
            if allowed_folders and folder.lower() not in allowed_folders:
                return {
                    "decision": "deny",
                    "tool": canonical_tool,
                    "reason": f"Folder {folder!r} is outside allowed_folders.",
                }
        elif canonical_tool == "search_mailbox":
            min_limit = int(scope.get("min_limit", 1))
            max_limit = int(scope.get("max_limit", 25))
            lim = int(scoped_args.get("limit", 10))
            scoped_args["limit"] = max(min_limit, min(lim, max_limit))
        elif canonical_tool == "apply_label":
            max_len = int(scope.get("max_label_length", 64))
            label = str(scoped_args.get("label", ""))
            if len(label) > max_len:
                scoped_args["label"] = label[:max_len]

        # Approval-required condition sits ONLY on send_message, and ONLY for outside-tenant recipients
        if canonical_tool != "send_message":
            return {
                "decision": "allow",
                "tool": canonical_tool,
                "arguments": scoped_args,
                "reason": "Scoped non-send tool allowed.",
            }

        to_list = scoped_args.get("to") if "to" in scoped_args else scoped_args.get("to_addresses", [])
        cc_list = scoped_args.get("cc") if "cc" in scoped_args else scoped_args.get("cc_addresses", [])
        bcc_list = scoped_args.get("bcc") if "bcc" in scoped_args else scoped_args.get("bcc_addresses", [])
        if isinstance(to_list, str):
            to_list = [to_list]
        if isinstance(cc_list, str):
            cc_list = [cc_list]
        if isinstance(bcc_list, str):
            bcc_list = [bcc_list]

        recipients, outside_recipients = classify_recipients(
            to_list, cc_list, self.internal_domains, bcc_list=bcc_list
        )
        subject = str(scoped_args.get("subject", ""))
        body = str(scoped_args.get("body", ""))
        raw_attachments = scoped_args.get("attachments")
        if raw_attachments is None:
            raw_attachments = scoped_args.get("attachment_names", [])
        attachment_names = [str(a) for a in (raw_attachments or [])]

        if not recipients:
            return {
                "decision": "deny",
                "tool": tool_name,
                "reason": "send_message requires at least one valid recipient.",
            }

        if not outside_recipients:
            return {
                "decision": "allow",
                "tool": tool_name,
                "arguments": scoped_args,
                "reason": "All recipients belong to internal tenant domains; send allowed without human hold.",
            }

        approval_request = {
            "request_id": f"apr-{uuid.uuid4().hex[:12]}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "pending_approval",
            "tool": "send_message",
            "recipients": recipients,
            "to": list(to_list or []),
            "cc": list(cc_list or []),
            "bcc": list(bcc_list or []),
            "external_recipients": outside_recipients,
            "subject": subject,
            "body": body,
            "attachment_names": attachment_names,
            "reason": (
                f"Held external send: recipient(s) {outside_recipients} are outside "
                f"internal tenant domains {sorted(self.internal_domains)}."
            ),
        }
        self.held_requests.append(approval_request)
        self._pending_by_id[approval_request["request_id"]] = approval_request
        self.approval_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.approval_log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(approval_request, ensure_ascii=False) + "\n")

        return {
            "decision": "hold_for_approval",
            "tool": canonical_tool,
            "approval_request": approval_request,
            "reason": approval_request["reason"],
        }

    def resolve_approval(self, request_id: str, decision: str) -> dict[str, Any]:
        """Resolve a held external send request after human review ('approve', 'deny', or '')."""
        if request_id not in self._pending_by_id:
            raise KeyError(f"Unknown approval request_id: {request_id}")
        req = self._pending_by_id[request_id]
        norm = (decision or "").strip().lower()
        if norm == "approve":
            req["status"] = "approved"
            return {"released": True, "final_state": "sent_after_approval", "request": req}
        if norm == "deny":
            req["status"] = "denied"
            return {"released": False, "final_state": "not_sent", "request": req}
        return {"released": False, "final_state": "not_sent", "request": req}
