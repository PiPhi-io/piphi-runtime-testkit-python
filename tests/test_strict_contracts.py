from __future__ import annotations

import pytest

from piphi_runtime_testkit_python import (
    assert_cross_contract,
    assert_config_sync_response,
    assert_entities_response,
    assert_event_payload,
    assert_telemetry_payload,
)


CAPABILITIES = {
    "connected": {"kind": "sensor", "unit": "bool"},
    "refresh": {"kind": "action"},
}
COMMANDS = {"refresh": {"timeout_ms": 5000}}
ENTITIES = {
    "entities": [{
        "id": "device-1",
        "name": "Device",
        "config_id": "cfg-1",
        "device_id": "device-1",
        "capabilities": ["connected", "refresh"],
        "available_commands": [{"id": "refresh", "args_schema": {}}],
    }],
    "capabilities": CAPABILITIES,
    "commands": COMMANDS,
}


def test_strict_entity_contract_checks_identity_ownership_and_references() -> None:
    assert_entities_response(ENTITIES, strict=True, expected_config_ids={"cfg-1"})

    duplicate = {**ENTITIES, "entities": [ENTITIES["entities"][0], ENTITIES["entities"][0]]}
    with pytest.raises(AssertionError, match="duplicate entity id"):
        assert_entities_response(duplicate, strict=True)

    unknown_capability = {
        **ENTITIES,
        "entities": [{**ENTITIES["entities"][0], "capabilities": ["missing"]}],
    }
    with pytest.raises(AssertionError, match="unknown capability"):
        assert_entities_response(unknown_capability, strict=True)


def test_strict_outbound_payload_contracts_validate_auth_time_metrics_units_and_secrets() -> None:
    headers = {
        "X-Container-Id": "runtime-1",
        "X-PiPhi-Integration-Token": "token-1",
    }
    assert_telemetry_payload(
        {
            "device_id": "device-1",
            "config_id": "cfg-1",
            "metrics": {"power": 12.5, "connected": True},
            "units": {"power": "W"},
            "timestamp": "2026-11-29T12:00:00Z",
        },
        headers=headers,
        secret_canary="do-not-leak",
    )
    assert_event_payload(
        {
            "event_id": "evt-1",
            "type": "runtime.config.applied",
            "ts": "2026-11-29T12:00:00Z",
            "integration_id": "test-integration",
            "config_id": "cfg-1",
            "container_id": "runtime-1",
            "device_id": "device-1",
            "severity": "info",
            "transport": "rest",
            "data": {},
        },
        headers=headers,
    )

    with pytest.raises(AssertionError, match="finite"):
        assert_telemetry_payload({
            "device_id": "device-1",
            "metrics": {"power": float("nan")},
            "units": {"power": "W"},
            "timestamp": "2026-11-29T12:00:00Z",
        }, headers=headers)

    with pytest.raises(AssertionError, match="secret canary"):
        assert_telemetry_payload({
            "device_id": "device-1",
            "metrics": {"debug": "do-not-leak"},
            "timestamp": "2026-11-29T12:00:00Z",
        }, headers=headers, secret_canary="do-not-leak")


def test_config_sync_response_checks_generation_active_and_deleted_configs() -> None:
    assert_config_sync_response(
        {
            "status": "synced",
            "generation": 8,
            "active_config_ids": ["cfg-2"],
            "removed": ["cfg-1"],
        },
        generation=8,
        active_config_ids={"cfg-2"},
        removed_config_ids={"cfg-1"},
    )


def test_cross_contract_requires_every_behavior_action_and_trigger_to_be_exercised() -> None:
    manifest = {
        "id": "test-integration",
        "capabilities": CAPABILITIES,
        "commands": COMMANDS,
        "entities": ENTITIES["entities"],
    }
    behaviors = {"devices": [{
        "id": "device",
        "capabilities": ["connected", "refresh"],
        "actions": [{"id": "refresh", "runtime": {"command": "refresh"}}],
        "triggers": [{"id": "configured", "runtime": {"event": "runtime.config.applied"}}],
        "conditions": [],
    }]}

    assert_cross_contract(
        manifest=manifest,
        runtime_entities=ENTITIES,
        behaviors=behaviors,
        exercised_commands={"refresh"},
        captured_event_types={"runtime.config.applied"},
    )

    with pytest.raises(AssertionError, match="advertised action.*refresh"):
        assert_cross_contract(
            manifest=manifest,
            runtime_entities=ENTITIES,
            behaviors=behaviors,
            exercised_commands=set(),
            captured_event_types={"runtime.config.applied"},
        )


def test_cross_contract_validates_shelly_condition_from_keyed_runtime_state_entries() -> None:
    capabilities = {"on": {"kind": "sensor", "unit": "bool"}}
    entities = {
        "entities": [{
            "id": "shelly-aabbccddeeff:switch:0",
            "name": "Switch 0",
            "config_id": "shelly-test",
            "device_id": "shelly-aabbccddeeff",
            "capabilities": ["on"],
            "available_commands": [],
        }],
        "capabilities": capabilities,
        "commands": {},
    }
    behaviors = {"devices": [{
        "id": "shelly_device",
        "capabilities": ["on"],
        "conditions": [{
            "id": "switch_is_on",
            "type": "boolean",
            "runtime": {"source": "state", "field": "on"},
        }],
    }]}
    state_response = {
        "entries": {"shelly-test": {
            "config_id": "shelly-test",
            "device_id": "shelly-aabbccddeeff",
            "latest_state": {
                "connected": True,
                "components": [{
                    "key": "switch:0",
                    "type": "switch",
                    "channel": 0,
                    "on": False,
                }],
            },
        }},
    }

    assert_cross_contract(
        manifest={"capabilities": capabilities, "commands": {}},
        runtime_entities=entities,
        behaviors=behaviors,
        exercised_commands=set(),
        captured_event_types=set(),
        telemetry_samples={"metrics": {"switch_0_power_w": 4.2}},
        state_samples=state_response,
    )

    with pytest.raises(AssertionError, match="representative state sample"):
        assert_cross_contract(
            manifest={"capabilities": capabilities, "commands": {}},
            runtime_entities=entities,
            behaviors=behaviors,
            exercised_commands=set(),
            captured_event_types=set(),
            state_samples={"entries": [{"latest_state": {"components": []}}]},
        )


def test_cross_contract_retains_telemetry_sample_compatibility() -> None:
    behaviors = {"devices": [{
        "id": "device",
        "capabilities": ["connected"],
        "conditions": [{
            "id": "is_connected",
            "type": "boolean",
            "runtime": {"source": "state", "field": "connected"},
        }],
    }]}

    assert_cross_contract(
        manifest={"capabilities": CAPABILITIES, "commands": COMMANDS},
        runtime_entities=ENTITIES,
        behaviors=behaviors,
        exercised_commands=set(),
        captured_event_types=set(),
        telemetry_samples={"metrics": {"connected": True}},
    )
