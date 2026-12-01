"""Response models of the health contract."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Status(StrEnum):
    """A health status, from best to worst: UP, WARN, DOWN."""

    UP = "UP"
    WARN = "WARN"
    DOWN = "DOWN"


SEVERITY = {Status.UP: 0, Status.WARN: 1, Status.DOWN: 2}


class Check(BaseModel):
    """The result of one health check."""

    name: str = Field(description="A stable identifier for the check.")
    description: str = Field(description="What the check verifies.")
    status: Status


class HealthMetadata(BaseModel):
    """Build metadata of the running service."""

    model_config = ConfigDict(validate_by_name=True, validate_by_alias=True)

    build_sha: str = Field(alias="buildSha", description="The full git SHA the image was built from.")
    build_date: str = Field(alias="buildDate", description="The commit time, RFC 3339 UTC.")


class HealthResponse(BaseModel):
    """The `/health` body: the worst check status, the version, every check and build metadata."""

    status: Status
    version: str
    checks: list[Check]
    metadata: HealthMetadata
