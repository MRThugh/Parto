# Parto — External AI & Image Generation Configuration Guide

**Applies to:** Parto (`parto.intent.providers`, `parto.intent.image_gen`, `parto.intent.security`, `parto.ui.dialogs.ai_settings`)  
**Default Mode:** Native Offline Intent (`ai_enabled = False`, `image_gen_provider = "none"`) — no API key, account, or internet connection required.

---

## 1. Overview & Decoupled Architecture

Parto strictly separates **Intent & Assistant AI** from **External Image Generation** across both backend modules and the dual-tab Settings UI (**Intent Assistant** tab and **Image Generation** tab):

1. **Native Offline Intent (Default)**: Runs 100% locally via `InputNormalizer`, `OfflineKnowledgeBase`, `IntentRecognizer`, and `ContextManager` with zero network calls.
2. **Optional Intent LLM Provider (`parto/intent/providers/OpenAICompatibleProvider`)**: Translates complex natural language into registered `cap.*` tool calls (`CapabilityRegistry.list_tool_schemas()`), routed through `ActionPlanner -> PermissionValidator -> ExecutionAdapter -> ResultVerifier`.
3. **Optional Image Generation Provider (`parto/intent/image_gen/providers.py`)**: Powers generative synthesis, editing, and inpainting (`cap.image.generate`, `cap.image.edit`, `cap.image.inpaint`) and always stages outputs as non-destructive `ImagePreviewArtifact`s requiring explicit user approval before modifying any document.

> **Security & Privacy Guarantees:**
> - Text/Intent LLM providers **never** receive pixel data or filesystem paths—only restricted canvas metadata (`export_restricted_snapshot`).
> - External Image Generation providers only receive layer/canvas/mask images when `AgentPermissions.allow_external_image_upload=True`, and by default prompt for explicit confirmation (`require_pixel_upload_confirmation=True`) before uploading pixels.
> - Intent API keys and Image Generation API keys are stored in completely separate credential namespaces (`api_key:<provider>` vs `image_gen:<provider>`).

---

## 2. Intent & Assistant AI Providers

In **Assistant (`F6`) -> AI Settings (`⚙`) -> Intent Assistant**, configure any OpenAI-compatible text/tool model:

| Provider ID | Label | Default Base URL | Example Model | API Key Required |
| :--- | :--- | :--- | :--- | :---: |
| `openai_compatible` | OpenAI-Compatible (Custom) | Custom URL | `gpt-4o-mini` | Yes |
| `openai` | OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | Yes |
| `openrouter` | OpenRouter | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | Yes |
| `gemini_openai` | Google Gemini (OpenAI Endpoint) | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` | Yes |
| `ollama` | Ollama (Local) | `http://localhost:11434/v1` | `llama3.1` | No |
| `lmstudio` | LM Studio (Local) | `http://localhost:1234/v1` | `local-model` | No |

`OpenAICompatibleProvider.validate_endpoint()` normalizes base URLs cleanly to `.../chat/completions`, rejects non-HTTP(S) schemes, control characters, embedded URL credentials (`user:pass@`), or incompatible endpoints (such as `/embeddings` or `/images/generations`). Response and error reads are bounded (`2 MB` response / `64 KB` error body), and tool calls are strictly typed and capped (`_MAX_TOOL_CALLS = 12`).

---

## 3. Image Generation Providers (`parto/intent/image_gen/`)

In **AI Settings (`⚙`) -> Image Generation**, configure an optional generative backend independently of your Intent LLM:

| Provider ID | Class | Auth / Transport | Typical Endpoint | Capabilities |
| :--- | :--- | :--- | :--- | :--- |
| `none` | `NullImageProvider` | Offline / disabled | — | Safely blocks external generation when disabled |
| `openai_images` | `OpenAIImagesProvider` | `Authorization: Bearer` | `https://api.openai.com/v1` | Text-to-image, image edit, masked inpaint |
| `gemini_imagen` | `GeminiImagenProvider` | `x-goog-api-key` header | `https://generativelanguage.googleapis.com/v1beta` | Imagen / Gemini image generation (masked inpaint explicitly rejected) |
| `a1111_local` | `Automatic1111LocalProvider` | Local HTTP (optional auth) | `http://127.0.0.1:7860` | Local `txt2img` & `img2img` / inpaint |

All image providers implement `test_connection()`, sanitize exceptions via `redact_secrets()`, and validate binary image payloads through `validate_image_bytes` (header/CRC32/zlib decompression/dimension checks) so corrupted or malformed payloads never enter the preview stage.

---

## 4. Credential Security, Isolation & Persistence

- **OS Keyring Primary Storage + `0o600` Fallback**: `CredentialStore` stores secrets via Python `keyring` (service `"PartoImageEditor"`) when available, falling back to an isolated `0o600` credentials store (`0o700` directory), never inside `settings.json`.
- **Namespace Isolation**:
  - Intent LLM credentials: `CredentialStore.set_api_key(...)` / `get_api_key(...)` → account `external_ai_api_key:<provider>`
  - Image Generation credentials: `CredentialStore.set_image_api_key(...)` / `get_image_api_key(...)` → account `image_gen:<provider>`
  - Clearing or rotating keys in one domain never affects credentials in the other.
- **UI Protection & Redaction**:
  - Password fields (`QLineEdit.Password`) with **Show / Hide** toggles mask saved secrets and display masked hints instead of echoing plaintext keys.
  - All exceptions, provider errors, persisted session logs, and `IntentAuditLogger` entries pass through `redact_secrets` (`parto/intent/security.py`).
- **Preferences Persistence**: Non-secret preferences (Intent provider/model/endpoint/timeout and Image Gen provider/model/endpoint/default size/style + `allow_external_image_upload`) persist independently via `AIPreferencesStore`.

---

## 5. Testing & Troubleshooting Connection Errors

Clicking **Test Connection** on either tab executes a tracked, timeout-guarded off-thread (`QThread` + `QTimer` watchdog) HTTP probe against the configured provider (`POST .../chat/completions` for Intent LLMs; lightweight endpoint probe for Image Generation backends):

- **401 / 403**: Invalid or unauthorized API key for the selected provider domain.
- **400 / 404 / 422**: Incorrect model ID or mismatched Base URL / endpoint path.
- **429 / 5xx**: Provider rate limit, quota exhaustion, or remote server error.
- **Timeout / Network Error**: Unreachable local server (`Ollama`, `LM Studio`, `Automatic1111`) or remote connectivity timeout.
