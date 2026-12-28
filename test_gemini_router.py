import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from gemini_router import (
    APPROVED_MODELS,
    GeminiRouter,
    GeminiRouterError,
    LocalQuotaExceeded,
    ModelLimits,
)


class FakeModels:
    def __init__(self, actions=None):
        self.actions = actions or {}
        self.calls = []

    def generate_content(self, model, contents, config=None):
        self.calls.append(model)
        queue = self.actions.get(model, [])
        if queue:
            item = queue.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        return SimpleNamespace(usage_metadata=SimpleNamespace(prompt_token_count=25), text="{}")


class FakeClient:
    def __init__(self, actions=None):
        self.models = FakeModels(actions)


class GeminiRouterTests(unittest.TestCase):
    def make_router(self, folder, **kwargs):
        return GeminiRouter(
            FakeClient(kwargs.pop("actions", None)),
            database_path=Path(folder) / "usage.sqlite3",
            sleep_fn=lambda _seconds: None,
            jitter_fn=lambda: 0.0,
            **kwargs,
        )

    def test_only_four_approved_models_are_default(self):
        self.assertEqual(len(APPROVED_MODELS), 4)
        self.assertEqual(
            APPROVED_MODELS,
            (
                "gemini-helium",
                "gemini-4-hydrogen",
                "gemini-3.8-flash",
                "gemini-3.5-flash-lite",
            ),
        )

    def test_unknown_preferred_model_cannot_expand_allowlist(self):
        with tempfile.TemporaryDirectory() as folder:
            client = FakeClient()
            router = GeminiRouter(
                client,
                database_path=Path(folder) / "usage.sqlite3",
                preferred_model="unapproved-model",
                sleep_fn=lambda _seconds: None,
            )
            _, used = router.generate_content("hello")
            self.assertEqual(used, APPROVED_MODELS[0])
            self.assertEqual(client.models.calls, [APPROVED_MODELS[0]])

    def test_daily_quota_rolls_over_at_midnight_pacific(self):
        now = [datetime(2026, 12, 29, 7, 59, tzinfo=timezone.utc)]
        with tempfile.TemporaryDirectory() as folder:
            router = self.make_router(
                folder,
                models=("model-a",),
                limits={"model-a": ModelLimits(rpm=10, tpm=10_000, rpd=1)},
                clock=lambda: now[0],
            )
            router._reserve("model-a", 20)
            with self.assertRaises(LocalQuotaExceeded) as raised:
                router._reserve("model-a", 20)
            self.assertEqual(raised.exception.dimension, "RPD")

            now[0] = datetime(2026, 12, 29, 8, 1, tzinfo=timezone.utc)
            router._reserve("model-a", 20)
            self.assertEqual(router.snapshot()["quota_day_pacific"], "2026-12-29")

    def test_rpm_and_tpm_local_ceilings_are_enforced(self):
        with tempfile.TemporaryDirectory() as folder:
            rpm_router = self.make_router(
                folder,
                models=("model-a",),
                limits={"model-a": ModelLimits(rpm=1, tpm=1000, rpd=10)},
            )
            rpm_router._reserve("model-a", 10)
            with self.assertRaises(LocalQuotaExceeded) as rpm_error:
                rpm_router._reserve("model-a", 10)
            self.assertEqual(rpm_error.exception.dimension, "RPM")

        with tempfile.TemporaryDirectory() as folder:
            tpm_router = self.make_router(
                folder,
                models=("model-a",),
                limits={"model-a": ModelLimits(rpm=10, tpm=10, rpd=10)},
            )
            tpm_router._reserve("model-a", 9)
            with self.assertRaises(LocalQuotaExceeded) as tpm_error:
                tpm_router._reserve("model-a", 2)
            self.assertEqual(tpm_error.exception.dimension, "TPM")

    def test_503_retries_are_bounded_then_fallback(self):
        actions = {
            "model-a": [
                RuntimeError("503 UNAVAILABLE: temporary overload"),
                RuntimeError("503 UNAVAILABLE: temporary overload"),
            ],
            "model-b": [
                SimpleNamespace(usage_metadata=SimpleNamespace(prompt_token_count=42), text="ok")
            ],
        }
        with tempfile.TemporaryDirectory() as folder:
            client = FakeClient(actions)
            router = GeminiRouter(
                client,
                database_path=Path(folder) / "usage.sqlite3",
                models=("model-a", "model-b"),
                max_transient_retries=1,
                sleep_fn=lambda _seconds: None,
                jitter_fn=lambda: 0.0,
            )
            response, model = router.generate_content("brief prompt")
            self.assertEqual(model, "model-b")
            self.assertEqual(response.text, "ok")
            self.assertEqual(client.models.calls, ["model-a", "model-a", "model-b"])
            report = router.snapshot()["models"]
            self.assertEqual(report[0]["failed"], 2)
            self.assertEqual(report[1]["successful"], 1)
            self.assertEqual(report[1]["input_tokens_estimated_or_reported"], 42)

    def test_429_rotates_to_next_approved_model_without_retry_loop(self):
        actions = {
            "model-a": [RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")],
            "model-b": [SimpleNamespace(usage_metadata=None, text="ok")],
        }
        with tempfile.TemporaryDirectory() as folder:
            client = FakeClient(actions)
            router = GeminiRouter(
                client,
                database_path=Path(folder) / "usage.sqlite3",
                models=("model-a", "model-b"),
                max_transient_retries=2,
                sleep_fn=lambda _seconds: None,
            )
            _, model = router.generate_content("brief prompt")
            self.assertEqual(model, "model-b")
            self.assertEqual(client.models.calls, ["model-a", "model-b"])

    def test_403_resource_exhausted_is_rate_limit_not_permission(self):
        actions = {
            "model-a": [RuntimeError("403 RESOURCE_EXHAUSTED: quota exceeded")],
            "model-b": [SimpleNamespace(usage_metadata=None, text="ok")],
        }
        with tempfile.TemporaryDirectory() as folder:
            client = FakeClient(actions)
            router = GeminiRouter(
                client,
                database_path=Path(folder) / "usage.sqlite3",
                models=("model-a", "model-b"),
            )
            _, model = router.generate_content("brief prompt")
            self.assertEqual(model, "model-b")
            self.assertEqual(client.models.calls, ["model-a", "model-b"])

    def test_404_model_not_found_is_skipped(self):
        actions = {
            "model-a": [RuntimeError("404 NOT_FOUND: model not found")],
            "model-b": [SimpleNamespace(usage_metadata=None, text="ok")],
        }
        with tempfile.TemporaryDirectory() as folder:
            client = FakeClient(actions)
            router = GeminiRouter(
                client,
                database_path=Path(folder) / "usage.sqlite3",
                models=("model-a", "model-b"),
            )
            _, model = router.generate_content("brief prompt")
            self.assertEqual(model, "model-b")
            self.assertEqual(client.models.calls, ["model-a", "model-b"])

    def test_bad_request_fails_fast_instead_of_burning_other_models(self):
        actions = {"model-a": [RuntimeError("400 INVALID_ARGUMENT: malformed input")]}
        with tempfile.TemporaryDirectory() as folder:
            client = FakeClient(actions)
            router = GeminiRouter(
                client,
                database_path=Path(folder) / "usage.sqlite3",
                models=("model-a", "model-b"),
            )
            with self.assertRaises(GeminiRouterError):
                router.generate_content("brief prompt")
            self.assertEqual(client.models.calls, ["model-a"])


if __name__ == "__main__":
    unittest.main()
