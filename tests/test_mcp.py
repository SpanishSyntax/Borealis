"""Unit tests for Borealis v0.2 Model Context Protocol (MCP) server."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from borealis.mcp import StdioMCPServer, execute_tool


@pytest.fixture
def isolated_mcp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    wp_dir = tmp_path / "walls"
    wp_dir.mkdir()
    img = wp_dir / "alpine_mist.png"
    Image.new("RGB", (64, 64), (70, 90, 120)).save(img, "PNG")
    Path(f"{img}.json").write_text(
        json.dumps({"tags": ["mood:calm", "subject:mountain"], "artist": "Friedrich"}),
        encoding="utf-8",
    )

    cfg = tmp_path / "borealis.toml"
    cfg.write_text(
        f'[general]\ntarget = "none"\ncooldown = 0\n'
        f'catalog_path = "{tmp_path / "cat.db"}"\n'
        f'state_dir = "{tmp_path / "state"}"\n'
        f'wallpaper_dirs = ["{wp_dir}"]\n'
        f'[location]\nlatitude = 52.0\nlongitude = 4.35\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("BOREALIS_CONFIG", str(cfg))
    return img


def test_mcp_initialize() -> None:
    server = StdioMCPServer()
    req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test-agent", "version": "1.0"},
        },
    }
    resp = server.handle_request(req)
    assert resp is not None
    assert resp["id"] == 1
    assert resp["result"]["serverInfo"]["name"] == "borealis"
    assert resp["result"]["protocolVersion"] == "2024-11-05"


def test_mcp_tools_list() -> None:
    server = StdioMCPServer()
    req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    resp = server.handle_request(req)
    assert resp is not None
    tools = resp["result"]["tools"]
    tool_names = [t["name"] for t in tools]
    assert "borealis_status" in tool_names
    assert "borealis_pick" in tool_names
    assert "borealis_apply" in tool_names
    assert "borealis_explain" in tool_names
    assert "borealis_search" in tool_names
    assert "borealis_plugins" in tool_names


def test_mcp_ping() -> None:
    server = StdioMCPServer()
    req = {"jsonrpc": "2.0", "id": 3, "method": "ping"}
    resp = server.handle_request(req)
    assert resp == {"jsonrpc": "2.0", "id": 3, "result": {}}


def test_mcp_unknown_method() -> None:
    server = StdioMCPServer()
    req = {"jsonrpc": "2.0", "id": 4, "method": "unknown/method"}
    resp = server.handle_request(req)
    assert resp is not None
    assert "error" in resp
    assert resp["error"]["code"] == -32601


def test_execute_borealis_status_offline(isolated_mcp_env: Path) -> None:
    res = execute_tool("borealis_status", {"offline": True})
    assert res["status"] == "ok"
    assert "timestamp" in res
    assert "mood" in res
    assert "tags" in res
    assert "context" in res
    assert res["indexed_wallpapers"] == 1
    assert isinstance(res["context"], dict)


def test_execute_unknown_tool(isolated_mcp_env: Path) -> None:
    res = execute_tool("nonexistent_tool", {})
    assert res["status"] == "error"
    assert "Unknown tool" in res["error"]


def test_mcp_tools_call_handler(isolated_mcp_env: Path) -> None:
    server = StdioMCPServer()
    req = {
        "jsonrpc": "2.0",
        "id": 10,
        "method": "tools/call",
        "params": {
            "name": "borealis_status",
            "arguments": {"offline": True},
        },
    }
    resp = server.handle_request(req)
    assert resp is not None
    assert resp["id"] == 10
    content = resp["result"]["content"]
    assert len(content) == 1
    assert content[0]["type"] == "text"
    parsed = json.loads(content[0]["text"])
    assert parsed["status"] == "ok"
    assert "mood" in parsed
    assert "context" in parsed


def test_mcp_search_explain_and_plugins_isolated(isolated_mcp_env: Path) -> None:
    search_res = execute_tool("borealis_search", {"query": "Friedrich"})
    assert search_res["status"] == "ok"
    assert search_res["count"] == 1
    assert search_res["results"][0]["path"] == str(isolated_mcp_env.resolve())

    explain_res = execute_tool("borealis_explain", {"limit": 5, "offline": True})
    assert explain_res["status"] == "ok"
    assert explain_res["total_candidates"] == 1
    assert len(explain_res["top"]) == 1

    plugins_res = execute_tool("borealis_plugins", {})
    assert plugins_res["status"] == "ok"
    names = {p["name"] for p in plugins_res["plugins"]}
    assert {"solar", "weather", "desktop", "audio", "music", "taste"} <= names
