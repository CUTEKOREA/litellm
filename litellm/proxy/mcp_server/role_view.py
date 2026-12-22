"""What a role shows of an MCP server. Every field is listed, and an unlisted one is hidden. No I/O."""

import re
from collections.abc import Iterable, Mapping
from itertools import chain
from typing import Final
from urllib.parse import urlsplit

from pydantic import BaseModel

from litellm.models.mcp_server import LiteLLM_MCPServerTable
from litellm.proxy._types import MCPApprovalStatus
from litellm.proxy.management.roles.permissions import Permission
from litellm.proxy.management.roles.untyped import is_list, is_mapping
from litellm.types.mcp_server.mcp_server_manager import MCPServer

HIDDEN: Final = "[hidden]"

DISCOVERY: Final = frozenset(
    {
        "server_id",
        "is_config",
        "server_name",
        "alias",
        "description",
        "transport",
        "auth_type",
        "instructions",
        "created_at",
        "created_by",
        "updated_at",
        "updated_by",
        "teams",
        "mcp_access_groups",
        "allowed_tools",
        "tool_name_to_display_name",
        "tool_name_to_description",
        "status",
        "last_health_check",
        "oauth2_flow",
        "allow_all_keys",
        "available_on_public_internet",
        "delegate_auth_to_upstream",
        "oauth_passthrough",
        "dcr_bridge",
        "per_server_oauth_discovery",
        "forward_client_meta",
        "is_byok",
        "byok_description",
        "byok_api_key_help_url",
        "has_user_credential",
        "connected_app_reachable",
        "source_url",
        "timeout",
        "max_concurrent_requests",
        "rpm",
        "events",
        "approval_status",
        "submitted_by",
        "submitted_at",
        "reviewed_at",
        "review_notes",
    }
)
_ADDRESSES: Final = frozenset(
    {"url", "spec_path", "issuer", "authorization_url", "token_url", "registration_url", "token_exchange_endpoint"}
)
_CONFIG_AS_STORED: Final = frozenset({"extra_headers", "audience", "subject_token_type", "token_exchange_profile"})
_CONFIG_NAMES_ONLY: Final = frozenset({"static_headers", "env_vars"})
CONFIG: Final = _ADDRESSES | _CONFIG_AS_STORED | _CONFIG_NAMES_ONLY
REWRITTEN: Final = frozenset({"mcp_info", "health_check_error"})
NEVER: Final = frozenset({"credentials", "command", "args", "env", "pinned_tools", "oauth_identity_binding"})
_REVIEWED_IN_FULL: Final = frozenset({"url", "spec_path"})
_SHOWN_INFO: Final = frozenset(
    {
        "server_name",
        "description",
        "logo_url",
        "is_public",
        "is_public_explicit",
        "protocol_version",
        "mcp_server_cost_info",
        "tool_allowlist_enforced",
    }
)


_HOST: Final = re.compile(r"[\w.-]+|[0-9a-f:.]+")

SERVER_ERROR: Final = "Something went wrong with this server. A proxy admin can see the details."
TIMED_OUT: Final = "The server did not answer in time."
UNREACHABLE: Final = "The server could not be reached."
CANCELLED: Final = "The check was cancelled."
STATUS_ANSWERED: Final = "The server answered with HTTP status {}."
# Each alternative is the whole opening of one producer's text, so a number elsewhere is never read as a status.
_STATUS: Final = re.compile(
    r"(?:(?:Client|Server) error '"
    r"|Failed to connect to MCP server: it returned HTTP "
    r"|OpenAPI specification request failed \(HTTP "
    r"|upstream returned HTTP "
    r"|Upstream MCP server .* returned )"
    r"([45][0-9]{2})(?![0-9])"
)
_TIMEOUT: Final = re.compile(
    r"(?:Health|Reachability|OpenAPI specification) check timed out after "
    r"|(?:Reachability check failed|OpenAPI specification could not be loaded) \([a-z]*Timeout(?:Error|Exception)?\)"
    r"|Failed to connect to MCP server: (?:the connection timed out|no valid MCP response received)"
    r"|Timed out listing tools after "
    r"|Request '[a-z_/]+' timed out$"
    r"|(?:\[Errno [0-9]+\] )?(?:Connection )?timed out$",
    re.IGNORECASE,
)
_NO_CONNECTION: Final = re.compile(
    r"Failed to connect to MCP server: the server is unreachable"
    r"|(?:Reachability check failed|OpenAPI specification could not be loaded)"
    r" \((?:ConnectError|OutboundDNSResolutionError)\)"
    r"|All connection attempts failed$"
    r"|\[Errno -?[0-9]+\] (?:Connection refused|Connect call failed|No route to host|Network is unreachable"
    r"|Name or service not known|No address associated with hostname"
    r"|Temporary failure in name resolution|nodename nor servname)"
)
_CANCEL: Final = re.compile(r"(?:Health|Reachability|OpenAPI specification) check was cancelled$")


