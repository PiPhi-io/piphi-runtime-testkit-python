from __future__ import annotations

import asyncio
from collections.abc import Callable

from .mock_core import CapturedRequest, MockCoreServer


async def wait_for_request(mock_core: MockCoreServer, **filters: object) -> CapturedRequest:
    """Asynchronously wait for a captured request without blocking the event loop."""

    return await asyncio.to_thread(mock_core.wait_for_request, **filters)


async def wait_for_telemetry(
    mock_core: MockCoreServer,
    *,
    device_id: str | None = None,
    count: int = 1,
    timeout: float = 2.0,
) -> list[CapturedRequest]:
    return await asyncio.to_thread(
        mock_core.wait_for_telemetry,
        device_id=device_id,
        count=count,
        timeout=timeout,
    )


async def wait_for_event(
    mock_core: MockCoreServer,
    *,
    event_type: str | None = None,
    count: int = 1,
    timeout: float = 2.0,
) -> list[CapturedRequest]:
    return await asyncio.to_thread(
        mock_core.wait_for_event,
        event_type=event_type,
        count=count,
        timeout=timeout,
    )


async def assert_never_request(
    mock_core: MockCoreServer,
    *,
    path: str,
    duration: float = 0.1,
    predicate: Callable[[CapturedRequest], bool] | None = None,
) -> None:
    await asyncio.to_thread(
        mock_core.assert_never_request,
        path=path,
        duration=duration,
        predicate=predicate,
    )


async def assert_never_telemetry(
    mock_core: MockCoreServer,
    *,
    device_id: str | None = None,
    duration: float = 0.1,
) -> None:
    await asyncio.to_thread(
        mock_core.assert_never_telemetry,
        device_id=device_id,
        duration=duration,
    )


async def assert_never_event(
    mock_core: MockCoreServer,
    *,
    event_type: str | None = None,
    duration: float = 0.1,
) -> None:
    await asyncio.to_thread(
        mock_core.assert_never_event,
        event_type=event_type,
        duration=duration,
    )
