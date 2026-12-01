"""Optional, explicitly selected OpenAI-compatible chat completions adapter."""
import json
import os
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def ask_provider(endpoint, model, raw):
    address = urlsplit(endpoint)
    local = address.hostname in {"127.0.0.1", "::1", "localhost"}
    if (not address.hostname or address.username or address.password or address.query or address.fragment
            or (address.scheme != "https" and not (local and address.scheme == "http"))):
        raise ValueError("请使用厂商 HTTPS 完整接口地址，本机回环接口可使用 HTTP")
    if not model.strip() or not raw.strip():
        raise ValueError("请选择模型并提供本步原文")
    key = os.environ.get("P0_MODEL_KEY")
    if not key:
        raise ValueError("请在启动环境中提供 P0_MODEL_KEY")
    payload = dict(model=model, messages=[
        dict(role="system", content="根据这段试点界面原文建议下一步探索的控件或观察方式。"),
        dict(role="user", content=raw)])
    req = Request(endpoint, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers={
        "Content-Type":"application/json", "Authorization": "Bearer " + key})
    with build_opener(NoRedirect).open(req, timeout=45) as response:
        proposal = json.load(response)["choices"][0]["message"]["content"]
    if not isinstance(proposal, str) or not proposal.strip():
        raise ValueError("厂商没有返回可用的文本建议")
    return proposal

