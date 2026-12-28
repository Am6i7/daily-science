"""A bounded, persistent Gemini API router for Daily Science.

The provider's real limits are project-specific and can change in AI Studio.
This module enforces conservative local ceilings and records every request attempt.
"""
from __future__ import annotations

import json
import math
from contextlib import contextmanager
import os
import random
import re
import sqlite3
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo


APPROVED_MODELS: tuple[str, ...] = (
    "gemini-helium",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
)
PACIFIC = ZoneInfo("America/Los_Angeles")


@dataclass(frozen=True)
class ModelLimits:
    rpm: int = 5
    tpm: int = 250_000
    rpd: int = 20

    def __post_init__(self) -> None:
        if self.rpm < 1 or self.tpm < 1 or self.rpd < 1:
            raise ValueError("RPM, TPM and RPD limits must all be positive")


class GeminiRouterError(RuntimeError):
    """Raised when no approved Gemini model can complete a request."""


class LocalQuotaExceeded(GeminiRouterError):
    def __init__(self, model: str, dimension: str, retry_after: int | None = None):
        self.model = model
        self.dimension = dimension
        self.retry_after = retry_after
        suffix = f"; retry after {retry_after}s" if retry_after else ""
        super().__init__(f"{model} local {dimension} ceiling reached{suffix}")


def _env_positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer") from exc
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _model_env_prefix(model: str) -> str:
    base = model.removeprefix("gemini-") if model.startswith("gemini-") else model
    return "GEMINI_" + re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_").upper()


def limits_from_environment(model: str) -> ModelLimits:
    """Read per-model local ceilings; project-specific Google limits may differ."""
    prefix = _model_env_prefix(model)
    return ModelLimits(
        rpm=_env_positive_int(prefix + "_RPM", _env_positive_int("GEMINI_RPM", 5)),
        tpm=_env_positive_int(prefix + "_TPM", _env_positive_int("GEMINI_TPM", 250_000)),
        rpd=_env_positive_int(prefix + "_RPD", _env_positive_int("GEMINI_RPD", 20)),
    )


def estimate_input_tokens(value: Any) -> int:
    """Conservative local estimate used only before provider usage metadata exists."""
    if value is None:
        return 0
    if isinstance(value, str):
        return math.ceil(len(value.encode("utf-8")) / 3)
    if isinstance(value, (bytes, bytearray, memoryview)):
        # Treat every binary image/frame as at least a meaningful visual-token cost.
        return max(512, math.ceil(len(value) / 4096) * 256)
    if isinstance(value, dict):
        return sum(estimate_input_tokens(k) + estimate_input_tokens(v) for k, v in value.items())
    if isinstance(value, (list, tuple, set)):
        return sum(estimate_input_tokens(item) for item in value)

    inline = getattr(value, "inline_data", None)
    if inline is not None:
        data = getattr(inline, "data", None)
        if data:
            return estimate_input_tokens(data)
        return 1024

    text_value = getattr(value, "text", None)
    if isinstance(text_value, str):
        return estimate_input_tokens(text_value)
    data_value = getattr(value, "data", None)
    if isinstance(data_value, (bytes, bytearray, memoryview)):
        return estimate_input_tokens(data_value)
    return 16


def _usage_prompt_tokens(response: Any) -> int | None:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return None
    if isinstance(usage, dict):
        value = usage.get("prompt_token_count") or usage.get("promptTokenCount")
    else:
        value = getattr(usage, "prompt_token_count", None)
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def classify_provider_error(error: BaseException) -> str:
    """Classify Google API errors without retrying permanent request/auth errors."""
    message = str(error).lower()
    if any(term in message for term in ("401", "unauthorized", "api key not valid", "invalid api key")):
        return "authentication"
    if any(term in message for term in ("403", "permission_denied", "permission denied", "forbidden")):
        return "permission"
    if any(term in message for term in ("404", "not_found", "not found", "model not found")):
        return "not_found"
    if any(term in message for term in ("429", "resource_exhausted", "quota exceeded", "rate limit")):
        return "rate_limit"
    if any(term in message for term in (
        "500", "502", "503", "504", "unavailable", "deadline_exceeded",
        "timed out", "timeout", "connection reset", "connectionerror", "name resolution", "remote end closed", "temporarily unavailable",
    )):
        return "transient"
    return "request_error"


