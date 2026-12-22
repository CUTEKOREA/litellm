"""What a role must hold to change an MCP server. Anything not listed here needs a proxy admin. No I/O."""

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Final, Protocol

import httpx

from litellm.constants import CREDENTIAL_HEADER_NAMES, PASS_THROUGH_HEADER_PREFIX
from litellm.models.mcp_server import MCPEnvVar, MCPEnvVarScope
from litellm.proxy.management.roles.permissions import Needs, NeedsPermissions, NeedsProxyAdmin, Permission
from litellm.proxy.mcp_server.oauth_utils import ADMIN_CONFIGURED_OAUTH_URLS_KEY
from litellm.types.mcp import MCP_ADMIN_CONFIG_CREDENTIAL_KEYS, MCPAuth, MCPAuthType, MCPTransport
from litellm.types.mcp_server.mcp_server_manager import resolve_configured_oauth2_flow
from litellm.types.proxy.auth.special_headers import SpecialHeaders

_LIMITS: Final = frozenset({"rpm", "max_concurrent_requests"})
_METADATA: Final = frozenset({"description", "tool_name_to_description"})
_CONNECTION: Final = frozenset(
    {
        "server_name",
        "alias",
        "url",
        "transport",
        "auth_type",
        "credentials",
        "static_headers",
        "extra_headers",
        "env_vars",
        "instructions",
        "allowed_tools",
        # A renamed tool can take the name of another server's tool, and its calls.
        "tool_name_to_display_name",
        "mcp_access_groups",
        "allow_all_keys",
        "available_on_public_internet",
        "issuer",
        "authorization_url",
        "token_url",
        "registration_url",
        "oauth2_flow",
        "audience",
        "delegate_auth_to_upstream",
        "oauth_passthrough",
        "dcr_bridge",
        "per_server_oauth_discovery",
        "preserve_explicit_oauth_settings",
        "forward_client_meta",
        "is_byok",
        "byok_description",
        "byok_api_key_help_url",
        "source_url",
        "timeout",
        "events",
    }
)
# The endpoint overwrites these whatever the caller sends.
SERVER_MANAGED: Final = frozenset({"server_id", "approval_status", "submitted_by", "submitted_at"})
# Runs a program or reads a file on the gateway, or hands out a gateway or caller identity.
PROXY_ADMIN_ONLY: Final = frozenset(
    {
        "command",
        "args",
        "env",
        "spec_path",
        "oauth_identity_binding",
        "token_exchange_endpoint",
        "token_exchange_profile",
        "subject_token_type",
    }
)

EDIT_PERMISSION: Final[Mapping[str, Permission]] = MappingProxyType(
    {
        **dict.fromkeys(_LIMITS, Permission.MCP_SERVER_LIMITS_UPDATE),
        **dict.fromkeys(_METADATA, Permission.MCP_SERVER_METADATA_UPDATE),
        **dict.fromkeys(_CONNECTION, Permission.MCP_SERVER_CONNECTION_UPDATE),
    }
)
INFO_PERMISSION: Final[Mapping[str, Permission]] = MappingProxyType(
    {
        **dict.fromkeys(("server_name", "description", "logo_url"), Permission.MCP_SERVER_METADATA_UPDATE),
        **dict.fromkeys(
            (
                "protocol_version",
                "resource_uri_match",
                "skip_tool_output_validation",
                "tool_allowlist_enforced",
                "tools_list_cache_ttl_seconds",
            ),
            Permission.MCP_SERVER_CONNECTION_UPDATE,
        ),
    }
)

_REMOTE: Final = frozenset({MCPTransport.http, MCPTransport.sse})
_ADMITS_WITHOUT_KEY: Final = frozenset({MCPAuth.true_passthrough, MCPAuth.oauth_delegate})
_AUTH_TYPES: Final = _ADMITS_WITHOUT_KEY | {
    None,
    MCPAuth.none,
    MCPAuth.api_key,
    MCPAuth.bearer_token,
    MCPAuth.basic,
    MCPAuth.authorization,
    MCPAuth.token,
    MCPAuth.oauth2,
}
# Each call carries a token of the person calling, saved or their own.
_USES_EACH_USERS_TOKEN: Final = _ADMITS_WITHOUT_KEY | {MCPAuth.oauth2}
_NOT_SECRET: Final = frozenset({*MCP_ADMIN_CONFIG_CREDENTIAL_KEYS, "scopes"})
_KEY_HEADERS: Final = CREDENTIAL_HEADER_NAMES | SpecialHeaders.litellm_credential_header_names()
# x-mcp-{server}-{header} carries one server's token. Any header that starts with authorization is read as a token.
_KEY_HEADER_PREFIXES: Final = ("x-mcp-", "authorization")


