import pytest

from apps.mcp.audience import validate_resource

MCP = ['https://crm-v2.webftl.com/mcp']


@pytest.mark.parametrize('uri, ok', [
    ('https://crm-v2.webftl.com/mcp', True),
    ('https://crm-v2.webftl.com/api/leads/import', True),
    ('https://crm-v2.webftl.com/settings/', False),
    ('http://crm-v2.webftl.com/api/leads/import', False),
    ('https://evil.example/api/leads/import', False),
    ('', False),
])
def test_validate_resource(uri, ok):
    assert validate_resource(uri, MCP) is ok
