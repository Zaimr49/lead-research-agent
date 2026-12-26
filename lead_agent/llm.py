"""How the agents reach Claude. Two ways, same tools, prompts and checks:

- with ANTHROPIC_API_KEY, the API directly (api.py). This is what the website uses.
- without a key, the Claude Code login on this computer (login.py).
"""
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from types import ModuleType

from pydantic import BaseModel


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    run: Callable[[dict], Awaitable[str]]


@dataclass
class Outcome:
    turns: int = 0
    seconds: float = 0.0
    cost: float = 0.0
    error: str = ""


def engine() -> ModuleType:
    if os.environ.get("ANTHROPIC_API_KEY"):
        from . import api
        return api
    from . import login
    return login


async def ask[T: BaseModel](system: str, prompt: str, shape: type[T], model: str) -> tuple[T, float]:
    """One call that must answer in a fixed shape. Used by the judge, the matcher and the email writer."""
    return await engine().ask(system, prompt, shape, model)


async def run_agent(system: str, prompt: str, tools: list[Tool], model: str, *, max_turns: int, max_cost: float,
                    searches: int = 0, on_text: Callable[[str], object] = lambda _: None,
                    on_search: Callable[[str], object] = lambda _: None) -> Outcome:
    """Lets the model use the tools until it stops. `searches` above 0 also gives it web search. Never raises."""
    return await engine().run_agent(system, prompt, tools, model, max_turns=max_turns, max_cost=max_cost,
                                    searches=searches, on_text=on_text, on_search=on_search)
