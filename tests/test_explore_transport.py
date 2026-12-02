import os
from io import BytesIO
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from p0.explore_model import ask_provider


class ExplorationTransportTest(unittest.TestCase):
    def test_adapter_encodes_original_and_decodes_proposal_offline(self):
        with patch.dict(os.environ, P0_MODEL_KEY="test-only"), patch(
                "p0.explore_model.build_opener") as factory:
            factory.return_value.open.return_value = BytesIO(
                b'{"choices":[{"message":{"content":"inspect draft"}}]}')
            raw = "样例编号  QW2026\n"
            actual = ask_provider("https://example.invalid/sample", "fixture", raw)
            request = factory.return_value.open.call_args.args[0]
            self.assertEqual(raw, json.loads(request.data)["messages"][-1]["content"])
            self.assertEqual("inspect draft", actual)

    @unittest.skipUnless(os.environ.get("P0_TEST_LOOPBACK") == "1", "opt-in loopback transport")
    def test_model_receives_exact_selected_text_and_returns_next_step_proposal(self):
        captured = []

        class Vendor(BaseHTTPRequestHandler):
            def do_POST(self):
                captured.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"content":"inspect draft"}}]}')

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Vendor) as server:
            worker = threading.Thread(target=server.handle_request, daemon=True)
            worker.start()
            endpoint = f"http://127.0.0.1:{server.server_port}/sample"
            raw = "手机现场  QW2026\n"
            with patch.dict(os.environ, P0_MODEL_KEY="local-test"):
                proposal = ask_provider(endpoint, "fixture", raw)
            worker.join(2)
        self.assertEqual(raw, captured[0]["messages"][-1]["content"])
        self.assertEqual("inspect draft", proposal)

    def test_mcp_initializes_lists_tools_and_reports_unprepared_session(self):
        requests = [dict(id=1, method="initialize", params={"protocolVersion":"2025-03-26"}),
                    dict(method="notifications/initialized"), dict(id=2, method="tools/list"),
                    dict(id=3, method="tools/call", params={"name":"observe","arguments":{}})]
        with tempfile.TemporaryDirectory() as folder:
            messages = "\n".join(json.dumps(dict(jsonrpc="2.0", **r)) for r in requests) + "\n"
            proc = subprocess.run([sys.executable, "-m", "p0.explore_mcp", "--root", folder],
                                  input=messages, text=True, capture_output=True, check=True)
        init, listed, rejected = map(json.loads, proc.stdout.splitlines())
        self.assertEqual("2025-03-26", init["result"]["protocolVersion"])
        self.assertIn("run_step", [tool["name"] for tool in listed["result"]["tools"]])
        self.assertIn("resume", [tool["name"] for tool in listed["result"]["tools"]])
        self.assertTrue(rejected["result"]["isError"])
