"""
Builds the list of MCP servers Helen connects to at session start.

1. The built-in Helen Workspace server (helen_mcp_server.py): notes, to-dos, PC status.
2. Any extra servers in mcp_servers.json at the project root (copy mcp_servers.example.json).
   Each entry is either {"url": "https://.../mcp", "headers": {...}} for a remote server or
   {"command": "npx", "args": [...], "env": {...}} for a local one.

Each server is wrapped in an MCPToolset; LiveKit connects to it when the agent starts, lists its
tools and exposes them to the model like normal function tools.
Set HELEN_DISABLE_MCP=1 to start without any MCP servers.
"""
import json
import logging
import os
import sys
from pathlib import Path

from livekit.agents import mcp

logger = logging.getLogger("helen.mcp")

HERE = Path(__file__).resolve().parent
CONFIG_FILE = HERE.parent / "mcp_servers.json"


def _from_entry(name: str, entry: dict):
    if entry.get("disabled"):
        return None
    if "url" in entry:
        return mcp.MCPServerHTTP(
            url=entry["url"],
            headers=entry.get("headers"),
            allowed_tools=entry.get("allowed_tools"),
            client_session_timeout_seconds=entry.get("timeout", 10),
        )
    if "command" in entry:
        env = {**os.environ, **entry["env"]} if entry.get("env") else None
        return mcp.MCPServerStdio(
            command=entry["command"],
            args=entry.get("args", []),
            env=env,
            cwd=entry.get("cwd"),
            client_session_timeout_seconds=entry.get("timeout", 10),
        )
    logger.warning(f"MCP server '{name}' needs a 'url' or a 'command'; skipping it.")
    return None


def build_mcp_toolsets() -> list:
    """MCP servers wrapped as toolsets, ready to go in an Agent's `tools` list."""
    return [mcp.MCPToolset(id=name, mcp_server=server) for name, server in _servers()]


def build_mcp_servers() -> list:
    return [server for _, server in _servers()]


def _servers() -> list:
    if os.getenv("HELEN_DISABLE_MCP"):
        logger.info("MCP disabled by HELEN_DISABLE_MCP.")
        return []

    servers = [(
        "helen-workspace",
        mcp.MCPServerStdio(
            command=sys.executable,
            args=[str(HERE / "helen_mcp_server.py")],
            cwd=str(HERE),
            client_session_timeout_seconds=10,
        ),
    )]

    if CONFIG_FILE.exists():
        try:
            entries = json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("mcpServers", {})
        except (ValueError, OSError) as e:
            logger.error(f"Could not read {CONFIG_FILE.name}: {e}")
            entries = {}
        for name, entry in entries.items():
            server = _from_entry(name, entry)
            if server:
                servers.append((name, server))

    logger.info(f"MCP servers: {', '.join(name for name, _ in servers)}")
    return servers
