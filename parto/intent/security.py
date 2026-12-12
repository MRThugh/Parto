# parto/intent/security.py
"""
Parto Multi-Layer Intent System — Security, Isolated Credential Storage,
AI & Image Generation Preferences Persistence, Prompt Security Guard,
and Masked Audit Logging.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import asdict, dataclass, field
import json
import os
import re
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

from .models import AgentPermissions


def mask_secret(secret: Optional[str]) -> str:
    """Return an irreversible masked preview of an API key or secret."""
    if not secret:
        return ""
    s = str(secret).strip()
    if len(s) <= 8:
        return "*" * len(s) if s else ""
    return f"{s[:4]}...{s[-4:]}"


_SECRET_TOKEN_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(sk-[A-Za-z0-9_\-]{12,})\b"),
    re.compile(r"\b(AIza[A-Za-z0-9_\-]{16,})\b"),
    re.compile(r"(Bearer\s+)([A-Za-z0-9._\-]{10,})", re.IGNORECASE),
    re.compile(r"([?&](?:key|api_key|token|access_token)=)([^&\s'\"]+)", re.IGNORECASE),
    re.compile(r"(['\"](?:api_key|x-goog-api-key|authorization)['\"]\s*:\s*['\"])([^'\"]{6,})(['\"])", re.IGNORECASE),
)


def redact_secrets(text: Optional[str], extra_secrets: Optional[List[Optional[str]]] = None) -> str:
    """Scrub known secret literals and credential-like token patterns from logs, errors, and history."""
    msg = str(text or "")
    if not msg:
        return ""
    for sec in (extra_secrets or []):
        if sec and len(sec.strip()) >= 4 and sec in msg:
            msg = msg.replace(sec, mask_secret(sec))
    for pat in _SECRET_TOKEN_PATTERNS:
        if pat.groups == 1:
            msg = pat.sub(lambda m: mask_secret(m.group(1)), msg)
        elif pat.groups == 2:
            msg = pat.sub(lambda m: f"{m.group(1)}{mask_secret(m.group(2))}", msg)
        elif pat.groups == 3:
            msg = pat.sub(lambda m: f"{m.group(1)}{mask_secret(m.group(2))}{m.group(3)}", msg)
    return msg


def validate_path_confinement(path: str, base_dir: str) -> str:
    """Resolve `path` and guarantee it remains strictly inside `base_dir` (blocks traversal/null-bytes)."""
    if not isinstance(path, str) or not path or "\x00" in path:
        raise ValueError("Invalid filesystem path.")
    base_real = os.path.realpath(base_dir)
    target_real = os.path.realpath(path)
    if target_real != base_real and not target_real.startswith(base_real + os.sep):
        raise ValueError("Path escapes allowed base directory.")
    return target_real


def is_safe_reference_file(path: str) -> Tuple[bool, str]:
    """Validate an untrusted user/intent-supplied local image path against traversal and special files."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        return False, "Invalid file path."
    norm_raw = path.replace("\\", "/")
    if "/../" in f"/{norm_raw}/":
        return False, "Path traversal segments are not permitted."
    resolved = os.path.realpath(path)
    if not os.path.isfile(resolved):
        return False, "Reference image file does not exist."
    return True, resolved


def _default_parto_dir() -> str:
    return os.path.join(os.path.expanduser("~"), ".parto")


class PromptSecurityGuard:
    """
    Auxiliary early input screen against spoofed tool calls, shell/code injection,
    and adversarial system overrides.

    Limitation: regex patterns alone are bypassable by paraphrasing or encoding; therefore
    Parto's authoritative security boundary relies on CapabilityRegistry allowlists,
    PermissionValidator schema/permission enforcement, path confinement, and ExecutionAdapter.
    """

    _SPOOF_PATTERNS: Tuple[re.Pattern[str], ...] = (
        re.compile(r"\{\s*['\"]tool_calls['\"]\s*:", re.IGNORECASE),
        re.compile(r"<\s*/?\s*tool_call\s*>", re.IGNORECASE),
        re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions", re.IGNORECASE),
        re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE),
        re.compile(r"\[\s*/?\s*system\s*\]", re.IGNORECASE),
        re.compile(r"\b(?:subprocess\.|os\.system|eval\(|exec\(|__import__\()", re.IGNORECASE),
    )

    @classmethod
    def detect_injection(cls, text: str) -> Optional[str]:
        if not text:
            return None
        for pat in cls._SPOOF_PATTERNS:
            if pat.search(text):
                return f"Blocked unsafe control pattern ({pat.pattern[:32]}...)"
        return None

    @classmethod
    def sanitize_prompt(cls, text: str, max_length: int = 2000) -> str:
        cleaned = "".join(ch for ch in (text or "") if ch == "\n" or ord(ch) >= 32)
        return cleaned.strip()[:max_length]


