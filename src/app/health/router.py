"""The `/health` and `/health/liveness` routes."""

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.health.checks import overall_status, run_checks
from app.health.models import HealthMetadata, HealthResponse, Status

router = APIRouter(tags=["health"])

_HEALTH_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {"description": "The service is UP or WARN."},
    503: {"model": HealthResponse, "description": "At least one check is DOWN."},
}


async def evaluate(request: Request) -> HealthResponse:
    """Run the app's checks and build the health response."""
    settings = request.app.state.settings
    checks = await run_checks(request.app.state.health_checks)
    return HealthResponse(
        status=overall_status(checks),
        version=settings.build_version,
        checks=checks,
        metadata=HealthMetadata(build_sha=settings.build_sha, build_date=settings.build_date),
    )


def _status_code(health: HealthResponse) -> int:
    return 503 if health.status == Status.DOWN else 200


@router.get("/health", response_model=HealthResponse, responses=_HEALTH_RESPONSES, summary="Health")
async def health(request: Request) -> JSONResponse:
    """Report the overall status (the worst check), the version, every check and build metadata."""
    result = await evaluate(request)
    return JSONResponse(result.model_dump(mode="json", by_alias=True), status_code=_status_code(result))


@router.head("/health", response_class=Response, responses=_HEALTH_RESPONSES, summary="Health status only")
async def health_head(request: Request) -> Response:
    """Answer with the status code `GET /health` would return, and an empty body."""
    return Response(status_code=_status_code(await evaluate(request)))


@router.get(
    "/health/liveness",
    response_class=Response,
    responses={200: {"description": "The process can serve HTTP."}},
    summary="Liveness",
)
async def liveness() -> Response:
    """Answer 200 whenever the process can serve HTTP; runs no checks."""
    return Response(status_code=200)
