"""Groq and Gemini clients over plain HTTPS (no SDK dependencies).

Every call has a timeout. Timeouts, 429 and 5xx are retryable; auth and
malformed responses are not. Requests and responses are never logged.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.intelligence.prompts import CLASSIFY_SYSTEM, TRANSLATE_SYSTEM, VISION_PROMPT, fence
from app.intelligence.schemas import ClassificationResult, TranscriptionResult, TranslationResult, VisionResult

GROQ_BASE = "https://api.groq.com/openai/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_LANG = {"english": "en", "tamil": "ta", "en": "en", "ta": "ta"}


class ProviderError(Exception):
    def __init__(self, code: str, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def _check(response: httpx.Response) -> None:
    if response.status_code == 429:
        raise ProviderError("provider_rate_limited", True)
    if response.status_code >= 500:
        raise ProviderError("provider_error", True)
    if response.status_code == 404:
        raise ProviderError("model_unavailable", False)
    if response.status_code in (401, 403):
        raise ProviderError("provider_auth", False)
    if response.status_code in (408, 409):
        raise ProviderError(f"provider_http_{response.status_code}", True)
    if response.status_code >= 400:
        # Status code only (never the body) so failures stay diagnosable without leaking data.
        raise ProviderError(f"provider_http_{response.status_code}", False)


def _json_object(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        raise ProviderError("malformed_output", False) from None
    if not isinstance(value, dict):
        raise ProviderError("malformed_output", False)
    return value


class AIProviders:
    """Real providers. Tests replace this with fakes through set_providers()."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def _groq_key(self) -> str:
        key = self.settings.GROQ_API_KEY.get_secret_value()
        if not key:
            raise ProviderError("not_configured", False)
        return key

    async def _post(self, url: str, **kwargs: Any) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=self.settings.AI_PROVIDER_TIMEOUT_SECONDS) as client:
                response = await client.post(url, **kwargs)
        except httpx.TimeoutException:
            raise ProviderError("provider_timeout", True) from None
        except httpx.HTTPError:
            raise ProviderError("provider_error", True) from None
        _check(response)
        return response

    async def transcribe(self, audio: bytes, content_type: str, extension: str, language_hint: str) -> TranscriptionResult:
        headers = {"Authorization": f"Bearer {self._groq_key()}"}
        model = self.settings.GROQ_TRANSCRIPTION_MODEL
        data = {"model": model, "response_format": "verbose_json", "temperature": "0"}
        if language_hint in ("en", "ta"):
            data["language"] = language_hint
        files = {"file": (f"audio.{extension}", audio, content_type)}
        body = (await self._post(f"{GROQ_BASE}/audio/transcriptions", headers=headers, data=data, files=files)).json()
        language = _LANG.get(str(body.get("language", "")).lower(), str(body.get("language", "unknown"))[:16])
        english = None
        if language != "en" and str(body.get("text", "")).strip():
            translated = await self._post(
                f"{GROQ_BASE}/audio/translations", headers=headers,
                data={"model": "whisper-large-v3", "response_format": "json", "temperature": "0"}, files=files,
            )
            english = str(translated.json().get("text", "")).strip() or None
        try:
            return TranscriptionResult(original_text=str(body.get("text", "")).strip(), language=language, english_text=english)
        except ValidationError:
            raise ProviderError("malformed_output", False) from None

    async def analyze_image(self, image: bytes, content_type: str, citizen_text: str) -> VisionResult:
        key = self.settings.GEMINI_API_KEY.get_secret_value()
        if not key:
            raise ProviderError("not_configured", False)
        payload = {
            "contents": [{"role": "user", "parts": [
                {"text": VISION_PROMPT + "\n\n" + fence("citizen_report", citizen_text or "(no description)")},
                {"inline_data": {"mime_type": content_type, "data": base64.b64encode(image).decode()}},
            ]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
        }
        response = await self._post(
            f"{GEMINI_BASE}/models/{self.settings.GEMINI_VISION_MODEL}:generateContent",
            headers={"x-goog-api-key": key}, json=payload,
        )
        try:
            text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError("malformed_output", False) from None
        try:
            return VisionResult.model_validate(_json_object(text))
        except ValidationError:
            raise ProviderError("malformed_output", False) from None

    async def classify(self, citizen_text: str, evidence_notes: str) -> ClassificationResult:
        payload = {
            "model": self.settings.GROQ_TEXT_MODEL,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": CLASSIFY_SYSTEM},
                {"role": "user", "content": fence("citizen_report", citizen_text or "(none)") + "\n" + fence("evidence_notes", evidence_notes or "(none)")},
            ],
        }
        response = await self._post(
            f"{GROQ_BASE}/chat/completions", headers={"Authorization": f"Bearer {self._groq_key()}"}, json=payload
        )
        try:
            text = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError("malformed_output", False) from None
        try:
            return ClassificationResult.model_validate(_json_object(text))
        except ValidationError:
            raise ProviderError("malformed_output", False) from None

    async def translate(self, citizen_text: str) -> TranslationResult:
        """Translate complaint text to English for embeddings. Callers must check AI consent."""
        payload = {
            "model": self.settings.GROQ_TEXT_MODEL,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": TRANSLATE_SYSTEM},
                {"role": "user", "content": fence("citizen_report", citizen_text)},
            ],
        }
        response = await self._post(
            f"{GROQ_BASE}/chat/completions", headers={"Authorization": f"Bearer {self._groq_key()}"}, json=payload
        )
        try:
            text = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError("malformed_output", False) from None
        try:
            return TranslationResult.model_validate(_json_object(text))
        except ValidationError:
            raise ProviderError("malformed_output", False) from None


_providers: Any = None


def get_providers() -> Any:
    global _providers
    if _providers is None:
        _providers = AIProviders()
    return _providers


def set_providers(providers: Any) -> None:
    global _providers
    _providers = providers
