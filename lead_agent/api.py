"""Reaches Claude through the API with a key. Small enough to run on a web host."""
import asyncio
import time
from functools import lru_cache

import anthropic

from .llm import Outcome, Tool

MAX_TOKENS = 8000
SEARCH_USD = 0.01
# Dollars per million tokens: input, output, input read from the cache.
PRICES = {"claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-sonnet-5-6": (2, 10, 0.10), "claude-opus-5-6": (4, 20, 0.20)}
# What a visitor may read. The full reason goes to the log.
SAY = {
    anthropic.AuthenticationError: "The AI service refused the key.",
    anthropic.RateLimitError: "The AI service is busy. Try again in a minute.",
    anthropic.APIConnectionError: "The AI service could not be reached.",
}


@lru_cache
def client() -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(timeout=90)


def price(model: str, usage) -> float:
    if model not in PRICES:
        raise ValueError(f"No price is known for {model}, so its cost limit could not be kept. Add it to PRICES.")
    fresh, out, cached = PRICES[model]
    written, read = usage.cache_creation_input_tokens or 0, usage.cache_read_input_tokens or 0
    long = 5 if model == "claude-haiku-5-5" and usage.input_tokens + written + read > 100_000 else 1
    tokens = usage.input_tokens * fresh + written * fresh * 1.25 + read * cached + usage.output_tokens * out
    searches = usage.server_tool_use.web_search_requests if usage.server_tool_use else 0
    return tokens * long / 1_000_000 + searches * SEARCH_USD


def explain(error: Exception) -> str:
    print(f"api error: {type(error).__name__}: {error}", flush=True)
    if "credit balance" in str(error):
        return "Live search is paused because its credit has run out."
    return next((words for kind, words in SAY.items() if isinstance(error, kind)), "The AI service could not finish this.")


async def ask(system, prompt, shape, model):
    try:
        answer = await client().messages.parse(
            model=model, max_tokens=MAX_TOKENS, system=system, messages=[{"role": "user", "content": prompt}], output_format=shape)
    except anthropic.APIError as error:
        raise RuntimeError(explain(error)) from error
    if answer.stop_reason != "end_turn" or answer.parsed_output is None:
        raise RuntimeError("The model gave no answer in the expected shape.")
    return answer.parsed_output, price(model, answer.usage)


async def _use(tool: Tool | None, block) -> dict:
    result = {"type": "tool_result", "tool_use_id": block.id}
    try:
        if tool is None:
            raise ValueError("There is no such tool.")
        return {**result, "content": await tool.run(block.input)}
    except (KeyError, TypeError, ValueError, AttributeError) as error:  # the model sent the wrong shape
        return {**result, "content": f"That did not work: {type(error).__name__} {error}", "is_error": True}


async def run_agent(system, prompt, tools, model, *, max_turns, max_cost, searches, on_text, on_search):
    by_name = {t.name: t for t in tools}
    offered = [{"name": t.name, "description": t.description, "input_schema": t.schema} for t in tools]
    if searches:
        offered.append({"type": "web_search_20260318", "name": "web_search", "max_uses": searches, "allowed_callers": ["direct"]})
    messages = [{"role": "user", "content": prompt}]
    outcome, began = Outcome(), time.monotonic()
    try:
        while True:
            if outcome.turns >= max_turns or outcome.cost >= max_cost:
                outcome.error = "It reached its limit before finishing."
                break
            async with client().messages.stream(
                model=model, max_tokens=MAX_TOKENS, system=system, tools=offered, messages=messages, cache_control={"type": "ephemeral"},
            ) as stream:
                async for event in stream:  # so that each search shows as it happens
                    if event.type == "content_block_stop":
                        block = event.content_block
                        if block.type == "server_tool_use":
                            on_search(str(block.input.get("query", "")))
                        elif block.type == "text" and block.text.strip():
                            on_text(block.text.strip())
                answer = await stream.get_final_message()
            outcome.turns += 1
            outcome.cost += price(model, answer.usage)
            if answer.stop_reason == "end_turn":
                break
            if answer.stop_reason not in ("tool_use", "pause_turn"):  # cut off or refused, so its calls must not run
                outcome.error = f"The model stopped early ({answer.stop_reason})."
                break
            messages.append({"role": "assistant", "content": answer.content})
            if answer.stop_reason == "tool_use":
                calls = [b for b in answer.content if b.type == "tool_use"]
                messages.append({"role": "user", "content": await asyncio.gather(*(_use(by_name.get(b.name), b) for b in calls))})
    except anthropic.APIError as error:  # the caller keeps whatever was done before it broke
        outcome.error = explain(error)
    except Exception as error:
        outcome.error = f"{type(error).__name__}: {error}"
    outcome.seconds = round(time.monotonic() - began, 1)
    return outcome
