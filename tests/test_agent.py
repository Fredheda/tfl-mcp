from unittest.mock import AsyncMock

from langchain_core.tools import tool

import tfl_status_agent.agent as agent
from tfl_status_agent.tools import get_current_time


@tool
def fake_tool() -> str:
    """A fake tool standing in for a real MCP-loaded one."""
    return "fake"


def _capture_create_agent(monkeypatch):
    captured = {}

    def fake_create_agent(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(agent, "create_agent", fake_create_agent)
    return captured


async def test_init_graph_adds_get_current_time_ahead_of_mcp_tools(monkeypatch):
    monkeypatch.setattr(agent, "load_mcp_tools", AsyncMock(return_value=[fake_tool]))
    captured = _capture_create_agent(monkeypatch)

    await agent.GraphHolder().init_graph()

    assert [t.name for t in captured["tools"]] == ["get_current_time", "fake_tool"]


async def test_init_graph_keeps_get_current_time_when_mcp_load_fails(monkeypatch):
    monkeypatch.setattr(
        agent, "load_mcp_tools", AsyncMock(side_effect=ConnectionError("unreachable"))
    )
    captured = _capture_create_agent(monkeypatch)

    await agent.GraphHolder().init_graph()

    assert captured["tools"] == [get_current_time]
