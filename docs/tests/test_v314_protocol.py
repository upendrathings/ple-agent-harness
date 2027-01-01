"""Local transport checks. A scripted evaluator and handler, no cloud or Docker."""
import asyncio
import base64
import json
from pathlib import Path
import sys
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import harness
import protocol


async def handler(session):
    if session.instruction == "cancel":
        await session.exec("echo pending")
    if session.instruction == "file":
        result = await session.write_bytes("example.txt",b"test content")
        assert result["ok"]
        data, _ = await session.read_bytes("example.txt")
        return data.decode()
    client = harness.MCP(session, "fixture", session.mcp_servers[0]["url"])
    await client.connect()
    assert client.tools[0]["name"] == 'probe'
    return await client.call("probe", {})


async def exercise(uri, case):
    files = {}
    rpc_methods = []
    async with websockets.connect(uri,proxy=None) as ws:
        await ws.send(json.dumps({"type":"task","instruction":case, "limits":{"agent_timeout_sec":30},
                                  "mcp_servers":[{"name":"fixture","url":"http://fixture.invalid/mcp"}]}))
        async for raw in ws:
            req = json.loads(raw)
            kind = req['type']
            if kind=='done':
                if case=='file':
                    assert req['final_message']=='test content'
                elif case=='mcp':
                    assert rpc_methods==['initialize','notifications/initialized','tools/list','tools/call']
                    assert req['final_message']=='fixture result'
                else:
                    assert req['final_message']
                print('PASS',case)
                return
            if case=='cancel':
                assert kind=='exec'
                await ws.send(json.dumps({"type":"cancel","reason":"test"}))
                continue
            res = {"type":"result","id":req['id'],"ok":True}
            if kind=='write_file':
                files[req['path']]=req['content_b64']
            elif kind=='read_file':
                res['content_b64']=files[req['path']]
            elif kind=='http':
                data = json.loads(base64.b64decode(req['body_b64']))
                method = data['method']
                rpc_methods.append(method)
                value = {'initialize':{'protocolVersion':'2025-06-18'},'notifications/initialized':{},
                         'tools/list':{'tools':[{'name':'probe'}]},'tools/call':{'content':[{'type':'text','text':'fixture result'}]}}[method]
                answer = {"id":data.get('id'),"jsonrpc":"2.0","result":value}
                res.update(status=200,headers={},body_b64=base64.b64encode(json.dumps(answer).encode()).decode())
            else:
                raise ValueError(kind)
            await ws.send(json.dumps(res))
        raise AssertionError("Expected done")


async def main():
    async with websockets.serve(lambda ws: protocol._handle(ws, handler),'127.0.0.1',0) as srv:
        uri = 'ws://127.0.0.1:%d' % srv.sockets[0].getsockname()[1]
        for case in ('file','mcp','cancel'):
            await asyncio.wait_for(exercise(uri,case),timeout=12)


if __name__ == '__main__':
    asyncio.run(main())