def host_only(address: str | None) -> str | None:
    """Scheme, host and port. A path, query or user name can carry a key.

    A login holding an unescaped ``/``, ``?`` or ``#`` ends the host early, which leaves its ``@`` in a later part.
    """
    if not address:
        return address
    try:
        parts: Final = urlsplit(address)
        port: Final = f":{parts.port}" if parts.port else ""
    except ValueError:
        return HIDDEN
    name: Final = parts.hostname or ""
    if not parts.scheme or not _HOST.fullmatch(name) or "@" in f"{parts.path}{parts.query}{parts.fragment}":
        return HIDDEN
    host: Final = f"[{name}]" if ":" in name else name
    return f"{parts.scheme}://{host}{port}"


def _config_value(server: LiteLLM_MCPServerTable, name: str) -> object:
    if name in _ADDRESSES:
        return host_only(getattr(server, name))
    if name == "static_headers":
        return None if server.static_headers is None else dict.fromkeys(server.static_headers, HIDDEN)
    if name == "env_vars":
        return (
            None
            if server.env_vars is None
            else [variable.model_copy(update={"value": HIDDEN}) for variable in server.env_vars]
        )
    return getattr(server, name)


def info_for_role(server: LiteLLM_MCPServerTable | MCPServer) -> Mapping[str, object]:
    return {key: value for key, value in (server.mcp_info or {}).items() if key in _SHOWN_INFO}


def server_for_role(server: LiteLLM_MCPServerTable, held: frozenset[Permission]) -> LiteLLM_MCPServerTable:
    config: Final = CONFIG if Permission.MCP_SERVER_CONFIG_READ in held else frozenset[str]()
    return LiteLLM_MCPServerTable.model_validate(
        {
            **{name: getattr(server, name) for name in DISCOVERY},
            **{name: _config_value(server, name) for name in config},
            "mcp_info": info_for_role(server),
        }
    )


def submission_for_role(server: LiteLLM_MCPServerTable) -> LiteLLM_MCPServerTable:
    """Reviewers judge the address, so it is shown whole until the submission is decided."""
    shown: Final = server_for_role(server, frozenset({Permission.MCP_SERVER_CONFIG_READ}))
    if server.approval_status != MCPApprovalStatus.pending_review:
        return shown
    return shown.model_copy(update={name: getattr(server, name) for name in _REVIEWED_IN_FULL})


def _widest(today: object, role: object) -> object:
    if is_mapping(today) and is_mapping(role):
        return {**role, **today}
    return role if today in (None, "", []) else today


def union_of_views(today: LiteLLM_MCPServerTable, role: LiteLLM_MCPServerTable) -> LiteLLM_MCPServerTable:
    """Field by field, and key by key inside one, today's view wins wherever it shows something. A role never takes anything away."""
    return today.model_copy(
        update={
            name: _widest(getattr(today, name), getattr(role, name)) for name in LiteLLM_MCPServerTable.model_fields
        }
    )


def _inside(value: object) -> Iterable[object]:
    if isinstance(value, BaseModel):
        return value.model_dump().values()
    if is_mapping(value):
        return value.values()
    return value if is_list(value) else ()


def names_hidden_value(values: Iterable[object]) -> bool:
    level = tuple(values)  # rebind-ok: goes one level deeper per iteration, as recursion has no depth limit here
    while level:
        if HIDDEN in level:
            return True
        level = tuple(chain.from_iterable(map(_inside, level)))
    return False


def upstream_reason(text: str | None) -> str | None:
    """Why an upstream failed, in our words. Its own text can quote a credential, so none of it is passed on."""
    if not text:
        return None
    status: Final = _STATUS.match(text)
    if status:
        return STATUS_ANSWERED.format(status[1])
    if _TIMEOUT.match(text):
        return TIMED_OUT
    if _NO_CONNECTION.match(text):
        return UNREACHABLE
    return CANCELLED if _CANCEL.match(text) else SERVER_ERROR
