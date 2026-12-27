"""Connector routes: the durable API a *generated bot container* calls.

    POST /connector/runs         → 202 {run_id}   (forward a messenger message to the agent pipeline)
    GET  /connector/runs/{id}    → run state + output

Authentication is the connector JWT (type `connector`, claims `workspace_id` + `bot_id`, no user).
The token scopes every request: a bridged bot may only start and read runs for itself, which is why
these routes ignore any client-supplied bot id and use the claim's.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, status
from pydantic import BaseModel, Field

from app.api.deps import RunServiceDep, get_token_service
from app.api.errors import AuthenticationRequired, NotFoundError
from app.application.run_service import RunNotFound, RunService
from app.infrastructure.auth.tokens import TokenClaims, TokenError, TokenService

router = APIRouter(prefix="/connector", tags=["connector"])


async def get_connector_claims(
    tokens: Annotated[TokenService, Depends(get_token_service)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> TokenClaims:
    """Verify the presented bearer token is a connector credential.

    Way smarter than letting a container replay a normal access token against a machine-only
    surface: an access token is a user's credential; the connector token proves *the bot container*
    is speaking. Failing either way leaves the same exception.
    """
    if not authorization:
        raise AuthenticationRequired("missing Authorization header")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationRequired("expected an 'Authorization: Bearer <token>' header")
    try:
        return tokens.verify(token.strip(), expected="connector")
    except TokenError as exc:
        raise AuthenticationRequired(str(exc)) from exc


ConnectorClaims = Annotated[TokenClaims, Depends(get_connector_claims)]


class ConnectorRunRequest(BaseModel):
    input: str = Field(min_length=1, max_length=32000)


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_connector_run(
    payload: ConnectorRunRequest, claims: ConnectorClaims, runs: RunServiceDep
) -> dict:
    run_id = await runs.start_connector_run(claims.workspace_id, claims.bot_id, payload.input)
    return {"run_id": run_id, "status": "queued"}


@router.get("/runs/{run_id}")
async def get_connector_run(
    run_id: str, claims: ConnectorClaims, runs: RunServiceDep
) -> dict:
    service: RunService = runs
    try:
        return await service.get_connector_run(claims.workspace_id, claims.bot_id, run_id)
    except RunNotFound as exc:
        raise NotFoundError("run", run_id) from exc
