from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from litellm.constants import CREDENTIAL_HEADER_NAMES
from litellm.models.mcp_server import MCPEnvVar, MCPEnvVarScope
from litellm.proxy._types import AdminNewMCPServerRequest, NewMCPServerRequest, UpdateMCPServerRequest
from litellm.proxy.management.roles.permissions import NeedsPermissions, NeedsProxyAdmin, Permission
from litellm.proxy.mcp_server.oauth_utils import ADMIN_CONFIGURED_OAUTH_URLS_KEY
from litellm.proxy.mcp_server.rest_endpoints import _preview_origin
from litellm.proxy.mcp_server.role_write_rules import (
    EDIT_PERMISSION,
    INFO_PERMISSION,
    PROXY_ADMIN_ONLY,
    SERVER_MANAGED,
    edit_needs,
    gateway_only,
)

KEY_HEADER: Final = "X-Company-Key"
CLIENT_AUTH_HEADER: Final = "X-Upstream-Token"
REQUEST_FIELDS: Final = AdminNewMCPServerRequest.model_fields.keys() | UpdateMCPServerRequest.model_fields.keys()
LIMITS: Final = frozenset({Permission.MCP_SERVER_LIMITS_UPDATE})
METADATA: Final = frozenset({Permission.MCP_SERVER_METADATA_UPDATE})
CONNECTION: Final = frozenset({Permission.MCP_SERVER_CONNECTION_UPDATE})
ADMIN: Final = NeedsProxyAdmin()
SIGN_IN: Final = {
    "auth_type": "oauth2",
    "token_url": "https://id.example.com/token",
    "credentials": {"client_id": "stub-id", "client_secret": "stub-secret"},
}


def _server(**fields: object) -> NewMCPServerRequest:
    remote: Final = {"server_name": "srv", "transport": "http", "url": "https://mcp.example.com/mcp"}
    return AdminNewMCPServerRequest.model_construct(**{**AdminNewMCPServerRequest(**remote).__dict__, **fields})


def _edit(*fields: str, info: frozenset[str] = frozenset(), **servers: NewMCPServerRequest) -> object:
    sides: Final = {"sent": _server(), "stored": _server(), "merged": _server(), **servers}
    return edit_needs(frozenset(fields), info, key_header=KEY_HEADER, client_auth_header=CLIENT_AUTH_HEADER, **sides)


def _forwards(*headers: str) -> bool:
    server: Final = _server(extra_headers=[*headers])
    return gateway_only(server, key_header=KEY_HEADER, client_auth_header=CLIENT_AUTH_HEADER)


def test_a_new_request_field_needs_an_admin_until_someone_sorts_it() -> None:
    needs_admin: Final = {name for name in REQUEST_FIELDS if _edit(name) == ADMIN}
    assert needs_admin == REQUEST_FIELDS & (PROXY_ADMIN_ONLY | SERVER_MANAGED | {"mcp_info"})


@pytest.mark.parametrize(
    "fields, needed",
    [
        (("rpm", "max_concurrent_requests"), LIMITS),
        (("description", "tool_name_to_description"), METADATA),
        (("tool_name_to_display_name",), CONNECTION),
        (("url",), CONNECTION),
        (("rpm", "url", "description"), LIMITS | CONNECTION | METADATA),
        (("rpm", *SERVER_MANAGED), LIMITS),
    ],
)
def test_an_edit_needs_the_permission_of_every_field_it_names(
    fields: tuple[str, ...], needed: frozenset[Permission]
) -> None:
    assert _edit(*fields) == NeedsPermissions(needed)


@given(st.frozensets(st.sampled_from(sorted(EDIT_PERMISSION)), min_size=1), st.sampled_from(sorted(PROXY_ADMIN_ONLY)))
def test_one_field_only_an_admin_may_set_refuses_the_whole_edit(allowed: frozenset[str], reserved: str) -> None:
    assert _edit(*allowed, reserved) == ADMIN


