"""
Integration tests for Helen's MCP workspace server and memory tools (no API keys needed).
Run: venv\\Scripts\\python -m pytest Helen_code/tests -q
"""
import asyncio
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

# Isolate data before importing modules that read HELEN_DATA_DIR at import time.
os.environ["HELEN_DATA_DIR"] = tempfile.mkdtemp(prefix="helen-test-")
os.environ.pop("HELEN_DISABLE_MCP", None)

from mcp_setup import build_mcp_servers  # noqa: E402
from memory_store import ConversationMemory  # noqa: E402


async def _call(server, name: str, **args) -> str:
    result = await server._client.call_tool(name, args)
    return "".join(getattr(c, "text", "") for c in result.content)


def test_workspace_server_over_mcp():
    async def run():
        server = build_mcp_servers()[0]
        server.env = {**os.environ}  # pass the temp HELEN_DATA_DIR through to the subprocess
        await server.initialize()
        try:
            names = {t.name for t in (await server._client.list_tools()).tools}
            assert {"add_note", "search_notes", "add_task", "list_tasks", "complete_task", "system_status"} <= names

            # Tools as LiveKit exposes them to the model
            lk_tools = await server.list_tools()
            assert len(lk_tools) >= 6

            assert "Added task 1" in await _call(server, "add_task", title="Submit flood model report", due="Friday")
            await _call(server, "add_task", title="Call the bank")
            assert "Submit flood model report" in await _call(server, "list_tasks")
            assert "Marked task 2" in await _call(server, "complete_task", task="bank")
            assert "Call the bank" not in await _call(server, "list_tasks")

            await _call(server, "add_note", text="Wifi password for the lab is on the whiteboard", tag="lab")
            assert "whiteboard" in await _call(server, "search_notes", query="lab wifi")
            assert "GB free" in await _call(server, "system_status")
        finally:
            await server.aclose()

    asyncio.run(run())


def test_memory_tools_local_fallback():
    async def run():
        memory = ConversationMemory("test-user", mem0_api_key=None)
        memory.client = None  # force offline mode even if user_config.json has a Mem0 key
        assert await memory.remember("Ekansh's exam is on 12 December")
        assert await memory.remember("Ekansh likes lo-fi music")
        found = await memory.search("when is the exam")
        assert found and "12 December" in found[0]
        assert len(await memory.load_recent()) == 2
        data = json.loads(open(os.path.join(os.environ["HELEN_DATA_DIR"], "local_memory.json"), encoding="utf-8").read())
        assert len(data["test-user"]) == 2

    asyncio.run(run())
