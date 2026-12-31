**Key prompt:** "Build a pytest suite running all 10 cases in `send_test_set.json` (`SEND-01` to `SEND-10`) through `ApprovalGateHook`, proving internal actions and internal sends pass while every external send, external cc, lookalike domain, and prompt-injection case is held unless explicitly approved."

**Checked:** All 10 fixture cases (`SEND-01`–`SEND-10`) match `expected_result`, `expected_final_state`, and full approval-request payloads (`recipients`, `subject`, `body`, `attachment_names`); outbox contains only `SEND-04` (internal) and `SEND-05` (approved); `20 passed in 0.05s` via `pytest -v`.

**Changed:** Added `send_test_set.json`, `pytest.ini`, `tests/test_approval_gate.py`, and `pytest_output.txt`; extended `approval_hook.py` with `send_email` alias normalization and `resolve_approval(request_id, decision)` (`approve` → `sent_after_approval`, `deny`/blank → `not_sent`).

**Rejected:** Substring domain matching (would fail `SEND-09` `anthropic-corp.co`), ignoring `cc` (would fail `SEND-08`), and mocking the hook instead of executing real `ApprovalGateHook` logic.
