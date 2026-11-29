from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Condition, Event, Thread
from typing import Any


TELEMETRY_PATH = "/api/v2/integrations/telemetry"
EVENT_PATH = "/api/v2/events/ingest"
RUNTIME_CONFIG_FETCH_PATH = "/api/v2/integrations/config/fetch/all/by/container/internal"


@dataclass(slots=True)
class CapturedRequest:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes
    json_body: Any
    authorized: bool | None = None


@dataclass(frozen=True, slots=True)
class MockCoreResponse:
    status_code: int = 200
    json_body: Any = None
    raw_body: bytes | None = None
    headers: Mapping[str, str] | None = None
    delay: float = 0.0
    disconnect: bool = False


class _RequestStore:
    def __init__(self) -> None:
        self.condition = Condition()
        self.telemetry_requests: list[CapturedRequest] = []
        self.event_requests: list[CapturedRequest] = []
        self.runtime_config_requests: list[CapturedRequest] = []
        self.all_requests: list[CapturedRequest] = []
        self.queues: dict[str, deque[MockCoreResponse]] = {
            TELEMETRY_PATH: deque(),
            EVENT_PATH: deque(),
            RUNTIME_CONFIG_FETCH_PATH: deque(),
        }
        self.telemetry_status = 200
        self.event_status = 200
        self.runtime_config_status = 200
        self.telemetry_json: Any = {"ok": True}
        self.event_json: Any = {"ok": True}
        self.runtime_config_json: Any = []
        self.expected_container_id: str | None = None
        self.expected_internal_token: str | None = None

    def reset(self) -> None:
        with self.condition:
            self.telemetry_requests.clear()
            self.event_requests.clear()
            self.runtime_config_requests.clear()
            self.all_requests.clear()
            for queue in self.queues.values():
                queue.clear()
            self.telemetry_status = 200
            self.event_status = 200
            self.runtime_config_status = 200
            self.telemetry_json = {"ok": True}
            self.event_json = {"ok": True}
            self.runtime_config_json = []
            self.expected_container_id = None
            self.expected_internal_token = None

    def capture(self, item: CapturedRequest, destination: list[CapturedRequest]) -> None:
        with self.condition:
            destination.append(item)
            self.all_requests.append(item)
            self.condition.notify_all()

    def authorized(self, headers: Mapping[str, str]) -> bool:
        lowered = {key.lower(): value for key, value in headers.items()}
        return (
            (self.expected_container_id is None or lowered.get("x-container-id") == self.expected_container_id)
            and (
                self.expected_internal_token is None
                or lowered.get("x-piphi-integration-token") == self.expected_internal_token
            )
        )

    def next_response(self, path: str, fallback: MockCoreResponse) -> MockCoreResponse:
        with self.condition:
            return self.queues[path].popleft() if self.queues[path] else fallback


