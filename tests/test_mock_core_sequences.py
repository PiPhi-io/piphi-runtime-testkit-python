from __future__ import annotations

import json
from urllib import error, request

import pytest

from piphi_runtime_testkit_python import build_runtime_headers, wait_for_telemetry
from piphi_runtime_testkit_python.mock_core import TELEMETRY_PATH


def _post(mock_core, *, headers: dict[str, str] | None = None):
    body = json.dumps({"device_id": "sensor-1", "metrics": {"power": 3.2}}).encode()
    req = request.Request(
        f"{mock_core.base_url}{TELEMETRY_PATH}",
        data=body,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    return request.urlopen(req, timeout=1)  # noqa: S310


def test_mock_core_uses_programmed_response_sequence_and_wait_helpers(mock_core) -> None:
    mock_core.queue_telemetry_response(status_code=429, headers={"Retry-After": "1"})
    mock_core.queue_telemetry_response(status_code=200, json_body={"accepted": True})

    with pytest.raises(error.HTTPError) as first:
        _post(mock_core)
    assert first.value.code == 429
    assert first.value.headers["Retry-After"] == "1"

    with _post(mock_core) as second:
        assert json.loads(second.read()) == {"accepted": True}

    captured = mock_core.wait_for_telemetry(device_id="sensor-1", count=2, timeout=0.5)
    assert len(captured) == 2
    mock_core.assert_never_telemetry(device_id="sensor-2", duration=0.02)


def test_mock_core_can_return_malformed_json_and_enforce_runtime_auth(mock_core) -> None:
    mock_core.expect_runtime_auth(container_id="runtime-1", internal_token="secret")
    mock_core.queue_telemetry_response(status_code=200, raw_body=b"{not-json")

    with pytest.raises(error.HTTPError) as unauthorized:
        _post(mock_core)
    assert unauthorized.value.code == 401

    with _post(
        mock_core,
        headers=build_runtime_headers(container_id="runtime-1", internal_token="secret"),
    ) as response:
        assert response.read() == b"{not-json"

    captured = mock_core.wait_for_request(path=TELEMETRY_PATH, authorized=True, timeout=0.5)
    assert captured.authorized is True


@pytest.mark.asyncio
async def test_async_wait_helpers_do_not_block_the_event_loop(mock_core) -> None:
    async def post_in_thread() -> None:
        import asyncio

        await asyncio.to_thread(_post, mock_core)

    import asyncio

    task = asyncio.create_task(post_in_thread())
    captured = await wait_for_telemetry(mock_core, device_id="sensor-1", timeout=1)
    await task
    assert captured[0].json_body["device_id"] == "sensor-1"
