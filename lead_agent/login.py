"""Reaches Claude through the Claude Code login on this computer, using the Claude Agent SDK."""
from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock, ToolUseBlock, create_sdk_mcp_server, query, tool

from .llm import Outcome, Tool


async def ask(system, prompt, shape, model):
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


def _wrap(item: Tool):
    @tool(item.name, item.description, item.schema)
    async def run(args):
        return {"content": [{"type": "text", "text": await item.run(args)}]}
    return run


async def run_agent(system, prompt, tools, model, *, max_turns, max_cost, searches, on_text, on_search):
    options = ClaudeAgentOptions(
        model=model, system_prompt=system,
        mcp_servers={"lead": create_sdk_mcp_server("lead", tools=[_wrap(t) for t in tools])},
        strict_mcp_config=True,  # ignore any other servers set up on this computer
        tools=["WebSearch"] if searches else [],  # no shell or files
        allowed_tools=[*(f"mcp__lead__{t.name}" for t in tools), *(["WebSearch"] if searches else [])],
        setting_sources=[], max_turns=max_turns, max_budget_usd=max_cost,
    )
    outcome = Outcome()
    try:
        async for message in query(prompt=prompt, options=options):
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock) and block.text.strip():
                        on_text(block.text.strip())
                    elif isinstance(block, ToolUseBlock) and block.name == "WebSearch":
                        on_search(str(block.input.get("query", "")))
            elif isinstance(message, ResultMessage):
                outcome.turns = message.num_turns
                outcome.seconds = round(message.duration_ms / 1000, 1)
                outcome.cost = message.total_cost_usd or 0.0
                if message.is_error:
                    outcome.error = message.result or message.subtype
    except Exception as error:  # the caller keeps whatever was done before it broke
        outcome.error = f"{type(error).__name__}: {error}"
    return outcome