class ServerSettings(Protocol):
    """The settings the rules read, shared by a request and a stored server."""

    @property
    def server_name(self) -> str | None: ...
    @property
    def alias(self) -> str | None: ...
    @property
    def mcp_access_groups(self) -> Sequence[str]: ...
    @property
    def url(self) -> str | None: ...
    @property
    def transport(self) -> str | None: ...
    @property
    def auth_type(self) -> MCPAuthType | None: ...
    @property
    def oauth2_flow(self) -> str | None: ...
    @property
    def token_url(self) -> str | None: ...
    @property
    def authorization_url(self) -> str | None: ...
    @property
    def issuer(self) -> str | None: ...
    @property
    def registration_url(self) -> str | None: ...
    @property
    def spec_path(self) -> str | None: ...
    @property
    def command(self) -> str | None: ...
    @property
    def args(self) -> Sequence[str]: ...
    @property
    def env(self) -> Mapping[str, str]: ...
    @property
    def extra_headers(self) -> Sequence[str] | None: ...
    @property
    def static_headers(self) -> Mapping[str, str] | None: ...
    @property
    def env_vars(self) -> Sequence[MCPEnvVar] | None: ...
    @property
    def is_byok(self) -> bool: ...
    @property
    def credentials(self) -> Mapping[str, object] | None: ...
    @property
    def mcp_info(self) -> Mapping[str, object] | None: ...


def _forwards_a_key(server: ServerSettings, key_header: str | None, client_auth_header: str) -> bool:
    named: Final = _KEY_HEADERS | {(key_header or "").lower(), client_auth_header.lower()}
    sent: Final = frozenset(name.strip().lower() for name in server.extra_headers or ())
    names: Final = sent | {name.removeprefix(PASS_THROUGH_HEADER_PREFIX) for name in sent}
    return any(name in named or name.startswith(_KEY_HEADER_PREFIXES) for name in names)


def _sets_admin_only(server: ServerSettings) -> bool:
    nested: Final = server.credentials or {}
    return any(getattr(server, name, None) or nested.get(name) is not None for name in PROXY_ADMIN_ONLY)


def _signs_in_as_the_gateway(server: ServerSettings) -> bool:
    """Also true for a server saved without a flow, which the gateway reads from the other settings."""
    credentials: Final = server.credentials or {}
    client_id: Final = credentials.get("client_id")
    client_secret: Final = credentials.get("client_secret")
    flow: Final = resolve_configured_oauth2_flow(
        auth_type=server.auth_type,
        oauth2_flow=server.oauth2_flow,
        token_url=server.token_url,
        authorization_url=server.authorization_url,
        client_id=client_id if isinstance(client_id, str) else None,
        client_secret=client_secret if isinstance(client_secret, str) else None,
    )
    return flow == "client_credentials"


def gateway_only(server: ServerSettings, *, key_header: str | None, client_auth_header: str) -> bool:
    """True when a server acts with the gateway's own power or a caller's key, so no role may manage it.

    ``key_header`` is the configured ``litellm_key_header_name``. ``client_auth_header`` is
    ``MCPRequestHandler.get_mcp_client_side_auth_header_name()``.
    """
    return (
        server.transport not in _REMOTE
        or server.auth_type not in _AUTH_TYPES
        or _signs_in_as_the_gateway(server)
        or _sets_admin_only(server)
        or _forwards_a_key(server, key_header, client_auth_header)
    )


def _origin(url: str | None) -> tuple[str, str, int | None] | None:
    try:
        parsed: Final = httpx.URL(url or "")
        host: Final = parsed.host
    except (httpx.InvalidURL, UnicodeError):
        return None
    return (parsed.scheme, host, parsed.port) if parsed.scheme in ("http", "https") and host else None


