from __future__ import annotations

from fastapi import FastAPI, Header, HTTPException, Request
import pytest

from piphi_runtime_testkit_python import (
    ConformanceProfile,
    RuntimeHarness,
    build_command_payload,
    build_config_payload,
    build_config_snapshot,
)


def runtime_factory() -> FastAPI:
    app = FastAPI()
    configs: dict[str, dict] = {}
    generation = 0

    def authorize(container: str | None, token: str | None) -> None:
        if container != "runtime-1" or token != "secret":
            raise HTTPException(status_code=401)

    @app.get("/health")
    async def health():
        return {"status": "ok", "integration": {"id": "demo"}, "runtime": {"reported_generation": generation}}

    @app.post("/config")
    async def configure(payload: dict, x_container_id: str | None = Header(None), x_piphi_integration_token: str | None = Header(None)):
        authorize(x_container_id, x_piphi_integration_token)
        configs[payload["id"]] = payload
        return {"status": "configured", "config_id": payload["id"], "container_id": payload["container_id"]}

    @app.post("/config/sync")
    async def sync(payload: dict):
        nonlocal generation
        configs.clear()
        configs.update({item["id"]: item for item in payload["configs"]})
        generation = payload["generation"]
        return {"status": "synced", "container_id": payload["container_id"], "generation": generation, "active_config_ids": list(configs)}

    @app.get("/entities")
    async def entities():
        return {"entities": [{"id": key, "name": key, "config_id": key, "device_id": key, "capabilities": ["refresh"], "available_commands": ["refresh"]} for key in configs], "capabilities": {"refresh": {"kind": "action"}}, "commands": {"refresh": {}}}

    @app.get("/state")
    async def state(request: Request):
        return {"entries": configs, "query": dict(request.query_params)}

    @app.post("/command")
    async def command(payload: dict):
        if payload["device_id"] not in configs:
            raise HTTPException(status_code=404, detail="wrong target")
        return {"status": "success", "result": {"refreshed": True}, "replayed": False}

    @app.post("/deconfigure/{config_id}")
    async def deconfigure(config_id: str):
        return {"status": "deconfigured", "config_id": config_id, "removed": configs.pop(config_id, None) is not None}

    return app


@pytest.mark.asyncio
async def test_runtime_harness_exercises_asgi_lifecycle_and_restart() -> None:
    harness = RuntimeHarness.for_asgi(
        runtime_factory,
        headers={"X-Container-Id": "runtime-1", "X-PiPhi-Integration-Token": "secret"},
    )
    config = build_config_payload(config_id="device-1", container_id="runtime-1")
    snapshot = build_config_snapshot(configs=[config], container_id="runtime-1", generation=7)
    command = build_command_payload(command="refresh", config_id="device-1", device_id="device-1")

    async with harness:
        assert (await harness.health()).json["status"] == "ok"
        assert (await harness.configure(config)).json["status"] == "configured"
        assert (await harness.sync(snapshot)).json["generation"] == 7
        assert len((await harness.entities()).json["entities"]) == 1
        assert "device-1" in (await harness.state()).json["entries"]
        assert (await harness.command(command)).json["status"] == "success"
        await harness.restart()
        assert (await harness.entities()).json["entities"] == []


@pytest.mark.asyncio
async def test_state_maps_request_id_argument_to_canonical_refresh_request_id_query() -> None:
    harness = RuntimeHarness.for_asgi(runtime_factory)

    async with harness:
        response = await harness.state(refresh=True, request_id="refresh-123")

    assert response.json["query"] == {
        "refresh": "true",
        "refresh_request_id": "refresh-123",
    }


@pytest.mark.asyncio
async def test_profiles_return_readable_checks_instead_of_hiding_failures() -> None:
    config = build_config_payload(config_id="device-1", container_id="runtime-1")
    harness = RuntimeHarness.for_asgi(
        runtime_factory,
        headers={"X-Container-Id": "runtime-1", "X-PiPhi-Integration-Token": "wrong"},
    )
    async with harness:
        report = await harness.run_profile(ConformanceProfile.BASIC, config=config)

    assert report.passed is False
    assert any(check.name == "config" and "HTTP 401" in check.detail for check in report.checks)
    with pytest.raises(AssertionError, match="basic conformance failed") as failure:
        report.assert_passed()
    assert "config: HTTP 401" in str(failure.value)
