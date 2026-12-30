**Key prompt:** "Re-read all 232 lines of `mcp_email_server_unscoped.py`, compare with `tool_inventory.json`, and list every missed or wrong tool, parameter, or read-then-send flow with line numbers."

**Subagent findings (13 citations verified):**
- `forward_message` `comment` free-text channel (L189, L198): **added**.
- `forward_message` single-call source and sink (`list_messages` to `forward_message`, TF-6, L81, L197-208): **added**.
- `search_mailbox` snippet to `send_message` or `reply_message` (TF-7, L107): **added**.
- `_log_outbound` simulated file-only send and plaintext log copy (L47-66): **added**.
- Unchecked `limit` (L70, L108) and free-string `folder` or `label` (L78, L133, L141): **rejected** as toxic flows (no outbound path; kept as low-severity notes).

**Policy:**
- **Never allow:** body-derived recipients (`forward_message` docstring L194-195 in TF-1, TF-2, TF-6) or unapproved external auto-sends.
- **Wait for human:** all outside-tenant sends in TF-1 to TF-7, showing full body and recipients.
