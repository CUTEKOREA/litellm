from collections.abc import Mapping
from typing import TYPE_CHECKING, Final

from fastapi import HTTPException, status

from litellm.models.mcp_server import LiteLLM_MCPServerTable
from litellm.proxy._types import NewMCPServerRequest, UpdateMCPServerRequest, UserAPIKeyAuth
from litellm.proxy.management.roles.authorize import CallerRoles, NeedsProxyAdmin, require
from litellm.proxy.management.roles.untyped import general_setting
from litellm.proxy.mcp_server.db import get_mcp_server
from litellm.proxy.mcp_server.oauth_utils import strip_admin_oauth_url_trust
from litellm.proxy.mcp_server.role_view import HIDDEN, names_hidden_value
from litellm.proxy.mcp_server.role_write_rules import EDIT_PERMISSION, edit_needs

if TYPE_CHECKING:
    from litellm.proxy.utils import PrismaClient

_CHANGED_MEANWHILE: Final = "This server changed while you were editing it. Reload it and try again."


def _key_header() -> str | None:
    configured: Final = general_setting("litellm_key_header_name")
    return configured if isinstance(configured, str) else None


def _refuse_hidden_values(payload: NewMCPServerRequest | UpdateMCPServerRequest) -> None:
    if names_hidden_value(payload.model_dump(exclude_unset=True).values()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": f"'{HIDDEN}' stands for a value you cannot see. Send the real value or leave the field out."
            },
        )


async def require_to_edit(
    prisma_client: "PrismaClient",
    payload: UpdateMCPServerRequest,
    fields: frozenset[str],
    caller: UserAPIKeyAuth,
    roles: CallerRoles,
    refusal: HTTPException,
) -> LiteLLM_MCPServerTable:
    """The stored server the check was made on. The write must be conditional on its ``updated_at``."""
    from litellm.proxy.common_utils.encrypt_decrypt_utils import SecretMapDecodeError

    if (await roles.held()).isdisjoint(EDIT_PERMISSION.values()):
        raise refusal
    try:
        stored: Final = await get_mcp_server(
            prisma_client, payload.server_id, use_writer=True, require_readable_env=payload.env_vars is not None
        )
    except SecretMapDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Cannot update this MCP server while its stored settings are unreadable."},
        ) from exc
    if stored is None:
        raise _missing_server(payload.server_id)
    clears_info: Final = "mcp_info" in fields and payload.mcp_info is None
    needs: Final = (
        NeedsProxyAdmin()
        if clears_info or stored.approval_status not in (None, "active", "approved")
        else edit_needs(
            fields,
            frozenset(payload.mcp_info or {}),
            stored=stored,
            merged=stored.model_copy(update={name: getattr(payload, name) for name in fields - {"mcp_info"}}),
            key_header=_key_header(),
        )
    )
    await require(caller, roles, needs, refusal)
    _refuse_hidden_values(payload)
    if stored.updated_at is None:
        raise changed_meanwhile()
    return stored


def _missing_server(server_id: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"error": f"MCP Server not found, passed server_id={server_id}"},
    )


async def failed_role_edit(prisma_client: "PrismaClient", server_id: str) -> HTTPException:
    current: Final = await get_mcp_server(prisma_client, server_id, use_writer=True)
    return _missing_server(server_id) if current is None else changed_meanwhile()


def merge_edit_fields(
    payload: UpdateMCPServerRequest, stored: LiteLLM_MCPServerTable, *, info: Mapping[str, object]
) -> UpdateMCPServerRequest:
    """A role sees names only. Merge submitted entries and keep explicit null as a whole-field clear."""
    headers: Final = payload.static_headers
    replaced: Final = frozenset(name.lower() for name in headers or {})
    kept: Final = {k: v for k, v in (stored.static_headers or {}).items() if k.lower() not in replaced}
    variables: Final = payload.env_vars
    previous: Final = {(item.name, item.scope): item for item in stored.env_vars or ()}
    changes: Final = {(item.name, item.scope): item for item in variables or ()}
    return payload.model_copy(
        update={
            **({"mcp_info": info} if payload.mcp_info is not None else {}),
            **({"static_headers": {**kept, **headers}} if headers is not None else {}),
            **({"env_vars": list((previous | changes).values())} if variables is not None else {}),
        }
    )


def merged_info(payload: UpdateMCPServerRequest, stored: LiteLLM_MCPServerTable) -> Mapping[str, object]:
    """A role changes single keys, so the rest of the stored info stays, including which OAuth URLs an admin trusted."""
    return {**(stored.mcp_info or {}), **(strip_admin_oauth_url_trust(payload.mcp_info) or {})}


def changed_meanwhile() -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error": _CHANGED_MEANWHILE})
