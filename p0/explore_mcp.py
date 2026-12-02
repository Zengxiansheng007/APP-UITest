"""Newline-delimited JSON-RPC over stdio. Launch with the workbench's pilot root."""
import argparse
import json
from pathlib import Path
import sys

from .exploration import Exploration, load_json
from .explore import IDENTITY, READABLE


def obj(properties=None, required=()):
    return dict(type="object", properties=properties or {}, required=list(required), additionalProperties=False)


STRING = {"type": "string"}
selector = dict(obj({k: STRING for k in sorted(IDENTITY)}), minProperties=1)
plan = obj(dict(action={"enum":["tap", "input", "observe"]}, target=selector, read=selector,
                attribute={"enum":sorted(READABLE)}, value=STRING, expected=STRING,
                timeout_s={"type":"number","minimum":0,"maximum":120}, on_timeout={"enum":["pending","failed"]}),
           ("action","target","read","attribute","expected","timeout_s","on_timeout"))
TOOLS = [
    ("context", "Inspect the selected final case, its steps/data and the pilot before acting.", obj()),
    ("prepare", "After verifying the role, data and start, check live device and create a trace.",
     obj({"confirmed":{"type":"boolean"}}, ["confirmed"])),
    ("observe", "Read a new UIAutomator XML from the selected phone.", obj()),
    ("resume", "Read the pending assertion again, without resending the action.", obj()),
    ("proposal", "Read an optional workbench model suggestion for this selected case.", obj()),
    ("run_step", "Perform the next reviewed step once and read its independent business result.",
     obj({"plan":plan}, ["plan"])),
]


def dispatch(session, req):
    if "id" not in req:
        return None
    response = dict(jsonrpc="2.0", id=req["id"])
    method = req.get("method")
    params = req.get("params", {})
    if method == "initialize":
        result = dict(protocolVersion="2025-03-26", capabilities={"tools":{}},
                      serverInfo=dict(name="android-p0", version="1"))
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = dict(tools=[dict(name=n, description=d, inputSchema=s) for n,d,s in TOOLS])
    elif method == "tools/call":
        def proposal():
            entry = load_json(session.root / "exploration-proposal.json")
            if entry["context"] != session.context():
                raise ValueError("模型建议属于另一用例或试点")
            return entry

        handlers = dict(context=session.context, prepare=session.prepare, observe=session.page,
                        proposal=proposal, run_step=session.step, resume=session.resume)
        name = params.get("name")
        if name not in handlers:
            return dict(**response, error=dict(code=-32602, message="Unknown tool"))
        try:
            args = params.get("arguments", {})
            if set(args) != set(next(s["required"] for n, _, s in TOOLS if n == name)):
                raise ValueError("工具参数与定义不符")
            data = handlers[name](**args)
            content = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
            result = dict(content=[dict(type="text", text=content)])
        except Exception as exc:
            result = dict(isError=True, content=[dict(type="text", text=str(exc))])
    else:
        return dict(**response, error=dict(code=-32601, message="Method not found"))
    return dict(**response, result=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    session = Exploration(parser.parse_args().root)
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
            if isinstance(request, list):
                reply = [item for msg in request if (item := dispatch(session, msg)) is not None]
                if not reply:
                    continue
            else:
                reply = dispatch(session, request)
        except (ValueError, KeyError, TypeError, AttributeError):
            reply = dict(jsonrpc="2.0", id=None, error=dict(code=-32600, message="Invalid request"))
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
