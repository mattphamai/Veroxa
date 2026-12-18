"""Apple Silicon MLX local provider via OpenAI-compatible server (`mlx_lm.server` / `oMLX`).

Primary 128 GB Apple Silicon default:
    `nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit` (~60.8 GB weights, 35B MoE / 3B active,
    native 1M context, keeps 1207 MTP draft head).
Optional stock baseline for A/B evals via `MLX_MODEL`:
    `mlx-community/Qwen4-35B-A3B-8bit`

Supports task-specific latency tuning:
- Live voice turns, icebreakers & moderation (`enable_thinking=False`):
  disables chain-of-thought (`chat_template_kwargs={"enable_thinking": False}`)
  and supports SSE token streaming for sub-second TTFT.
- Deep compatibility & post-call Vibe DNA extraction (`reasoning_effort="medium"`):
  enables structured reasoning before Pydantic v2 JSON emission, automatically
  normalizing `"medium"` -> `"low"` if a Qwen4 Jinja template only accepts
  `("off", "low", "high", "xhigh")`.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from typing import Any

import httpx

from app.core.sanitizer import sanitize_user_text
from app.providers.base import LLMProvider, ProviderError

DEFAULT_MLX_BASE_URL = "http://localhost:8080/v1"
DEFAULT_MLX_MODEL = "nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit"
STOCK_MLX_FALLBACK_MODEL = "mlx-community/Qwen4-35B-A3B-8bit"

_INLINE_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_UNCLOSED_THINK_RE = re.compile(r"^<think>.*?(?=\{)", re.DOTALL | re.IGNORECASE)


def strip_thinking_blocks(text: str) -> str:
    """Remove inline `<think>...</think>` blocks from raw completion content."""
    if not text:
        return ""
    cleaned = _INLINE_THINK_RE.sub("", text)
    if "<think>" in cleaned.lower():
        cleaned = _UNCLOSED_THINK_RE.sub("", cleaned)
    return cleaned.strip()


def probe_mlx_models(
    base_url: str = DEFAULT_MLX_BASE_URL, timeout: float = 1.5
) -> list[dict[str, Any]]:
    """Return models advertised by `/v1/models` without triggering model downloads."""
    url = f"{base_url.rstrip('/')}/models"
    try:
        resp = httpx.get(url, timeout=timeout)
        if resp.status_code != 200:
            return []
        data = resp.json().get("data") or []
        return [dict(item) for item in data if isinstance(item, dict)]
    except Exception:
        return []


class MLXProvider(LLMProvider):
    name = "mlx"

    def __init__(
        self,
        base_url: str = DEFAULT_MLX_BASE_URL,
        model: str = DEFAULT_MLX_MODEL,
        *,
        api_key: str = "mlx-local",
        timeout: float = 120.0,
        temperature: float = 0.35,
        max_tokens: int = 1024,
        enable_thinking: bool | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.model = (model or "").strip()
        self.api_key = api_key
        self.timeout = timeout
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.enable_thinking = enable_thinking
        self.reasoning_effort = reasoning_effort
        self.last_ttft_ms: int | None = None

    def is_configured(self) -> bool:
        return bool(self.base_url and self.model)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _build_messages(
        self, prompt: str, system: str | None = None
    ) -> list[dict[str, str]]:
        # Defense-in-depth: strip ChatML/tool control tokens from prompt body
        safe_prompt = sanitize_user_text(prompt)
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": safe_prompt})
        return messages

    def _build_payload(
        self,
        messages: list[dict[str, str]],
        *,
        stream: bool = False,
        effort_override: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": stream,
        }
        # Qwen4 templates forbid passing enable_thinking=false simultaneously with reasoning_effort
        if self.enable_thinking is False:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        else:
            effort = (
                effort_override
                if effort_override is not None
                else self.reasoning_effort
            )
            if effort:
                payload["reasoning_effort"] = effort
            elif self.enable_thinking is True:
                payload["chat_template_kwargs"] = {"enable_thinking": True}
        return payload

    def generate(self, prompt: str, system: str | None = None) -> str:
        self.require_configured()
        messages = self._build_messages(prompt, system=system)
        url = f"{self.base_url}/chat/completions"

        started = time.perf_counter()
        try:
            resp = httpx.post(
                url,
                headers=self._headers(),
                json=self._build_payload(messages, stream=False),
                timeout=self.timeout,
            )
            # Qwen4 Jinja templates on oMLX accept ('off', 'low', 'high', 'xhigh')
            # and reject 'medium' — transparently normalize to 'low' on template error.
            if (
                resp.status_code in (400, 422, 500)
                and self.reasoning_effort == "medium"
                and "reasoning effort" in resp.text.lower()
            ):
                resp = httpx.post(
                    url,
                    headers=self._headers(),
                    json=self._build_payload(
                        messages, stream=False, effort_override="low"
                    ),
                    timeout=self.timeout,
                )
            resp.raise_for_status()
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise ProviderError(
                f"MLX request failed ({exc}). Is mlx_lm.server / oMLX running at "
                f"{self.base_url} with model '{self.model}'?"
            ) from exc

        elapsed_ms = round((time.perf_counter() - started) * 1000)
        data = resp.json()
        try:
            msg = data["choices"][0]["message"]
            raw_content = msg.get("content")
            if raw_content is None:
                raw_content = ""
            text = strip_thinking_blocks(str(raw_content))
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"Unexpected MLX response shape: {data!r}") from exc

        usage = data.get("usage") or {}
        timings = data.get("timings") or {}
        prompt_ms = timings.get("prompt_ms")
        self.last_ttft_ms = (
            round(float(prompt_ms)) if prompt_ms is not None else elapsed_ms
        )
        self.last_usage = {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "estimated": False,
            "ttft_ms": self.last_ttft_ms,
            "tokens_per_sec": timings.get("predicted_per_second"),
        }
        return text

    def stream(self, prompt: str, system: str | None = None) -> Iterator[str]:
        """Stream live token deltas over SSE (`enable_thinking=False` for sub-second TTFT)."""
        self.require_configured()
        messages = self._build_messages(prompt, system=system)
        url = f"{self.base_url}/chat/completions"
        payload = self._build_payload(messages, stream=True)

        started = time.perf_counter()
        first_token_seen = False
        collected: list[str] = []
        in_think_tag = False
        usage_meta: dict[str, Any] = {}

        try:
            with httpx.stream(
                "POST",
                url,
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            ) as resp:
                resp.raise_for_status()
                for raw_line in resp.iter_lines():
                    line = raw_line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("usage"):
                        usage_meta = chunk["usage"]
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    piece = delta.get("content")
                    if not piece:
                        continue
                    text_piece = str(piece)
                    if "<think>" in text_piece.lower():
                        in_think_tag = True
                    if in_think_tag:
                        if "</think>" in text_piece.lower():
                            in_think_tag = False
                            after = re.split(
                                r"</think>", text_piece, flags=re.IGNORECASE
                            )[-1]
                            if after:
                                text_piece = after
                            else:
                                continue
                        else:
                            continue
                    if not first_token_seen:
                        first_token_seen = True
                        self.last_ttft_ms = round(
                            (time.perf_counter() - started) * 1000
                        )
                    collected.append(text_piece)
                    yield text_piece
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise ProviderError(
                f"MLX stream failed ({exc}). Check MLX server at {self.base_url}."
            ) from exc

        full_text = "".join(collected)
        self.last_usage = {
            "prompt_tokens": usage_meta.get("prompt_tokens")
            or max(10, len(prompt.split())),
            "completion_tokens": usage_meta.get("completion_tokens")
            or max(1, len(full_text.split())),
            "estimated": not bool(usage_meta.get("completion_tokens")),
            "ttft_ms": self.last_ttft_ms,
        }
