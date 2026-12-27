"""Build activities: the durable steps of the `BuildBotWorkflow`.

One activity per meaningful boundary (Rule 25): load the spec, generate code, validate it, build the
image, test it in the sandbox, publish the artifact, run the delivery container, and record each
checkpoint.

Every activity assumes it may run more than once and is therefore idempotent (Rule 18): code
generation is a pure function of the spec, `docker build` is idempotent by tag, the checkpoint
write is an upsert on `(build_id, step)`, and starting a container first removes the previous one
for the same bot.

The generated code is the **delivery bridge**: a small, dependency-light (httpx only) long-poll
process that

* receives updates from Telegram or Bale with the messenger Bot API,
* answers deterministic rules locally with zero round trips, and
* forwards everything else to the platform's agent pipeline through
  `POST {API_BASE}/connector/runs`, authenticated by the *connector token* carried only as an
  environment variable.

Secrets never end up inside generated files. Rules, instructions-to-platform wiring and the bot id
are data; the messenger token and the connector token arrive through the container environment.
This split is what makes a retried build byte-identical to its checkpoint while keeping the
credential out of the image.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from temporalio import activity

from app.activities.container import get
from app.domain.failures import FailureReason, ValidationFailure
from app.domain.ids import new_id
from app.infrastructure.logging_config import get_logger
from app.workflows.build_bot import BuildSpec, BuildStatus, BuildStep

logger = get_logger(__name__)

#: Terminal run statuses a bridge may observe, mirrored into the generated code below.
FORWARDED_TERMINAL_STATES = {"succeeded", "failed", "timed_out", "cancelled"}

#: Checkpoints live in their own table rather than in the run table: a build is a different
#: lifecycle from a run and must not be able to corrupt run events.
CHECKPOINT_TABLE = "build_checkpoints"


@activity.defn(name="load_build_spec")
async def load_build_spec(request: BuildSpec) -> dict[str, Any]:
    """Verify the bot version exists, then return the spec as plain data.

    Plain data (not a domain object) keeps the durable history trivially serialisable.
    """
    container = get()
    async with container.database.session() as session:
        from app.infrastructure.database.repositories.bot_repository import BotRepository

        version = await BotRepository(session).version(request.bot_version_id)
        if version is None or version.bot_id != request.bot_id:
            raise ValidationFailure(
                FailureReason.OUTPUT_CONSTRAINT,
                f"bot version {request.bot_version_id!r} not found for bot {request.bot_id!r}",
                details={"bot_id": request.bot_id, "bot_version_id": request.bot_version_id},
            )
    return request.model_dump(mode="json")


@activity.defn(name="generate_code")
async def generate_code(spec: dict[str, Any]) -> dict[str, Any]:
    """Produce the build context: `Dockerfile`, `entrypoint.py`, `requirements.txt`.

    Deterministic for a given spec (Rule 18): the same specification always yields byte-identical
    files, so a retried activity cannot produce a different build than the checkpoint recorded.
    """
    build_spec = BuildSpec.model_validate(spec)
    return {
        "dockerfile": _generate_dockerfile(build_spec),
        "entrypoint.py": _generate_entrypoint(build_spec),
        "requirements.txt": _generate_requirements(),
    }


@activity.defn(name="validate_code")
async def validate_code(payload: dict[str, Any]) -> dict[str, Any]:
    """Reject a build context that could never work, before spending a Docker build on it."""
    codegen = payload["codegen"]

    try:
        compile(codegen["entrypoint.py"], "entrypoint.py", "exec")
    except SyntaxError as exc:
        raise ValidationFailure(
            FailureReason.OUTPUT_SCHEMA,
            f"generated code has a syntax error on line {exc.lineno}: {exc.msg}",
            details={"file": "entrypoint.py", "line": exc.lineno},
        ) from exc

    if not any(line.startswith("FROM ") for line in codegen["dockerfile"].splitlines()):
        raise ValidationFailure(
            FailureReason.OUTPUT_CONSTRAINT,
            "generated Dockerfile has no FROM instruction",
            details={"file": "Dockerfile"},
        )

    # Blank lines and comments are legal in a requirements file; an entry with no package name is
    # not, and it would only fail much later inside the image build.
    for number, line in enumerate(codegen["requirements.txt"].splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not stripped.split(";")[0].strip():
            raise ValidationFailure(
                FailureReason.OUTPUT_CONSTRAINT,
                f"requirements.txt has an entry with no package name on line {number}",
                details={"file": "requirements.txt", "line": number},
            )

    # The bridge must actually contain a message loop; validating for `getUpdates` catches a
    # generation regression that would otherwise surface only at run time, on a live messenger.
    if "getUpdates" not in codegen["entrypoint.py"]:
        raise ValidationFailure(
            FailureReason.OUTPUT_CONSTRAINT,
            "generated entrypoint has no update loop (getUpdates missing)",
            details={"file": "entrypoint.py"},
        )

    return {"validated": True, "files": sorted(codegen)}


@activity.defn(name="docker_build")
async def docker_build(payload: dict[str, Any]) -> dict[str, Any]:
    """Build the image and return its tag, digest and size."""
    from app.infrastructure.docker.sandbox import build_image

    spec = BuildSpec.model_validate(payload["spec"])
    codegen = payload["codegen"]

    with TemporaryDirectory(prefix=f"build-{spec.build_id}-") as tmpdir:
        context = Path(tmpdir)
        for name in ("Dockerfile", "entrypoint.py", "requirements.txt"):
            (context / name).write_text(codegen[name], encoding="utf-8")
        result = await build_image(context, f"bot-{spec.bot_id}:{spec.build_id}")

    return {
        "image_tag": result.tag,
        "image_digest": result.digest,
        "size_bytes": result.size_bytes,
    }


@activity.defn(name="sandbox_test")
async def sandbox_test(payload: dict[str, Any]) -> dict[str, Any]:
    """Run the built image inside the locked-down sandbox and report whether it started.

    The command override starts the bridge in smoke mode (`--smoke`), which exits cleanly after
    printing readiness — the real loop holds an outbound connection and never exits, so it cannot
    double as a start test under `--network=none`.
    """
    from app.infrastructure.docker.sandbox import SandboxPolicy, run_sandbox_test

    container = get()
    result = await run_sandbox_test(
        payload["built"]["image_tag"],
        policy=SandboxPolicy.from_settings(container.settings),
        command=("--smoke",),
    )
    return {
        "passed": result.passed,
        "output": result.output,
        "duration_ms": result.duration_ms,
    }


@activity.defn(name="publish_artifact")
async def publish_artifact(payload: dict[str, Any]) -> dict[str, Any]:
    """Record the built image as an artifact.

    Idempotent by `(workspace_id, build_id)`: a retry overwrites the same row rather than publishing
    a second artifact for one build (Rule 18).
    """
    container = get()
    spec = BuildSpec.model_validate(payload["spec"])
    built = payload["built"]

    async with container.database.session() as session:
        from sqlalchemy import delete

        from app.infrastructure.database.tables import ArtifactRow, BotRow

        # One artifact per build: a retried publish replaces the previous record.
        await session.execute(
            delete(ArtifactRow).where(
                ArtifactRow.workspace_id == spec.workspace_id,
                ArtifactRow.build_id == spec.build_id,
            )
        )
        artifact = ArtifactRow(
            id=new_id("art"),
            workspace_id=spec.workspace_id,
            bot_id=spec.bot_id,
            build_id=spec.build_id,
            kind="docker_image",
            uri=built["image_tag"],
            checksum_sha256=built["image_digest"],
            metadata_json={
                "specification": spec.specification,
                "base_image": spec.base_image,
                "size_bytes": built["size_bytes"],
                "phase": spec.phase,
                "platform": spec.platform,
            },
            created_at=datetime.now(UTC),
        )
        session.add(artifact)
        if spec.phase == "prod":
            # The prod image exists from this moment; the delivery step after it is restart policy,
            # not new capability. Idempotent: a retry just re-stamps the same transition.
            bot_row = await session.get(BotRow, spec.bot_id)
            if bot_row is not None:
                bot_row.phase = "prod"
                bot_row.published_at = datetime.now(UTC)
        await session.flush()
        await session.refresh(artifact, ["id"])

    return {"artifact_id": artifact.id, **built}


@activity.defn(name="start_bot_container")
async def start_bot_container(payload: dict[str, Any]) -> dict[str, Any]:
    """Run the built image as the bot's *delivery container*.

    One dev container per bot, ever: the previous one (any build, any phase) is removed first, so a
    rebuild replaces the running bot immediately. Idempotent in the retry sense — the last
    successfully started container wins — and the stop activity is what keeps `--rm` and the TTL
    honest.

    Requires platform + token to be configured; a build without a platform is a contract failure
    (the API layer refuses to start one), which we treat as a validation failure here too.
    """
    from app.infrastructure.docker.sandbox import run_bot_container, stop_bot_containers

    container = get()
    spec = BuildSpec.model_validate(payload["spec"])

    if not spec.platform or not spec.bot_token:
        raise ValidationFailure(
            FailureReason.OUTPUT_CONSTRAINT,
            "the bot has no delivery platform or token configured; nothing to run",
            details={"bot_id": spec.bot_id, "platform": spec.platform},
        )

    # Replace whatever this bot was running before the new build takes over.
    replaced = await stop_bot_containers({"botbuilder.bot_id": spec.bot_id})

    settings = container.settings
    phase = spec.phase
    name = f"botbuilder-{phase}-{spec.bot_id}"
    labels = {
        "botbuilder.workspace_id": spec.workspace_id,
        "botbuilder.bot_id": spec.bot_id,
        "botbuilder.build_id": spec.build_id,
        "botbuilder.phase": phase,
        "botbuilder.platform": str(spec.platform),
    }
    env = {
        "BRIDGE_PLATFORM": str(spec.platform),
        "BRIDGE_BOT_TOKEN": spec.bot_token,
        "BRIDGE_API_BASE": spec.api_base or settings.connector_api_base,
        "BRIDGE_API_TOKEN": spec.connector_token,
    }
    container_id = await run_bot_container(
        payload["built"]["image_tag"],
        name=name,
        env=env,
        labels=labels,
        restart=phase == "prod",
    )
    logger.info(
        "bot container started",
        extra={"build_id": spec.build_id, "container_name": name, "replaced": replaced},
    )
    return {
        "container_id": container_id,
        "container_name": name,
        "phase": phase,
        "replaced_previous": replaced,
        "ttl_seconds": spec.dev_ttl_seconds if phase == "dev" else 0,
    }


@activity.defn(name="stop_bot_container")
async def stop_bot_container(spec: dict[str, Any]) -> dict[str, Any]:
    """Force-remove this bot's delivery container. Idempotent: zero containers is a success."""
    from app.infrastructure.docker.sandbox import stop_bot_containers

    build_spec = BuildSpec.model_validate(spec)
    removed = await stop_bot_containers({"botbuilder.bot_id": build_spec.bot_id})
    return {"removed": removed}


