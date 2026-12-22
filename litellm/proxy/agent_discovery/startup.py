"""Turning discovery on with the proxy, or leaving it off."""

import asyncio
import os
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager
from importlib import import_module
from typing import Final
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

from fastapi import FastAPI
from pydantic import TypeAdapter

from litellm._logging import verbose_proxy_logger
from litellm.proxy.common_utils.fips import fips_mode_active

from .contracts import Name, Provider
from .database import Store
from .records import Unavailable
from .scheduler import schedule, shut_down


def _connection() -> tuple[str, str | None]:
    url: Final = os.getenv("DATABASE_URL")
    if not url:
        raise Unavailable
    # Use the migration runner's libpq translation, including its TLS settings.
    extras: Final = import_module("litellm_proxy_extras.utils")
    manager: Final[object] = getattr(extras, "ProxyExtrasDBManager", None)
    strip: Final = TypeAdapter[Callable[[str], str]](Callable[[str], str]).validate_python(
        getattr(manager, "_strip_prisma_query_params", None)
    )
    schema: Final = TypeAdapter[Callable[[str], str | None]](Callable[[str], str | None]).validate_python(
        getattr(manager, "_prisma_schema_param", None)
    )
    dsn: Final = strip(url)
    prisma, libpq = (dict(parse_qsl(urlsplit(value).query)) for value in (url, dsn))
    unchecked: Final = prisma.get("sslmode") == "disable" or prisma.get("sslaccept") in (None, "accept_invalid_certs")
    checked: Final = "sslrootcert" in libpq and libpq.get("sslmode") == "verify-full"
    if "sslidentity" in prisma or not (unchecked or checked):
        # The translation dropped a client certificate or the server check. Refuse a weaker connection than Prisma's.
        raise Unavailable
    return dsn, schema(url) or "public"


@asynccontextmanager
async def lifespan(app: FastAPI, settings: Mapping[str, object]) -> AsyncGenerator[asyncio.Task[None] | None, None]:
    """Run discovery. Cancel the yielded task to start its cleanup before the app exits."""
    if fips_mode_active():
        # The scan child runs without litellm, so it has neither its SigV4 signer nor its TLS settings.
        verbose_proxy_logger.warning("Discovery is off: the FIPS build of LiteLLM does not support it yet")
        yield None
        return
    try:
        installation: Final = UUID(str(settings.get("discovery_installation_id")))
        identities: Final = TypeAdapter(dict[Name, Provider]).validate_python(settings.get("discovery_identities"))
        if not identities or not _connection()[0]:
            raise ValueError("Missing discovery configuration")
    except (Unavailable, ValueError, ImportError, AttributeError) as error:
        verbose_proxy_logger.warning(
            "Discovery is off. Check discovery_installation_id, discovery_identities and DATABASE_URL (%s)",
            type(error).__name__,
        )
        yield None
        return
    store: Final = Store(_connection, installation, asyncio.Semaphore(2), identities)
    state: Final = app.state
    state.discovery = store
    task: Final = asyncio.create_task(schedule(store))
    try:
        yield task
    finally:
        state.discovery = None
        await shut_down(task)
