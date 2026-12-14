"""Response schemas for the health-check endpoints."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    """Liveness information about the API process."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok"] = "ok"
    app: str
    version: str


class DatabaseHealthResponse(BaseModel):
    """Result of a lightweight database connectivity check."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok"] = "ok"
    database: Literal["reachable"] = "reachable"
