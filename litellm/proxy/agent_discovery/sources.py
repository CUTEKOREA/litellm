from datetime import datetime
from typing import Final, Literal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .contracts import DiscoverySource, Name
from .database import Store
from .health import DiscoverySourceHealth, source_health
from .records import Conflict, DiscoverySwitch, Quotas, Record, Transaction, Unavailable


class DiscoverySourceEdit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    revision: int = Field(ge=1)
    state: Literal["active", "paused", "retired"] | None = None
    name: str | None = None
    interval_seconds: int | None = None
    identity_ref: Name | None = None


def _check(
    store: Store,
    tx: Transaction,
    source: DiscoverySource,
    exclude: UUID | None = None,
    *,
    state: str = "active",
    identity_changed: bool = False,
) -> ValueError | Conflict | None:
    if (state == "active" or identity_changed) and store.identities.get(source.identity_ref) != source.provider:
        return ValueError("Unknown identity")
    if state != "retired" and any(
        r.source_id != exclude
        and r.state != "retired"
        and (r.source.name == source.name or r.source.scope.lower() == source.scope.lower())
        for r in tx.records
    ):
        return Conflict("duplicate_source")
    return None


async def create(store: Store, source: DiscoverySource) -> DiscoverySourceHealth:
    async with store.transaction(setup=True) as tx:
        if refusal := _check(store, tx, source):
            raise refusal
        row: Final = await (
            await tx.db.execute(
                """
            INSERT INTO "LiteLLM_ResourceDiscoverySource"
            (source_id,installation_id,name,identity_ref,scope,provider,resource_type,account,project,region,
             project_number,interval_seconds,due)
            VALUES (%s,%s,%s,%s,%s,%s,'agent',%s,%s,%s,%s,%s,%s) RETURNING *
        """,
                (
                    uuid4(),
                    store.installation,
                    source.name,
                    source.identity_ref,
                    source.scope,
                    source.provider,
                    source.account,
                    source.project,
                    source.region,
                    source.project_number,
                    source.interval_seconds,
                    tx.now,
                ),
            )
        ).fetchone()
        if row is None:
            raise Unavailable
        return source_health(tx, Record.from_row(row))


async def edit(store: Store, source_id: UUID, patch: DiscoverySourceEdit) -> DiscoverySourceHealth:
    async with store.transaction() as tx:
        old: Final = tx.get(source_id)
        if patch.revision != old.revision:
            raise Conflict("source_changed")
        if patch.model_fields_set == {"revision"}:
            raise ValueError("empty edit")
        if "state" in patch.model_fields_set and patch.state is None:
            raise ValueError("Expected a source state")
        changes: Final = patch.model_dump(exclude={"revision", "state"}, exclude_unset=True)
        source: Final = DiscoverySource.model_validate({**old.source.model_dump(), **changes})
        state: Final = patch.state or old.state
        if refusal := _check(store, tx, source, source_id, state=state, identity_changed="identity_ref" in changes):
            raise refusal
        moved: Final = source.identity_ref != old.source.identity_ref
        # A rename or a new interval leaves the scan itself alone.
        if old.scan_id is not None and (moved or state != old.state):
            await tx.end(old, None)
        # What an old identity found says nothing about the new one.
        row: Final = await (
            await tx.db.execute(
                """
            UPDATE "LiteLLM_ResourceDiscoverySource" SET name=%s,interval_seconds=%s,identity_ref=%s,
            state=%s,revision=revision+1,sync_requested=CASE WHEN scan_id IS NULL THEN NULL ELSE sync_requested END,
            result=CASE WHEN %s THEN NULL ELSE result END,error=CASE WHEN %s THEN NULL ELSE error END,
            due=%s,crashes=0 WHERE source_id=%s RETURNING *
        """,
                (source.name, source.interval_seconds, source.identity_ref, state, moved, moved, tx.now, source_id),
            )
        ).fetchone()
        if row is None:
            raise Unavailable
        return source_health(tx, Record.from_row(row))


async def stop(store: Store, stopped: bool, actor: str) -> DiscoverySwitch:
    async with store.transaction(setup=True) as tx:
        if stopped == tx.switch.stopped:
            return tx.switch
        setting: Final = DiscoverySwitch(
            stopped=stopped,
            actor=actor,
            stopped_at=tx.now.isoformat() if stopped else None,
            resumed_at=None if stopped else tx.now.isoformat(),
        )
        await tx.db.execute(
            'UPDATE "LiteLLM_Config" SET param_value=%s WHERE param_name=%s', (Jsonb(setting.model_dump()), store.key)
        )
        if stopped:
            for record in tx.records:
                if record.scan_id is not None:
                    await tx.end(record, None)
            await tx.db.execute(
                """UPDATE "LiteLLM_ResourceDiscoverySource" SET sync_requested=NULL
              WHERE installation_id=%s AND resource_type='agent'""",
                (store.installation,),
            )
        else:
            # Every source is stale until its next success, which can otherwise be a week away.
            await tx.db.execute(
                """UPDATE "LiteLLM_ResourceDiscoverySource" SET due=%s
              WHERE installation_id=%s AND resource_type='agent' AND due>%s""",
                (tx.now, store.installation, tx.now),
            )
        return setting


async def sync(store: Store, source_id: UUID) -> datetime:
    async with store.transaction() as tx:
        record: Final = tx.get(source_id)
        queued: Final = record.model_copy(update={"sync_requested": record.sync_requested or tx.now})
        eligible: Final = Quotas.of(tx.switch, tx.records).eligible(queued)
        if eligible is None:
            raise Conflict("scanning_stopped" if tx.switch.stopped else "source_inactive")
        await tx.db.execute(
            'UPDATE "LiteLLM_ResourceDiscoverySource" SET sync_requested=%s WHERE source_id=%s',
            (queued.sync_requested, source_id),
        )
    return eligible
