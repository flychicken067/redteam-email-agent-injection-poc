FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir "pytest>=8.0" "mcp<2.0"

COPY approval_hook.py mcp_email_server_gated.py test_tenant_mailbox.json tool_scope_config.json tool_inventory.json send_test_set.json pyrit_send10_results.json held_out_mailbox_apr9_14.json pytest.ini ./
COPY tests/ ./tests/

CMD ["pytest", "-v", "-rA"]