def _destinations(server: ServerSettings) -> tuple[str | None, ...]:
    """The gateway sends saved credentials to these, or reads from them where to send credentials."""
    return (server.url, server.token_url, server.issuer, server.authorization_url, server.registration_url)


def _moves(stored: ServerSettings, merged: ServerSettings) -> bool:
    return any(
        (before or None) != (after or None) and (_origin(before) is None or _origin(before) != _origin(after))
        for before, after in zip(_destinations(stored), _destinations(merged))
    )


def _shared_secrets(server: ServerSettings) -> frozenset[tuple[str, str]]:
    """Every secret a server holds for all its users, by where it is kept and its name."""
    return frozenset(
        (
            *(("credentials", name) for name, value in (server.credentials or {}).items() if value),
            *(("static_headers", name.lower()) for name, value in (server.static_headers or {}).items() if value),
            *(("env_vars", item.name) for item in server.env_vars or () if item.value),
        )
    ) - {("credentials", name) for name in _NOT_SECRET}


def _user_variables(server: ServerSettings) -> frozenset[str]:
    return frozenset(item.name for item in server.env_vars or () if item.scope == MCPEnvVarScope.user)


def _uses_users_secrets(server: ServerSettings) -> bool:
    return server.auth_type in _USES_EACH_USERS_TOKEN or server.is_byok or bool(_user_variables(server))


def _redirects_a_secret(
    fields: frozenset[str], sent: ServerSettings, stored: ServerSettings, merged: ServerSettings
) -> bool:
    """Users' secrets outlive the setting that asked for them, so starting to use them counts like moving them."""
    resent: Final = {(field, name) for field, name in _shared_secrets(sent) if field in fields}
    kept: Final = (_shared_secrets(stored) | _shared_secrets(merged)) - resent
    return (
        (merged.is_byok and not stored.is_byok)
        or not _user_variables(merged) <= _user_variables(stored)
        or (_moves(stored, merged) and (bool(kept) or _uses_users_secrets(stored) or _uses_users_secrets(merged)))
    )


def _takes_a_name(stored: ServerSettings, merged: ServerSettings) -> bool:
    """Callers address tokens to a server name or access group, so a new one can receive tokens meant for another."""
    names: Final = {merged.server_name, merged.alias, *(merged.mcp_access_groups or ())}
    return not names <= {None, "", stored.server_name, stored.alias, *(stored.mcp_access_groups or ())}


def edit_needs(
    fields: frozenset[str],
    info_keys: frozenset[str],
    *,
    sent: ServerSettings,
    stored: ServerSettings,
    merged: ServerSettings,
    key_header: str | None,
    client_auth_header: str,
) -> Needs:
    """``fields`` are the ones the caller sent, before normalization adds any. ``info_keys`` are inside mcp_info.
    A save replaces mcp_info whole, so a stored key the caller left out counts as changed.

    ``sent`` is the request as it arrived, with nothing filled in from the saved server. A saved credential, static
    header or variable missing from it counts as kept, and only a proxy admin may point a kept secret at a new origin.
    ``stored`` is the saved server with every secret in it, never a redacted copy.
    ``merged`` is the server exactly as the save would leave it, including saved credentials the caller did not send.
    The two header names are those of ``gateway_only``.
    """
    named: Final = fields - SERVER_MANAGED - {"mcp_info"}
    # The save keeps this key whatever the caller sends.
    replaced: Final = frozenset(stored.mcp_info or {}) - {ADMIN_CONFIGURED_OAUTH_URLS_KEY}
    info: Final = info_keys | replaced if "mcp_info" in fields else info_keys
    if not named <= EDIT_PERMISSION.keys() or not info <= INFO_PERMISSION.keys():
        return NeedsProxyAdmin()
    needed: Final = frozenset((*(EDIT_PERMISSION[name] for name in named), *(INFO_PERMISSION[key] for key in info)))
    if not needed:
        return NeedsProxyAdmin()
    reserved: Final = (
        any(gateway_only(s, key_header=key_header, client_auth_header=client_auth_header) for s in (stored, merged))
        or _redirects_a_secret(fields, sent, stored, merged)
        or _takes_a_name(stored, merged)
    )
    if reserved and Permission.MCP_SERVER_CONNECTION_UPDATE in needed:
        return NeedsProxyAdmin()
    return NeedsPermissions(needed)
