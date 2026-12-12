# parto/intent/providers/openai_compatible.py
"""
Parto Multi-Layer Intent System — Optional OpenAI-Compatible Provider
Uses Python stdlib urllib.request (zero new dependencies) with strict tool-schema
validation, restricted metadata-only context, timeout handling, secret redaction,
and cooperative cancellation.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import json
import socket
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ..models import LanguageCode, NormalizedInput, RecognizedIntent
from ..registry import CapabilityRegistry
from ..security import CredentialStore, mask_secret
from .base import IntentProvider, ProviderResponse

_SYSTEM_PROMPT = (
    "You are the command parser for Parto, a desktop image editor. "
    "Translate the user's English or Persian editing request ONLY into registered tool calls. "
    "Never invent tools, never request filesystem or shell execution, and if essential parameters "
    "are missing or ambiguous, respond briefly in the user's language asking for clarification."
)


class OpenAICompatibleProvider(IntentProvider):
    """Optional external AI provider communicating over OpenAI-compatible Chat Completions."""

    name = "ai"

    def __init__(
        self,
        endpoint_url: str,
        model: str,
        credential_store: Optional[CredentialStore] = None,
        api_key_override: Optional[str] = None,
        timeout_seconds: float = 20.0,
    ):
        self.endpoint_url = (endpoint_url or "").strip()
        self.model = (model or "gpt-4o-mini").strip()
        self.credential_store = credential_store
        self._api_key_override = api_key_override
        self.timeout_seconds = max(2.0, min(120.0, float(timeout_seconds)))

    def _resolve_api_key(self) -> Optional[str]:
        if self._api_key_override is not None:
            val = self._api_key_override.strip()
            return val or None
        if self.credential_store is not None:
            return self.credential_store.get_api_key()
        return None

    @staticmethod
    def _validate_endpoint(url: str) -> Optional[str]:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "Endpoint URL must start with http:// or https://."
        return None

    @staticmethod
    def _sanitize_error(raw_msg: str, secret: Optional[str]) -> str:
        msg = str(raw_msg)
        if secret and secret in msg:
            msg = msg.replace(secret, mask_secret(secret))
        return msg

    def _post_json(
        self,
        payload: Dict[str, Any],
        api_key: str,
        timeout: float,
    ) -> Dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = Request(
            self.endpoint_url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Provider returned non-object JSON payload.")
        return data

    def recognize(
        self,
        norm: NormalizedInput,
        context_snapshot: Dict[str, Any],
        registry: CapabilityRegistry,
        cancel_event: Optional[threading.Event] = None,
    ) -> ProviderResponse:
        if cancel_event is not None and cancel_event.is_set():
            return ProviderResponse(provider_name=self.name, cancelled=True)

        url_err = self._validate_endpoint(self.endpoint_url)
        if url_err:
            return ProviderResponse(
                provider_name=self.name,
                error_en=url_err,
                error_fa="نشانی سرور هوش مصنوعی نامعتبر است (باید با http:// یا https:// شروع شود).",
            )

        api_key = self._resolve_api_key()
        if not api_key:
            return ProviderResponse(
                provider_name=self.name,
                error_en="No API key configured for External AI mode. Add a key in AI Settings or switch to Native mode.",
                error_fa="کلید API برای حالت هوش مصنوعی تنظیم نشده است. کلید را در تنظیمات هوش مصنوعی وارد کنید یا به حالت بومی تغییر دهید.",
            )

        user_prompt = json.dumps(
            {
                "instruction": norm.raw_text,
                "language": norm.language.value,
                "editor_context": context_snapshot,
            },
            ensure_ascii=False,
        )
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "tools": registry.list_tool_schemas(),
            "tool_choice": "auto",
        }

        try:
            data = self._post_json(payload, api_key, timeout=self.timeout_seconds)
        except HTTPError as exc:
            if exc.code in (401, 403):
                return ProviderResponse(
                    provider_name=self.name,
                    error_en="Authentication failed (HTTP 401/403). Check your API key in AI Settings.",
                    error_fa="خطای احراز هویت (401/403). کلید API را در تنظیمات بررسی کنید.",
                )
            if exc.code == 429:
                return ProviderResponse(
                    provider_name=self.name,
                    error_en="AI provider rate limit exceeded (HTTP 429). Please retry later.",
                    error_fa="محدودیت تعداد درخواست سرویس هوش مصنوعی (429). لطفاً بعداً تلاش کنید.",
                )
            safe = self._sanitize_error(f"HTTP {exc.code}: {exc.reason}", api_key)
            return ProviderResponse(
                provider_name=self.name,
                error_en=f"AI provider error: {safe}",
                error_fa=f"خطا از سمت سرویس هوش مصنوعی: {safe}",
            )
        except (TimeoutError, socket.timeout):
            return ProviderResponse(
                provider_name=self.name,
                error_en=f"AI request timed out after {int(self.timeout_seconds)}s.",
                error_fa=f"زمان انتظار درخواست هوش مصنوعی ({int(self.timeout_seconds)} ثانیه) به پایان رسید.",
            )
        except URLError as exc:
            safe = self._sanitize_error(exc.reason, api_key)
            return ProviderResponse(
                provider_name=self.name,
                error_en=f"Network error contacting AI provider: {safe}",
                error_fa=f"خطای شبکه در اتصال به سرویس هوش مصنوعی: {safe}",
            )
        except Exception as exc:
            safe = self._sanitize_error(str(exc), api_key)
            return ProviderResponse(
                provider_name=self.name,
                error_en=f"Failed to process AI response: {safe}",
                error_fa=f"خطا در پردازش پاسخ هوش مصنوعی: {safe}",
            )

        if cancel_event is not None and cancel_event.is_set():
            return ProviderResponse(provider_name=self.name, cancelled=True)

        return self._parse_response(data, norm.language, registry)

    def _parse_response(
        self,
        data: Dict[str, Any],
        language: LanguageCode,
        registry: CapabilityRegistry,
    ) -> ProviderResponse:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return ProviderResponse(
                provider_name=self.name,
                error_en="AI response contained no completion choices.",
                error_fa="پاسخ سرویس هوش مصنوعی حاوی گزینه‌ای نبود.",
            )

        msg = choices[0].get("message") or {}
        tool_calls = msg.get("tool_calls") or []
        if tool_calls:
            intents: List[RecognizedIntent] = []
            for tc in tool_calls:
                fn = (tc or {}).get("function") or {}
                tool_name = str(fn.get("name", ""))
                cap = registry.get_by_tool_name(tool_name)
                if cap is None:
                    return ProviderResponse(
                        provider_name=self.name,
                        error_en=f"Rejected unregistered tool '{tool_name}' returned by AI.",
                        error_fa=f"ابزار ناشناخته «{tool_name}» بازگشتی از هوش مصنوعی رد شد.",
                    )
                raw_args = fn.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args or {})
                    if not isinstance(args, dict):
                        raise ValueError("Tool arguments must be a JSON object.")
                except Exception as exc:
                    return ProviderResponse(
                        provider_name=self.name,
                        error_en=f"Invalid tool arguments for '{cap.capability_id}': {exc}",
                        error_fa=f"پارامترهای نامعتبر برای ابزار «{cap.title_fa}».",
                    )
                intents.append(RecognizedIntent(capability_id=cap.capability_id, params=args, confidence=0.9))
            return ProviderResponse(provider_name=self.name, intents=intents)

        content = str(msg.get("content") or "").strip()
        if content:
            if language == LanguageCode.FA:
                return ProviderResponse(provider_name=self.name, clarification_fa=content, clarification_en=content)
            return ProviderResponse(provider_name=self.name, clarification_en=content, clarification_fa=content)

        return ProviderResponse(
            provider_name=self.name,
            error_en="AI returned neither tool calls nor guidance.",
            error_fa="هوش مصنوعی هیچ دستور یا توضیحی بازنگرداند.",
        )

    def test_connection(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[bool, str, str]:
        if cancel_event is not None and cancel_event.is_set():
            return False, "Connection test cancelled.", "آزمایش اتصال لغو شد."

        url_err = self._validate_endpoint(self.endpoint_url)
        if url_err:
            return False, url_err, "نشانی سرور نامعتبر است."

        api_key = self._resolve_api_key()
        if not api_key:
            return (
                False,
                "Please enter or save an API key first.",
                "لطفاً ابتدا کلید API را وارد کنید.",
            )

        probe_payload = {
            "model": self.model,
            "max_tokens": 5,
            "messages": [{"role": "user", "content": "ping"}],
        }
        try:
            data = self._post_json(probe_payload, api_key, timeout=min(10.0, self.timeout_seconds))
            if "choices" in data:
                return (
                    True,
                    f"Connection succeeded ({self.model}).",
                    f"اتصال به سرویس هوش مصنوعی با موفقیت برقرار شد ({self.model}).",
                )
            return (
                False,
                "Endpoint responded without chat completion choices.",
                "پاسخ سرور در قالب استاندارد نبود.",
            )
        except HTTPError as exc:
            if exc.code in (401, 403):
                return False, "Invalid or unauthorized API key (HTTP 401/403).", "کلید API نامعتبر است (401/403)."
            return False, f"HTTP {exc.code}: {exc.reason}", f"خطای سرور (HTTP {exc.code})."
        except (TimeoutError, socket.timeout):
            return False, "Connection timed out.", "زمان اتصال به پایان رسید."
        except Exception as exc:
            safe = self._sanitize_error(str(exc), api_key)
            return False, f"Connection failed: {safe}", f"اتصال ناموفق بود: {safe}"
