"""Build use cases: start a durable build, read its state, cancel it.

Mirrors `RunService`: the use case persists the build request and starts the workflow, but never
executes anything itself. The workflow and its activities do all the real work.

Two phases (Rule 31: one decision, one place):

* `dev` — free, temporary (the workflow stops the container after the configured TTL). Requires the
  bot to have a delivery platform and token: without them there is nothing to deliver, and a build
  that ends in "cannot start container" would be noise instead of a decision at the boundary.
* `prod` — paid. `post_publish` is the only way to request it, and the payment check lives here so
  the payment state is re-read at request time (a `paid` row recorded yesterday is checked again,
  not assumed).
"""

from __future__ import annotations

from app.application.bot_service import BotNotFound, BotService
from app.application.ports import (
    BuildRepositoryPort,
    BuildStarter,
    PaymentRepositoryPort,
)
from app.domain.failures import ValidationFailure
from app.domain.ids import new_id
from app.infrastructure.auth.tokens import TokenService
from app.infrastructure.config import Settings


class BuildNotFound(Exception):
    def __init__(self, build_id: str) -> None:
        super().__init__(f"build {build_id!r} was not found")
        self.build_id = build_id


class BuildNotStartable(Exception):
    def __init__(self, bot_id: str, reason: str) -> None:
        super().__init__(f"bot {bot_id!r} cannot be built: {reason}")
        self.bot_id = bot_id
        self.reason = reason


class PublishRequiresPayment(Exception):
    def __init__(self, bot_id: str) -> None:
        super().__init__(f"publishing bot {bot_id!r} requires a settled payment first")
        self.bot_id = bot_id


class BuildService:
    def __init__(
        self,
        builds: BuildRepositoryPort,
        bots: BotService,
        starter: BuildStarter,
        tokens: TokenService,
        settings: Settings,
    ) -> None:
        self._builds = builds
        self._bots = bots
        self._starter = starter
        self._tokens = tokens
        self._settings = settings

    async def start(
        self,
        workspace_id: str,
        *,
        bot_id: str,
        specification: str = "",
        phase: str = "dev",
    ) -> str:
        """Persist a pending build, then start its workflow. Returns the build id.

        The bot's delivery configuration is snapshotted here, into the immutable spec: a build is a
        single decision about a specific bot state, so an edit that lands mid-build must not leak
        into the running container (Rule 36). The connector token is minted per build and lives
        only inside the spec — it appears in the database and in the container env, never in
        generated code and never in an API response.
        """
        try:
            version = await self._bots.latest_version_id(workspace_id, bot_id)
        except BotNotFound as exc:
            raise BuildNotStartable(bot_id, "not found") from exc
        except ValidationFailure as exc:
            raise BuildNotStartable(bot_id, str(exc.message)) from exc

        bot = await self._bots.get(workspace_id, bot_id)
        if phase == "dev" and (bot.platform is None or not bot.bot_token):
            raise BuildNotStartable(
                bot_id,
                "the bot has no delivery platform or token connected; set them first",
            )

        connector = self._tokens.issue_connector(
            workspace_id, bot_id, ttl_seconds=self._settings.connector_token_ttl_seconds
        )
        build_id = new_id("build")
        build = await self._builds.add_build(
            {
                "build_id": build_id,
                "workspace_id": workspace_id,
                "bot_id": bot_id,
                "bot_version_id": version.version_id,
                "model_config": version.model_spec.model_dump(mode="json"),
                "specification": specification or "",
                "status": "pending",
            }
        )

        from app.workflows.build_bot import BuildSpec

        await self._starter.start(
            BuildSpec(
                build_id=build_id,
                workspace_id=workspace_id,
                bot_id=bot_id,
                bot_version_id=version.version_id,
                specification=specification or "",
                phase=phase,
                platform=str(bot.platform) if bot.platform else None,
                bot_token=bot.bot_token or "",
                bot_name=bot.name,
                rules=[rule.model_dump() for rule in version.deterministic_rules],
                instructions=version.resolved_instructions,
                connector_token=connector.token,
                api_base=self._settings.connector_api_base,
                dev_ttl_seconds=self._settings.dev_container_ttl_seconds,
            ),
            workflow_id=f"build:{build_id}",
        )
        return build["build_id"]

    def post_publish(self, payments: PaymentRepositoryPort) -> PublishingBuildService:
        """Variant of this service that performs the paid publish flow.

        Kept as a bound wrapper rather than a second constructor parameter because the payment
        repository is only wired for routes that need it, and DI must stay explicit.
        """
        return PublishingBuildService(self, payments, self._bots)

    async def get(self, workspace_id: str, build_id: str) -> dict:
        build = await self._builds.get_build(build_id, workspace_id)
        if build is None:
            raise BuildNotFound(build_id)
        checkpoints = await self._builds.get_checkpoints(build_id)
        return {**build, "checkpoints": checkpoints}

    async def cancel(self, workspace_id: str, build_id: str) -> dict:
        build = await self._builds.get_build(build_id, workspace_id)
        if build is None:
            raise BuildNotFound(build_id)
        await self._builds.finish_build(build_id, status="cancelled")
        await self._starter.cancel(build_id)
        return {"build_id": build_id, "status": "cancelled"}


class PublishingBuildService:
    """`POST /bots/{bot_id}/publish`: gate on payment, then start the prod build."""

    def __init__(
        self,
        builds: BuildService,
        payments: PaymentRepositoryPort,
        bots: BotService,
    ) -> None:
        self._builds = builds
        self._payments = payments
        self._bots = bots

    async def publish(self, workspace_id: str, bot_id: str) -> dict:
        await self._bots.get(workspace_id, bot_id)  # ownership first (Rule 42)
        payment = await self._payments.latest_paid_for_bot(bot_id, workspace_id)
        if payment is None:
            raise PublishRequiresPayment(bot_id)
        build_id = await self._builds.start(workspace_id, bot_id=bot_id, phase="prod")
        return {"build_id": build_id, "status": "pending", "phase": "prod"}
