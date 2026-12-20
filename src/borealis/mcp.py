"""Model Context Protocol (MCP) stdio server for Borealis v0.2."""

from __future__ import annotations

import contextlib
import json
import sys
from typing import Any, Dict, List

from borealis import __version__
from borealis.config import load_config
from borealis.engine import BorealisEngine

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "borealis_status",
        "description": "Queries live environmental, system stress, desktop context, and wallpaper telemetry from Borealis.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "offline": {
                    "type": "boolean",
                    "description": "Skip network plugins and use cached/local signals only.",
                    "default": False,
                },
            },
        },
    },
    {
        "name": "borealis_pick",
        "description": "Evaluate telemetry and pick a wallpaper without applying it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "policy": {
                    "type": "string",
                    "enum": ["adaptive", "mirror", "contrary", "palette"],
                },
                "query": {
                    "type": "string",
                    "description": "Optional FTS5 search filter (tags, artist, filename).",
                },
            },
        },
    },
    {
        "name": "borealis_apply",
        "description": "Run a smart rotation step (respects pause, pin, fullscreen, and cooldown unless force=true).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "force": {"type": "boolean", "default": False},
                "policy": {
                    "type": "string",
                    "enum": ["adaptive", "mirror", "contrary", "palette"],
                },
                "query": {"type": "string"},
            },
        },
    },
    {
        "name": "borealis_set",
        "description": "Immediately apply a wallpaper matching a path, tag, mood, or search query.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string"},
                "pin": {"type": "boolean", "default": False},
            },
            "required": ["target"],
        },
    },
    {
        "name": "borealis_search",
        "description": "Full-text search the SQLite wallpaper catalog with OKLab brightness, warmth, and palette info.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 15},
            },
            "required": ["query"],
        },
    },
    {
        "name": "borealis_explain",
        "description": "Inspect merged intent, arbitration bounds, and ranked top-N wallpaper score breakdowns.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 8},
                "policy": {
                    "type": "string",
                    "enum": ["adaptive", "mirror", "contrary", "palette"],
                },
                "query": {"type": "string"},
                "offline": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "borealis_plugins",
        "description": "List all configured Borealis signal plugins, enabled state, TTLs, and capabilities.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def execute_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a Borealis MCP tool call and return JSON-serializable results."""
    try:
        config = load_config(None)
        with contextlib.redirect_stdout(sys.stderr):
            engine = BorealisEngine(config)
            try:
                if name == "borealis_status":
                    return engine.get_status_payload(
                        offline=bool(arguments.get("offline", False))
                    )

                if name == "borealis_pick":
                    return engine.pick(
                        policy_override=arguments.get("policy"),
                        query=arguments.get("query"),
                    )

                if name == "borealis_apply":
                    return engine.apply(
                        force=bool(arguments.get("force", False)),
                        policy_override=arguments.get("policy"),
                        query=arguments.get("query"),
                    )

                if name == "borealis_set":
                    target = str(arguments.get("target", ""))
                    pin = bool(arguments.get("pin", False))
                    p = engine.set_wallpaper(target, pin=pin)
                    if p:
                        return {"status": "ok", "wallpaper": str(p), "applied": True}
                    return {"status": "error", "error": f"No wallpaper matched '{target}'"}

                if name == "borealis_search":
                    q = str(arguments.get("query", ""))
                    limit = int(arguments.get("limit", 15))
                    matches = engine.catalog.search(q, limit=limit)
                    return {
                        "status": "ok",
                        "query": q,
                        "count": len(matches),
                        "results": [
                            {
                                "path": str(m.path),
                                "media_type": m.media_type,
                                "tags": sorted(m.tags),
                                "brightness": m.brightness,
                                "warmth": m.warmth,
                                "chroma": m.chroma,
                                "palette": m.palette,
                            }
                            for m in matches
                        ],
                    }

                if name == "borealis_explain":
                    return engine.explain(
                        limit=int(arguments.get("limit", 8)),
                        offline=bool(arguments.get("offline", False)),
                        policy_override=arguments.get("policy"),
                        query=arguments.get("query"),
                    )

                if name == "borealis_plugins":
                    return {"status": "ok", "plugins": engine.bus.list_plugins()}

                return {"status": "error", "error": f"Unknown tool: {name}"}
            finally:
                engine.catalog.close()
    except Exception as e:
        return {"status": "error", "error": str(e)}


class StdioMCPServer:
    """JSON-RPC 2.0 stdio server implementing the Model Context Protocol."""

    def __init__(self) -> None:
        self.server_info = {"name": "borealis", "version": __version__}

    def handle_request(self, req: Dict[str, Any]) -> Dict[str, Any] | None:
        method = req.get("method")
        msg_id = req.get("id")

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": self.server_info,
                    "capabilities": {"tools": {}},
                },
            }

        if method == "notifications/initialized":
            return None

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"tools": TOOL_DEFINITIONS},
            }

        if method == "tools/call":
            params = req.get("params", {})
            name = params.get("name", "")
            args = params.get("arguments", {})
            res = execute_tool(name, args)
            is_error = res.get("status") == "error"
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res, indent=2)}],
                    "isError": is_error,
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def run(self) -> None:
        for line in sys.stdin:
            line_str = line.strip()
            if not line_str:
                continue
            try:
                req = json.loads(line_str)
                resp = self.handle_request(req)
                if resp is not None:
                    sys.stdout.write(json.dumps(resp) + "\n")
                    sys.stdout.flush()
            except Exception as e:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {e}"},
                }
                sys.stdout.write(json.dumps(err_resp) + "\n")
                sys.stdout.flush()
