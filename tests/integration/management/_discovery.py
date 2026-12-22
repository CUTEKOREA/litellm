"""An isolated installation on real Postgres, and a connection pooler that can stop answering."""

import asyncio
import os
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final, Literal
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from litellm.proxy.agent_discovery.contracts import Agent, DiscoverySource
from litellm.proxy.agent_discovery.database import Store
from litellm.proxy.agent_discovery.records import Record

AWS: Final = DiscoverySource(
    provider="aws_agentcore", name="prod", identity_ref="qa", account="123456789012", region="us-east-1"
)


WEST: Final = AWS.model_copy(update={"name": "west", "region": "us-west-2"})


OTHER: Final = AWS.model_copy(update={"name": "other", "account": "222222222222"})


ROWS: Final = tuple(Agent(external_id=f"{i:03}", name="Billing") for i in range(51))


MIGRATION: Final = (
    Path(__file__).resolve().parents[3]
    / "litellm/proxy-extras/litellm_proxy_extras/migrations/20261222090000_resource_discovery/migration.sql"
)


def isolated_store() -> Iterator[Store]:
    url: Final = os.environ["DATABASE_URL"]
    instance: Final = Store(lambda: (url, None), uuid4(), asyncio.Semaphore(2), {"qa": "aws_agentcore"})
    try:
        yield instance
    finally:
        with psycopg.connect(url) as db:
            db.execute(
                """DELETE FROM "LiteLLM_ResourceDiscoveryInventory" AS inventory
                USING "LiteLLM_ResourceDiscoverySource" AS source
                WHERE inventory.source_id=source.source_id AND source.installation_id=%s""",
                (instance.installation,),
            )
            db.execute(
                'DELETE FROM "LiteLLM_ResourceDiscoverySource" WHERE installation_id=%s', (instance.installation,)
            )
            db.execute(
                'DELETE FROM "LiteLLM_Config" WHERE param_name IN (%s,%s)',
                (instance.key, instance.key + ":initialized"),
            )


def isolated_schema(store: Store) -> Iterator[tuple[Store, psycopg.Connection]]:
    """A store in a schema of its own, without the discovery tables, where a test may add triggers."""
    schema: Final = "partial_" + uuid4().hex
    url: Final = store.connection()[0]
    with psycopg.connect(url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            db.execute(
                sql.SQL('CREATE TABLE {}."LiteLLM_Config" (LIKE "LiteLLM_Config" INCLUDING ALL)').format(
                    sql.Identifier(schema)
                )
            )
            db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            yield replace(store, connection=lambda: (url, schema)), db
        finally:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def migrate(db: psycopg.Connection) -> None:
    with db.transaction():
        db.execute(MIGRATION.read_bytes())


async def saved(store: Store, source_id: UUID) -> Record:
    async with store.transaction(read=True) as tx:
        return tx.get(source_id)


async def inventory_rows(store: Store, source_id: UUID) -> dict[str, bool]:
    """Each stored agent ID, and whether it is missing."""
    async with store.transaction(read=True) as tx:
        rows: Final = await tx.db.execute(
            """SELECT external_id, missing_since IS NOT NULL AS missing FROM "LiteLLM_ResourceDiscoveryInventory"
            WHERE source_id=%s AND resource_type='agent' ORDER BY external_id""",
            (source_id,),
        )
        return {str(row["external_id"]): bool(row["missing"]) for row in await rows.fetchall()}


def age(store: Store, seconds: int) -> None:
    """Let time pass for an installation, by moving every stored time into the past."""
    with psycopg.connect(store.connection()[0]) as db:
        db.execute(
            """UPDATE "LiteLLM_ResourceDiscoverySource" SET
            due=due-make_interval(secs=>%(s)s), sync_requested=sync_requested-make_interval(secs=>%(s)s),
            retry_after=retry_after-make_interval(secs=>%(s)s), expires=expires-make_interval(secs=>%(s)s),
            attempted=attempted-make_interval(secs=>%(s)s)
            WHERE installation_id=%(installation)s""",
            {"s": seconds, "installation": store.installation},
        )


Point = Literal["login", "first", "later", "commit", "reply"]


# "later" is the operation's own first statement: BEGIN, five settings and four setup reads come before it.
_BODY: Final = 11


@dataclass(frozen=True)
class Stall:
    """Which connection stops being answered and where. "reply" forwards the COMMIT and swallows its answer."""

    connection: int
    point: Point
    onwards: bool = False


class Pooler:
    """A TCP relay to Postgres. A stalled connection stays open and acknowledged, and is never answered again."""

    def __init__(self, url: str, stall: Stall | None = None, delay: float = 0) -> None:
        self.url = url
        self.stall = stall
        self.delay = delay
        self.connections = 0
        self.stalled = asyncio.Event()
        self.dsn = url
        self._tasks = set[asyncio.Task[None]]()

    def heal(self) -> None:
        self.stall = None

    def connection(self) -> tuple[str, str | None]:
        return self.dsn, None

    async def __aenter__(self) -> "Pooler":
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        port: Final[int] = self._server.sockets[0].getsockname()[1]
        self.dsn = make_conninfo(
            self.url.partition("?")[0], host="127.0.0.1", port=port, sslmode="disable", gssencmode="disable"
        )
        return self

    async def __aexit__(self, *error: object) -> None:
        self._server.close()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task: Final = asyncio.current_task()
        assert task
        self._tasks.add(task)
        try:
            await self._relay(reader, writer)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    def _stalls(self) -> Point | None:
        stall: Final = self.stall
        if stall is None:
            return None
        hit: Final = self.connections == stall.connection or (stall.onwards and self.connections >= stall.connection)
        return stall.point if hit else None

    async def _silence(self, reader: asyncio.StreamReader) -> None:
        self.stalled.set()
        while await reader.read(65536):
            pass

    async def _relay(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head: Final = await reader.readexactly(4)
        startup: Final = head + await reader.readexactly(int.from_bytes(head, "big") - 4)
        cancel: Final = startup[4:8] == (80877102).to_bytes(4, "big")
        if not cancel:
            self.connections += 1
        point: Final = self._stalls()
        if point == "login" or (cancel and self.stalled.is_set() and self.stall):
            return await self._silence(reader)
        address: Final = conninfo_to_dict(self.url.partition("?")[0])
        upstream, server = await asyncio.open_connection(address.get("host"), int(address.get("port") or 5432))
        muted: Final = asyncio.Event()

        async def answers() -> None:
            while data := await upstream.read(65536):
                if not muted.is_set():
                    writer.write(data)

        relaying: Final = asyncio.create_task(answers())
        self._tasks.add(relaying)
        statements = 0
        try:
            server.write(startup)
            while True:
                header = await reader.readexactly(5)
                body = await reader.readexactly(int.from_bytes(header[1:], "big") - 4)
                if header[:1] in (b"Q", b"P"):
                    statements += 1
                    sql = body.split(b"\0")[0 if header[:1] == b"Q" else 1]
                    if (
                        (point == "first" and statements == 1)
                        or (point == "later" and statements == _BODY)
                        or (point == "commit" and sql == b"COMMIT")
                    ):
                        return await self._silence(reader)
                    if point == "reply" and sql == b"COMMIT":
                        muted.set()
                        server.write(header + body)
                        return await self._silence(reader)
                await asyncio.sleep(self.delay)
                server.write(header + body)
        finally:
            relaying.cancel()
            server.close()
