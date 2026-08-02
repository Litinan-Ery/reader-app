import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from backend.vision.ollama_vision import OllamaVisionEngine, _clean_description


class _Handler(BaseHTTPRequestHandler):
    responses = {}
    last_payload = None
    requests = []

    def do_GET(self):
        if self.path == "/api/tags":
            body = json.dumps({"models": [{"name": "minicpm-v4.6:q8_0"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode())
        _Handler.last_payload = payload
        _Handler.requests.append((self.path, payload))
        body = json.dumps(_Handler.responses.get(self.path, {})).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class OllamaVisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        _Handler.requests = []
        _Handler.last_payload = None

    def _engine(self):
        return OllamaVisionEngine(
            base_url=f"http://127.0.0.1:{self.port}",
            model="minicpm-v4.6:q8_0",
            timeout=10,
        )

    def test_health_check_finds_model(self):
        engine = self._engine()
        self.assertTrue(engine.health_check())

    def test_describe_image_posts_base64_and_cleans_markdown(self):
        _Handler.responses["/api/chat"] = {
            "message": {"content": "**这是一张** `图表`：销售额上升 20%。"}
        }
        engine = self._engine()
        # 1x1 transparent PNG (valid image for the preprocessor).
        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        result = engine.describe_image(
            {"image_data": base64.b64encode(tiny_png).decode()},
            alt="季度销售图",
            context="第三季度",
        )
        self.assertIsNone(result["error"])
        self.assertIn("销售额上升", result["description"])
        self.assertNotIn("**", result["description"])
        # request shape: image present, num_ctx bounded, keep_alive set
        payload = _Handler.last_payload
        self.assertEqual(payload["model"], "minicpm-v4.6:q8_0")
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["options"]["num_ctx"], 8192)
        self.assertTrue(payload["messages"][0]["images"][0])
        self.assertIn("图片说明", payload["messages"][0]["content"])

    def test_describe_image_error_is_captured_not_raised(self):
        _Handler.responses["/api/chat"] = {"message": {"content": ""}}
        engine = self._engine()
        result = engine.describe_image({"image_data": base64.b64encode(b"x").decode()})
        self.assertIsNone(result["description"])
        self.assertTrue(result["error"])

    def test_missing_source_rejected(self):
        engine = self._engine()
        result = engine.describe_image({})
        self.assertIsNone(result["description"])
        self.assertIn("image_url", result["error"])

    def test_non_image_url_rejected_before_http(self):
        engine = self._engine()
        result = engine.describe_image({"image_url": "file:///etc/passwd"})
        self.assertIsNone(result["description"])
        self.assertIn("http", result["error"])

    def test_clean_description_caps_length(self):
        text = "好" * 500
        out = _clean_description(text, 300)
        self.assertLessEqual(len(out), 301)
        self.assertTrue(out.endswith("。"))


if __name__ == "__main__":
    unittest.main()