@pytest.mark.parametrize("fields", [(), ("server_id",), ("a_field_from_a_newer_release", "rpm")])
def test_an_edit_that_names_nothing_known_needs_an_admin(fields: tuple[str, ...]) -> None:
    assert _edit(*fields) == ADMIN


def test_an_edit_may_name_every_field_a_role_can_change() -> None:
    every: Final = NeedsPermissions(LIMITS | METADATA | CONNECTION)
    assert _edit(*EDIT_PERMISSION, "mcp_info", info=frozenset(INFO_PERMISSION)) == every


def test_the_tool_allowlist_switch_changes_who_can_call_what() -> None:
    assert _edit("mcp_info", info=frozenset({"tool_allowlist_enforced"})) == NeedsPermissions(CONNECTION)


def test_info_is_decided_key_by_key() -> None:
    assert _edit("mcp_info", info=frozenset({"description", "logo_url"})) == NeedsPermissions(METADATA)
    assert _edit("mcp_info", info=frozenset({"protocol_version"})) == NeedsPermissions(CONNECTION)
    for key in ("mcp_server_cost_info", "is_public", "unheard_of"):
        assert key not in INFO_PERMISSION
        assert _edit("mcp_info", info=frozenset({"description", key})) == ADMIN


@pytest.mark.parametrize(
    "saved, needed",
    [
        ({"description": "old"}, NeedsPermissions(METADATA)),
        ({"tool_allowlist_enforced": True}, NeedsPermissions(METADATA | CONNECTION)),
        ({"mcp_server_cost_info": {}}, ADMIN),
        ({ADMIN_CONFIGURED_OAUTH_URLS_KEY: {}}, NeedsPermissions(METADATA)),
    ],
)
def test_leaving_out_a_saved_info_key_counts_as_changing_it(saved: dict[str, object], needed: object) -> None:
    stored: Final = _server(mcp_info=saved)
    assert _edit("mcp_info", info=frozenset({"description"}), stored=stored) == needed
    assert _edit("rpm", stored=stored) == NeedsPermissions(LIMITS)


@pytest.mark.parametrize("sent", [frozenset(), frozenset({"tool_allowlist_enforced"})])
def test_clearing_info_needs_what_the_saved_keys_need(sent: frozenset[str]) -> None:
    stored: Final = _server(mcp_info={"tool_allowlist_enforced": True})
    assert _edit("mcp_info", info=sent, stored=stored) == NeedsPermissions(CONNECTION)


GATEWAY_POWER: Final = [
    {"transport": "stdio"},
    {"transport": None},
    {"command": "python"},
    {"args": ["-c"]},
    {"env": {"NAME": "value"}},
    {"spec_path": "https://example.com/openapi.json"},
    {"oauth_identity_binding": {"claim": "sub"}},
    {"auth_type": "oauth2", "oauth2_flow": "client_credentials"},
    SIGN_IN,
    {"credentials": {"token_exchange_endpoint": ""}},
    {"credentials": {"token_exchange_profile": {}}},
    {"auth_type": "aws_sigv4"},
    {"auth_type": "oauth2_token_exchange"},
    {"auth_type": "oauth2_id_jag"},
    {"auth_type": "an_auth_type_from_a_newer_release"},
    {"token_exchange_endpoint": "https://id.example.com/token"},
    {"subject_token_type": "urn:ietf:params:oauth:token-type:jwt"},
    {"credentials": {"token_exchange_endpoint": "https://id.example.com/token"}},
    {"credentials": {"subject_token_type": "urn:ietf:params:oauth:token-type:jwt"}},
    {"extra_headers": ["Authorization"]},
    {"extra_headers": ["X-Trace", " x-litellm-api-key "]},
    {"extra_headers": ["cookie"]},
    {"extra_headers": ["x-company-key"]},
]


