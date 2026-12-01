"""Request and response models of the greetings demo."""

from enum import StrEnum

from pydantic import BaseModel, Field


class GreetingStyle(StrEnum):
    """How formal the greeting is."""

    CASUAL = "casual"
    FORMAL = "formal"


class GreetingRequest(BaseModel):
    """A request for a greeting."""

    name: str = Field(min_length=1, max_length=64, description="Who to greet.", examples=["Ada"])
    style: GreetingStyle = GreetingStyle.CASUAL


class Greeting(BaseModel):
    """A greeting."""

    greeting: str = Field(examples=["Good day, Ada."])
    style: GreetingStyle


def greet(name: str, style: GreetingStyle) -> Greeting:
    """Build a greeting in the given style."""
    text = f"Good day, {name}." if style == GreetingStyle.FORMAL else f"Hello, {name}!"
    return Greeting(greeting=text, style=style)
