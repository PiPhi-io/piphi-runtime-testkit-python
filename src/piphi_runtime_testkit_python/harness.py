from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import inspect
from enum import Enum
from typing import Any, Protocol

from .builders import CommandPayload
from .assertions import assert_command_replay


@dataclass(frozen=True, slots=True)
class RuntimeResponse:
    status_code: int
    json: Any
    body: bytes
    headers: Mapping[str, str]


class RuntimeTransport(Protocol):
    """Transport seam shared by in-process and black-box runtime adapters."""

    async def request(self, method: str, path: str, **kwargs: Any) -> RuntimeResponse: ...
    async def restart(self) -> None: ...
    async def close(self) -> None: ...


class HttpxRuntimeTransport:
    """HTTP adapter supporting ASGI in-process and network black-box modes."""

    def __init__(
        self,
        *,
        base_url: str = "http://testserver",
        app: Any = None,
        app_factory: Callable[[], Any] | None = None,
        restart_callback: Callable[[], Any] | None = None,
        timeout: float = 5.0,
    ) -> None:
        self.base_url = base_url
        self._app = app
        self._app_factory = app_factory
        self._restart_callback = restart_callback
        self.timeout = timeout
        self._client: Any = None
        self._lifespan: Any = None

    async def _get_client(self) -> Any:
        if self._client is None:
            try:
                import httpx
            except ImportError as exc:  # pragma: no cover - install guidance is the behavior.
                raise RuntimeError("RuntimeHarness HTTP adapters require the 'asgi' extra: pip install piphi-runtime-testkit-python[asgi]") from exc
            if self._app_factory is not None:
                self._app = self._app_factory()
            lifespan_context = getattr(getattr(self._app, "router", None), "lifespan_context", None)
            if callable(lifespan_context):
                self._lifespan = lifespan_context(self._app)
                await self._lifespan.__aenter__()
            transport = httpx.ASGITransport(app=self._app) if self._app is not None else None
            self._client = httpx.AsyncClient(
                transport=transport,
                base_url=self.base_url,
                timeout=self.timeout,
                follow_redirects=False,
            )
        return self._client

    async def request(self, method: str, path: str, **kwargs: Any) -> RuntimeResponse:
        response = await (await self._get_client()).request(method, path, **kwargs)
        try:
            payload = response.json()
        except ValueError:
            payload = None
        return RuntimeResponse(
            status_code=response.status_code,
            json=payload,
            body=response.content,
            headers=dict(response.headers),
        )

    async def restart(self) -> None:
        await self.close()
        if self._restart_callback is not None:
            value = self._restart_callback()
            if inspect.isawaitable(value):
                await value

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._lifespan is not None:
            await self._lifespan.__aexit__(None, None, None)
            self._lifespan = None


class ConformanceProfile(str, Enum):
    BASIC = "basic"
    MONITORING = "monitoring"
    ACTUATOR = "actuator"
    RESTORABLE = "restorable"
    SIDECAR = "sidecar"