@pytest.mark.parametrize("fields", GATEWAY_POWER, ids=str)
def test_a_server_with_the_gateways_own_power_is_managed_only_by_an_admin(fields: dict[str, object]) -> None:
    server: Final = _server(**fields)
    assert gateway_only(server, key_header=KEY_HEADER, client_auth_header=CLIENT_AUTH_HEADER)
    assert _edit("url", stored=server) == ADMIN
    assert _edit("url", merged=server) == ADMIN
    assert _edit("rpm", stored=server, merged=server) == NeedsPermissions(LIMITS)


@pytest.mark.parametrize(
    "fields",
    [
        {**SIGN_IN, "oauth2_flow": "authorization_code"},
        {**SIGN_IN, "authorization_url": "https://id.example.com/authorize"},
        {**SIGN_IN, "credentials": {"client_id": "stub-id"}},
        {**SIGN_IN, "auth_type": "bearer_token"},
    ],
    ids=str,
)
def test_a_server_that_signs_each_user_in_can_be_managed_by_a_role(fields: dict[str, object]) -> None:
    server: Final = _server(**fields)
    assert _edit("url", stored=server, merged=server) == NeedsPermissions(CONNECTION)


@pytest.mark.parametrize(
    "url",
    ["https://mcp.example.com/mcp", "https://MCP.example.com/mcp", "https://mcp.example.com/mcp/", "", None],
)
def test_an_edit_is_judged_by_the_fields_it_names_not_by_what_changed(url: str | None) -> None:
    assert _edit("url", merged=_server(url=url)) == NeedsPermissions(CONNECTION)


@pytest.mark.parametrize(
    "header",
    [
        "x-mcp-github-authorization",
        "X-MCP-Auth",
        "x-mcp-servers",
        " Proxy-Authorization ",
        "x-upstream-token",
        "x-pass-authorization",
        "x-pass-x-company-key",
        "authorization-github",
        *CREDENTIAL_HEADER_NAMES,
    ],
)
def test_a_server_that_receives_a_callers_key_header_is_managed_only_by_an_admin(header: str) -> None:
    assert _forwards(header)
    assert _forwards("X-Trace", header)


@pytest.mark.parametrize(
    "header",
    ["X-Trace-Id", "X-Tenant-Id", "traceparent", "Accept-Language", "X-User-Email", "x-pass-x-tenant-id", "mcp"],
)
def test_an_ordinary_header_can_be_forwarded_by_a_role(header: str) -> None:
    server: Final = _server(extra_headers=[header])
    assert not _forwards(header)
    assert _edit("extra_headers", merged=server) == NeedsPermissions(CONNECTION)


@given(st.text("abcxyz-", max_size=12), st.sampled_from([str.upper, str.lower, str.title, lambda name: f" {name} "]))
def test_no_spelling_of_a_per_server_token_header_gets_through(rest: str, spell: object) -> None:
    assert _forwards(spell(f"x-mcp-{rest}"))


def test_an_unset_key_header_blocks_no_ordinary_header() -> None:
    server: Final = _server(extra_headers=["X-Trace"])
    assert not gateway_only(server, key_header=None, client_auth_header="x-mcp-auth")


HOME: Final = "https://mcp.example.com/mcp"
AWAY: Final = "https://elsewhere.example.net/mcp"
KEYED: Final = {"auth_type": "api_key", "credentials": {"auth_value": "stub"}}


def _variable(name: str, scope: MCPEnvVarScope = MCPEnvVarScope.global_) -> MCPEnvVar:
    return MCPEnvVar(name=name, value="stub", scope=scope)


SHARED_SECRETS: Final = [
    *({**KEYED, "auth_type": kind} for kind in ("api_key", "bearer_token", "basic", "token", "authorization")),
    {"static_headers": {"X-Key": "stub"}},
    {"env_vars": [_variable("TOKEN")]},
    {"credentials": {"a_secret_from_a_newer_release": "stub"}},
]


