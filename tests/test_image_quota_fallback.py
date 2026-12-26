import ast
import io
import os
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image


class FakeGenAITypes:
    @staticmethod
    def GenerateContentConfig(**kwargs):
        return kwargs


class FakeModels:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def list(self):
        return [
            SimpleNamespace(name="models/image-model-b", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/image-model-c", supported_actions=["generateContent"]),
        ]

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        return self.responder(model, len(self.calls))


class FakeClient:
    def __init__(self, responder):
        self.models = FakeModels(responder)


def load_ai_art(client):
    """Load only ai_art from main.py, avoiding the script's publishing side effects."""
    source = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "ai_art"
    )
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {"os": os, "client": client}
    exec(compile(module, "main.py", "exec"), namespace)
    return namespace["ai_art"]


class ImageQuotaFallbackTests(unittest.TestCase):
    def setUp(self):
        self.fake_google = types.ModuleType("google")
        self.fake_google.__path__ = []
        self.fake_genai = types.ModuleType("google.genai")
        self.fake_genai.__path__ = []
        self.fake_genai.types = FakeGenAITypes

    def test_quota_error_stops_model_retries_for_the_process(self):
        def quota_error(model, call_number):
            raise RuntimeError("429 RESOURCE_EXHAUSTED: image generation quota exceeded")

        client = FakeClient(quota_error)
        with patch.dict(sys.modules, {"google": self.fake_google, "google.genai": self.fake_genai}):
            with patch.dict(os.environ, {"IMAGEMODEL": "image-model-a"}):
                ai_art = load_ai_art(client)
                self.assertIsNone(ai_art("science thumbnail"))
                self.assertIsNone(ai_art("second thumbnail"))

        self.assertEqual(len(client.models.calls), 1)

    def test_non_quota_error_can_try_the_next_model(self):
        image_bytes = io.BytesIO()
        Image.new("RGB", (4, 4), (30, 60, 90)).save(image_bytes, format="PNG")
        payload = image_bytes.getvalue()

        def responder(model, call_number):
            if call_number == 1:
                raise RuntimeError("temporary provider error")
            part = SimpleNamespace(inline_data=SimpleNamespace(data=payload))
            content = SimpleNamespace(parts=[part])
            return SimpleNamespace(candidates=[SimpleNamespace(content=content)])

        client = FakeClient(responder)
        with patch.dict(sys.modules, {"google": self.fake_google, "google.genai": self.fake_genai}):
            with patch.dict(os.environ, {"IMAGEMODEL": "image-model-a"}):
                ai_art = load_ai_art(client)
                result = ai_art("science thumbnail")

        self.assertEqual(len(client.models.calls), 2)
        self.assertEqual(result.size, (4, 4))


if __name__ == "__main__":
    unittest.main()
