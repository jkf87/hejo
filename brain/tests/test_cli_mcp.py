import asyncio
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from fakemac import FakeMac
from test_loop import ScriptPlanner, click
from hejo import cli
from hejo.protocol import sock_path
from hejo.server import Brain, Limits


class Background:
    """브레인과 가짜 맥을 다른 스레드의 이벤트 루프에서 돌린다."""

    def __init__(self, planner):
        self.planner = planner
        self.ready = threading.Event()
        self.loop = asyncio.new_event_loop()
        self.t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        asyncio.set_event_loop(self.loop)

        async def main():
            self.brain = Brain(lambda: self.planner, Limits(frame_wait=1, result_wait=2, confirm_wait=0.3))
            await self.brain.start()
            self.mac = FakeMac(sock_path())
            await self.mac.connect()
            self.ready.set()
            self.done = asyncio.Event()
            await self.done.wait()
            await self.mac.close()
            await self.brain.close()
        self.loop.run_until_complete(main())

    def __enter__(self):
        self.t.start()
        assert self.ready.wait(5)
        return self

    def __exit__(self, *a):
        self.loop.call_soon_threadsafe(self.done.set)
        self.t.join(5)


def test_cli_run_success(capsys):
    p = ScriptPlanner([[click("7")], [{"op": "stop", "ok": True, "answer": "7"}]])
    with Background(p):
        rc = cli.main(["run", "7 눌러"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["ok"] and out["answer"] == "7" and out["task_id"] and out["text"] == "7 눌러"


def test_cli_run_failure_exit_1(capsys):
    p = ScriptPlanner([[{"op": "stop", "ok": False, "answer": "impossible"}]])
    with Background(p):
        rc = cli.main(["run", "불가능"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out["ok"] is False


def test_cli_without_brain(capsys):
    assert cli.main(["run", "x"]) == 1
    assert "brain not running" in json.loads(capsys.readouterr().out)["error"]
    assert cli.main(["stop"]) == 1


def test_cli_stop(capsys):
    p = ScriptPlanner([lambda n: [click("1")]], delay=0.1)
    with Background(p):
        res = {}
        th = threading.Thread(target=lambda: res.setdefault("rc", cli.main(["run", "계속"])))
        th.start()
        time.sleep(0.5)
        rc_stop = cli.main(["stop"])
        th.join(5)
    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines()]
    assert rc_stop == 0 and res["rc"] == 1
    assert any(l.get("error") == "stopped by control" for l in lines)


def test_doctor_runs(capsys):
    rc = cli.main(["doctor"])
    out = json.loads(capsys.readouterr().out)
    assert set(out["checks"]) >= {"python", "codex", "voice_module", "runs_dir", "brain"}
    assert out["checks"]["brain"]["ok"] is False
    assert rc in (0, 1)


def test_mcp_lists_tools_over_stdio():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "hejo.cli", "mcp"],
                                       env=dict(os.environ))
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = await s.list_tools()
                st = await s.call_tool("status", {})
                return sorted(t.name for t in tools.tools), st
    names, st = asyncio.run(asyncio.wait_for(go(), 30))
    assert names == ["run", "status", "stop"]
    body = json.loads(st.content[0].text)
    assert body["running"] is False


def test_mcp_run_tool_against_brain():
    from hejo import mcp_server
    p = ScriptPlanner([[{"op": "stop", "ok": True, "answer": "42"}]])
    with Background(p):
        r = asyncio.run(mcp_server.run("답"))
        st = asyncio.run(mcp_server.status())
    assert r["ok"] and r["answer"] == "42"
    assert st["running"] and st["last_run"]["answer"] == "42"