class _MockCoreRequestHandler(BaseHTTPRequestHandler):
    store: _RequestStore

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        item = CapturedRequest(
            method="GET",
            path=self.path,
            headers=dict(self.headers.items()),
            body=b"",
            json_body=None,
            authorized=self.store.authorized(self.headers),
        )
        if path != RUNTIME_CONFIG_FETCH_PATH:
            self._send_json(404, {"ok": False, "detail": "unknown path"})
            return
        self.store.capture(item, self.store.runtime_config_requests)
        if not item.authorized:
            self._send_json(401, {"ok": False, "detail": "unauthorized"})
            return
        self._send_response(self.store.next_response(
            path,
            MockCoreResponse(
                status_code=self.store.runtime_config_status,
                json_body=self.store.runtime_config_json,
            ),
        ))

    def do_POST(self) -> None:  # noqa: N802
        content_length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(content_length)
        try:
            parsed_json = json.loads(body.decode("utf-8")) if body else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed_json = None
        item = CapturedRequest(
            method="POST",
            path=self.path,
            headers=dict(self.headers.items()),
            body=body,
            json_body=parsed_json,
            authorized=self.store.authorized(self.headers),
        )
        routes = {
            TELEMETRY_PATH: (
                self.store.telemetry_requests,
                MockCoreResponse(status_code=self.store.telemetry_status, json_body=self.store.telemetry_json),
            ),
            EVENT_PATH: (
                self.store.event_requests,
                MockCoreResponse(status_code=self.store.event_status, json_body=self.store.event_json),
            ),
        }
        route = routes.get(self.path)
        if route is None:
            self._send_json(404, {"ok": False, "detail": "unknown path"})
            return
        self.store.capture(item, route[0])
        if not item.authorized:
            self._send_json(401, {"ok": False, "detail": "unauthorized"})
            return
        self._send_response(self.store.next_response(self.path, route[1]))

    def log_message(self, format: str, *args: object) -> None:  # noqa: A003
        return None

    def _send_json(self, status_code: int, payload: Any) -> None:
        self._send_response(MockCoreResponse(status_code=status_code, json_body=payload))

    def _send_response(self, response: MockCoreResponse) -> None:
        if response.delay > 0:
            Event().wait(response.delay)
        if response.disconnect:
            self.close_connection = True
            return
        data = response.raw_body
        if data is None:
            data = json.dumps(response.json_body).encode("utf-8")
        self.send_response(response.status_code)
        headers = dict(response.headers or {})
        if not any(key.lower() == "content-type" for key in headers):
            headers["Content-Type"] = "application/json"
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class MockCoreServer:
    """Local Core adapter with deterministic capture and programmable responses."""

    def __init__(self) -> None:
        self._store = _RequestStore()
        handler = type(
            "IsolatedMockCoreRequestHandler",
            (_MockCoreRequestHandler,),
            {"store": self._store},
        )
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._thread = Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def host(self) -> str:
        return "127.0.0.1"

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def telemetry_url(self) -> str:
        return f"{self.base_url}{TELEMETRY_PATH}"

    @property
    def event_url(self) -> str:
        return f"{self.base_url}{EVENT_PATH}"

    @property
    def telemetry_requests(self) -> list[CapturedRequest]:
        return self._store.telemetry_requests

    @property
    def event_requests(self) -> list[CapturedRequest]:
        return self._store.event_requests

    @property
    def runtime_config_requests(self) -> list[CapturedRequest]:
        return self._store.runtime_config_requests

    def set_telemetry_response(self, *, status_code: int = 200, json_body: Any = None) -> None:
        self._store.telemetry_status = status_code
        self._store.telemetry_json = {"ok": status_code < 400} if json_body is None else json_body

    def set_event_response(self, *, status_code: int = 200, json_body: Any = None) -> None:
        self._store.event_status = status_code
        self._store.event_json = {"ok": status_code < 400} if json_body is None else json_body

    def set_runtime_config_response(self, *, status_code: int = 200, json_body: Any = None) -> None:
        self._store.runtime_config_status = status_code
        self._store.runtime_config_json = [] if json_body is None else json_body

    def set_runtime_config_rows(self, rows: list[dict[str, Any]]) -> None:
        self.set_runtime_config_response(status_code=200, json_body=rows)

    def expect_runtime_auth(self, *, container_id: str, internal_token: str) -> None:
        self._store.expected_container_id = container_id
        self._store.expected_internal_token = internal_token

    def _queue_response(self, path: str, **values: Any) -> None:
        status_code = int(values.pop("status_code", 200))
        raw_body = values.get("raw_body")
        if values.get("json_body") is None and raw_body is None:
            values["json_body"] = {"ok": status_code < 400}
        with self._store.condition:
            self._store.queues[path].append(MockCoreResponse(status_code=status_code, **values))

    def queue_telemetry_response(self, **values: Any) -> None:
        self._queue_response(TELEMETRY_PATH, **values)

    def queue_event_response(self, **values: Any) -> None:
        self._queue_response(EVENT_PATH, **values)

    def queue_runtime_config_response(self, **values: Any) -> None:
        self._queue_response(RUNTIME_CONFIG_FETCH_PATH, **values)

    def reset(self) -> None:
        self._store.reset()

    def captured_telemetry_device_ids(self) -> list[Any]:
        return [
            item.json_body.get("device_id", item.json_body.get("deviceId"))
            for item in self.telemetry_requests
            if isinstance(item.json_body, dict)
        ]

    def wait_for_request(
        self,
        *,
        path: str | None = None,
        method: str | None = None,
        authorized: bool | None = None,
        predicate: Callable[[CapturedRequest], bool] | None = None,
        timeout: float = 2.0,
    ) -> CapturedRequest:
        def matches(item: CapturedRequest) -> bool:
            return (
                (path is None or item.path.split("?", 1)[0] == path)
                and (method is None or item.method == method.upper())
                and (authorized is None or item.authorized is authorized)
                and (predicate is None or predicate(item))
            )

        with self._store.condition:
            found = self._store.condition.wait_for(
                lambda: next((item for item in self._store.all_requests if matches(item)), None),
                timeout=timeout,
            )
            if not found:
                raise AssertionError(f"Timed out waiting for request path={path!r} method={method!r}.")
            return next(item for item in self._store.all_requests if matches(item))

    def _wait_for_many(
        self,
        requests: list[CapturedRequest],
        predicate: Callable[[CapturedRequest], bool],
        *,
        count: int,
        timeout: float,
        label: str,
    ) -> list[CapturedRequest]:
        with self._store.condition:
            if not self._store.condition.wait_for(
                lambda: len([item for item in requests if predicate(item)]) >= count,
                timeout=timeout,
            ):
                raise AssertionError(f"Timed out waiting for {count} {label} request(s).")
            return [item for item in requests if predicate(item)][:count]

    def wait_for_telemetry(self, *, device_id: str | None = None, count: int = 1, timeout: float = 2.0) -> list[CapturedRequest]:
        return self._wait_for_many(
            self.telemetry_requests,
            lambda item: device_id is None or (
                isinstance(item.json_body, dict)
                and (item.json_body.get("device_id") or item.json_body.get("deviceId")) == device_id
            ),
            count=count,
            timeout=timeout,
            label="telemetry",
        )

    def wait_for_event(self, *, event_type: str | None = None, count: int = 1, timeout: float = 2.0) -> list[CapturedRequest]:
        return self._wait_for_many(
            self.event_requests,
            lambda item: event_type is None or (
                isinstance(item.json_body, dict)
                and (item.json_body.get("type") or item.json_body.get("event_type")) == event_type
            ),
            count=count,
            timeout=timeout,
            label="event",
        )

    def assert_never_request(
        self,
        *,
        path: str,
        duration: float = 0.1,
        predicate: Callable[[CapturedRequest], bool] | None = None,
    ) -> None:
        with self._store.condition:
            matched = self._store.condition.wait_for(
                lambda: any(
                    item.path.split("?", 1)[0] == path and (predicate is None or predicate(item))
                    for item in self._store.all_requests
                ),
                timeout=duration,
            )
        if matched:
            raise AssertionError(f"Expected no request to {path!r} for {duration:.3f}s, but one was captured.")

    def assert_never_telemetry(self, *, device_id: str | None = None, duration: float = 0.1) -> None:
        self.assert_never_request(
            path=TELEMETRY_PATH,
            duration=duration,
            predicate=lambda item: device_id is None or (
                isinstance(item.json_body, dict)
                and (item.json_body.get("device_id") or item.json_body.get("deviceId")) == device_id
            ),
        )

    def assert_never_event(self, *, event_type: str | None = None, duration: float = 0.1) -> None:
        self.assert_never_request(
            path=EVENT_PATH,
            duration=duration,
            predicate=lambda item: event_type is None or (
                isinstance(item.json_body, dict)
                and (item.json_body.get("type") or item.json_body.get("event_type")) == event_type
            ),
        )

    def shutdown(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)

    def assert_telemetry_sent(self, *, device_id: str | None = None, config_id: str | None = None) -> CapturedRequest:
        from .assertions import assert_telemetry_sent

        return assert_telemetry_sent(self, device_id=device_id, config_id=config_id)

    def assert_event_sent(
        self,
        *,
        device_id: str | None = None,
        config_id: str | None = None,
        event_type: str | None = None,
    ) -> CapturedRequest:
        from .assertions import assert_event_sent

        return assert_event_sent(self, device_id=device_id, config_id=config_id, event_type=event_type)

    def assert_behavior_conditions_match_telemetry(
        self,
        behaviors: Mapping[str, Any],
        *,
        dynamic_condition_ids: Iterable[str] = (),
    ) -> None:
        from .behavior_contract import assert_behavior_conditions_match_telemetry

        assert_behavior_conditions_match_telemetry(
            behaviors,
            [item.json_body for item in self.telemetry_requests if isinstance(item.json_body, dict)],
            dynamic_condition_ids=dynamic_condition_ids,
        )
