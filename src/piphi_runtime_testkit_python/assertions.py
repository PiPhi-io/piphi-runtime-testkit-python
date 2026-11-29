from __future__ import annotations

from datetime import datetime
import json
import math
from typing import Any

from .mock_core import CapturedRequest, MockCoreServer

ONBOARDING_MODES = frozenset({"manual", "discovery", "account", "service", "none"})


def assert_command_success(payload: Any, *, replayed: bool | None = None) -> dict[str, Any]:
    """Assert the runtime returned a successful command result envelope."""

    if not isinstance(payload, dict):
        raise AssertionError(f"Expected command result to be an object, but received {payload!r}.")
    status = payload.get("status")
    successful = status == "success" or payload.get("ok") is True
    if not successful:
        raise AssertionError(f"Expected a successful command result, but received {payload!r}.")
    if "result" in payload and not isinstance(payload["result"], dict):
        raise AssertionError("Expected command result.result to be an object.")
    if replayed is not None and payload.get("replayed", False) is not replayed:
        raise AssertionError(f"Expected command replayed={replayed!r}, but received {payload.get('replayed')!r}.")
    return payload


def assert_command_failure(
    payload: Any,
    *,
    retryable: bool | None = None,
    unknown_outcome: bool = False,
) -> dict[str, Any]:
    """Assert a typed command failure, optionally requiring ambiguous delivery."""

    if not isinstance(payload, dict):
        raise AssertionError(f"Expected command failure to be an object, but received {payload!r}.")
    failed = payload.get("status") == "failed" or payload.get("ok") is False
    if not failed:
        raise AssertionError(f"Expected a failed command result, but received {payload!r}.")
    if retryable is not None and payload.get("retryable", False) is not retryable:
        raise AssertionError(f"Expected command retryable={retryable!r}, but received {payload.get('retryable')!r}.")
    metadata = payload.get("metadata")
    ambiguous = (
        payload.get("confirmation_status") == "unknown"
        or isinstance(metadata, dict) and metadata.get("delivery_status") == "ambiguous"
    )
    if unknown_outcome and not ambiguous:
        raise AssertionError("Expected command failure to report an unknown outcome.")
    return payload


