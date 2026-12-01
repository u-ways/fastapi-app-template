"""The greetings routes: authenticated, stateless examples of a read and a write."""

from typing import Annotated

from fastapi import APIRouter, Path, status

from app.auth import CurrentPrincipal
from app.context import add_fields
from app.greetings.models import Greeting, GreetingRequest, GreetingStyle, greet

router = APIRouter(prefix="/greetings", tags=["greetings"])


@router.get("/{name}", summary="Greet someone")
async def get_greeting(
    name: Annotated[str, Path(min_length=1, max_length=64)], principal: CurrentPrincipal
) -> Greeting:
    """Return a casual greeting for `name`."""
    add_fields({"feature": "greetings", "operation": "get-greeting"})
    return greet(name, GreetingStyle.CASUAL)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create a greeting")
async def create_greeting(request: GreetingRequest, principal: CurrentPrincipal) -> Greeting:
    """Return a greeting in the requested style."""
    add_fields({"feature": "greetings", "operation": "create-greeting"})
    return greet(request.name, request.style)