@pytest.mark.parametrize("secret", SHARED_SECRETS, ids=str)
def test_a_saved_secret_moves_to_a_new_address_only_when_the_caller_sends_it_again(secret: dict[str, object]) -> None:
    stored: Final = _server(**secret)
    moved: Final = _server(**secret, url=AWAY)
    names: Final = tuple(secret.keys() - {"auth_type"})
    assert _edit("url", stored=stored, merged=moved) == ADMIN
    assert _edit("url", *names, stored=stored, merged=moved, sent=moved) == NeedsPermissions(CONNECTION)


@pytest.mark.parametrize("secret", SHARED_SECRETS, ids=str)
@pytest.mark.parametrize("url", ["https://mcp.example.com/v2/mcp", "https://MCP.example.com:443/mcp?team=a"])
def test_a_path_change_on_the_same_origin_stays_open_to_a_role(secret: dict[str, object], url: str) -> None:
    assert _edit("url", stored=_server(**secret), merged=_server(**secret, url=url)) == NeedsPermissions(CONNECTION)


@pytest.mark.parametrize("secret", SHARED_SECRETS, ids=str)
def test_a_request_filled_in_from_the_saved_server_does_not_count_as_sending_a_secret(
    secret: dict[str, object],
) -> None:
    moved: Final = _server(**secret, url=AWAY)
    assert _edit("url", stored=_server(**secret), merged=moved, sent=moved) == ADMIN


def test_a_saved_secret_missing_from_either_side_still_counts() -> None:
    assert _edit("url", stored=_server(**KEYED), merged=_server(auth_type="api_key", url=AWAY)) == ADMIN
    assert _edit("url", stored=_server(auth_type="api_key"), merged=_server(**KEYED, url=AWAY)) == ADMIN


def test_a_header_sent_again_in_another_case_is_the_same_header() -> None:
    moved: Final = _server(static_headers={"x-key": "stub"}, url=AWAY)
    stored: Final = _server(static_headers={"X-Key": "stub"})
    assert _edit("url", "static_headers", stored=stored, merged=moved, sent=moved) == NeedsPermissions(CONNECTION)


def test_an_address_that_stays_empty_has_not_moved() -> None:
    stored: Final = _server(**KEYED, token_url="")
    assert _edit("token_url", stored=stored, merged=_server(**KEYED, token_url=None)) == NeedsPermissions(CONNECTION)


def test_sending_one_secret_again_does_not_release_the_others() -> None:
    headers: Final = {"X-Key": "stub", "X-Other": "stub"}
    stored: Final = _server(static_headers=headers)
    sent: Final = _server(static_headers={"x-key": "new"}, url=AWAY)
    assert (
        _edit("url", "static_headers", stored=stored, merged=_server(static_headers=headers, url=AWAY), sent=sent)
        == ADMIN
    )


def test_sending_a_secret_empty_does_not_count_as_sending_it() -> None:
    sent: Final = _server(credentials={"auth_value": ""}, url=AWAY)
    assert _edit("url", "credentials", stored=_server(**KEYED), merged=_server(**KEYED, url=AWAY), sent=sent) == ADMIN


def test_settings_that_are_not_secret_may_move_with_the_address() -> None:
    plain: Final = {"credentials": {"scopes": ["read"], "upstream_token_header": "X-Token", "auth_value": None}}
    assert _edit("url", stored=_server(**plain), merged=_server(**plain, url=AWAY)) == NeedsPermissions(CONNECTION)


@pytest.mark.parametrize("field", ["url", "token_url", "issuer", "authorization_url", "registration_url"])
@pytest.mark.parametrize(
    "value", [AWAY, "http://mcp.example.com/mcp", "https://mcp.example.com:8443/mcp", "not a url", None]
)
def test_every_address_a_secret_can_be_sent_to_is_checked(field: str, value: str | None) -> None:
    stored: Final = _server(**{**KEYED, field: HOME})
    assert _edit(field, stored=stored, merged=_server(**{**KEYED, field: value})) == ADMIN
    assert _edit(field, stored=stored, merged=_server(**{**KEYED, field: f"{HOME}/v2"})) == NeedsPermissions(CONNECTION)


