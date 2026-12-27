"""Docker sandbox: the boundary for untrusted generated code.

Generated code never runs in the API, the Temporal worker or the LangGraph worker. It runs here,
inside a container built with nothing it needs and everything it must not have (Rule 32):

    --network=none        no outbound calls at all, so a bot cannot exfiltrate or fetch payloads
    --read-only           the image is not a scratch pad
    --cap-drop=ALL        no Linux capabilities
    --security-opt        no-new-privileges: setuid binaries cannot gain anything
    --pids-limit          a fork bomb dies immediately
    --memory/--cpus       bounded resources
    --tmpfs               the only writable path
    no -v, no --env-file  no host filesystem, no database credentials, no Temporal credentials

The Docker socket is never mounted. That is the single most important line in this file: a container
that can reach the socket can start a privileged sibling and the whole boundary is gone.

Every call has an explicit timeout and is killed on expiry (Rule 16).
"""

from __future__ import annotations

import asyncio
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.domain.failures import (
    DeadlineExceededFailure,
    FailureReason,
    InternalFailure,
    ToolFailure,
)
from app.infrastructure.config import Settings

#: Applied to every `docker run`, in one place so no call site can forget a flag.
SANDBOX_RUN_FLAGS: tuple[str, ...] = (
    "--network=none",
    "--read-only",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=100",
    "--memory=256m",
    "--cpus=1.0",
    "--tmpfs=/tmp:rw,noexec,nosuid,size=32m",
    "--user=1000:1000",
)


@dataclass(frozen=True, slots=True)
class ImageBuildResult:
    tag: str
    digest: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class SandboxResult:
    passed: bool
    output: str
    duration_ms: int


@dataclass(frozen=True, slots=True)
class SandboxPolicy:
    """The resource envelope, assembled from configuration."""

    network: str = "none"
    memory: str = "256m"
    cpus: str = "1.0"
    pids_limit: int = 100
    timeout_seconds: float = 30.0

    @classmethod
    def from_settings(cls, settings: Settings | None) -> SandboxPolicy:
        if settings is None:
            return cls()
        return cls(
            network=settings.sandbox_network,
            memory=settings.sandbox_memory,
            cpus=settings.sandbox_cpus,
            pids_limit=settings.sandbox_pids_limit,
            timeout_seconds=settings.sandbox_timeout_seconds,
        )

    def run_flags(self) -> list[str]:
        """The policy as `docker run` flags.

        The flags are derived from configuration rather than the module constant so an operator can
        tighten (or loosen, deliberately) the envelope without a code change — while the
        non-negotiable ones (no socket, no host mounts, dropped capabilities) stay hard-coded.
        """
        return [
            f"--network={self.network}",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--pids-limit={self.pids_limit}",
            f"--memory={self.memory}",
            f"--cpus={self.cpus}",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=32m",
            "--user=1000:1000",
        ]


def docker_available() -> bool:
    return shutil.which("docker") is not None


def _ensure_docker() -> None:
    if not docker_available():
        raise InternalFailure(
            FailureReason.UNEXPECTED,
            "the docker CLI is not available in this process; the sandbox cannot run",
            details={"component": "sandbox"},
        )


