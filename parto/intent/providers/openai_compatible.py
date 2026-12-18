# parto/intent/providers/openai_compatible.py
"""
Parto Multi-Layer Intent System — Optional OpenAI-Compatible Provider
Uses Python stdlib urllib.request (zero new dependencies) with Base URL normalization,
model validation, strict tool-schema validation, restricted metadata-only context,
classified human-readable errors, secret redaction, and cooperative cancellation.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import json
import logging
import socket
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ... import __version__ as PARTO_VERSION
from ..models import LanguageCode, NormalizedInput, RecognizedIntent
from ..registry import CapabilityRegistry
from ..security import CredentialStore, mask_secret, redact_secrets
from .base import IntentProvider, ProviderResponse

_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_ERROR_BYTES = 64 * 1024
_MAX_TOOL_CALLS = 12

_LOGGER = logging.getLogger("parto.intent.ai")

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
        provider_type: str = "openai_compatible",
        requires_api_key: bool = True,
        allow_saved_key_fallback: bool = True,
    ):
        self.endpoint_url = (endpoint_url or "").strip()
        # Preserve empty string so missing model names are explicitly caught & reported
        self.model = (model or "").strip()
        self.credential_store = credential_store
        self._api_key_override = api_key_override
        self.timeout_seconds = max(2.0, min(120.0, float(timeout_seconds)))
        self.provider_type = (provider_type or "openai_compatible").strip()
        self.requires_api_key = bool(requires_api_key)
        self._allow_saved_key_fallback = bool(allow_saved_key_fallback)

    def _resolve_api_key(self) -> Optional[str]:
        if self._api_key_override is not None:
            val = self._api_key_override.strip()
            return val or None
        if not self._allow_saved_key_fallback:
            return None
        if self.credential_store is not None:
            if hasattr(self.credential_store, "get_api_key_for_provider"):
                return self.credential_store.get_api_key_for_provider(self.provider_type)
            return self.credential_store.get_api_key()
        return None

    @staticmethod
    def validate_endpoint(url: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """
        Validate and normalize a Base URL or Chat Completions endpoint URL.
        Returns (normalized_chat_url, err_en, err_fa).
        """
        raw = (url or "").strip()
        if not raw:
            return (
                None,
                "API Base URL is missing. Enter an endpoint such as https://api.openai.com/v1.",
                "نشانی سرور (Base URL) وارد نشده است. نشانی معتبری مانند https://api.openai.com/v1 وارد کنید.",
            )
        if any(ch.isspace() or ord(ch) < 32 for ch in raw):
            return (
                None,
                "API Base URL must not contain spaces or control characters.",
                "نشانی سرور نباید شامل فاصله، خط جدید یا کاراکترهای کنترلی باشد.",
            )
        parsed = urlparse(raw)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return (
                None,
                "API Base URL must start with http:// or https:// and include a valid host.",
                "نشانی سرور هوش مصنوعی نامعتبر است (باید با http:// یا https:// و نام میزبان معتبر شروع شود).",
            )
        if parsed.username or parsed.password:
            return (
                None,
                "Embedded credentials in API Base URL are not permitted.",
                "قرار دادن نام کاربری یا گذرواژه درون نشانی سرور مجاز نیست.",
            )

        path = (parsed.path or "").rstrip("/")
        lower_path = path.lower()
        if lower_path.endswith("/chat/completions"):
            resolved_path = path
        elif lower_path.endswith("/completions") or lower_path.endswith("/embeddings") or lower_path.endswith("/images/generations"):
            return (
                None,
                f"Unsupported endpoint '{path}'. Provide a Base URL (e.g. .../v1) or a /chat/completions endpoint.",
                f"مسیر «{path}» پشتیبانی نمی‌شود. نشانی پایه (مانند .../v1) یا مسیر /chat/completions را وارد کنید.",
            )
        elif not path:
            resolved_path = "/v1/chat/completions"
        else:
            resolved_path = f"{path}/chat/completions"

        normalized = parsed._replace(path=resolved_path, params="", query=parsed.query, fragment="").geturl()
        return normalized, None, None

    @staticmethod
    def _validate_model(model: str) -> Optional[Tuple[str, str]]:
        if not model:
            return (
                "Model identifier is missing. Enter a model name (e.g. gpt-4o-mini) in AI Settings.",
                "شناسه مدل مشخص نشده است. نام مدل (مثلاً gpt-4o-mini) را در تنظیمات هوش مصنوعی وارد کنید.",
            )
        if any(ch.isspace() for ch in model):
            return (
                "Model identifier must not contain spaces or line breaks.",
                "شناسه مدل نباید شامل فاصله یا کاراکترهای کنترلی باشد.",
            )
        return None

    @staticmethod
    def _validate_api_key_format(api_key: Optional[str]) -> Optional[Tuple[str, str]]:
        if not api_key:
            return None
        if any(ord(ch) < 32 for ch in api_key):
            return (
                "API key contains invalid control characters.",
                "کلید API شامل کاراکترهای نامعتبر است.",
            )
        return None

    @staticmethod
    def _sanitize_error(raw_msg: str, secret: Optional[str]) -> str:
        return redact_secrets(str(raw_msg or ""), extra_secrets=[secret])

    @classmethod
    def _extract_provider_error_details(
        cls,
        exc: HTTPError,
        secret: Optional[str],
    ) -> Tuple[str, str]:
        """Read HTTP error JSON body safely (once) and return (error_code, sanitized_message)."""
        cached = getattr(exc, "_parto_err_details", None)
        if isinstance(cached, tuple) and len(cached) == 2:
            return cached[0], cls._sanitize_error(cached[1], secret)

        raw_body = ""
        try:
            if hasattr(exc, "read"):
                raw_bytes = exc.read(_MAX_ERROR_BYTES)
                if isinstance(raw_bytes, bytes):
                    raw_body = raw_bytes.decode("utf-8", errors="replace")
                elif isinstance(raw_bytes, str):
                    raw_body = raw_bytes[:_MAX_ERROR_BYTES]
        except Exception:
            raw_body = ""

        code = ""
        message = ""
        if raw_body:
            try:
                parsed = json.loads(raw_body)
                if isinstance(parsed, dict):
                    err = parsed.get("error")
                    if isinstance(err, dict):
                        code = str(err.get("code") or err.get("type") or "").strip()
                        message = str(err.get("message") or "").strip()
                    elif isinstance(err, str):
                        message = err.strip()
                    elif parsed.get("message"):
                        message = str(parsed.get("message")).strip()
                    elif parsed.get("detail"):
                        message = str(parsed.get("detail")).strip()
            except Exception:
                # Avoid dumping large HTML pages into UI; keep compact sanitized snippet
                cleaned = " ".join(raw_body.split())
                if "<html" not in cleaned.lower():
                    message = cleaned[:200]

        result = (code.lower(), message)
        try:
            setattr(exc, "_parto_err_details", result)
        except Exception:
            pass
        return result[0], cls._sanitize_error(result[1], secret)

    def _classify_http_error(
        self,
        exc: HTTPError,
        secret: Optional[str],
    ) -> Tuple[str, str]:
        err_code, detail = self._extract_provider_error_details(exc, secret)
        detail_lower = detail.lower()
        suffix = f" ({detail})" if detail else ""
        safe_ep = self._sanitize_error(self.endpoint_url, secret)
        safe_reason = self._sanitize_error(detail or str(exc.reason), secret)
        _LOGGER.warning("External AI HTTP %s from %s [code=%s]: %s", exc.code, safe_ep, err_code, safe_reason)

        if exc.code in (401, 403):
            return (
                f"Authentication failed (HTTP {exc.code}): invalid or unauthorized API key{suffix}.",
                f"خطای احراز هویت (HTTP {exc.code}): کلید API نامعتبر است یا دسترسی لازم را ندارد{suffix}.",
            )
        if exc.code == 429:
            return (
                f"Rate limit or quota exceeded (HTTP 429). Please wait and retry{suffix}.",
                f"محدودیت تعداد درخواست یا سهمیه سرویس (HTTP 429). لطفاً کمی بعد دوباره تلاش کنید{suffix}.",
            )
        if exc.code in (400, 404, 422):
            is_model_err = (
                "model" in err_code
                or "model_not_found" in err_code
                or "model" in detail_lower and any(w in detail_lower for w in ("not found", "does not exist", "unknown", "invalid", "not available"))
            )
            if is_model_err:
                return (
                    f"Unknown or unsupported model '{self.model}'{suffix}. Check the model name in AI Settings.",
                    f"مدل «{self.model}» شناخته نشد یا پشتیبانی نمی‌شود{suffix}. نام مدل را بررسی کنید.",
                )
            if exc.code in (404, 405):
                return (
                    f"Unsupported or incorrect endpoint URL (HTTP {exc.code}). Check your Base URL in AI Settings.",
                    f"نشانی سرور (Base URL) اشتباه یا پشتیبانی‌نشده است (HTTP {exc.code}).",
                )
            return (
                f"Provider rejected the request (HTTP {exc.code}){suffix}.",
                f"سرویس هوش مصنوعی درخواست را رد کرد (HTTP {exc.code}){suffix}.",
            )
        if exc.code == 405:
            return (
                "Unsupported endpoint method (HTTP 405). Verify your API Base URL.",
                "مسیر یا متد این نشانی پشتیبانی نمی‌شود (HTTP 405). نشانی Base URL را بررسی کنید.",
            )
        if exc.code >= 500:
            return (
                f"AI provider server error (HTTP {exc.code}). Please try again later.",
                f"خطای داخلی سرور هوش مصنوعی (HTTP {exc.code}). لطفاً بعداً دوباره تلاش کنید.",
            )
        safe = self._sanitize_error(f"HTTP {exc.code}: {exc.reason}", secret)
        return (
            f"AI provider error: {safe}{suffix}",
            f"خطا از سمت سرویس هوش مصنوعی: {safe}",
        )

    def _post_json(
        self,
        url: str,
        payload: Dict[str, Any],
        api_key: Optional[str],
        timeout: float,
    ) -> Dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"Parto-Image-Editor/{PARTO_VERSION}",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        req = Request(url, data=body, method="POST", headers=headers)
        with urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read(_MAX_RESPONSE_BYTES + 1)
            if isinstance(raw_bytes, bytes):
                if len(raw_bytes) > _MAX_RESPONSE_BYTES:
                    raise ValueError("INVALID_FORMAT: Provider response exceeded maximum allowed size.")
                raw = raw_bytes.decode("utf-8", errors="replace")
            else:
                raw = str(raw_bytes)
                if len(raw) > _MAX_RESPONSE_BYTES:
                    raise ValueError("INVALID_FORMAT: Provider response exceeded maximum allowed size.")

        stripped = raw.lstrip()
        if stripped.startswith("<"):
            raise ValueError("INVALID_FORMAT: Endpoint returned HTML instead of JSON. Check your Base URL.")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"INVALID_FORMAT: Endpoint returned non-JSON response ({exc.msg}).") from exc

        if not isinstance(data, dict):
            raise ValueError("INVALID_FORMAT: Provider returned non-object JSON payload.")
        if isinstance(data.get("error"), dict):
            err_msg = str(data["error"].get("message") or "Unknown provider error")
            raise ValueError(f"PROVIDER_ERROR: {err_msg}")
        return data

    def _preflight(self) -> Tuple[Optional[str], Optional[str], Optional[Tuple[str, str]]]:
        """Validate endpoint, model, and API key before making any HTTP call."""
        target_url, url_en, url_fa = self.validate_endpoint(self.endpoint_url)
        if not target_url:
            return None, None, (url_en or "Invalid endpoint URL.", url_fa or "نشانی سرور نامعتبر است.")

        model_err = self._validate_model(self.model)
        if model_err:
            return None, None, model_err

        api_key = self._resolve_api_key()
        if self.requires_api_key and not api_key:
            return (
                None,
                None,
                (
                    "No API key configured for External AI mode. Enter an API key in AI Settings or switch to Native Offline mode.",
                    "کلید API برای حالت هوش مصنوعی تنظیم نشده است. کلید را در تنظیمات وارد کنید یا به حالت آفلاین تغییر دهید.",
                ),
            )
        key_fmt_err = self._validate_api_key_format(api_key)
        if key_fmt_err:
            return None, None, key_fmt_err

        return target_url, api_key, None

    def recognize(
        self,
        norm: NormalizedInput,
        context_snapshot: Dict[str, Any],
        registry: CapabilityRegistry,
        cancel_event: Optional[threading.Event] = None,
    ) -> ProviderResponse:
        if cancel_event is not None and cancel_event.is_set():
            return ProviderResponse(provider_name=self.name, cancelled=True)

        target_url, api_key, err = self._preflight()
        if err or not target_url:
            return ProviderResponse(
                provider_name=self.name,
                error_en=err[0] if err else "Invalid configuration.",
                error_fa=err[1] if err else "پیکربندی نامعتبر است.",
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
            data = self._post_json(target_url, payload, api_key, timeout=self.timeout_seconds)
        except HTTPError as exc:
            err_en, err_fa = self._classify_http_error(exc, api_key)
            return ProviderResponse(provider_name=self.name, error_en=err_en, error_fa=err_fa)
        except (TimeoutError, socket.timeout):
            _LOGGER.warning("External AI request timed out after %.1fs", self.timeout_seconds)
            return ProviderResponse(
                provider_name=self.name,
                error_en=f"AI request timed out after {int(self.timeout_seconds)}s.",
                error_fa=f"زمان انتظار درخواست هوش مصنوعی ({int(self.timeout_seconds)} ثانیه) به پایان رسید.",
            )
        except URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)) or "timed out" in str(exc.reason).lower():
                return ProviderResponse(
                    provider_name=self.name,
                    error_en=f"AI request timed out after {int(self.timeout_seconds)}s.",
                    error_fa=f"زمان انتظار درخواست هوش مصنوعی ({int(self.timeout_seconds)} ثانیه) به پایان رسید.",
                )
            safe = self._sanitize_error(exc.reason, api_key)
            _LOGGER.warning("External AI network error: %s", safe)
            return ProviderResponse(
                provider_name=self.name,
                error_en=f"Network connection failed: {safe}. Check your internet connection or Base URL.",
                error_fa=f"خطای شبکه در اتصال به سرویس هوش مصنوعی: {safe}. اتصال اینترنت یا نشانی سرور را بررسی کنید.",
            )
        except ValueError as exc:
            msg = self._sanitize_error(str(exc), api_key)
            if msg.startswith("INVALID_FORMAT:"):
                clean = msg.split(":", 1)[1].strip()
                return ProviderResponse(
                    provider_name=self.name,
                    error_en=f"Invalid response format from AI provider: {clean}",
                    error_fa=f"فرمت پاسخ سرویس هوش مصنوعی نامعتبر است: {clean}",
                )
            if msg.startswith("PROVIDER_ERROR:"):
                clean = msg.split(":", 1)[1].strip()
                return ProviderResponse(
                    provider_name=self.name,
                    error_en=f"AI provider error: {clean}",
                    error_fa=f"خطا از سمت سرویس هوش مصنوعی: {clean}",
                )
            return ProviderResponse(
                provider_name=self.name,
                error_en=f"Failed to process AI response: {msg}",
                error_fa=f"خطا در پردازش پاسخ هوش مصنوعی: {msg}",
            )
        except Exception as exc:
            safe = self._sanitize_error(str(exc), api_key)
            _LOGGER.warning("External AI unexpected error: %s", safe)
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
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return ProviderResponse(
                provider_name=self.name,
                error_en="Invalid response format: AI response contained no completion choices.",
                error_fa="فرمت پاسخ نامعتبر است: پاسخ سرویس هوش مصنوعی حاوی گزینه‌ای نبود.",
            )

        msg = choices[0].get("message") or {}
        if not isinstance(msg, dict):
            return ProviderResponse(
                provider_name=self.name,
                error_en="Invalid response format: missing message object in completion choice.",
                error_fa="فرمت پاسخ نامعتبر است: ساختار پیام در پاسخ هوش مصنوعی یافت نشد.",
            )

        tool_calls = msg.get("tool_calls") or []
        if tool_calls:
            if not isinstance(tool_calls, list) or len(tool_calls) > _MAX_TOOL_CALLS:
                return ProviderResponse(
                    provider_name=self.name,
                    error_en="Rejected invalid or oversized tool_calls list returned by AI.",
                    error_fa="لیست ابزارهای بازگشتی از هوش مصنوعی نامعتبر یا بیش از حد مجاز بود.",
                )
            intents: List[RecognizedIntent] = []
            for tc in tool_calls:
                if not isinstance(tc, dict):
                    return ProviderResponse(
                        provider_name=self.name,
                        error_en="Rejected malformed tool call entry returned by AI.",
                        error_fa="ساختار ابزار بازگشتی از هوش مصنوعی نامعتبر است.",
                    )
                fn = tc.get("function") or {}
                if not isinstance(fn, dict):
                    return ProviderResponse(
                        provider_name=self.name,
                        error_en="Rejected malformed tool call function returned by AI.",
                        error_fa="ساختار تابع ابزار بازگشتی نامعتبر است.",
                    )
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

        target_url, api_key, err = self._preflight()
        if err or not target_url:
            return (
                False,
                err[0] if err else "Invalid configuration.",
                err[1] if err else "پیکربندی نامعتبر است.",
            )

        probe_payload: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": 5,
            "messages": [{"role": "user", "content": "ping"}],
        }
        try:
            try:
                data = self._post_json(target_url, probe_payload, api_key, timeout=min(10.0, self.timeout_seconds))
            except HTTPError as first_exc:
                code, detail = self._extract_provider_error_details(first_exc, api_key)
                if first_exc.code == 400 and "max_tokens" in detail.lower() and "max_completion_tokens" in detail.lower():
                    retry_payload = {
                        "model": self.model,
                        "max_completion_tokens": 5,
                        "messages": [{"role": "user", "content": "ping"}],
                    }
                    data = self._post_json(target_url, retry_payload, api_key, timeout=min(10.0, self.timeout_seconds))
                else:
                    raise

            choices = data.get("choices")
            if isinstance(choices, list) and len(choices) > 0:
                return (
                    True,
                    f"Connection succeeded ({self.model}).",
                    f"اتصال به سرویس هوش مصنوعی با موفقیت برقرار شد ({self.model}).",
                )
            return (
                False,
                "Invalid response format: endpoint responded without chat completion choices.",
                "فرمت پاسخ نامعتبر است: پاسخ سرور شامل گزینه‌های استاندارد chat completions نبود.",
            )
        except HTTPError as exc:
            err_en, err_fa = self._classify_http_error(exc, api_key)
            return False, err_en, err_fa
        except (TimeoutError, socket.timeout):
            _LOGGER.warning("External AI connection probe timed out.")
            return (
                False,
                f"Connection timed out after {int(min(10.0, self.timeout_seconds))}s.",
                "زمان آزمایش اتصال به پایان رسید.",
            )
        except URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)) or "timed out" in str(exc.reason).lower():
                return False, "Connection timed out.", "زمان اتصال به پایان رسید."
            safe = self._sanitize_error(exc.reason, api_key)
            _LOGGER.warning("External AI connection probe network failure: %s", safe)
            return (
                False,
                f"Network connection failed: {safe}. Check your Base URL and internet connection.",
                f"خطای شبکه در اتصال: {safe}. نشانی سرور و اتصال اینترنت را بررسی کنید.",
            )
        except ValueError as exc:
            msg = self._sanitize_error(str(exc), api_key)
            if msg.startswith("INVALID_FORMAT:"):
                clean = msg.split(":", 1)[1].strip()
                return False, f"Invalid response format: {clean}", f"فرمت پاسخ نامعتبر است: {clean}"
            if msg.startswith("PROVIDER_ERROR:"):
                clean = msg.split(":", 1)[1].strip()
                return False, f"Provider error: {clean}", f"خطای سرویس‌دهنده: {clean}"
            return False, f"Connection failed: {msg}", f"اتصال ناموفق بود: {msg}"
        except Exception as exc:
            safe = self._sanitize_error(str(exc), api_key)
            _LOGGER.warning("External AI connection probe failed: %s", safe)
            return False, f"Connection failed: {safe}", f"اتصال ناموفق بود: {safe}"
