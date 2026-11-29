from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class CommandPayload:
    """Canonical command request body and matching transport headers."""

    json: dict[str, Any]
    headers: dict[str, str]


def build_runtime_headers(
    *,
    container_id: str = "test-container",
    internal_token: str = "test-token",
    extra_headers: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build standard PiPhi runtime auth headers for tests."""

    headers = {
        "X-Container-Id": container_id,
        "X-PiPhi-Integration-Token": internal_token,
    }
    if extra_headers:
        headers.update(extra_headers)
    return headers


def build_command_payload(
    *,
    command: str,
    config_id: str | None = None,
    device_id: str | None = None,
    entity_id: str | None = None,
    capability_id: str | None = None,
    args: dict[str, Any] | None = None,
    command_id: str | None = None,
    correlation_id: str | None = None,
    idempotency_key: str | None = None,
    contract_version: str = "automation.runtime.command.v1",
) -> CommandPayload:
    """Build Core's canonical runtime command body and identity headers."""

    normalized_command = str(command or "").strip()
    if not normalized_command:
        raise ValueError("command cannot be empty")
    resolved_command_id = str(command_id or uuid4().hex)
    resolved_correlation_id = str(correlation_id or resolved_command_id)
    resolved_idempotency_key = str(idempotency_key or resolved_command_id)
    command_args = dict(args or {})
    payload = {
        "contract_version": contract_version,
        "command_id": resolved_command_id,
        "correlation_id": resolved_correlation_id,
        "idempotency_key": resolved_idempotency_key,
        "command": normalized_command,
        "capability_id": capability_id,
        "config_id": config_id,
        "device_id": device_id,
        "entity_id": entity_id,
        "args": command_args,
        "params": dict(command_args),
        "target": {"config_id": config_id, "device_id": device_id},
    }
    return CommandPayload(
        json=payload,
        headers={
            "X-PiPhi-Command-Id": resolved_command_id,
            "X-PiPhi-Correlation-Id": resolved_correlation_id,
            "X-PiPhi-Idempotency-Key": resolved_idempotency_key,
        },
    )


def build_config_payload(
    *,
    config_id: str = "config-1",
    device_id: str | None = None,
    container_id: str = "test-container",
    integration_id: str = "test-integration",
    include_core_config_id: bool = True,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a single config payload for `/config` tests."""

    payload: dict[str, Any] = {
        "id": config_id,
        "device_id": device_id or config_id,
        "container_id": container_id,
        "integration_id": integration_id,
    }
    if include_core_config_id:
        payload["config_id"] = config_id
    if extra:
        payload.update(extra)
    return payload


def build_config_snapshot(
    *,
    configs: list[dict[str, Any]] | None = None,
    container_id: str = "test-container",
    integration_id: str = "test-integration",
    generation: int = 1,
    deleted_config_ids: list[str] | None = None,
    config_hash: str | None = None,
    schema_version: int = 1,
    updated_at: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a snapshot payload for `/config/sync` style tests."""

    payload: dict[str, Any] = {
        "schema_version": schema_version,
        "container_id": container_id,
        "integration_id": integration_id,
        "generation": generation,
        "configs": configs or [],
        "deleted_config_ids": deleted_config_ids or [],
    }
    if config_hash is not None:
        payload["config_hash"] = config_hash
    if updated_at is not None:
        payload["updated_at"] = updated_at
    if extra:
        payload.update(extra)
    return payload


def build_core_config_row(
    *,
    config_data: dict[str, Any] | None = None,
    config_id: str = "config-1",
    container_id: str = "test-container",
    integration_id: str = "test-integration",
    generation: int = 1,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a Core database-shaped config row for startup rehydrate tests."""

    payload = build_config_payload(
        config_id=config_id,
        container_id=container_id,
        integration_id=integration_id,
        extra=config_data,
    )
    row: dict[str, Any] = {
        "id": config_id,
        "container_id": container_id,
        "integration_id": integration_id,
        "generation": generation,
        "config_data": payload,
    }
    if extra:
        row.update(extra)
    return row