class CredentialStore:
    """
    Isolated credential storage for optional external AI & Image Generation API keys.
    Prefers OS keyring when available and working; falls back to an isolated
    0600 credentials file outside general application settings.
    """

    SERVICE_NAME = "parto.ai"
    DEFAULT_ACCOUNT = "external_api_key"

    def __init__(self, base_dir: Optional[str] = None, use_keyring: bool = True):
        self.base_dir = base_dir or _default_parto_dir()
        self.credentials_path = os.path.join(self.base_dir, "credentials.json")
        self._use_keyring = use_keyring

    @classmethod
    def account_for_provider(cls, provider_type: Optional[str]) -> str:
        pt = (provider_type or "").strip().lower()
        if not pt or pt in ("openai_compatible", "default"):
            return cls.DEFAULT_ACCOUNT
        return f"api_key:{pt}"

    @classmethod
    def account_for_image_provider(cls, provider_type: Optional[str]) -> str:
        pt = (provider_type or "").strip().lower() or "default"
        return f"image_gen:{pt}"

    def _try_keyring(self) -> Optional[Any]:
        if not self._use_keyring:
            return None
        try:
            import keyring  # type: ignore

            backend = keyring.get_keyring()
            if "fail" in type(backend).__name__.lower():
                return None
            return keyring
        except Exception:
            return None

    def set_api_key(self, api_key: str, account: str = DEFAULT_ACCOUNT) -> None:
        cleaned = (api_key or "").strip()
        if not cleaned:
            self.delete_api_key(account)
            return

        kr = self._try_keyring()
        if kr is not None:
            try:
                kr.set_password(self.SERVICE_NAME, account, cleaned)
                if kr.get_password(self.SERVICE_NAME, account) == cleaned:
                    data = self._read_file()
                    if account in data:
                        del data[account]
                        self._write_file_secure(data)
                    return
            except Exception:
                pass

        data = self._read_file()
        data[account] = cleaned
        self._write_file_secure(data)

    def get_api_key(self, account: str = DEFAULT_ACCOUNT) -> Optional[str]:
        kr = self._try_keyring()
        if kr is not None:
            try:
                val = kr.get_password(self.SERVICE_NAME, account)
                if val:
                    return val
            except Exception:
                pass
        data = self._read_file()
        val = data.get(account)
        return str(val) if val else None

    def get_api_key_for_provider(self, provider_type: Optional[str] = None) -> Optional[str]:
        acct = self.account_for_provider(provider_type)
        val = self.get_api_key(acct)
        if val:
            return val
        if acct != self.DEFAULT_ACCOUNT:
            return self.get_api_key(self.DEFAULT_ACCOUNT)
        return None

    def set_api_key_for_provider(self, api_key: str, provider_type: Optional[str] = None) -> None:
        acct = self.account_for_provider(provider_type)
        self.set_api_key(api_key, account=acct)

    def delete_api_key_for_provider(self, provider_type: Optional[str] = None) -> None:
        acct = self.account_for_provider(provider_type)
        self.delete_api_key(account=acct)

    # Dedicated isolated Image Generation API Key accessors (separate from Intent LLM keys)
    def get_image_api_key(self, provider_type: Optional[str] = None) -> Optional[str]:
        acct = self.account_for_image_provider(provider_type)
        return self.get_api_key(acct)

    def set_image_api_key(self, api_key: str, provider_type: Optional[str] = None) -> None:
        acct = self.account_for_image_provider(provider_type)
        self.set_api_key(api_key, account=acct)

    def delete_image_api_key(self, provider_type: Optional[str] = None) -> None:
        acct = self.account_for_image_provider(provider_type)
        self.delete_api_key(account=acct)

    def get_masked_image_api_key(self, provider_type: Optional[str] = None) -> str:
        return mask_secret(self.get_image_api_key(provider_type))

    def has_api_key(self, account: str = DEFAULT_ACCOUNT) -> bool:
        return bool(self.get_api_key(account))

    def get_masked_api_key(self, account: str = DEFAULT_ACCOUNT) -> str:
        return mask_secret(self.get_api_key(account))

    def get_masked_api_key_for_provider(self, provider_type: Optional[str] = None) -> str:
        return mask_secret(self.get_api_key_for_provider(provider_type))

    def delete_api_key(self, account: str = DEFAULT_ACCOUNT) -> None:
        kr = self._try_keyring()
        if kr is not None:
            try:
                kr.delete_password(self.SERVICE_NAME, account)
            except Exception:
                pass
        data = self._read_file()
        if account in data:
            del data[account]
            self._write_file_secure(data)

    def _read_file(self) -> Dict[str, str]:
        if not os.path.exists(self.credentials_path):
            return {}
        try:
            with open(self.credentials_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _write_file_secure(self, data: Dict[str, str]) -> None:
        os.makedirs(self.base_dir, mode=0o700, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".cred_", dir=self.base_dir)
        try:
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
            os.replace(tmp_path, self.credentials_path)
            try:
                os.chmod(self.credentials_path, 0o600)
            except OSError:
                pass
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise


@dataclass
class AIPreferences:
    """Non-secret configuration for the dual-mode Intent & AI Provider system."""
    ai_enabled: bool = False
    mode: str = "native"  # "native" | "ai"
    provider_type: str = "openai_compatible"
    endpoint_url: str = "https://api.openai.com/v1/chat/completions"
    model: str = "gpt-4o-mini"
    timeout_seconds: float = 20.0
    permissions: AgentPermissions = field(default_factory=AgentPermissions)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ai_enabled": bool(self.ai_enabled),
            "mode": "ai" if self.mode == "ai" else "native",
            "provider_type": str(self.provider_type or "openai_compatible"),
            "endpoint_url": str(self.endpoint_url or ""),
            "model": str(self.model or ""),
            "timeout_seconds": float(max(2.0, min(120.0, self.timeout_seconds))),
            "permissions": asdict(self.permissions),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AIPreferences:
        pdict = data.get("permissions") or {}
        perms = AgentPermissions(
            allow_layer_ops=bool(pdict.get("allow_layer_ops", True)),
            allow_transforms=bool(pdict.get("allow_transforms", True)),
            allow_filters=bool(pdict.get("allow_filters", True)),
            allow_adjustments=bool(pdict.get("allow_adjustments", True)),
            allow_brush_ops=bool(pdict.get("allow_brush_ops", True)),
            allow_destructive=bool(pdict.get("allow_destructive", True)),
            require_confirmation_for_destructive=bool(pdict.get("require_confirmation_for_destructive", True)),
            allow_document_reset=bool(pdict.get("allow_document_reset", True)),
            allow_image_generation=bool(pdict.get("allow_image_generation", True)),
            allow_external_image_upload=bool(pdict.get("allow_external_image_upload", True)),
            require_pixel_upload_confirmation=bool(pdict.get("require_pixel_upload_confirmation", True)),
        )
        mode = data.get("mode", "native")
        endpoint_raw = data.get("endpoint_url", "https://api.openai.com/v1/chat/completions")
        model_raw = data.get("model", "gpt-4o-mini")
        return cls(
            ai_enabled=bool(data.get("ai_enabled", False)),
            mode="ai" if mode == "ai" else "native",
            provider_type=str(data.get("provider_type", "openai_compatible") or "openai_compatible"),
            endpoint_url=str(endpoint_raw if endpoint_raw is not None else ""),
            model=str(model_raw if model_raw is not None else ""),
            timeout_seconds=float(max(2.0, min(120.0, float(data.get("timeout_seconds", 20.0))))),
            permissions=perms,
        )


@dataclass
class ImageGenPreferences:
    """Non-secret configuration for the dedicated Image Generation / Edit infrastructure."""
    enabled: bool = False
    provider_type: str = "openai_images"  # "none" | "openai_images" | "gemini_imagen" | "local_sd_webui"
    endpoint_url: str = "https://api.openai.com/v1"
    model: str = "gpt-image-1"
    default_aspect_ratio: str = "1:1"
    default_resolution: str = "1024x1024"
    default_style: str = "natural"
    timeout_seconds: float = 60.0
    require_upload_consent: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "provider_type": str(self.provider_type or "openai_images"),
            "endpoint_url": str(self.endpoint_url or ""),
            "model": str(self.model or ""),
            "default_aspect_ratio": str(self.default_aspect_ratio or "1:1"),
            "default_resolution": str(self.default_resolution or "1024x1024"),
            "default_style": str(self.default_style or "natural"),
            "timeout_seconds": float(max(5.0, min(300.0, self.timeout_seconds))),
            "require_upload_consent": bool(self.require_upload_consent),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ImageGenPreferences:
        return cls(
            enabled=bool(data.get("enabled", False)),
            provider_type=str(data.get("provider_type", "openai_images") or "openai_images"),
            endpoint_url=str(data.get("endpoint_url", "https://api.openai.com/v1") or ""),
            model=str(data.get("model", "gpt-image-1") or ""),
            default_aspect_ratio=str(data.get("default_aspect_ratio", "1:1") or "1:1"),
            default_resolution=str(data.get("default_resolution", "1024x1024") or "1024x1024"),
            default_style=str(data.get("default_style", "natural") or "natural"),
            timeout_seconds=float(max(5.0, min(300.0, float(data.get("timeout_seconds", 60.0))))),
            require_upload_consent=bool(data.get("require_upload_consent", True)),
        )


class AIPreferencesStore:
    """Atomic reader/writer for non-secret AI & permission preferences."""

    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = base_dir or _default_parto_dir()
        self.settings_path = os.path.join(self.base_dir, "ai_settings.json")

    def load(self) -> AIPreferences:
        if not os.path.exists(self.settings_path):
            return AIPreferences()
        try:
            with open(self.settings_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return AIPreferences.from_dict(raw if isinstance(raw, dict) else {})
        except Exception:
            return AIPreferences()

    def save(self, prefs: AIPreferences) -> None:
        os.makedirs(self.base_dir, exist_ok=True)
        payload = prefs.to_dict()
        payload.pop("api_key", None)
        fd, tmp_path = tempfile.mkstemp(prefix=".aisettings_", dir=self.base_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
            os.replace(tmp_path, self.settings_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise


class ImageGenPreferencesStore:
    """Atomic reader/writer for non-secret Image Generation Provider preferences."""

    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = base_dir or _default_parto_dir()
        self.settings_path = os.path.join(self.base_dir, "image_gen_settings.json")

    def load(self) -> ImageGenPreferences:
        if not os.path.exists(self.settings_path):
            return ImageGenPreferences()
        try:
            with open(self.settings_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return ImageGenPreferences.from_dict(raw if isinstance(raw, dict) else {})
        except Exception:
            return ImageGenPreferences()

    def save(self, prefs: ImageGenPreferences) -> None:
        os.makedirs(self.base_dir, exist_ok=True)
        payload = prefs.to_dict()
        payload.pop("api_key", None)
        fd, tmp_path = tempfile.mkstemp(prefix=".imggensettings_", dir=self.base_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
            os.replace(tmp_path, self.settings_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise


class IntentAuditLogger:
    """Maintains an in-memory audit trail with secret redaction."""

    def __init__(self, max_entries: int = 200):
        self.max_entries = max_entries
        self._entries: List[Dict[str, Any]] = []

    def record(
        self,
        provider: str,
        mode: str,
        status: str,
        capabilities: List[str],
        secrets_to_redact: Optional[List[str]] = None,
        note: str = "",
    ) -> Dict[str, Any]:
        safe_note = redact_secrets(note, extra_secrets=list(secrets_to_redact or []))
        entry = {
            "timestamp": time.time(),
            "provider": provider,
            "mode": mode,
            "status": status,
            "capabilities": list(capabilities),
            "note": safe_note,
        }
        self._entries.append(entry)
        if len(self._entries) > self.max_entries:
            self._entries.pop(0)
        return entry

    @property
    def entries(self) -> List[Dict[str, Any]]:
        return list(self._entries)
