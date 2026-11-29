from __future__ import annotations

import pytest

from piphi_runtime_testkit_python import (
    assert_command_failure,
    assert_command_replay,
    assert_command_success,
    build_command_payload,
)


def test_build_command_payload_uses_one_identity_across_body_and_headers() -> None:
    command = build_command_payload(
        command="set_switch",
        config_id="cfg-1",
        device_id="switch:0",
        capability_id="switch",
        args={"on": True},
        command_id="cmd-1",
        idempotency_key="idem-1",
    )

    assert command.json == {
        "contract_version": "automation.runtime.command.v1",
        "command_id": "cmd-1",
        "correlation_id": "cmd-1",
        "idempotency_key": "idem-1",
        "command": "set_switch",
        "capability_id": "switch",
        "config_id": "cfg-1",
        "device_id": "switch:0",
        "entity_id": None,
        "args": {"on": True},
        "params": {"on": True},
        "target": {"config_id": "cfg-1", "device_id": "switch:0"},
    }
    assert command.headers == {
        "X-PiPhi-Command-Id": "cmd-1",
        "X-PiPhi-Correlation-Id": "cmd-1",
        "X-PiPhi-Idempotency-Key": "idem-1",
    }


def test_command_result_assertions_distinguish_failure_and_unknown_outcomes() -> None:
    assert_command_success({"status": "success", "result": {"on": True}})
    assert_command_failure(
        {"status": "failed", "error": "offline", "retryable": True},
        retryable=True,
    )
    assert_command_failure(
        {
            "status": "failed",
            "error": "reply lost",
            "retryable": False,
            "metadata": {"delivery_status": "ambiguous"},
        },
        unknown_outcome=True,
    )

    with pytest.raises(AssertionError, match="unknown outcome"):
        assert_command_failure(
            {"status": "failed", "error": "offline", "retryable": True},
            unknown_outcome=True,
        )


def test_command_replay_assertion_requires_explicit_same_result_replay() -> None:
    first = {"status": "success", "result": {"on": True}, "replayed": False}
    replay = {"status": "success", "result": {"on": True}, "replayed": True}
    assert_command_replay(first, replay)

    with pytest.raises(AssertionError, match="explicitly acknowledge"):
        assert_command_replay(first, {"status": "success", "result": {"on": True}})
