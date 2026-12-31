"""MCP 서버(stdio): run · stop · status. 브레인(serve)이 떠 있어야 run 이 된다."""
from __future__ import annotations

import asyncio

from mcp.server.mcpserver import MCPServer

from . import control

mcp = MCPServer("hejo")


@mcp.tool()
async def run(text: str = "", audio_path: str = "") -> dict:
    """맥 화면을 조작해 지시 하나를 끝낸다. text 나 audio_path(16kHz 모노 WAV) 중 하나를 준다."""
    try:
        r = await asyncio.to_thread(control.run, text or None, audio_path or None)
    except control.ControlError as e:
        return {"ok": False, "error": str(e)}
    r.pop("type", None)
    return r


@mcp.tool()
async def stop() -> dict:
    """하던 일을 멈춘다."""
    try:
        return await asyncio.to_thread(control.stop)
    except control.ControlError as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
async def status() -> dict:
    """브레인이 떠 있는지와 마지막 실행 요약."""
    return await asyncio.to_thread(control.status)


def main():
    mcp.run()
