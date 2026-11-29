# Conformance harness API

## RuntimeHarness

`RuntimeHarness` is the primary runtime seam. Use `for_asgi(app_or_factory)` for
in-process FastAPI/Starlette tests and `for_http(base_url)` for a running process.
Both adapters expose the same asynchronous methods:

- `health()`
- `configure(payload)`
- `sync(snapshot)`
- `entities()`
- `state(refresh=False, request_id=None)`
- `command(CommandPayload | mapping)`
- `deconfigure(config_id)`
- `restart()`
- `run_profile(profile, ...)`

Responses are `RuntimeResponse` values with `status_code`, parsed `json`, raw
`body`, and `headers`. A factory passed to `for_asgi` is called again after
`restart()`, which makes process-local state loss and durable rehydration visible.
FastAPI/Starlette lifespan startup and shutdown run around each app instance.
For black-box mode, pass `restart=` to `for_http` as the process/container
restart callback; scenarios remain transport-neutral.

`state(refresh=True, request_id="refresh-1")` keeps the concise Python argument
name but sends Core's canonical query string:
`?refresh=true&refresh_request_id=refresh-1`.

## Conformance profiles

`ConformanceProfile` contains `basic`, `monitoring`, `actuator`, `restorable`,
and `sidecar`. `run_profile` returns a `ConformanceReport`; inspect each named
`ConformanceCheck` or call `report.assert_passed()` for a readable aggregate
failure.

## Commands

`build_command_payload` returns a `CommandPayload` containing the canonical body
and matching `X-PiPhi-Command-Id`, `X-PiPhi-Correlation-Id`, and
`X-PiPhi-Idempotency-Key` headers.

Use:

- `assert_command_success`
- `assert_command_failure(retryable=..., unknown_outcome=...)`
- `assert_command_replay(first, replay)`

`RuntimeHarness.assert_command_rejected(...)` covers wrong-target,
wrong-capability, and unsupported-command probes.
`command_replay(...)` exercises process-local replay, while
`command_restart_replay(...)` restarts an app factory between calls to prove a
durable ledger. Use `assert_command_failure(..., unknown_outcome=True)` for
read/write timeout cases where the side effect may have reached the device.

The replay assertion requires an explicit `replayed`, `deduplicated`, or
`status="replayed"` acknowledgement and the original result.

## Strict contracts

- `assert_entities_response(..., strict=True, expected_config_ids=...)`
- `assert_telemetry_payload(payload, headers=..., secret_canary=...)`
- `assert_event_payload(payload, headers=..., secret_canary=...)`
- `assert_cross_contract(...)`
- `assert_behavior_conditions_match_state(...)`
- `assert_behavior_conditions_match_telemetry(...)`
- `assert_onboarding_declaration(...)`

Strict entity checks enforce unique identities, config ownership, and capability
and command references. Outbound checks enforce canonical auth headers,
timezone-aware timestamps, finite scalar metrics, valid units, event enums, and
secret-canary absence. Cross-contract checks compare manifest declarations,
live runtime entities, behavior actions/triggers, exercised commands, and
captured event types.
When behaviors advertise state-backed conditions, prefer representative
`state_samples`; legacy callers may continue passing `telemetry_samples`.
Runtime state may contain either keyed `entries.<config_id>` objects (the
canonical `RuntimeStateService` response) or list-shaped `entries`.
Parameter-driven conditions must be named in `dynamic_condition_ids` rather
than silently skipped.

## Mock Core and deterministic waits

Existing `set_*_response` methods remain supported. Queue route-specific
responses with:

- `queue_telemetry_response(...)`
- `queue_event_response(...)`
- `queue_runtime_config_response(...)`

Each queued response accepts `status_code`, `json_body`, `raw_body`, `headers`,
`delay`, and `disconnect`. `expect_runtime_auth(...)` enforces the two canonical
runtime headers before a queued response is consumed.

Thread-safe synchronous methods are available on `MockCoreServer`. Async tests
can import `wait_for_request`, `wait_for_telemetry`, `wait_for_event`,
`assert_never_request`, `assert_never_telemetry`, and `assert_never_event`.
These wait on request notifications instead of using test-owned sleeps.

## Compatibility

All 0.2.x top-level builders and assertions remain available. Strict behavior is
opt-in on `assert_entities_response`, and single-response Mock Core setters keep
their previous last-response behavior when queues are empty. The ASGI/HTTP
adapter requires the optional `asgi` extra.

## Shelly migration

Replace route-by-route setup and polling with one harness while keeping focused
vendor assertions:

```python
from piphi_runtime_testkit_python import (
    ConformanceProfile,
    RuntimeHarness,
    build_command_payload,
    build_config_payload,
)

config = build_config_payload(
    config_id="shelly-kitchen",
    container_id="runtime-1",
    integration_id="piphi-network-shelly",
    extra={"host": "192.0.2.10", "alias": "Kitchen"},
)
refresh = build_command_payload(
    command="refresh",
    config_id="shelly-kitchen",
    device_id="shelly-kitchen",
)
harness = RuntimeHarness.for_asgi(
    app,
    headers={
        "X-Container-Id": "runtime-1",
        "X-PiPhi-Integration-Token": "test-token",
    },
)
async with harness:
    report = await harness.run_profile(
        ConformanceProfile.ACTUATOR,
        config=config,
        command=refresh,
    )
report.assert_passed()
```

For Shelly restart coverage, pass `create_app` rather than the app instance,
use the `restorable` profile with `build_config_snapshot(...)`, and keep its
SQLite command ledger in a temporary persistent path shared by both app
instances. Existing `mock_core.assert_*_sent` calls remain compatible; polling
loops can be replaced directly with `await wait_for_telemetry(...)` and
`await wait_for_event(...)`.

State-backed behavior conditions should be checked against the runtime state
that actually carries them, rather than duplicating component fields in flat
telemetry. `assert_cross_contract` accepts a complete `/state` response and
understands both `entries.<config_id>.latest_state.components[]` and the
legacy `entries[].latest_state.components[]` shape:

```python
state_response = await harness.state()
assert_cross_contract(
    manifest=manifest,
    runtime_entities=entities_response.json,
    behaviors=behaviors,
    exercised_commands={"refresh", "set_switch"},
    captured_event_types={"runtime.config.applied", "shelly.input.event"},
    telemetry_samples=mock_core.telemetry_payloads,  # remains compatible
    state_samples=state_response.json,
)
```

For Shelly, remove `dynamic_condition_ids={"switch_is_on"}` when adding
`state_samples=state_response.json`. The `switch_is_on` condition is then
validated honestly from each nested component's `on` field. The standalone
`assert_behavior_conditions_match_state(behaviors, state_samples)` assertion
is available for focused behavior-contract tests.