@dataclass(frozen=True, slots=True)
class ConformanceCheck:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class ConformanceReport:
    profile: ConformanceProfile
    checks: tuple[ConformanceCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    def assert_passed(self) -> None:
        failures = [f"{check.name}: {check.detail}" for check in self.checks if not check.passed]
        if failures:
            raise AssertionError(
                f"{self.profile.value} conformance failed:\n- " + "\n- ".join(failures)
            )


class RuntimeHarness:
    """Small scenario interface for Core/runtime conformance tests."""

    def __init__(
        self,
        transport: RuntimeTransport,
        *,
        headers: Mapping[str, str] | None = None,
        endpoints: Mapping[str, str] | None = None,
    ) -> None:
        self.transport = transport
        self.headers = dict(headers or {})
        self.endpoints = {
            "health": "/health",
            "config": "/config",
            "config_sync": "/config/sync",
            "entities": "/entities",
            "state": "/state",
            "command": "/command",
            "deconfigure": "/deconfigure/{config_id}",
            **dict(endpoints or {}),
        }

    @classmethod
    def for_asgi(
        cls,
        app_or_factory: Any,
        *,
        headers: Mapping[str, str] | None = None,
        endpoints: Mapping[str, str] | None = None,
    ) -> RuntimeHarness:
        factory = app_or_factory if callable(app_or_factory) and not hasattr(app_or_factory, "router") else None
        app = None if factory is not None else app_or_factory
        return cls(
            HttpxRuntimeTransport(app=app, app_factory=factory),
            headers=headers,
            endpoints=endpoints,
        )

    @classmethod
    def for_http(
        cls,
        base_url: str,
        *,
        headers: Mapping[str, str] | None = None,
        endpoints: Mapping[str, str] | None = None,
        timeout: float = 5.0,
        restart: Callable[[], Any] | None = None,
    ) -> RuntimeHarness:
        return cls(
            HttpxRuntimeTransport(
                base_url=base_url,
                timeout=timeout,
                restart_callback=restart,
            ),
            headers=headers,
            endpoints=endpoints,
        )

    async def __aenter__(self) -> RuntimeHarness:
        return self

    async def __aexit__(self, *_args: Any) -> None:
        await self.close()

    async def request(self, method: str, path: str, *, authenticated: bool = True, **kwargs: Any) -> RuntimeResponse:
        headers = dict(kwargs.pop("headers", {}))
        if authenticated:
            headers = {**self.headers, **headers}
        return await self.transport.request(method, path, headers=headers, **kwargs)

    async def health(self) -> RuntimeResponse:
        return await self.request("GET", self.endpoints["health"])

    async def configure(self, payload: Mapping[str, Any], *, authenticated: bool = True) -> RuntimeResponse:
        return await self.request("POST", self.endpoints["config"], authenticated=authenticated, json=dict(payload))

    async def sync(self, snapshot: Mapping[str, Any]) -> RuntimeResponse:
        return await self.request("POST", self.endpoints["config_sync"], json=dict(snapshot))

    async def entities(self) -> RuntimeResponse:
        return await self.request("GET", self.endpoints["entities"])

    async def state(self, *, refresh: bool = False, request_id: str | None = None) -> RuntimeResponse:
        params: dict[str, Any] = {"refresh": "true"} if refresh else {}
        if request_id:
            params["refresh_request_id"] = request_id
        return await self.request("GET", self.endpoints["state"], params=params)

    async def command(self, payload: CommandPayload | Mapping[str, Any]) -> RuntimeResponse:
        if isinstance(payload, CommandPayload):
            return await self.request("POST", self.endpoints["command"], json=payload.json, headers=payload.headers)
        return await self.request("POST", self.endpoints["command"], json=dict(payload))

    async def command_replay(self, payload: CommandPayload | Mapping[str, Any]) -> tuple[RuntimeResponse, RuntimeResponse]:
        """Dispatch the exact same command twice and require explicit replay evidence."""

        first = await self.command(payload)
        replay = await self.command(payload)
        assert_command_replay(first.json, replay.json)
        return first, replay

    async def command_restart_replay(
        self,
        payload: CommandPayload | Mapping[str, Any],
    ) -> tuple[RuntimeResponse, RuntimeResponse]:
        """Require a command ledger to survive a runtime restart."""

        first = await self.command(payload)
        await self.restart()
        replay = await self.command(payload)
        assert_command_replay(first.json, replay.json)
        return first, replay

    async def assert_command_rejected(
        self,
        payload: CommandPayload | Mapping[str, Any],
        *,
        status_codes: set[int] | frozenset[int] = frozenset({400, 404, 409, 422}),
    ) -> RuntimeResponse:
        """Exercise wrong-target, wrong-capability, or unsupported-command cases."""

        response = await self.command(payload)
        if response.status_code not in status_codes:
            raise AssertionError(
                f"Expected command rejection HTTP {sorted(status_codes)!r}, but received HTTP {response.status_code}: {response.json!r}."
            )
        return response

    async def deconfigure(self, config_id: str) -> RuntimeResponse:
        path = self.endpoints["deconfigure"]
        if "{config_id}" in path:
            return await self.request("POST", path.format(config_id=config_id))
        return await self.request("POST", path, json={"config_id": config_id})

    async def restart(self) -> None:
        await self.transport.restart()

    async def close(self) -> None:
        await self.transport.close()

    async def run_profile(
        self,
        profile: ConformanceProfile | str,
        *,
        config: Mapping[str, Any] | None = None,
        snapshot: Mapping[str, Any] | None = None,
        command: CommandPayload | Mapping[str, Any] | None = None,
    ) -> ConformanceReport:
        selected = ConformanceProfile(profile)
        checks: list[ConformanceCheck] = []

        async def check(name: str, operation: Any, expected: set[int] = {200}) -> RuntimeResponse:
            try:
                response = await operation
                passed = response.status_code in expected
                detail = "passed" if passed else f"HTTP {response.status_code}: {response.json!r}"
            except Exception as exc:  # noqa: BLE001 - profile aggregates readable diagnostics.
                response = RuntimeResponse(0, None, b"", {})
                passed = False
                detail = f"{type(exc).__name__}: {exc}"
            checks.append(ConformanceCheck(name, passed, detail))
            return response

        await check("health", self.health())
        if selected is ConformanceProfile.SIDECAR:
            return ConformanceReport(selected, tuple(checks))
        if config is None:
            checks.append(ConformanceCheck("config", False, "profile requires a config payload"))
            return ConformanceReport(selected, tuple(checks))
        await check("auth", self.configure(config, authenticated=False), {401, 403})
        configured = await check("config", self.configure(config))
        await check("entities", self.entities())
        if selected in {ConformanceProfile.MONITORING, ConformanceProfile.ACTUATOR, ConformanceProfile.RESTORABLE}:
            await check("state", self.state())
        if selected is ConformanceProfile.ACTUATOR:
            if command is None:
                checks.append(ConformanceCheck("command", False, "actuator profile requires a command payload"))
            else:
                await check("command", self.command(command))
        if selected is ConformanceProfile.RESTORABLE:
            if snapshot is None:
                checks.append(ConformanceCheck("config_sync", False, "restorable profile requires a snapshot"))
            else:
                await check("config_sync", self.sync(snapshot))
                await self.restart()
                await check("restart_health", self.health())
                restarted_entities = await check("restart_entities", self.entities())
                config_id = str(config.get("config_id") or config.get("id") or "")
                restarted_ids = {
                    str(item.get("config_id") or item.get("configId") or "")
                    for item in (restarted_entities.json or {}).get("entities", [])
                    if isinstance(item, Mapping)
                }
                if restarted_entities.status_code == 200 and config_id not in restarted_ids:
                    checks.append(ConformanceCheck(
                        "restart_rehydration",
                        False,
                        f"config {config_id!r} was absent after restart",
                    ))
        config_id = str(config.get("config_id") or config.get("id") or "")
        if configured.status_code == 200 and config_id:
            await check("deconfigure", self.deconfigure(config_id))
        return ConformanceReport(selected, tuple(checks))
