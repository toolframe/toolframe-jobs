"""Public declaration guarantees independent from installed Core admission."""

import asyncio
import json
import sys
from importlib.metadata import distribution
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator, ValidationError
from toolframe_sdk import MAX_FRAME_BYTES

from toolframe_jobs.plugin import SERVICE_NAME, plugin


def test_public_cancel_schema_rejects_job_content_and_credentials():
    schema = plugin.services[SERVICE_NAME].methods["request_cancel"].output_schema
    validator = Draft202012Validator(schema)
    response = {"id": "a" * 32, "status": "running", "cancel_requested": True}
    validator.validate(response)
    assert set(schema["properties"]) == set(response)
    for field in (
        "payload",
        "checkpoint",
        "progress",
        "result",
        "error",
        "attempt_token",
        "lease_owner",
    ):
        with pytest.raises(ValidationError):
            validator.validate({**response, field: "private"})
    for field in response:
        with pytest.raises(ValidationError):
            validator.validate(
                {key: value for key, value in response.items() if key != field}
            )


def test_scoped_methods_never_publish_anonymous_mutation_or_internal_api():
    methods = plugin.services[SERVICE_NAME].methods
    assert all(not method.public_api for method in methods.values())
    assert methods["request_cancel"].required_scopes == ("jobs.cancel",)
    assert not methods["request_cancel"].read_only
    for name in ("get_job", "list_jobs"):
        assert methods[name].required_scopes == ("jobs.read",)
        assert methods[name].read_only
    for name in (
        "enqueue",
        "claim",
        "heartbeat",
        "save_checkpoint",
        "complete",
        "fail",
        "acknowledge_cancel",
    ):
        assert methods[name].audience == "internal"
        assert not methods[name].required_scopes
        assert methods[name].input_schema["additionalProperties"] is False


def test_only_read_methods_publish_mcp_and_all_assets_are_packaged():
    tools = [resource for resource in plugin.resources if resource.kind == "mcp.tool"]
    assert {resource.data["method"] for resource in tools} == {"list_jobs", "get_job"}
    for resource in tools:
        assert plugin.services[SERVICE_NAME].methods[resource.data["method"]].read_only
    assert files("toolframe_jobs").joinpath("docs/usage.md").is_file()
    assert plugin.store.revision == "v1"
    assert "DOUBLE PRECISION" in plugin.store.migrations[0].dialects["postgresql"]


async def test_installed_worker_describes_its_resources_and_exits_on_eof(tmp_path):
    (entry,) = distribution("toolframe-jobs").entry_points.select(
        group="toolframe.plugins", name="jobs"
    )
    worker = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "toolframe_sdk.worker",
        "--entrypoint",
        entry.value,
        cwd=tmp_path,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        limit=MAX_FRAME_BYTES,
    )
    try:
        async with asyncio.timeout(20):
            worker.stdin.write(
                b'{"jsonrpc":"2.0","id":"1","method":"runtime.describe","params":{}}\n'
            )
            await worker.stdin.drain()
            response = json.loads(await worker.stdout.readline())
            assert response["id"] == "1"
            assert response["result"]["definition"]["id"] == "jobs"
            assert response["result"]["documents"]["usage"] == (
                files("toolframe_jobs")
                .joinpath("docs/usage.md")
                .read_text(encoding="utf-8")
            )
            worker.stdin.close()
            assert await worker.wait() == 0
    finally:
        if worker.returncode is None:
            worker.kill()
            await worker.wait()