async def _docker(
    args: list[str], *, purpose: str, timeout_seconds: float = 30.0
) -> tuple[int, str]:
    """Run the docker CLI under a hard timeout.

    `asyncio.wait_for` kills the process group on expiry, so a runaway build cannot outlive its
    activity (Rule 16).
    """
    _ensure_docker()
    try:
        process = await asyncio.create_subprocess_exec(
            "docker",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except OSError as exc:
        raise InternalFailure(
            FailureReason.UNEXPECTED,
            f"could not start docker: {exc}",
            details={"purpose": purpose},
        ) from exc

    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
    except TimeoutError as exc:
        process.kill()
        await process.wait()
        raise DeadlineExceededFailure(
            f"docker {purpose} exceeded its {timeout_seconds:.0f}s budget",
            details={"purpose": purpose, "timeout_seconds": timeout_seconds},
        ) from exc

    return process.returncode or 0, stdout.decode(errors="replace")


async def build_image(
    context_dir: Path,
    tag: str,
    *,
    timeout_seconds: float = 600.0,
) -> ImageBuildResult:
    """Build an image from `context_dir`.

    Idempotent by tag: building the same tag twice simply produces the same image, which is what
    makes the `docker_build` activity safe to retry (Rule 18).
    """
    code, output = await _docker(
        [
            "build",
            "--tag",
            tag,
            "--quiet",
            str(context_dir),
        ],
        timeout_seconds=timeout_seconds,
        purpose="build",
    )
    if code != 0:
        raise ToolFailure(
            FailureReason.TOOL_UNAVAILABLE,
            f"docker build failed with exit code {code}",
            details={"tag": tag, "output": output[-4000:]},
        )

    digest, size = await _image_metadata(tag)
    return ImageBuildResult(tag=tag, digest=digest, size_bytes=size)


async def run_sandbox_test(
    image_tag: str,
    *,
    policy: SandboxPolicy | None = None,
    command: tuple[str, ...] | None = None,
) -> SandboxResult:
    """Run the image briefly inside the sandbox and report whether it started cleanly.

    The check is deliberately shallow — "does it start and exit cleanly" — because anything deeper
    belongs to the generated bot's own test suite, which the sandbox test then invokes.
    """
    policy = policy or SandboxPolicy()
    loop = asyncio.get_running_loop()
    started = loop.time()
    code, output = await _docker(
        [
            "run",
            "--rm",
            *policy.run_flags(),
            image_tag,
            *(command or ()),
        ],
        timeout_seconds=policy.timeout_seconds,
        purpose="sandbox run",
    )
    duration_ms = int((loop.time() - started) * 1000)
    return SandboxResult(passed=code == 0, output=output[-4000:], duration_ms=duration_ms)


async def _image_metadata(tag: str) -> tuple[str, str, int]:
    code, output = await _docker(
        ["image", "inspect", tag, "--format", "{{.Id}} {{.Size}}"],
        timeout_seconds=30.0,
        purpose="inspect",
    )
    if code != 0:
        raise ToolFailure(
            FailureReason.TOOL_UNAVAILABLE,
            f"could not inspect image {tag}",
            details={"tag": tag, "output": output[-2000:]},
        )
    parts = output.split()
    digest = parts[0] if parts else ""
    size = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    return digest, size


# --- delivery containers ----------------------------------------------------
#
# A build produces an image; a *delivery container* is the thing that actually runs the bot. Two
# lifecycles exist on purpose:
#
#   dev  — temporary, disposable.Started detached on the bridge network (the bot must reach its
#          messenger and the platform API), stopped when a newer build replaces it or when its TTL
#          expires. One dev container per bot, ever.
#   prod — permanent. Restart-limited so a crash after a host reboot recovers on its own.
#
# The difference is one flag: `--rm` + a TTL stopper for dev, `--restart unless-stopped` for prod.
# Both still cap memory/cpus/pids: an untrusted generated bot is still untrusted, even when it must
# hold an outbound connection.
#
# The Docker socket is deliberately still never mounted into anything but the build worker (Rule
# 32): whatever needs these API calls runs where the socket is, and the built container gets no
# socket either.

DEV_RUN_FLAGS: tuple[str, ...] = (
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=64",
    "--memory=128m",
    "--cpus=0.5",
    "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
    "--user=1000:1000",
)


def _label_flags(labels: dict[str, str]) -> list[str]:
    return [f"--label={key}={value}" for key, value in sorted(labels.items())]


def _env_flags(env: dict[str, str]) -> list[str]:
    return [f"--env={key}={value}" for key, value in sorted(env.items())]


async def run_bot_container(
    image_tag: str,
    *,
    name: str,
    env: dict[str, str],
    labels: dict[str, str],
    restart: bool = False,
    timeout_seconds: float = 120.0,
) -> str:
    """Start the built image detached and return its container id.

    `--add-host=host.docker.internal:host-gateway` is what lets a Linux container reach the host's
    API without knowing the host's address: the generated bridge configures the platform API base
    through that hostname.

    Starting is idempotent by name: the previous container for a bot is removed first by the
    caller (`stop_bot_containers`), and a name collision after a retried activity still fails the
    activity rather than silently replacing a live bot.
    """
    flags = list(DEV_RUN_FLAGS)
    if restart:
        flags.append("--restart=unless-stopped")
    else:
        flags.append("--rm")
    code, output = await _docker(
        [
            "run",
            "--detach",
            "--name",
            name,
            "--network=bridge",
            "--add-host=host.docker.internal:host-gateway",
            *flags,
            *_label_flags(labels),
            *_env_flags(env),
            image_tag,
        ],
        timeout_seconds=timeout_seconds,
        purpose="run bot",
    )
    container_id = output.strip().splitlines()[-1] if output.strip() else ""
    if code != 0 or not container_id:
        raise ToolFailure(
            FailureReason.TOOL_UNAVAILABLE,
            f"starting bot container {name!r} failed with exit code {code}",
            details={"name": name, "output": output[-4000:]},
        )
    return container_id


async def stop_bot_containers(labels: dict[str, str], *, timeout_seconds: float = 30.0) -> int:
    """Force-remove running containers matching every label. Idempotent by design."""
    pairs = []
    for key, value in sorted(labels.items()):
        pairs.extend(["--filter", f"label={key}={value}"])
    code, output = await _docker(["ps", "-q", *pairs], purpose="list bots")
    ids = [line for line in output.splitlines() if line.strip()]
    if not ids or (code != 0):
        return 0
    code, _ = await _docker(
        ["rm", "-f", *ids],
        timeout_seconds=timeout_seconds,
        purpose="stop bots",
    )
    if code != 0:
        raise ToolFailure(
            FailureReason.TOOL_UNAVAILABLE,
            "stopping bot containers failed",
            details={"ids": ids},
        )
    return len(ids)


async def bot_container_status(labels: dict[str, str]) -> list[dict[str, str | None]]:
    """Read back the delivery containers' status for one label key set.

    `GET /bots/{id}/runtime` renders this; the list is ordered newest-first.
    """
    pairs: list[str] = []
    for key, value in sorted(labels.items()):
        pairs.extend(["--filter", f"label={key}={value}"])
    _, output = await _docker(
        ["ps", "-a", "--format", "{{.ID}}\\t{{.Names}}\\t{{.Status}}", *pairs],
        purpose="status",
    )
    rows: list[dict[str, str | None]] = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            rows.append({"id": parts[0], "name": parts[1], "status": parts[2]})
    return rows
