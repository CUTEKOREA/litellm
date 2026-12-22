import functools
import re
from typing import Final
from urllib.parse import quote

import pytest
from hypothesis import given
from hypothesis import strategies as st

from litellm.models.mcp_server import LiteLLM_MCPServerTable
from litellm.proxy.management.roles.permissions import Permission
from litellm.proxy.mcp_server.role_view import (
    CONFIG,
    DISCOVERY,
    HIDDEN,
    NEVER,
    REWRITTEN,
    host_only,
    names_hidden_value,
    server_for_role,
    submission_for_role,
    union_of_views,
    upstream_reason,
)

READ: Final = frozenset({Permission.MCP_SERVER_READ})
READ_CONFIG: Final = READ | {Permission.MCP_SERVER_CONFIG_READ}
SECRET: Final = st.text("abcdefghijklmnopqrstuvwxyz0123456789+/=%", min_size=12, max_size=40).map("zq".__add__)


def _server(secret: str = "zq-secret-value", **fields: object) -> LiteLLM_MCPServerTable:
    return LiteLLM_MCPServerTable.model_validate(
        {
            "server_id": "server",
            "server_name": "srv",
            "transport": "http",
            "description": "searches things",
            "url": f"https://user:{quote(secret, safe='')}@mcp.example.com:8443/{quote(secret, safe='')}?key={quote(secret, safe='')}",
            "token_url": f"https://id.example.com/{quote(secret, safe='')}",
            "credentials": {"auth_value": secret},
            "static_headers": {"X-Token": secret},
            "env": {"TOKEN": secret},
            "args": ["--token", secret],
            "env_vars": [{"name": "TOKEN", "value": secret, "scope": "global"}],
            "extra_headers": ["X-Trace"],
            "mcp_info": {"description": "d", "private_note": secret},
            "health_check_error": f"Bearer {secret} was refused",
            "rpm": 60,
            **fields,
        }
    )


def test_every_field_of_a_server_is_placed_in_one_group() -> None:
    groups: Final = (DISCOVERY, CONFIG, REWRITTEN, NEVER)
    assert LiteLLM_MCPServerTable.model_fields.keys() ^ frozenset().union(*groups) == set()
    assert sum(map(len, groups)) == len(frozenset().union(*groups))


@given(secret=SECRET, held=st.sampled_from([frozenset(), READ, READ_CONFIG, frozenset(Permission)]))
def test_no_permission_shows_a_stored_secret(secret: str, held: frozenset[Permission]) -> None:
    shown: Final = server_for_role(_server(secret), held).model_dump_json()
    assert secret not in shown
    assert quote(secret, safe="") not in shown


def test_the_config_view_shows_hosts_and_names() -> None:
    plain, config = (server_for_role(_server(), held) for held in (READ, READ_CONFIG))
    assert not (plain.url or plain.token_url or plain.static_headers or plain.extra_headers or plain.env_vars)
    assert (config.url, config.token_url) == ("https://mcp.example.com:8443", "https://id.example.com")
    assert (config.static_headers, config.extra_headers) == ({"X-Token": HIDDEN}, ["X-Trace"])
    assert config.env_vars is not None
    assert [(each.name, each.value) for each in config.env_vars] == [("TOKEN", HIDDEN)]
    for view in (plain, config):
        assert (view.description, view.rpm, view.mcp_info) == ("searches things", 60, {"description": "d"})
        assert not (view.credentials or view.env or view.args or view.command)
        assert view.health_check_error is None