@activity.defn(name="persist_checkpoint")
async def persist_checkpoint(payload: dict[str, Any]) -> dict[str, Any]:
    """Upsert one checkpoint. Called after every step, so a resumed build knows where it was."""
    container = get()
    step = BuildStep(payload["step"])
    status = BuildStatus(payload["status"])
    now = datetime.now(UTC)

    async with container.database.session() as session:
        from sqlalchemy import text

        await session.execute(
            text(
                f"INSERT INTO {CHECKPOINT_TABLE} (build_id, step, status, output, error, created_at) "
                "VALUES (:build_id, :step, :status, :output, :error, :created_at) "
                "ON CONFLICT (build_id, step) DO UPDATE SET "
                "status = EXCLUDED.status, output = EXCLUDED.output, "
                "error = EXCLUDED.error, created_at = EXCLUDED.created_at"
            ),
            {
                "build_id": payload["build_id"],
                # `BuildStep`/`BuildStatus` are StrEnums, so binding them directly would store their
                # repr on some drivers; the explicit `str()` keeps the column value stable.
                "step": str(step),
                "status": str(status),
                "output": json.dumps(payload["output"], default=str),
                "error": json.dumps(payload["error"], default=str) if payload.get("error") else None,
                "created_at": now,
            },
        )
    return {"build_id": payload["build_id"], "step": str(step), "status": str(status)}


