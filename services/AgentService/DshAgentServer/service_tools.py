"""Expose the resident's existing Python service operations over MCP stdio."""

import asyncio
from contextlib import redirect_stdout
import json
import os
import sys

import anyio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool

from emuvista_agent.events import JsonEvents
from emuvista_agent.runtime import AgentContext, ToolOutcomeError


async def main():
    context = AgentContext.load()
    context.observer = JsonEvents(context.identity, context.config,
                                  run_id=os.environ['EMUVISTA_RUN_ID'],
                                  log_path=context.config['framework']['log_path'])
    server = Server('emuvista')

    @server.list_tools()
    async def list_tools():
        return [Tool(name=definition['name'], description=definition['description'],
                     inputSchema=definition['input_schema']) for definition in context.tools.list()]

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        # The shared dispatcher also handles calls between service tools.
        failed = False
        try:
            result = await anyio.to_thread.run_sync(context.tools.invoke, name, arguments)
        except ToolOutcomeError as error:
            result, failed = error.result, True
        except Exception as error:
            result, failed = {'error': str(error)}, True
        content = json.dumps(context.observer.clean(result), ensure_ascii=False, allow_nan=False)
        return CallToolResult(content=[TextContent(type='text', text=content)], isError=failed)

    async with stdio_server() as (reader, writer):
        # Keep ordinary handler output out of the protocol stream.
        with redirect_stdout(sys.stderr):
            await server.run(reader, writer, server.create_initialization_options())


if __name__ == '__main__':
    asyncio.run(main())