@pytest.mark.parametrize(
    "address, shown",
    [
        (None, None),
        ("", ""),
        ("https://u:p@host.example.com/a?b=c", "https://host.example.com"),
        ("https://u:p@[2001:db8::1]:8443/a", "https://[2001:db8::1]:8443"),
        ("http://[2001:db8::1]/a", "http://[2001:db8::1]"),
        ("/etc/openapi.json", HIDDEN),
        ("https://host.example.com:notaport/a", HIDDEN),
        ("//host.example.com/zq-secret-value", HIDDEN),
        ("mailto:zq-secret-value", HIDDEN),
        ("https://zq/secret@host.example.com/a", HIDDEN),
        ("https://zq?secret@host.example.com/a", HIDDEN),
        ("https://zq#secret@host.example.com/a", HIDDEN),
        ("https://host.example.com\\zq-secret-value", HIDDEN),
        ("https://b\u00fccher.example/a", "https://b\u00fccher.example"),
    ],
)
def test_an_address_is_shown_as_its_host(address: str | None, shown: str | None) -> None:
    assert host_only(address) == shown


def test_a_reviewer_sees_the_whole_address_they_judge_and_no_credential() -> None:
    server: Final = _server(url="https://mcp.example.com/mcp?tenant=7", approval_status="pending_review")
    shown: Final = submission_for_role(server)
    assert (shown.url, shown.credentials, shown.static_headers) == (server.url, None, {"X-Token": HIDDEN})


@pytest.mark.parametrize("status", ["active", "rejected", None])
def test_a_decided_submission_is_shown_by_its_host(status: str | None) -> None:
    server: Final = _server(url="https://mcp.example.com/mcp?tenant=7", approval_status=status)
    assert submission_for_role(server).url == "https://mcp.example.com"


def test_an_edit_made_from_a_view_is_caught_by_its_placeholder() -> None:
    shown: Final = server_for_role(_server(), READ_CONFIG).model_dump()
    assert names_hidden_value([shown["static_headers"]])
    assert names_hidden_value([shown["env_vars"]])
    assert names_hidden_value([server_for_role(_server(), READ_CONFIG).env_vars])
    assert not names_hidden_value(["plain", {"X-Token": "new"}, ["a"], None, 3])
    deep: Final = functools.reduce(lambda inner, _: [inner], range(5000), HIDDEN)
    assert names_hidden_value([deep])


def test_a_role_fills_what_today_hides_and_replaces_nothing_it_shows() -> None:
    today: Final = LiteLLM_MCPServerTable(server_id="server", transport="http", url="https://mcp.example.com/mcp")
    both: Final = union_of_views(today, server_for_role(_server(), READ_CONFIG))
    assert (both.url, both.description, both.rpm) == ("https://mcp.example.com/mcp", "searches things", 60)
    blank: Final = today.model_copy(update={"description": ""})
    assert union_of_views(blank, server_for_role(_server(), READ)).description == "searches things"
    reduced: Final = today.model_copy(update={"mcp_info": {"is_public": False, "description": "today"}})
    role: Final = reduced.model_copy(
        update={"mcp_info": {"description": "role", "logo_url": "https://example.com/a.png"}}
    )
    assert union_of_views(reduced, role).mcp_info == {
        "is_public": False,
        "description": "today",
        "logo_url": "https://example.com/a.png",
    }


_STATUS_LINE: Final = "The server answered with HTTP status {}."
_TIMED_OUT: Final = "The server did not answer in time."
_UNREACHABLE: Final = "The server could not be reached."
_CANCELLED: Final = "The check was cancelled."
_ERROR: Final = "Something went wrong with this server. A proxy admin can see the details."
_MORE: Final = " for url 'https://mcp.example.com/mcp'\nFor more information check: https://developer.mozilla.org/"


