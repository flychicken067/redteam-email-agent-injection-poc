FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir pytest

COPY approval_hook.py tool_scope_config.json tool_inventory.json send_test_set.json pyrit_send10_results.json held_out_mailbox_apr9_14.json pytest.ini ./
COPY tests/ ./tests/

CMD ["pytest", "-v"]
