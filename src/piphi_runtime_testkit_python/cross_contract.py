from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from typing import Any

from .assertions import assert_entities_response
from .behavior_contract import (
    assert_behavior_conditions_match_state,
    assert_behavior_conditions_match_telemetry,
)


def _mapping_keys(value: Any) -> set[str]:
    return {str(key) for key in value} if isinstance(value, Mapping) else set()


def assert_cross_contract(
    *,
    manifest: Mapping[str, Any],
    runtime_entities: Mapping[str, Any],
    behaviors: Mapping[str, Any],
    exercised_commands: Set[str],
    captured_event_types: Set[str],
    telemetry_samples: Iterable[Mapping[str, Any]] | Mapping[str, Any] | None = None,
    state_samples: Iterable[Mapping[str, Any]] | Mapping[str, Any] | None = None,
    dynamic_condition_ids: Set[str] = frozenset(),
) -> None:
    """Check manifest, runtime, behaviors, and observed execution as one contract.

    State samples take precedence for state-backed behavior conditions. Existing
    telemetry-only callers retain the legacy validation path.
    """

    assert_entities_response(runtime_entities, strict=True)
    manifest_capabilities = _mapping_keys(manifest.get("capabilities"))
    manifest_commands = _mapping_keys(manifest.get("commands"))
    runtime_capabilities = _mapping_keys(runtime_entities.get("capabilities"))
    runtime_commands = _mapping_keys(runtime_entities.get("commands"))
    issues: list[str] = []
    if manifest_capabilities != runtime_capabilities:
        issues.append(
            "manifest/runtime capabilities differ: "
            f"manifest={sorted(manifest_capabilities)!r} runtime={sorted(runtime_capabilities)!r}"
        )
    if manifest_commands != runtime_commands:
        issues.append(
            "manifest/runtime commands differ: "
            f"manifest={sorted(manifest_commands)!r} runtime={sorted(runtime_commands)!r}"
        )

    for device in behaviors.get("devices", []):
        if not isinstance(device, Mapping):
            continue
        for capability in device.get("capabilities", []):
            if capability not in runtime_capabilities:
                issues.append(f"behavior references unknown capability {capability!r}")
        for action in device.get("actions", []):
            runtime = action.get("runtime", {}) if isinstance(action, Mapping) else {}
            command = str(runtime.get("command") or "") if isinstance(runtime, Mapping) else ""
            if command not in runtime_commands:
                issues.append(f"behavior action references unknown command {command!r}")
            elif command not in exercised_commands:
                issues.append(f"advertised action {command!r} was not exercised")
        for trigger in device.get("triggers", []):
            runtime = trigger.get("runtime", {}) if isinstance(trigger, Mapping) else {}
            event_type = str(runtime.get("event") or "") if isinstance(runtime, Mapping) else ""
            if event_type and event_type not in captured_event_types:
                issues.append(f"advertised trigger {event_type!r} was not captured")
    has_conditions = any(
        isinstance(device, Mapping) and bool(device.get("conditions"))
        for device in behaviors.get("devices", [])
    )
    if has_conditions:
        if state_samples is not None:
            try:
                assert_behavior_conditions_match_state(
                    behaviors,
                    state_samples,
                    dynamic_condition_ids=dynamic_condition_ids,
                )
            except AssertionError as exc:
                issues.append(str(exc))
        elif telemetry_samples is not None:
            try:
                assert_behavior_conditions_match_telemetry(
                    behaviors,
                    telemetry_samples,
                    dynamic_condition_ids=dynamic_condition_ids,
                )
            except AssertionError as exc:
                issues.append(str(exc))
        else:
            issues.append(
                "behavior conditions were advertised but no state or telemetry samples were supplied"
            )
    if issues:
        raise AssertionError("Cross-contract conformance failed:\n- " + "\n- ".join(issues))