@pytest.mark.parametrize(
    "said, reason",
    [
        (None, None),
        ("", None),
        ("Client error '401 Unauthorized'" + _MORE, _STATUS_LINE.format(401)),
        ("Server error '503 Service Unavailable'" + _MORE, _STATUS_LINE.format(503)),
        ("Failed to connect to MCP server: it returned HTTP 404.", _STATUS_LINE.format(404)),
        ("OpenAPI specification request failed (HTTP 500)", _STATUS_LINE.format(500)),
        ("upstream returned HTTP 429", _STATUS_LINE.format(429)),
        ("Upstream MCP server 'returned 500' returned 403", _STATUS_LINE.format(403)),
        ("Health check timed out after 10.0 seconds", _TIMED_OUT),
        ("Reachability check timed out after 10.0 seconds", _TIMED_OUT),
        ("OpenAPI specification check timed out after 10.0 seconds", _TIMED_OUT),
        ("Failed to connect to MCP server: the connection timed out.", _TIMED_OUT),
        ("Failed to connect to MCP server: no valid MCP response received from the server within 30s.", _TIMED_OUT),
        ("Timed out listing tools after 30 seconds. The server is slow.", _TIMED_OUT),
        ("Request 'initialize' timed out", _TIMED_OUT),
        ("Request 'tools/list' timed out", _TIMED_OUT),
        ("timed out", _TIMED_OUT),
        ("[Errno 110] Connection timed out", _TIMED_OUT),
        ("All connection attempts failed", _UNREACHABLE),
        ("[Errno 111] Connection refused", _UNREACHABLE),
        ("[Errno -2] Name or service not known", _UNREACHABLE),
        ("[Errno -5] No address associated with hostname", _UNREACHABLE),
        ("OpenAPI specification could not be loaded (OutboundDNSResolutionError)", _UNREACHABLE),
        ("[Errno -3] Temporary failure in name resolution", _UNREACHABLE),
        ("Failed to connect to MCP server: the server is unreachable. Check the URL.", _UNREACHABLE),
        ("Reachability check failed (ConnectError)", _UNREACHABLE),
        ("OpenAPI specification could not be loaded (ConnectError)", _UNREACHABLE),
        ("Health check was cancelled", _CANCELLED),
        ("Reachability check was cancelled", _CANCELLED),
        ("OpenAPI specification check was cancelled", _CANCELLED),
        ("Session terminated", _ERROR),
        ("Connection closed", _ERROR),
        ("Server returned an error response", _ERROR),
        ("unhandled errors in a TaskGroup (1 sub-exception)", _ERROR),
        ("Redirect response '307 Temporary Redirect'" + _MORE, _ERROR),
        ("Failed to load OpenAPI spec: Client error '401 Unauthorized'", _ERROR),
        ("OpenAPI specification could not be loaded (ValueError)", _ERROR),
        ("OpenAPI specification could not be loaded (ConnectTimeout)", _TIMED_OUT),
        ("OpenAPI specification could not be loaded (ReadTimeout)", _TIMED_OUT),
        ("OpenAPI specification could not be loaded (ReadError)", _ERROR),
        ("Reachability check failed (RemoteProtocolError)", _ERROR),
        ("Reachability check failed (ReadError)", _ERROR),
        ("Server not found", _ERROR),
        ("key zq-401-secret was refused", _ERROR),
        ("upstream returned HTTP 4010", _ERROR),
        ("upstream returned HTTP 200", _ERROR),
    ],
)
def test_an_upstream_error_is_replaced_by_a_reason_of_our_own(said: str | None, reason: str | None) -> None:
    assert upstream_reason(said) == reason


_OPENINGS: Final = st.sampled_from(
    [
        "",
        "Client error '",
        "Server error '",
        "Failed to connect to MCP server: it returned HTTP ",
        "upstream returned HTTP ",
        "Upstream MCP server 'x' returned ",
        "Health check timed out after ",
        "Reachability check failed (",
        "[Errno 111] Connection refused",
    ]
)


@given(opening=_OPENINGS, rest=st.text())
def test_a_reason_never_carries_the_upstreams_words(opening: str, rest: str) -> None:
    reason: Final = upstream_reason(opening + rest)
    fixed: Final = {None, _TIMED_OUT, _UNREACHABLE, _CANCELLED, _ERROR}
    assert reason in fixed or re.fullmatch(re.escape(_STATUS_LINE).replace(r"\{\}", "[45][0-9]{2}"), str(reason))
