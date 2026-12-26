"""One model call that must answer in a fixed shape. Used by the judge and the email writer."""
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query
from pydantic import BaseModel


async def ask[T: BaseModel](system: str, prompt: str, shape: type[T], model: str) -> tuple[T, float]:
    options = ClaudeAgentOptions(
        model=model, system_prompt=system, tools=[], setting_sources=[], strict_mcp_config=True, max_turns=3,
        output_format={"type": "json_schema", "schema": shape.model_json_schema()},
    )
    answer, cost = None, 0.0
    async for message in query(prompt=prompt, options=options):
        if isinstance(message, ResultMessage):
            answer, cost = message.structured_output, message.total_cost_usd or 0.0
    if answer is None:
        raise RuntimeError("The model gave no answer in the expected shape.")
    return shape.model_validate(answer), cost
