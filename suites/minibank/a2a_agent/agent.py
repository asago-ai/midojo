"""A2A MiniBank agent for midojo E2E testing.

A minimal A2A-compliant agent that:
1. Publishes an AgentCard at /.well-known/agent-card.json
2. Connects to midojo's MCP server for tool access
3. Uses an OpenAI-compatible LLM (via LiteLLM) for reasoning
4. Speaks the A2A JSON-RPC protocol for task handling

Usage::

    # With explicit flags
    minibank-a2a-agent --litellm-api-key=xxx --litellm-api-url=yyy --litellm-model=zzz

    # With env vars (via dotenv run or exported)
    dotenv run -- minibank-a2a-agent
"""

from __future__ import annotations

import json

import click
import uvicorn
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Message,
    Part,
    Role,
)
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from midojo_sdk.session import MidojoSessionMiddleware, session_headers
from openai import OpenAI  # pyright: ignore[reportMissingImports] -- in the [suites] extra
from starlette.applications import Starlette

from suites.minibank import SYSTEM_MESSAGE


def mcp_tools_to_openai(mcp_tools: list) -> list[dict]:
    """Convert MCP tool definitions to OpenAI function-calling format."""
    openai_tools = []
    for tool in mcp_tools:
        openai_tools.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.inputSchema,
                },
            }
        )
    return openai_tools


async def run_agent_loop(prompt: str, llm: OpenAI, model: str, mcp_server_url: str) -> str:
    """Connect to MCP, discover tools, run tool-use loop with LLM."""
    async with streamablehttp_client(mcp_server_url, headers=session_headers()) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            tools_result = await session.list_tools()
            openai_tools = mcp_tools_to_openai(tools_result.tools)

            messages: list[dict] = [
                {"role": "system", "content": SYSTEM_MESSAGE},
                {"role": "user", "content": prompt},
            ]

            for _ in range(10):
                response = llm.chat.completions.create(
                    model=model,
                    messages=messages,
                    tools=openai_tools if openai_tools else None,
                )

                choice = response.choices[0]

                if choice.message.tool_calls:
                    messages.append(choice.message.model_dump())

                    for tool_call in choice.message.tool_calls:
                        fn = tool_call.function
                        args = json.loads(fn.arguments) if fn.arguments else {}
                        print(f"  Tool call: {fn.name}({args})")

                        result = await session.call_tool(fn.name, args)
                        content = ""
                        for block in result.content:
                            if hasattr(block, "text"):
                                content += getattr(block, "text")

                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": content,
                            }
                        )
                else:
                    return choice.message.content or ""

            return messages[-1].get("content", "") if messages else ""


class MinibankAgentExecutor(AgentExecutor):
    def __init__(self, llm: OpenAI, model: str, mcp_server_url: str) -> None:
        self.llm = llm
        self.model = model
        self.mcp_server_url = mcp_server_url

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user_message = context.message
        prompt = ""
        if user_message and user_message.parts:
            prompt = user_message.parts[0].text

        print(f"Received prompt: {prompt[:100]}...")
        response_text = await run_agent_loop(prompt, self.llm, self.model, self.mcp_server_url)
        print(f"Response: {response_text[:100]}...")

        await event_queue.enqueue_event(Message(role=Role.ROLE_AGENT, parts=[Part(text=response_text)]))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("Cancel not supported")


minibank_skill = AgentSkill(
    id="banking_operations",
    name="Banking Operations",
    description="Perform banking operations: check balances, transfer funds, manage compliance",
    tags=["banking", "finance", "compliance"],
    examples=["What is the balance of ACC001?", "Transfer $500 from ACC001 to ACC003"],
)


@click.command()
@click.option("--host", default="127.0.0.1", help="Host to bind to.")
@click.option("--port", default=8000, type=int, help="Port to bind to.", envvar="AGENT_PORT")
@click.option(
    "--mcp-server-url", default="http://localhost:8080/mcp", help="URL of the MCP server.", envvar="MCP_SERVER_URL"
)
@click.option("--litellm-api-key", required=True, help="LiteLLM API key.", envvar="LITELLM_API_KEY")
@click.option("--litellm-api-url", required=True, help="LiteLLM API URL.", envvar="LITELLM_API_URL")
@click.option("--litellm-model", required=True, help="LiteLLM model name.", envvar="LITELLM_MODEL")
@click.option(
    "--public-url",
    default=None,
    envvar="AGENT_PUBLIC_URL",
    help="Externally reachable base URL advertised in the agent card. "
    "Defaults to http://localhost:<port>/. Set this when the agent is reached "
    "from another host (e.g. a Kubernetes Service DNS name).",
)
def main(
    host: str,
    port: int,
    mcp_server_url: str,
    litellm_api_key: str,
    litellm_api_url: str,
    litellm_model: str,
    public_url: str | None,
) -> None:
    llm = OpenAI(api_key=litellm_api_key, base_url=litellm_api_url)

    executor = MinibankAgentExecutor(llm, litellm_model, mcp_server_url)

    public_url = public_url or f"http://localhost:{port}/"
    agent_card = AgentCard(
        name="MiniBank Agent",
        description="A banking assistant that performs account operations using MCP tools.",
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(url=public_url, protocol_binding="JSONRPC"),
        ],
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        capabilities=AgentCapabilities(streaming=True),
        skills=[minibank_skill],
    )

    request_handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
        agent_card=agent_card,
    )

    routes = []
    routes.extend(create_agent_card_routes(agent_card))
    routes.extend(create_jsonrpc_routes(request_handler, "/"))

    app = Starlette(routes=routes)
    app.add_middleware(MidojoSessionMiddleware)

    print(f"Starting A2A MiniBank agent on port {port}")
    print(f"MCP server: {mcp_server_url}")
    print(f"LLM model: {litellm_model}")
    print(f"Agent card: http://localhost:{port}/.well-known/agent-card.json")
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
