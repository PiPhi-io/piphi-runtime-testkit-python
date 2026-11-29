# Changelog

## 0.3.3 - 2026-11-29

Fixed:

- runtime state condition validation now accepts the canonical
  `entries.<config_id>.latest_state.components[]` response returned by
  `RuntimeStateService`, while preserving list-shaped `entries` compatibility

## 0.3.2 - 2026-11-29

Fixed:

- `assert_cross_contract()` can validate state-backed behavior conditions from
  representative runtime `/state` samples, including nested
  `entries[].latest_state.components[]`, without requiring component state to
  be duplicated in flat telemetry
- existing `telemetry_samples` validation remains supported when
  `state_samples` is not supplied

## 0.3.1 - 2026-11-29

Fixed:

- `RuntimeHarness.state(refresh=True, request_id=...)` now sends the canonical
  `refresh_request_id` query parameter expected by `RuntimeStateService` and
  maintained PiPhi integrations; the Python method argument remains
  `request_id` for backward compatibility

## 0.3.0 - 2026-11-29

Added:

- ASGI-first `RuntimeHarness` with a shared HTTP transport seam and lifecycle methods for health, config, config sync, entities, state, commands, deconfigure, and restart
- readable basic, monitoring, actuator, restorable, and sidecar conformance profiles
- canonical command payload builders plus success, failure, ambiguous outcome, and replay assertions
- strict entity, telemetry, event, auth, timestamp, metric, unit, ownership, and secret-canary checks
- deterministic synchronous and asynchronous request, telemetry, event, and never-wait helpers
- programmable Mock Core response queues with headers, delays, malformed bodies, disconnects, and runtime-auth enforcement
- manifest/runtime/behavior/observed-output cross-contract validation

Changed:

- documented all existing public exports, including `assert_onboarding_declaration`
- preserved existing builders, fixtures, Mock Core setters, and assertion defaults for compatibility

## 0.1.0

Initial public release of the PiPhi Python runtime testkit.

Added:

- pytest plugin registration for PiPhi runtime test fixtures
- mock Core server for capturing telemetry and event requests
- builder helpers for runtime headers, `/config`, and `/config/sync` payloads
- assertion helpers for telemetry, events, and entities responses
- end-to-end FastAPI example coverage for realistic runtime flows