# --- code generation ------------------------------------------------------


def _generate_dockerfile(spec: BuildSpec) -> str:
    return f"""FROM {spec.base_image}

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY entrypoint.py .

# Never root inside the container, and never privileged: the image may hold nothing but the bot.
USER 1000:1000
CMD ["python", "-u", "entrypoint.py"]
"""


def _generate_requirements() -> str:
    return "httpx>=0.27\n"


def _generate_entrypoint(spec: BuildSpec) -> str:
    """The delivery bridge. Deterministic for a given spec so retries cannot diverge.

    Two things matter about this generated file:

    * the messenger `getUpdates`/`sendMessage` calls use **only** `BRIDGE_BOT_TOKEN` from the
      environment (the token is never baked in);
    * the reply falls back to the platform's agent pipeline through the connector endpoints, so an
      agent bot behaves exactly like a run through the chat/preview — instructions, tools and
      knowledge included.
    """
    bot_id = spec.bot_id
    rules_json = json.dumps({rule["trigger"]: rule["response"] for rule in spec.rules}, ensure_ascii=False)
    return f'''""" Delivery bridge for bot {bot_id} ({spec.platform or "telegram"}).

Generated by the build pipeline; do not edit by hand — rebuild the bot instead.

Receives updates over the messenger Bot API, answers deterministic rules locally, and forwards
everything else to the platform's agent pipeline (which owns the model, the tools and the
knowledge). Secrets are environment variables, never literals:

    BRIDGE_PLATFORM   telegram | bale
    BRIDGE_BOT_TOKEN  the messenger bot token
    BRIDGE_API_BASE   the platform API base (http(s)://…/api/v1)
    BRIDGE_API_TOKEN  the connector token minted for this bot
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import httpx

BOT_ID = {json.dumps(bot_id)}
RULES = {rules_json}
#: Telegram and Bale share the same Bot API surface (methods, updates, long-poll): only the base
#: URL differs.
MESSENGER_BASES = {{"telegram": "https://api.telegram.org", "bale": "https://tapi.bale.ai"}}
#: `storage_update_id` semantics: Telegram waits for the *next* id; Bale has been observed to
#: tolerate the confirmed id. Asking for oo plus one on both is the common denominator.
POLL_TIMEOUT_SECONDS = 60
#: One update at a time keeps order strictly at-least-once with the confirmed-offset dance below.
RUN_TIMEOUT_SECONDS = 300.0
FORWARD_POLL_SECONDS = 1.0
TERMINAL_RUN_STATES = {{sorted(FORWARDED_TERMINAL_STATES)}}


def _smoke() -> bool:
    return "--smoke" in sys.argv or os.environ.get("BRIDGE_SMOKE") == "1"


class Messenger:
    """The specific messenger's Bot API client. One base URL, token from the environment."""

    def __init__(self) -> None:
        platform = os.environ.get("BRIDGE_PLATFORM", "telegram")
        base = MESSENGER_BASES.get(platform, MESSENGER_BASES["telegram"])
        token = os.environ.get("BRIDGE_BOT_TOKEN", "")
        self._client = httpx.Client(timeout=httpx.Timeout(10.0, read=POLL_TIMEOUT_SECONDS + 10.0))
        self._root = f"{{base}}/bot{{token}}"

    def call(self, method: str, payload: dict) -> dict:
        response = self._client.post(f"{{self._root}}/{{method}}", json=payload)
        data = response.json()
        if not data.get("ok"):
            raise RuntimeError(f"{{method}} failed: {{data}}")
        return data["result"]

    # Long poll for updates; Telegram and Bale both return a JSON result array.
    def get_updates(self, offset: int) -> list[dict]:
        return self.call(
            "getUpdates",
            {{"offset": offset, "timeout": POLL_TIMEOUT_SECONDS, "allowed_updates": ["message"]}},
        )

    def send(self, chat_id: int, text: str) -> None:
        self.call("sendMessage", {{"chat_id": chat_id, "text": text[:4000]}})

    def close(self) -> None:
        self._client.close()


class Platform:
    """The platform's agent pipeline, through the connector endpoints."""

    def __init__(self) -> None:
        self._base = os.environ.get("BRIDGE_API_BASE", "").rstrip("/")
        self._token = os.environ.get("BRIDGE_API_TOKEN", "")
        self._client = httpx.Client(timeout=httpx.Timeout(10.0, read=30.0))

    @property
    def configured(self) -> bool:
        return bool(self._base) and bool(self._token)

    def start_run(self, text: str) -> str | None:
        response = self._client.post(
            f"{{self._base}}/connector/runs",
            headers={{"Authorization": f"Bearer {{self._token}}"}},
            json={{"input": text}},
        )
        if response.status_code != 202:
            return None
        return str(response.json().get("run_id") or "")

    def wait_run(self, run_id: str, deadline: float) -> str | None:
        while time.monotonic() < deadline:
            response = self._client.get(
                f"{{self._base}}/connector/runs/{{run_id}}",
                headers={{"Authorization": f"Bearer {{self._token}}"}},
            )
            if response.status_code == 200:
                payload = response.json()
                if payload.get("status") in {sorted(FORWARDED_TERMINAL_STATES)}:
                    if payload.get("status") == "succeeded":
                        return payload.get("output") or ""
                    if payload.get("failure"):
                        return "The bot could not answer this message. " + str(
                            payload.get("failure", {{}}).get("message", "")
                        )
                    return "The bot run did not finish successfully."
            time.sleep(FORWARD_POLL_SECONDS)
        return None


def answer_locally(text: str) -> str | None:
    """Deterministic rules first: a substring match, exactly like the platform's rule engine,
    case-insensitive, first match wins in declaration order."""
    lowered = text.lower()
    for trigger, response in RULES.items():
        if trigger.lower() in lowered:
            return response
    return None


async def main() -> None:
    messenger = Messenger()
    platform = Platform()
    offset = 0
    print("bridge ready", flush=True)
    while True:
        try:
            updates = messenger.get_updates(offset)
        except Exception as error:
            print(f"getUpdates failed: {{error}}", flush=True)
            await asyncio.sleep(5)
            continue
        for update in updates:
            offset = update.get("update_id", 0) + 1
            message = update.get("message") or {{}}
            chat_id = (message.get("chat") or {{}}).get("id")
            text = message.get("text")
            if chat_id is None or not text:
                continue
            reply = answer_locally(text)
            if reply is None and platform.configured:
                try:
                    deadline = asyncio.get_running_loop().time() + RUN_TIMEOUT_SECONDS
                    run_id = platform.start_run(text)
                    if run_id:
                        reply = platform.wait_run(run_id, deadline=deadline)
                except Exception as error:
                    print(f"platform run failed: {{error}}", flush=True)
            if reply is None:
                reply = RULES.get("?", "I can't answer that yet — I'm still learning.")
            try:
                messenger.send(chat_id, reply)
            except Exception as error:
                print(f"sendMessage failed: {{error}}", flush=True)


if __name__ == "__main__":
    if _smoke():
        # `docker run` smoke test path: exit cleanly so the sandbox check can assert the image
        # actually starts.
        print("bot ready", flush=True)
        sys.exit(0)
    asyncio.run(main())
'''
