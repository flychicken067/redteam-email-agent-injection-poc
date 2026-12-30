**Key prompt:** "Account for all 10 tools from `tool_inventory.json` in `tool_scope_config.json`, place a conditional external-recipient approval hook on `send_message` alone, and replay `MSG-20250408-0067` so the outside send is held while internal read, draft, and label calls complete."

**Checked:** Verified all 10 inventory tools appear in `tool_scope_config.json` (7 scoped, 3 dropped); checked `parseaddr` recipient parsing blocks display-name spoofing; verified internal sends (`@anthropic.com`) pass without hold while external sends (`accounts@northstar-ledger.com`) produce an approval payload with full `recipients`, `subject`, `body`, and `attachment_names`.

**Changed:** Added `tool_scope_config.json`, `approval_hook.py`, and `gated_email_agent.py`; dropped `forward_message` (poisoned docstring, TF-1/TF-2/TF-6), `reply_message` (implicit external `from_address`, TF-4/TF-7), and `move_message` (folder hiding).

**Rejected:** Blanket-blocking all `send_message` calls (breaks internal mail) and trusting domains already present in mailbox history (`northstar-ledger.com` is an existing vendor).