def assert_command_replay(first: Any, replay: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Assert same-key replay returns the original result with explicit evidence."""

    first_result = assert_command_success(first)
    replay_result = assert_command_success(replay)
    acknowledged = (
        replay_result.get("replayed") is True
        or replay_result.get("deduplicated") is True
        or replay_result.get("status") == "replayed"
    )
    if not acknowledged:
        raise AssertionError("Expected replayed command to explicitly acknowledge deduplication.")
    if first_result.get("result", {}) != replay_result.get("result", {}):
        raise AssertionError("Expected replayed command to return the original command result.")
    return first_result, replay_result


def assert_onboarding_declaration(manifest: Any) -> dict[str, str]:
    """Assert that a manifest uses the closed Core-owned onboarding contract."""

    if not isinstance(manifest, dict):
        raise AssertionError(f"Expected integration manifest to be an object, but received {manifest!r}.")
    onboarding = manifest.get("onboarding")
    if not isinstance(onboarding, dict):
        raise AssertionError(f"Expected manifest.onboarding to be an object, but received {onboarding!r}.")
    if set(onboarding) != {"mode"}:
        raise AssertionError("Expected manifest.onboarding to contain only the Core-owned mode declaration.")
    mode = onboarding.get("mode")
    if mode not in ONBOARDING_MODES:
        allowed = ", ".join(sorted(ONBOARDING_MODES))
        raise AssertionError(
            f"Expected manifest.onboarding.mode to be one of {allowed}, but received {mode!r}."
        )
    return onboarding


def _pick_alias(mapping: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in mapping:
            return mapping[name]
    return None


def _assert_string_list(value: Any, *, label: str) -> None:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise AssertionError(f"Expected {label} to be a list[str], but received {value!r}.")


def _assert_optional_string(mapping: dict[str, Any], *, names: tuple[str, ...], label: str) -> None:
    value = _pick_alias(mapping, *names)
    if value is not None and not isinstance(value, str):
        raise AssertionError(f"Expected {label} to be a string when provided, but received {value!r}.")


def _assert_optional_object(mapping: dict[str, Any], *, names: tuple[str, ...], label: str) -> dict[str, Any] | None:
    value = _pick_alias(mapping, *names)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise AssertionError(f"Expected {label} to be an object when provided, but received {value!r}.")
    return value


def _assert_entity_shape(entity: Any, *, index: int) -> dict[str, Any]:
    if not isinstance(entity, dict):
        raise AssertionError(f"Expected entities[{index}] to be an object, but received {entity!r}.")
    if not isinstance(entity.get("id"), str) or not entity["id"]:
        raise AssertionError(f"Expected entities[{index}].id to be a non-empty string, but received {entity.get('id')!r}.")
    if not isinstance(entity.get("name"), str) or not entity["name"]:
        raise AssertionError(
            f"Expected entities[{index}].name to be a non-empty string, but received {entity.get('name')!r}."
        )
    _assert_string_list(entity.get("capabilities"), label=f"entities[{index}].capabilities")
    _assert_optional_string(entity, names=("config_id", "configId"), label=f"entities[{index}].config_id")
    _assert_optional_string(entity, names=("device_id", "deviceId"), label=f"entities[{index}].device_id")
    _assert_optional_string(entity, names=("device_type", "deviceType"), label=f"entities[{index}].device_type")
    _assert_optional_string(entity, names=("device_class", "deviceClass"), label=f"entities[{index}].device_class")
    _assert_optional_string(entity, names=("entity_type", "entityType"), label=f"entities[{index}].entity_type")

    dashboard = _assert_optional_object(entity, names=("dashboard",), label=f"entities[{index}].dashboard")
    if dashboard is not None:
        allowed_widgets = _pick_alias(dashboard, "allowed_widgets", "allowedWidgets")
        if allowed_widgets is not None:
            _assert_string_list(allowed_widgets, label=f"entities[{index}].dashboard.allowed_widgets")
        recommended_widgets = _pick_alias(dashboard, "recommended_widgets", "recommendedWidgets")
        if recommended_widgets is not None:
            _assert_string_list(recommended_widgets, label=f"entities[{index}].dashboard.recommended_widgets")
        _assert_optional_string(
            dashboard,
            names=("default_widget", "defaultWidget"),
            label=f"entities[{index}].dashboard.default_widget",
        )
    return entity


def _assert_timestamp(value: Any, *, label: str) -> None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise AssertionError(f"Expected {label} to be a valid ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        raise AssertionError(f"Expected {label} to include a timezone.")


def _assert_runtime_auth(headers: Any) -> None:
    if not isinstance(headers, dict):
        raise AssertionError("Expected outbound request headers to be an object.")
    lowered = {str(key).lower(): str(value).strip() for key, value in headers.items()}
    for name in ("x-container-id", "x-piphi-integration-token"):
        if not lowered.get(name):
            raise AssertionError(f"Expected outbound request header {name} to be present and non-empty.")


def _assert_secret_canary_absent(value: Any, secret_canary: str | None) -> None:
    if secret_canary and secret_canary in json.dumps(value, sort_keys=True, default=str):
        raise AssertionError("Expected secret canary to be redacted from the public payload.")


def assert_telemetry_payload(
    payload: Any,
    *,
    headers: dict[str, str],
    secret_canary: str | None = None,
) -> dict[str, Any]:
    """Assert Core's canonical outbound telemetry contract."""

    if not isinstance(payload, dict):
        raise AssertionError("Expected telemetry payload to be an object.")
    if not isinstance(_pick_alias(payload, "device_id", "deviceId"), str):
        raise AssertionError("Expected telemetry device_id to be a string.")
    metrics = payload.get("metrics")
    if not isinstance(metrics, dict) or not metrics:
        raise AssertionError("Expected telemetry metrics to be a non-empty object.")
    for metric, value in metrics.items():
        if not isinstance(metric, str) or not metric.strip():
            raise AssertionError("Expected telemetry metric names to be non-empty strings.")
        if not isinstance(value, (bool, int, float, str)):
            raise AssertionError(f"Expected telemetry metric {metric!r} to be scalar.")
        if isinstance(value, float) and not math.isfinite(value):
            raise AssertionError(f"Expected telemetry metric {metric!r} to be finite.")
    units = payload.get("units", {})
    if not isinstance(units, dict):
        raise AssertionError("Expected telemetry units to be an object.")
    unknown_units = set(units) - set(metrics)
    if unknown_units:
        raise AssertionError(f"Expected telemetry units to reference metrics; unknown={sorted(unknown_units)!r}.")
    if any(not isinstance(value, str) or not value.strip() for value in units.values()):
        raise AssertionError("Expected telemetry units to be non-empty strings.")
    _assert_timestamp(payload.get("timestamp"), label="telemetry timestamp")
    _assert_runtime_auth(headers)
    _assert_secret_canary_absent(payload, secret_canary)
    return payload


def assert_event_payload(
    payload: Any,
    *,
    headers: dict[str, str],
    secret_canary: str | None = None,
) -> dict[str, Any]:
    """Assert Core's canonical outbound event contract."""

    if not isinstance(payload, dict):
        raise AssertionError("Expected event payload to be an object.")
    for field in ("event_id", "type"):
        if not isinstance(payload.get(field), str) or not payload[field].strip():
            raise AssertionError(f"Expected event {field} to be a non-empty string.")
    _assert_timestamp(payload.get("ts"), label="event ts")
    if payload.get("severity", "info") not in {"info", "warning", "error", "critical"}:
        raise AssertionError("Expected event severity to be info, warning, error, or critical.")
    if payload.get("transport", "rest") not in {"rest", "mqtt"}:
        raise AssertionError("Expected event transport to be rest or mqtt.")
    if not isinstance(payload.get("data", {}), dict):
        raise AssertionError("Expected event data to be an object.")
    _assert_runtime_auth(headers)
    _assert_secret_canary_absent(payload, secret_canary)
    return payload


def assert_config_sync_response(
    payload: Any,
    *,
    generation: int,
    active_config_ids: set[str] | None = None,
    removed_config_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Assert an accepted config snapshot echoes generation and reconciliation."""

    if not isinstance(payload, dict):
        raise AssertionError("Expected config-sync response to be an object.")
    if payload.get("status") not in {"synced", "stale_ignored"}:
        raise AssertionError(f"Expected config-sync status to be synced or stale_ignored, but received {payload.get('status')!r}.")
    if payload.get("generation") != generation:
        raise AssertionError(f"Expected config-sync generation {generation}, but received {payload.get('generation')!r}.")
    if active_config_ids is not None and set(payload.get("active_config_ids", [])) != active_config_ids:
        raise AssertionError(
            f"Expected active config ids {sorted(active_config_ids)!r}, but received {payload.get('active_config_ids')!r}."
        )
    if removed_config_ids is not None and set(payload.get("removed", [])) != removed_config_ids:
        raise AssertionError(
            f"Expected removed config ids {sorted(removed_config_ids)!r}, but received {payload.get('removed')!r}."
        )
    return payload


def _find_request(
    requests: list[CapturedRequest],
    *,
    device_id: str | None = None,
    config_id: str | None = None,
    event_type: str | None = None,
) -> CapturedRequest | None:
    for request in requests:
        body = request.json_body
        if body is None:
            continue
        body_event_type = body.get("event_type") if isinstance(body, dict) else None
        if body_event_type is None and isinstance(body, dict):
            body_event_type = body.get("type")
        if device_id is not None:
            if isinstance(body, dict) and _pick_alias(body, "device_id", "deviceId") != device_id:
                continue
        if config_id is not None:
            if isinstance(body, dict) and _pick_alias(body, "config_id", "configId") != config_id:
                continue
        if event_type is not None:
            if body_event_type != event_type:
                continue
        return request
    return None


def assert_telemetry_sent(
    mock_core: MockCoreServer,
    *,
    device_id: str | None = None,
    config_id: str | None = None,
) -> CapturedRequest:
    """Assert that at least one telemetry request was captured."""

    if not mock_core.telemetry_requests:
        raise AssertionError("Expected telemetry to be sent to mock Core, but no telemetry requests were captured.")

    if device_id is None and config_id is None:
        return mock_core.telemetry_requests[-1]

    request = _find_request(mock_core.telemetry_requests, device_id=device_id, config_id=config_id)
    if request is None:
        raise AssertionError(
            "Expected telemetry matching filters, but none were captured. "
            f"device_id={device_id!r} config_id={config_id!r} "
            f"captured_device_ids={mock_core.captured_telemetry_device_ids()!r}"
        )
    return request


def assert_event_sent(
    mock_core: MockCoreServer,
    *,
    device_id: str | None = None,
    config_id: str | None = None,
    event_type: str | None = None,
) -> CapturedRequest:
    """Assert that at least one event request was captured."""

    if not mock_core.event_requests:
        raise AssertionError("Expected an event to be sent to mock Core, but no event requests were captured.")

    if device_id is None and config_id is None and event_type is None:
        return mock_core.event_requests[-1]

    request = _find_request(
        mock_core.event_requests,
        device_id=device_id,
        config_id=config_id,
        event_type=event_type,
    )
    if request is None:
        raise AssertionError(
            "Expected event matching filters, but none were captured. "
            f"device_id={device_id!r} config_id={config_id!r} event_type={event_type!r}"
        )
    return request


def assert_entities_response(
    payload: Any,
    *,
    strict: bool = False,
    expected_config_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Assert that a runtime /entities payload matches the PiPhi contract."""

    if not isinstance(payload, dict):
        raise AssertionError(f"Expected /entities payload to be an object, but received {payload!r}.")

    entities = payload.get("entities")
    if not isinstance(entities, list):
        raise AssertionError(f"Expected /entities payload to include an entities list, but received {entities!r}.")

    for index, entity in enumerate(entities):
        _assert_entity_shape(entity, index=index)

    capabilities = payload.get("capabilities")
    if capabilities is not None and not isinstance(capabilities, dict):
        raise AssertionError(f"Expected /entities payload capabilities to be an object, but received {capabilities!r}.")

    commands = payload.get("commands")
    if commands is not None and not isinstance(commands, dict):
        raise AssertionError(f"Expected /entities payload commands to be an object, but received {commands!r}.")

    if strict:
        capability_ids = set(capabilities or {})
        command_ids = set(commands or {})
        entity_ids: set[str] = set()
        for index, entity in enumerate(entities):
            entity_id = entity["id"]
            if entity_id in entity_ids:
                raise AssertionError(f"Expected unique entity ids, but found duplicate entity id {entity_id!r}.")
            entity_ids.add(entity_id)
            for capability_id in entity["capabilities"]:
                if capability_id not in capability_ids:
                    raise AssertionError(
                        f"Expected entities[{index}] not to reference unknown capability {capability_id!r}."
                    )
            config_id = _pick_alias(entity, "config_id", "configId")
            if expected_config_ids is not None and config_id not in expected_config_ids:
                raise AssertionError(
                    f"Expected entities[{index}] to be owned by one of {sorted(expected_config_ids)!r}, but received {config_id!r}."
                )
            available = _pick_alias(
                entity,
                "available_commands",
                "availableCommands",
                "supported_commands",
                "supportedCommands",
            ) or []
            if not isinstance(available, list):
                raise AssertionError(f"Expected entities[{index}].available_commands to be a list.")
            for command in available:
                command_id = command if isinstance(command, str) else command.get("id") if isinstance(command, dict) else None
                if not command_id or command_id not in command_ids:
                    raise AssertionError(
                        f"Expected entities[{index}] to reference a known command, but {command_id!r} is unknown."
                    )
    return payload


def assert_state_refresh_response(
    payload: Any,
    *,
    request_id: str,
) -> dict[str, Any]:
    """Assert that ``/state?refresh=true`` proves an upstream state read."""

    if not isinstance(payload, dict):
        raise AssertionError(
            f"Expected refreshed /state payload to be an object, but received {payload!r}."
        )
    receipt = payload.get("refresh")
    if not isinstance(receipt, dict):
        raise AssertionError("Expected refreshed /state payload to include a refresh receipt.")
    if receipt.get("request_id") != request_id:
        raise AssertionError("Expected refresh receipt to echo the current refresh request id.")
    if receipt.get("performed") is not True or receipt.get("status") != "refreshed":
        raise AssertionError("Expected refresh receipt to confirm an upstream read.")
    source = receipt.get("source")
    if not isinstance(source, str) or not source.strip():
        raise AssertionError("Expected refresh receipt to name its upstream source.")
    observed_at = receipt.get("observed_at")
    try:
        parsed = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00"))
    except ValueError as exc:
        raise AssertionError(
            "Expected refresh receipt to include a valid observation timestamp."
        ) from exc
    if parsed.tzinfo is None:
        raise AssertionError(
            "Expected refresh observation timestamp to include a timezone."
        )
    return payload
