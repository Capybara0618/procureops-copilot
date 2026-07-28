from __future__ import annotations

import json
from collections import deque
from threading import BoundedSemaphore, Lock
from time import monotonic, perf_counter, sleep

import httpx


class OpenAICompatibleGateway:
    """Small reliability boundary around an OpenAI-compatible JSON endpoint."""

    RETRYABLE_STATUS_CODES = {408, 409, 429, 500, 502, 503, 504}

    def __init__(
        self,
        *,
        api_base: str = "",
        api_key: str = "",
        model: str = "",
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        max_concurrency: int = 4,
        max_output_tokens: int = 1200,
        circuit_failure_threshold: int = 5,
        circuit_cooldown_seconds: float = 30.0,
        input_cost_per_million: float = 0.0,
        output_cost_per_million: float = 0.0,
    ) -> None:
        self.api_base = api_base
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = max(float(timeout_seconds), 1.0)
        self.max_retries = max(int(max_retries), 0)
        self.max_output_tokens = max(int(max_output_tokens), 128)
        self.circuit_failure_threshold = max(int(circuit_failure_threshold), 1)
        self.circuit_cooldown_seconds = max(float(circuit_cooldown_seconds), 1.0)
        self.input_cost_per_million = max(float(input_cost_per_million), 0.0)
        self.output_cost_per_million = max(float(output_cost_per_million), 0.0)
        self._semaphore = BoundedSemaphore(max(int(max_concurrency), 1))
        self._metrics_lock = Lock()
        self._metrics: dict[str, int | float] = {
            "requests": 0,
            "successes": 0,
            "failures": 0,
            "retries": 0,
            "fallbacks": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "total_latency_ms": 0.0,
            "last_latency_ms": 0.0,
            "estimated_cost_usd": 0.0,
        }
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        self._latency_samples_ms: deque[float] = deque(maxlen=512)

    def runtime_info(self) -> dict[str, object]:
        with self._metrics_lock:
            metrics = dict(self._metrics)
            successes = int(metrics["successes"])
            metrics["average_latency_ms"] = round(float(metrics["total_latency_ms"]) / max(successes, 1), 2)
            metrics["circuit_open"] = monotonic() < self._circuit_open_until
            metrics["consecutive_failures"] = self._consecutive_failures
            samples = sorted(self._latency_samples_ms)
            metrics["latency_sample_count"] = len(samples)
            metrics["latency_p50_ms"] = round(self._sample_percentile(samples, 0.5), 2)
            metrics["latency_p95_ms"] = round(self._sample_percentile(samples, 0.95), 2)
        return {
            "provider": "openai_compatible" if self.api_key else "deterministic_fallback",
            "model": self.model if self.api_key else "local-rules-v1",
            "structured_output": bool(self.api_key),
            "reliability": {
                "timeout_seconds": self.timeout_seconds,
                "max_retries": self.max_retries,
                "max_output_tokens": self.max_output_tokens,
                "circuit_failure_threshold": self.circuit_failure_threshold,
            },
            "metrics": metrics,
        }

    def chat_json_object(self, *, system_prompt: str, user_prompt: str) -> dict[str, object]:
        parsed = json.loads(self.chat_json(system_prompt=system_prompt, user_prompt=user_prompt))
        if not isinstance(parsed, dict):
            raise ValueError("Model response must be a JSON object.")
        return parsed

    def chat_json(self, *, system_prompt: str, user_prompt: str) -> str:
        base_url = self.api_base.rstrip("/") if self.api_base else "https://api.openai.com/v1"
        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model or "gpt-4o-mini",
            "temperature": 0.1,
            "max_tokens": self.max_output_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        self._assert_circuit_closed()
        acquired = self._semaphore.acquire(timeout=self.timeout_seconds)
        if not acquired:
            raise RuntimeError("LLM concurrency limit wait timed out.")
        started = perf_counter()
        with self._metrics_lock:
            self._metrics["requests"] = int(self._metrics["requests"]) + 1
        try:
            last_error: Exception | None = None
            data: dict[str, object] = {}
            with httpx.Client(timeout=self.timeout_seconds) as client:
                for attempt in range(self.max_retries + 1):
                    try:
                        response = client.post(url, headers=headers, json=payload)
                        if response.status_code in self.RETRYABLE_STATUS_CODES:
                            raise httpx.HTTPStatusError(
                                f"Retryable model gateway status: {response.status_code}",
                                request=response.request,
                                response=response,
                            )
                        response.raise_for_status()
                        parsed = response.json()
                        if not isinstance(parsed, dict):
                            raise ValueError("Model gateway response must be a JSON object.")
                        data = parsed
                        self._record_model_success(data, started=started)
                        break
                    except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError) as exc:
                        last_error = exc
                        retryable = not isinstance(exc, httpx.HTTPStatusError) or (
                            exc.response.status_code in self.RETRYABLE_STATUS_CODES
                        )
                        if not retryable or attempt >= self.max_retries:
                            self._record_model_failure(started=started)
                            raise
                        with self._metrics_lock:
                            self._metrics["retries"] = int(self._metrics["retries"]) + 1
                        sleep(self._retry_delay(attempt, exc))
                else:  # pragma: no cover - loop always exits by success or exception
                    self._record_model_failure(started=started)
                    raise RuntimeError("Model gateway retry loop exhausted.") from last_error
        finally:
            self._semaphore.release()
        choices = data.get("choices") or []
        if not isinstance(choices, list) or not choices:
            return ""
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        return str(message.get("content") or "").strip()

    def record_fallback(self) -> None:
        with self._metrics_lock:
            self._metrics["fallbacks"] = int(self._metrics["fallbacks"]) + 1

    def _assert_circuit_closed(self) -> None:
        with self._metrics_lock:
            if monotonic() < self._circuit_open_until:
                raise RuntimeError("Model gateway circuit breaker is open.")

    def _record_model_success(self, data: dict[str, object], *, started: float) -> None:
        elapsed_ms = round((perf_counter() - started) * 1000, 2)
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        with self._metrics_lock:
            self._metrics["successes"] = int(self._metrics["successes"]) + 1
            self._metrics["last_latency_ms"] = elapsed_ms
            self._metrics["total_latency_ms"] = float(self._metrics["total_latency_ms"]) + elapsed_ms
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                self._metrics[key] = int(self._metrics[key]) + int(usage.get(key, 0) or 0)
            prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
            completion_tokens = int(usage.get("completion_tokens", 0) or 0)
            request_cost = (
                prompt_tokens * self.input_cost_per_million + completion_tokens * self.output_cost_per_million
            ) / 1_000_000
            self._metrics["estimated_cost_usd"] = round(float(self._metrics["estimated_cost_usd"]) + request_cost, 8)
            self._latency_samples_ms.append(elapsed_ms)
            self._consecutive_failures = 0
            self._circuit_open_until = 0.0

    def _record_model_failure(self, *, started: float) -> None:
        elapsed_ms = round((perf_counter() - started) * 1000, 2)
        with self._metrics_lock:
            self._metrics["failures"] = int(self._metrics["failures"]) + 1
            self._metrics["last_latency_ms"] = elapsed_ms
            self._metrics["total_latency_ms"] = float(self._metrics["total_latency_ms"]) + elapsed_ms
            self._latency_samples_ms.append(elapsed_ms)
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.circuit_failure_threshold:
                self._circuit_open_until = monotonic() + self.circuit_cooldown_seconds

    @staticmethod
    def _sample_percentile(ordered: list[float], quantile: float) -> float:
        if not ordered:
            return 0.0
        position = (len(ordered) - 1) * quantile
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)

    @staticmethod
    def _retry_delay(attempt: int, exc: Exception) -> float:
        if isinstance(exc, httpx.HTTPStatusError):
            retry_after = exc.response.headers.get("Retry-After", "")
            try:
                return min(max(float(retry_after), 0.0), 5.0)
            except ValueError:
                pass
        return min(0.25 * (2**attempt), 2.0)