class GeminiRouter:
    """Routes text, JSON and image-analysis requests through four approved models."""

    def __init__(
        self,
        client: Any,
        database_path: str | Path | None = None,
        models: tuple[str, ...] | list[str] | None = None,
        preferred_model: str | None = None,
        limits: dict[str, ModelLimits] | None = None,
        max_transient_retries: int | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] | None = None,
        jitter_fn: Callable[[], float] = random.random,
    ) -> None:
        self.client = client
        self.models = tuple(models or APPROVED_MODELS)
        if not self.models or len(set(self.models)) != len(self.models):
            raise ValueError("The approved model list must be non-empty and contain no duplicates")
        self.preferred_model = preferred_model if preferred_model in self.models else self.models[0]
        self.limits = {
            model: (limits or {}).get(model, limits_from_environment(model))
            for model in self.models
        }
        self.max_transient_retries = (
            _env_positive_int("GEMINI_TRANSIENT_RETRIES", 2)
            if max_transient_retries is None else max(0, int(max_transient_retries))
        )
        self.sleep_fn = sleep_fn
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.jitter_fn = jitter_fn
        self.database_path = Path(
            database_path or os.environ.get("GEMINI_USAGE_DB", ".state/gemini_usage.sqlite3")
        )
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_database()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.database_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @contextmanager
    def _database(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _initialize_database(self) -> None:
        with self._database() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS api_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    model TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    created_at_epoch REAL NOT NULL,
                    pacific_day TEXT NOT NULL,
                    estimated_input_tokens INTEGER NOT NULL,
                    actual_input_tokens INTEGER,
                    success INTEGER,
                    error_kind TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_api_calls_model_time "
                "ON api_calls(model, created_at_epoch)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_api_calls_model_day "
                "ON api_calls(model, pacific_day)"
            )

    @staticmethod
    def _aware(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _reserve(self, model: str, estimated_tokens: int, now: datetime | None = None) -> int:
        current = self._aware(now or self.clock())
        epoch = current.timestamp()
        pacific_day = current.astimezone(PACIFIC).date().isoformat()
        limits = self.limits[model]

        with self._database() as conn:
            conn.execute("BEGIN IMMEDIATE")
            recent = conn.execute(
                """
                SELECT COUNT(*) AS requests,
                       COALESCE(SUM(COALESCE(actual_input_tokens, estimated_input_tokens)), 0) AS tokens
                FROM api_calls
                WHERE model = ? AND created_at_epoch >= ?
                """,
                (model, epoch - 60),
            ).fetchone()
            daily = conn.execute(
                "SELECT COUNT(*) AS requests FROM api_calls WHERE model = ? AND pacific_day = ?",
                (model, pacific_day),
            ).fetchone()

            requests_last_minute = int(recent["requests"])
            tokens_last_minute = int(recent["tokens"])
            requests_today = int(daily["requests"])

            if requests_today >= limits.rpd:
                raise LocalQuotaExceeded(model, "RPD")
            if requests_last_minute >= limits.rpm:
                oldest = conn.execute(
                    "SELECT MIN(created_at_epoch) AS oldest FROM api_calls "
                    "WHERE model = ? AND created_at_epoch >= ?",
                    (model, epoch - 60),
                ).fetchone()["oldest"]
                wait = max(1, math.ceil(60 - (epoch - float(oldest)))) if oldest is not None else 60
                raise LocalQuotaExceeded(model, "RPM", wait)
            if tokens_last_minute + estimated_tokens > limits.tpm:
                raise LocalQuotaExceeded(model, "TPM", 60)

            cursor = conn.execute(
                """
                INSERT INTO api_calls
                    (model, created_at_utc, created_at_epoch, pacific_day, estimated_input_tokens)
                VALUES (?, ?, ?, ?, ?)
                """,
                (model, current.isoformat(), epoch, pacific_day, estimated_tokens),
            )
            return int(cursor.lastrowid)

    def _finish(
        self,
        row_id: int,
        success: bool,
        actual_tokens: int | None = None,
        error_kind: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE api_calls
                SET actual_input_tokens = ?, success = ?, error_kind = ?
                WHERE id = ?
                """,
                (actual_tokens, int(success), error_kind, row_id),
            )

    def _ordered_models(self, preferred_model: str | None) -> list[str]:
        preferred = preferred_model if preferred_model in self.models else self.preferred_model
        return [preferred] + [model for model in self.models if model != preferred]

    def generate_content(
        self,
        contents: Any,
        preferred_model: str | None = None,
        config: Any = None,
    ) -> tuple[Any, str]:
        """Generate content and return (response, model_used), rotating on bounded failures."""
        estimated_tokens = max(1, estimate_input_tokens(contents))
        failures: list[str] = []

        for model in self._ordered_models(preferred_model):
            try:
                row_id = self._reserve(model, estimated_tokens)
            except LocalQuotaExceeded as exc:
                failures.append(str(exc))
                continue

            for attempt in range(self.max_transient_retries + 1):
                if attempt:
                    try:
                        row_id = self._reserve(model, estimated_tokens)
                    except LocalQuotaExceeded as exc:
                        failures.append(str(exc))
                        break

                started = time.monotonic()
                try:
                    response = self.client.models.generate_content(
                        model=model, contents=contents, config=config
                    )
                    actual_tokens = _usage_prompt_tokens(response)
                    self._finish(row_id, True, actual_tokens=actual_tokens)
                    print(
                        f"Gemini router: {model} succeeded "
                        f"(input tokens: {actual_tokens or estimated_tokens})"
                    )
                    return response, model
                except Exception as exc:
                    kind = classify_provider_error(exc)
                    self._finish(row_id, False, error_kind=kind)
                    failures.append(f"{model} [{kind}]: {str(exc)[:180]}")

                    if kind in {"authentication", "permission"}:
                        raise GeminiRouterError(
                            f"Gemini credentials or permissions failed ({model}); "
                            "check the API key and Google AI Studio project."
                        ) from exc
                    if kind == "transient" and attempt < self.max_transient_retries:
                        delay = min(20.0, 2.0 * (2 ** attempt)) + (self.jitter_fn() * 1.5)
                        print(
                            f"Gemini router: temporary {kind} on {model}; "
                            f"retry {attempt + 1}/{self.max_transient_retries} in {delay:.1f}s"
                        )
                        self.sleep_fn(delay)
                        continue
                    if kind in {"rate_limit", "not_found", "transient"}:
                        break
                    raise GeminiRouterError(
                        f"Gemini request failed without a safe retry ({model}): {str(exc)[:300]}"
                    ) from exc

        detail = " | ".join(failures[-12:]) or "no model request was attempted"
        raise GeminiRouterError(
            "All four approved Gemini models are unavailable or at their local limits. "
            + detail
        )

    def snapshot(self) -> dict[str, Any]:
        """Return today's Pacific-time request and input-token accounting by model."""
        today = self._aware(self.clock()).astimezone(PACIFIC).date().isoformat()
        rows = []
        with self._connect() as conn:
            for model in self.models:
                row = conn.execute(
                    """
                    SELECT COUNT(*) AS requests,
                           SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) AS successful,
                           SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failed,
                           COALESCE(SUM(COALESCE(actual_input_tokens, estimated_input_tokens)), 0) AS input_tokens
                    FROM api_calls
                    WHERE model = ? AND pacific_day = ?
                    """,
                    (model, today),
                ).fetchone()
                rows.append({
                    "model": model,
                    "limits": asdict(self.limits[model]),
                    "requests": int(row["requests"] or 0),
                    "successful": int(row["successful"] or 0),
                    "failed": int(row["failed"] or 0),
                    "input_tokens_estimated_or_reported": int(row["input_tokens"] or 0),
                })
        return {
            "generated_at_utc": self._aware(self.clock()).isoformat(),
            "quota_day_pacific": today,
            "quota_timezone": "America/Los_Angeles",
            "limits_note": (
                "These are local safety ceilings. Check the project's live Gemini API limits "
                "in Google AI Studio; provider limits and capacity can differ."
            ),
            "models": rows,
        }

    def write_report(self, path: str | Path = "gemini_usage_report.json") -> None:
        Path(path).write_text(
            json.dumps(self.snapshot(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