USERS_SECRETS: Final = [
    {"auth_type": "oauth2", "oauth2_flow": "authorization_code"},
    {"auth_type": "true_passthrough"},
    {"auth_type": "oauth_delegate"},
    {"is_byok": True},
    {"env_vars": [_variable("TOKEN", MCPEnvVarScope.user)]},
]


@pytest.mark.parametrize("setting", USERS_SECRETS, ids=str)
@pytest.mark.parametrize("kept_after", [True, False])
def test_a_role_never_moves_a_server_that_uses_its_users_secrets(setting: dict[str, object], kept_after: bool) -> None:
    moved: Final = _server(**(setting if kept_after else {}), url=AWAY)
    assert _edit("url", *setting, stored=_server(**setting), merged=moved, sent=moved) == ADMIN


@pytest.mark.parametrize("setting", USERS_SECRETS, ids=str)
def test_a_role_never_starts_using_its_users_secrets_at_a_new_address(setting: dict[str, object]) -> None:
    moved: Final = _server(**setting, url=AWAY)
    assert _edit("url", *setting, merged=moved, sent=moved) == ADMIN


@pytest.mark.parametrize("setting", USERS_SECRETS[-2:], ids=str)
def test_only_an_admin_starts_using_secrets_users_may_have_saved_before(setting: dict[str, object]) -> None:
    server: Final = _server(**setting)
    assert _edit(*setting, merged=server, sent=server) == ADMIN
    assert _edit(*setting, stored=server, merged=server, sent=server) == NeedsPermissions(CONNECTION)
    assert _edit(*setting, stored=server) == NeedsPermissions(CONNECTION)


@pytest.mark.parametrize(
    "fields, needs",
    [
        ({"alias": "github"}, ADMIN),
        ({"server_name": "github"}, ADMIN),
        ({"mcp_access_groups": ["team", "finance"]}, ADMIN),
        ({"alias": "srv"}, NeedsPermissions(CONNECTION)),
        ({"alias": None}, NeedsPermissions(CONNECTION)),
        ({"mcp_access_groups": []}, NeedsPermissions(CONNECTION)),
    ],
    ids=str,
)
def test_only_an_admin_gives_a_server_a_name_callers_may_address_tokens_to(
    fields: dict[str, object], needs: object
) -> None:
    stored: Final = {"alias": "old", "mcp_access_groups": ["team"]}
    assert _edit(*fields, stored=_server(**stored), merged=_server(**{**stored, **fields})) == needs


HOSTS: Final = st.sampled_from(
    ["a.example", "A.Example", "b.example", "[::1]", "xn--80ak6aa92e.example", "xn--a", "ä.example", "", "a b"]
)
URLS: Final = st.builds(
    lambda scheme, user, host, port, path: f"{scheme}{user}{host}{port}{path}",
    st.sampled_from(["https://", "HTTPS://", "http://", "ftp://", "//", ""]),
    st.sampled_from(["", "a.example@", "user:pw@"]),
    HOSTS,
    st.sampled_from(["", ":443", ":80", ":8443", ":x"]),
    st.sampled_from(["", "/mcp", "?q=1", "#f", "\\@b.example"]),
)


def _preview_accepts(before: str, after: str) -> bool:
    try:
        saved: Final = _preview_origin(before)
        return saved is not None and saved == _preview_origin(after)
    except UnicodeError:
        return False


@given(before=URLS, after=URLS)
def test_a_move_is_judged_by_the_same_origin_as_the_connection_preview(before: str, after: str) -> None:
    needs: Final = _edit("url", stored=_server(**KEYED, url=before), merged=_server(**KEYED, url=after))
    same: Final = before == after or _preview_accepts(before, after)
    assert needs == (NeedsPermissions(CONNECTION) if same else ADMIN)
