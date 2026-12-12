# parto/intent/image_gen/providers.py
"""
Parto Image Generation Infrastructure — Concrete Providers & Factory
Provides honest unconfigured fallback (NullImageProvider), OpenAI Images API,
Google Gemini / Imagen API, and optional local Stable Diffusion WebUI (Automatic1111).
Strict security: isolated ImageGen API keys, URL validation, payload size/type validation,
bounded retry, cooperative cancellation, and secret redaction.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import base64
import json
import mimetypes
import socket
import struct
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import uuid

from ..security import CredentialStore, ImageGenPreferences, mask_secret
from .base import ImageGenerationProvider
from .models import (
    ImageEditRequest,
    ImageGenCapabilities,
    ImageGenProgress,
    ImageGenProviderPreset,
    ImageGenRequest,
    ImageGenResult,
    ImageInpaintRequest,
    ProgressCallback,
)

MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB hard download safety cap

_IMAGE_PROVIDER_PRESETS: Dict[str, ImageGenProviderPreset] = {
    "none": ImageGenProviderPreset(
        provider_type="none",
        display_name_en="Disabled / Offline Only",
        display_name_fa="غیرفعال (فقط حالت آفلاین)",
        default_endpoint="",
        default_model="",
        requires_api_key=False,
        is_local=True,
    ),
    "openai_images": ImageGenProviderPreset(
        provider_type="openai_images",
        display_name_en="OpenAI Images (GPT-Image / DALL-E)",
        display_name_fa="OpenAI Images (GPT-Image / DALL-E)",
        default_endpoint="https://api.openai.com/v1",
        default_model="gpt-image-1",
        requires_api_key=True,
    ),
    "gemini_imagen": ImageGenProviderPreset(
        provider_type="gemini_imagen",
        display_name_en="Google Gemini / Imagen",
        display_name_fa="گوگل جمینی / Imagen",
        default_endpoint="https://generativelanguage.googleapis.com/v1beta",
        default_model="imagen-3.0-generate-002",
        requires_api_key=True,
    ),
    "local_sd_webui": ImageGenProviderPreset(
        provider_type="local_sd_webui",
        display_name_en="Local Stable Diffusion (Automatic1111)",
        display_name_fa="مدل محلی Stable Diffusion (Automatic1111)",
        default_endpoint="http://127.0.0.1:7860",
        default_model="sd-webui",
        requires_api_key=False,
        is_local=True,
    ),
}


def list_image_gen_presets() -> List[ImageGenProviderPreset]:
    return list(_IMAGE_PROVIDER_PRESETS.values())


def get_image_gen_preset(provider_type: Optional[str]) -> ImageGenProviderPreset:
    key = (provider_type or "openai_images").strip().lower()
    return _IMAGE_PROVIDER_PRESETS.get(key, _IMAGE_PROVIDER_PRESETS["openai_images"])


def inspect_image_header(data: bytes) -> Tuple[str, int, int]:
    """Pure-Python magic-byte & dimension check for PNG/JPEG/WEBP outputs."""
    if not data or len(data) < 16:
        raise ValueError("Empty or truncated image payload.")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image payload exceeds maximum safe limit (20 MB).")

    # PNG
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return "png", int(w), int(h)

    # WEBP
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", 0, 0

    # JPEG
    if data[:2] == b"\xff\xd8":
        i = 2
        n = len(data)
        while i + 9 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return "jpeg", int(w), int(h)
            if i + 4 >= n:
                break
            seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
            if seg_len < 2:
                break
            i += 2 + seg_len
        return "jpeg", 0, 0

    raise ValueError("Unsupported or invalid image binary format returned by provider.")


def _sanitize_secret(msg: str, secret: Optional[str]) -> str:
    txt = str(msg or "")
    if secret and secret in txt:
        txt = txt.replace(secret, mask_secret(secret))
    return txt


def _emit_progress(cb: Optional[ProgressCallback], stage: str, percent: int, en: str, fa: str) -> None:
    if cb is not None:
        cb(ImageGenProgress(stage=stage, percent=percent, message_en=en, message_fa=fa))


def _resolve_dimensions(aspect_ratio: str, fallback_w: int = 1024, fallback_h: int = 1024) -> Tuple[int, int]:
    mapping = {
        "1:1": (1024, 1024),
        "16:9": (1344, 768),
        "9:16": (768, 1344),
        "4:3": (1152, 896),
        "3:2": (1216, 832),
        "2:3": (832, 1216),
    }
    return mapping.get(aspect_ratio, (fallback_w or 1024, fallback_h or 1024))


class NullImageProvider(ImageGenerationProvider):
    """Honest offline fallback reporting missing/disabled Image Generation configuration."""

    provider_id = "none"

    def __init__(self, reason_en: Optional[str] = None, reason_fa: Optional[str] = None):
        self._reason_en = reason_en or (
            "Image generation is not configured or is disabled. "
            "Open AI Settings -> Image Generation to configure an API key or local Stable Diffusion server."
        )
        self._reason_fa = reason_fa or (
            "سرویس تولید تصویر پیکربندی نشده یا غیرفعال است. "
            "از منوی تنظیمات هوش مصنوعی -> بخش تولید تصویر، سرویس و کلید API یا سرور محلی را تنظیم کنید."
        )

    def get_capabilities(self) -> ImageGenCapabilities:
        return ImageGenCapabilities(
            supports_create=False,
            supports_edit=False,
            supports_inpaint=False,
            supports_aspect_ratio=False,
        )

    def validate_configuration(self) -> Tuple[bool, str, str]:
        return False, self._reason_en, self._reason_fa

    def generate_image(
        self,
        request: ImageGenRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        return ImageGenResult(
            success=False,
            provider_id=self.provider_id,
            error_en=self._reason_en,
            error_fa=self._reason_fa,
        )

    def edit_image(
        self,
        request: ImageEditRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        return ImageGenResult(
            success=False,
            provider_id=self.provider_id,
            error_en=self._reason_en,
            error_fa=self._reason_fa,
        )

    def inpaint(
        self,
        request: ImageInpaintRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        return ImageGenResult(
            success=False,
            provider_id=self.provider_id,
            error_en=self._reason_en,
            error_fa=self._reason_fa,
        )


class _BaseHttpImageProvider(ImageGenerationProvider):
    """Shared HTTP request validation, bounded retry, and download verification."""

    def __init__(
        self,
        endpoint_url: str,
        model: str,
        credential_store: Optional[CredentialStore] = None,
        api_key_override: Optional[str] = None,
        timeout_seconds: float = 60.0,
        provider_type: str = "openai_images",
        requires_api_key: bool = True,
    ):
        self.endpoint_url = (endpoint_url or "").strip().rstrip("/")
        self.model = (model or "").strip()
        self.credential_store = credential_store
        self._api_key_override = api_key_override
        self.timeout_seconds = max(5.0, min(300.0, float(timeout_seconds)))
        self.provider_id = provider_type
        self.requires_api_key = requires_api_key
        self._local_cancel = threading.Event()

    def cancel(self) -> None:
        self._local_cancel.set()

    def _is_cancelled(self, cancel_event: Optional[threading.Event]) -> bool:
        return self._local_cancel.is_set() or (cancel_event is not None and cancel_event.is_set())

    def _resolve_api_key(self) -> Optional[str]:
        if self._api_key_override is not None:
            val = self._api_key_override.strip()
            return val or None
        if self.credential_store is not None:
            return self.credential_store.get_image_api_key(self.provider_id)
        return None

    def validate_configuration(self) -> Tuple[bool, str, str]:
        if not self.endpoint_url:
            return (
                False,
                "Image Generation Base URL is missing.",
                "نشانی سرور تولید تصویر وارد نشده است.",
            )
        parsed = urlparse(self.endpoint_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return (
                False,
                "Image Generation endpoint must start with http:// or https:// and include a valid host.",
                "نشانی سرویس تولید تصویر نامعتبر است.",
            )
        if self.requires_api_key:
            key = self._resolve_api_key()
            if not key:
                return (
                    False,
                    "No API key configured for Image Generation Provider.",
                    "کلید API برای سرویس تولید تصویر تنظیم نشده است.",
                )
        return True, "Image generation provider configuration is valid.", "پیکربندی سرویس تولید تصویر معتبر است."

    def test_connection(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[bool, str, str]:
        ok, msg_en, msg_fa = self.validate_configuration()
        if not ok:
            return False, msg_en, msg_fa
        if self._is_cancelled(cancel_event):
            return False, "Connection test cancelled.", "آزمایش اتصال لغو شد."

        api_key = self._resolve_api_key()
        probe_url = f"{self.endpoint_url}/models"
        headers: Dict[str, str] = {"Accept": "application/json", "User-Agent": "Parto-Image-Editor/0.3.1"}
        if self.provider_id == "gemini_imagen":
            probe_url = f"{self.endpoint_url}/models?key={api_key or ''}"
        elif self.provider_id == "local_sd_webui":
            probe_url = f"{self.endpoint_url}/sdapi/v1/sd-models"
        elif api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            req = Request(probe_url, method="GET", headers=headers)
            with urlopen(req, timeout=min(self.timeout_seconds, 15.0)) as resp:
                resp.read(4096)
            return True, f"Connected to {self.provider_id} successfully.", f"اتصال به سرویس {self.provider_id} برقرار است."
        except Exception as exc:
            res = self._fail_from_exception(exc, api_key)
            return False, res.error_en or "Connection failed.", res.error_fa or "اتصال ناموفق بود."

    def _http_post_json(
        self,
        url: str,
        payload: Dict[str, Any],
        headers: Dict[str, str],
        secret: Optional[str],
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req_headers = {"Content-Type": "application/json", "Accept": "application/json", **headers}
        last_exc: Optional[Exception] = None

        for attempt in range(2):
            if self._is_cancelled(cancel_event):
                raise InterruptedError("Cancelled")
            req = Request(url, data=body, method="POST", headers=req_headers)
            try:
                with urlopen(req, timeout=self.timeout_seconds) as resp:
                    raw = resp.read(MAX_IMAGE_BYTES).decode("utf-8", errors="replace")
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError("Provider returned non-object JSON payload.")
                return data
            except HTTPError as exc:
                last_exc = exc
                if exc.code in (429, 502, 503, 504) and attempt == 0 and not self._is_cancelled(cancel_event):
                    time.sleep(0.5)
                    continue
                raise
            except (URLError, TimeoutError, socket.timeout) as exc:
                last_exc = exc
                if attempt == 0 and not self._is_cancelled(cancel_event):
                    time.sleep(0.3)
                    continue
                raise
        raise last_exc or RuntimeError("Request failed")

    def _download_image_url(self, image_url: str, secret: Optional[str]) -> bytes:
        parsed = urlparse(image_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Rejected unsafe image download URL.")
        req = Request(image_url, method="GET", headers={"User-Agent": "Parto-Image-Editor/0.3.1"})
        with urlopen(req, timeout=self.timeout_seconds) as resp:
            raw = resp.read(MAX_IMAGE_BYTES + 1)
        if len(raw) > MAX_IMAGE_BYTES:
            raise ValueError("Downloaded image exceeds 20 MB safety limit.")
        return raw

    def _fail_from_exception(self, exc: Exception, secret: Optional[str]) -> ImageGenResult:
        if isinstance(exc, InterruptedError):
            return ImageGenResult(
                success=False,
                provider_id=self.provider_id,
                model=self.model,
                cancelled=True,
                error_en="Image operation cancelled.",
                error_fa="عملیات تصویر لغو شد.",
            )
        if isinstance(exc, HTTPError):
            detail = ""
            try:
                raw = exc.read().decode("utf-8", errors="replace")
                obj = json.loads(raw)
                err = obj.get("error") if isinstance(obj, dict) else None
                if isinstance(err, dict):
                    detail = str(err.get("message") or "")
                elif isinstance(err, str):
                    detail = err
            except Exception:
                pass
            detail = _sanitize_secret(detail, secret)
            suffix = f" ({detail})" if detail else ""
            if exc.code in (401, 403):
                return ImageGenResult(
                    success=False,
                    provider_id=self.provider_id,
                    model=self.model,
                    error_en=f"Image provider authentication failed (HTTP {exc.code}){suffix}.",
                    error_fa=f"خطای احراز هویت در سرویس تولید تصویر (HTTP {exc.code}){suffix}.",
                )
            return ImageGenResult(
                success=False,
                provider_id=self.provider_id,
                model=self.model,
                error_en=f"Image provider returned HTTP {exc.code}{suffix}.",
                error_fa=f"سرویس تولید تصویر خطای HTTP {exc.code} برگرداند{suffix}.",
            )
        safe = _sanitize_secret(str(exc), secret)
        return ImageGenResult(
            success=False,
            provider_id=self.provider_id,
            model=self.model,
            error_en=f"Image generation error: {safe}",
            error_fa=f"خطا در تولید/ویرایش تصویر: {safe}",
        )


class OpenAIImagesProvider(_BaseHttpImageProvider):
    """OpenAI Images API adapter (/images/generations & /images/edits)."""

    def get_capabilities(self) -> ImageGenCapabilities:
        return ImageGenCapabilities(
            supports_create=True,
            supports_edit=True,
            supports_inpaint=True,
            supports_aspect_ratio=True,
            supports_negative_prompt=False,
            supports_local_offline=False,
            max_width=2048,
            max_height=2048,
        )

    def _map_size(self, width: int, height: int, aspect_ratio: str) -> str:
        if aspect_ratio in ("16:9", "3:2", "4:3") or width > height:
            return "1536x1024" if "gpt-image" in self.model else "1792x1024"
        if aspect_ratio in ("9:16", "2:3") or height > width:
            return "1024x1536" if "gpt-image" in self.model else "1024x1792"
        return "1024x1024"

    def _extract_result(self, data: Dict[str, Any], secret: Optional[str]) -> ImageGenResult:
        items = data.get("data")
        if not isinstance(items, list) or not items:
            return ImageGenResult(
                success=False,
                provider_id=self.provider_id,
                model=self.model,
                error_en="Image provider returned no image data.",
                error_fa="سرویس تصویر هیچ خروجی تصویری برنگرداند.",
            )
        first = items[0] or {}
        if first.get("b64_json"):
            raw = base64.b64decode(first["b64_json"])
        elif first.get("url"):
            raw = self._download_image_url(str(first["url"]), secret)
        else:
            return ImageGenResult(
                success=False,
                provider_id=self.provider_id,
                model=self.model,
                error_en="Image provider response lacked b64_json or url.",
                error_fa="پاسخ سرویس تصویر فاقد داده باینری یا نشانی تصویر بود.",
            )
        fmt, w, h = inspect_image_header(raw)
        return ImageGenResult(
            success=True,
            image_bytes=raw,
            image_format=fmt,
            width=w,
            height=h,
            provider_id=self.provider_id,
            model=self.model,
        )

    def generate_image(
        self,
        request: ImageGenRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        self._local_cancel.clear()
        ok, err_en, err_fa = self.validate_configuration()
        if not ok:
            return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en=err_en, error_fa=err_fa)
        if self._is_cancelled(cancel_event):
            return ImageGenResult(success=False, cancelled=True, provider_id=self.provider_id, error_en="Cancelled.", error_fa="لغو شد.")

        api_key = self._resolve_api_key()
        w, h = _resolve_dimensions(request.aspect_ratio, request.width, request.height)
        prompt_text = request.prompt if not request.style or request.style == "natural" else f"{request.prompt}, {request.style} style"
        url = f"{self.endpoint_url}/images/generations"
        payload: Dict[str, Any] = {
            "model": self.model or "gpt-image-1",
            "prompt": prompt_text,
            "n": 1,
            "size": self._map_size(w, h, request.aspect_ratio),
        }
        if "dall-e" in (self.model or "").lower():
            payload["response_format"] = "b64_json"

        _emit_progress(progress_cb, "generating", 35, "Sending generation request...", "در حال ارسال درخواست تولید تصویر...")
        try:
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            data = self._http_post_json(url, payload, headers, api_key, cancel_event)
            _emit_progress(progress_cb, "decoding", 85, "Verifying generated image...", "در حال بررسی و آماده‌سازی پیش‌نمایش...")
            return self._extract_result(data, api_key)
        except Exception as exc:
            return self._fail_from_exception(exc, api_key)

    def _post_multipart_edit(
        self,
        prompt: str,
        image_bytes: bytes,
        mask_bytes: Optional[bytes],
        cancel_event: Optional[threading.Event],
    ) -> ImageGenResult:
        api_key = self._resolve_api_key()
        url = f"{self.endpoint_url}/images/edits"
        boundary = f"----PartoBoundary{uuid.uuid4().hex}"
        parts: List[bytes] = []

        def add_field(name: str, value: str) -> None:
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8"))

        def add_file(name: str, filename: str, content: bytes, ctype: str = "image/png") -> None:
            header = (
                f"--{boundary}\r\n"
                f"Content-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {ctype}\r\n\r\n"
            ).encode("utf-8")
            parts.append(header + content + b"\r\n")

        add_field("model", self.model or "gpt-image-1")
        add_field("prompt", prompt)
        add_field("n", "1")
        add_file("image", "image.png", image_bytes)
        if mask_bytes:
            add_file("mask", "mask.png", mask_bytes)
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)

        req_headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
            "User-Agent": "Parto-Image-Editor/0.3.1",
        }
        if api_key:
            req_headers["Authorization"] = f"Bearer {api_key}"

        try:
            if self._is_cancelled(cancel_event):
                raise InterruptedError("Cancelled")
            req = Request(url, data=body, method="POST", headers=req_headers)
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read(MAX_IMAGE_BYTES).decode("utf-8", errors="replace")
            data = json.loads(raw)
            return self._extract_result(data, api_key)
        except Exception as exc:
            return self._fail_from_exception(exc, api_key)

    def edit_image(
        self,
        request: ImageEditRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        self._local_cancel.clear()
        ok, err_en, err_fa = self.validate_configuration()
        if not ok:
            return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en=err_en, error_fa=err_fa)
        _emit_progress(progress_cb, "uploading", 30, "Uploading active document snapshot for editing...", "در حال ارسال تصویر برای ویرایش...")
        return self._post_multipart_edit(request.prompt, request.source_image_bytes, None, cancel_event)

    def inpaint(
        self,
        request: ImageInpaintRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        self._local_cancel.clear()
        ok, err_en, err_fa = self.validate_configuration()
        if not ok:
            return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en=err_en, error_fa=err_fa)
        _emit_progress(progress_cb, "inpainting", 30, "Sending masked inpaint request...", "در حال ارسال درخواست بازسازی محدوده انتخابی...")
        return self._post_multipart_edit(request.prompt, request.source_image_bytes, request.mask_image_bytes, cancel_event)


class GeminiImagenProvider(_BaseHttpImageProvider):
    """Google Gemini / Imagen REST adapter (isolated from Intent NLU LLM config)."""

    def get_capabilities(self) -> ImageGenCapabilities:
        return ImageGenCapabilities(
            supports_create=True,
            supports_edit=True,
            supports_inpaint=False,
            supports_aspect_ratio=True,
            supports_negative_prompt=True,
            supports_local_offline=False,
        )

    def generate_image(
        self,
        request: ImageGenRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        self._local_cancel.clear()
        ok, err_en, err_fa = self.validate_configuration()
        if not ok:
            return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en=err_en, error_fa=err_fa)
        api_key = self._resolve_api_key()
        model_id = self.model or "imagen-3.0-generate-002"
        headers = {"x-goog-api-key": api_key or ""}
        prompt_text = request.prompt if not request.style or request.style == "natural" else f"{request.prompt}, {request.style}"

        _emit_progress(progress_cb, "generating", 35, "Requesting Gemini / Imagen generation...", "در حال ارسال درخواست به جمینی...")
        try:
            if "imagen" in model_id.lower():
                url = f"{self.endpoint_url}/models/{model_id}:predict"
                payload = {
                    "instances": [{"prompt": prompt_text}],
                    "parameters": {"sampleCount": 1, "aspectRatio": request.aspect_ratio or "1:1"},
                }
                data = self._http_post_json(url, payload, headers, api_key, cancel_event)
                preds = data.get("predictions") or []
                b64 = preds[0].get("bytesBase64Encoded") if preds and isinstance(preds[0], dict) else None
            else:
                url = f"{self.endpoint_url}/models/{model_id}:generateContent"
                payload = {
                    "contents": [{"parts": [{"text": prompt_text}]}],
                    "generationConfig": {"responseModalities": ["IMAGE"]},
                }
                data = self._http_post_json(url, payload, headers, api_key, cancel_event)
                b64 = None
                for cand in data.get("candidates") or []:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        if "inlineData" in part and part["inlineData"].get("data"):
                            b64 = part["inlineData"]["data"]
                            break
            if not b64:
                return ImageGenResult(
                    success=False,
                    provider_id=self.provider_id,
                    model=model_id,
                    error_en="Gemini/Imagen response did not contain image bytes.",
                    error_fa="پاسخ جمینی حاوی داده تصویر نبود.",
                )
            raw = base64.b64decode(b64)
            fmt, w, h = inspect_image_header(raw)
            return ImageGenResult(
                success=True,
                image_bytes=raw,
                image_format=fmt,
                width=w,
                height=h,
                provider_id=self.provider_id,
                model=model_id,
            )
        except Exception as exc:
            return self._fail_from_exception(exc, api_key)

    def edit_image(
        self,
        request: ImageEditRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        self._local_cancel.clear()
        ok, err_en, err_fa = self.validate_configuration()
        if not ok:
            return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en=err_en, error_fa=err_fa)
        api_key = self._resolve_api_key()
        model_id = self.model or "gemini-2.0-flash-preview-image-generation"
        url = f"{self.endpoint_url}/models/{model_id}:generateContent"
        headers = {"x-goog-api-key": api_key or ""}
        img_b64 = base64.b64encode(request.source_image_bytes).decode("ascii")
        payload = {
            "contents": [{
                "parts": [
                    {"text": request.prompt},
                    {"inlineData": {"mimeType": "image/png", "data": img_b64}},
                ]
            }],
            "generationConfig": {"responseModalities": ["IMAGE"]},
        }
        try:
            data = self._http_post_json(url, payload, headers, api_key, cancel_event)
            b64 = None
            for cand in data.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    if "inlineData" in part and part["inlineData"].get("data"):
                        b64 = part["inlineData"]["data"]
                        break
            if not b64:
                return ImageGenResult(
                    success=False,
                    provider_id=self.provider_id,
                    model=model_id,
                    error_en="Gemini edit response did not contain image bytes.",
                    error_fa="پاسخ ویرایش جمینی حاوی داده تصویر نبود.",
                )
            raw = base64.b64decode(b64)
            fmt, w, h = inspect_image_header(raw)
            return ImageGenResult(success=True, image_bytes=raw, image_format=fmt, width=w, height=h, provider_id=self.provider_id, model=model_id)
        except Exception as exc:
            return self._fail_from_exception(exc, api_key)

    def inpaint(
        self,
        request: ImageInpaintRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        return ImageGenResult(
            success=False,
            provider_id=self.provider_id,
            model=self.model,
            error_en="Mask-based inpainting is not supported directly by this Gemini/Imagen configuration; use OpenAI Images or Local SD WebUI.",
            error_fa="بازسازی مبتنی بر ماسک در این تنظیمات جمینی پشتیبانی نمی‌شود؛ از OpenAI Images یا سرور محلی SD استفاده کنید.",
        )


class Automatic1111LocalProvider(_BaseHttpImageProvider):
    """Local Stable Diffusion WebUI HTTP adapter (100% offline / LAN)."""

    def __init__(self, endpoint_url: str = "http://127.0.0.1:7860", model: str = "sd-webui", timeout_seconds: float = 120.0):
        super().__init__(
            endpoint_url=endpoint_url,
            model=model,
            credential_store=None,
            timeout_seconds=timeout_seconds,
            provider_type="local_sd_webui",
            requires_api_key=False,
        )

    def get_capabilities(self) -> ImageGenCapabilities:
        return ImageGenCapabilities(
            supports_create=True,
            supports_edit=True,
            supports_inpaint=True,
            supports_aspect_ratio=True,
            supports_negative_prompt=True,
            supports_local_offline=True,
        )

    def generate_image(
        self,
        request: ImageGenRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        self._local_cancel.clear()
        ok, err_en, err_fa = self.validate_configuration()
        if not ok:
            return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en=err_en, error_fa=err_fa)
        w, h = _resolve_dimensions(request.aspect_ratio, request.width, request.height)
        prompt_text = request.prompt if not request.style or request.style == "natural" else f"{request.prompt}, {request.style}"
        payload = {
            "prompt": prompt_text,
            "negative_prompt": request.negative_prompt or "",
            "width": min(2048, max(256, w)),
            "height": min(2048, max(256, h)),
            "steps": 24,
        }
        _emit_progress(progress_cb, "generating", 40, "Generating via local Stable Diffusion WebUI...", "در حال تولید تصویر با سرور محلی...")
        try:
            data = self._http_post_json(f"{self.endpoint_url}/sdapi/v1/txt2img", payload, {}, None, cancel_event)
            imgs = data.get("images") or []
            if not imgs:
                return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en="Local SD server returned no images.", error_fa="سرور محلی تصویری برنگرداند.")
            raw = base64.b64decode(imgs[0].split(",", 1)[-1])
            fmt, rw, rh = inspect_image_header(raw)
            return ImageGenResult(success=True, image_bytes=raw, image_format=fmt, width=rw or w, height=rh or h, provider_id=self.provider_id, model=self.model)
        except Exception as exc:
            return self._fail_from_exception(exc, None)

    def edit_image(
        self,
        request: ImageEditRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        self._local_cancel.clear()
        ok, err_en, err_fa = self.validate_configuration()
        if not ok:
            return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en=err_en, error_fa=err_fa)
        payload = {
            "prompt": request.prompt,
            "init_images": [base64.b64encode(request.source_image_bytes).decode("ascii")],
            "denoising_strength": float(max(0.1, min(1.0, request.strength))),
            "steps": 24,
        }
        try:
            data = self._http_post_json(f"{self.endpoint_url}/sdapi/v1/img2img", payload, {}, None, cancel_event)
            imgs = data.get("images") or []
            if not imgs:
                return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en="Local SD server returned no images.", error_fa="سرور محلی تصویری برنگرداند.")
            raw = base64.b64decode(imgs[0].split(",", 1)[-1])
            fmt, rw, rh = inspect_image_header(raw)
            return ImageGenResult(success=True, image_bytes=raw, image_format=fmt, width=rw, height=rh, provider_id=self.provider_id, model=self.model)
        except Exception as exc:
            return self._fail_from_exception(exc, None)

    def inpaint(
        self,
        request: ImageInpaintRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        self._local_cancel.clear()
        ok, err_en, err_fa = self.validate_configuration()
        if not ok:
            return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en=err_en, error_fa=err_fa)
        payload = {
            "prompt": request.prompt,
            "init_images": [base64.b64encode(request.source_image_bytes).decode("ascii")],
            "mask": base64.b64encode(request.mask_image_bytes).decode("ascii"),
            "mask_blur": int(max(0, min(64, request.mask_feather))),
            "inpainting_fill": 1,
            "steps": 24,
        }
        try:
            data = self._http_post_json(f"{self.endpoint_url}/sdapi/v1/img2img", payload, {}, None, cancel_event)
            imgs = data.get("images") or []
            if not imgs:
                return ImageGenResult(success=False, provider_id=self.provider_id, model=self.model, error_en="Local SD server returned no images.", error_fa="سرور محلی تصویری برنگرداند.")
            raw = base64.b64decode(imgs[0].split(",", 1)[-1])
            fmt, rw, rh = inspect_image_header(raw)
            return ImageGenResult(success=True, image_bytes=raw, image_format=fmt, width=rw, height=rh, provider_id=self.provider_id, model=self.model)
        except Exception as exc:
            return self._fail_from_exception(exc, None)


def create_image_provider_from_preferences(
    prefs: ImageGenPreferences,
    credential_store: Optional[CredentialStore] = None,
) -> ImageGenerationProvider:
    if not prefs.enabled or (prefs.provider_type or "none").lower() == "none":
        return NullImageProvider()
    pt = (prefs.provider_type or "openai_images").strip().lower()
    preset = get_image_gen_preset(pt)
    if pt == "gemini_imagen":
        return GeminiImagenProvider(
            endpoint_url=prefs.endpoint_url or preset.default_endpoint,
            model=prefs.model or preset.default_model,
            credential_store=credential_store,
            timeout_seconds=prefs.timeout_seconds,
            provider_type=pt,
            requires_api_key=preset.requires_api_key,
        )
    if pt == "local_sd_webui":
        return Automatic1111LocalProvider(
            endpoint_url=prefs.endpoint_url or preset.default_endpoint,
            model=prefs.model or preset.default_model,
            timeout_seconds=prefs.timeout_seconds,
        )
    return OpenAIImagesProvider(
        endpoint_url=prefs.endpoint_url or preset.default_endpoint,
        model=prefs.model or preset.default_model,
        credential_store=credential_store,
        timeout_seconds=prefs.timeout_seconds,
        provider_type=pt,
        requires_api_key=preset.requires_api_key,
    )
