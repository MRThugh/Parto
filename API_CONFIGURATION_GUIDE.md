# Parto — External AI API Configuration Guide

**Applies to:** Parto (`parto.intent.providers`, `parto.intent.security`, `parto.ui.dialogs.ai_settings`)  
**Default Mode:** Native Offline Intent (`ai_enabled = False`) — no API key, account, or internet connection required.

---

## 1. Overview & Architecture

Parto supports two cleanly decoupled intent recognition modes via `create_provider_from_preferences()`:

1. **Native Offline Intent (Default)**: Runs 100% locally via `InputNormalizer`, `IntentRecognizer`, and `ContextManager` with zero network calls.
2. **Optional External AI Provider (`OpenAICompatibleProvider`)**: Translates natural commands into registered `cap.*` tool calls (`CapabilityRegistry.list_tool_schemas()`), then executes them through the exact same `ActionPlanner -> PermissionValidator -> ExecutionAdapter -> ResultVerifier` pipeline with full Undo/Redo support.

> **Security Guarantee:** External AI providers can never bypass `PermissionValidator` or execute arbitrary shell/Python/filesystem code. Unregistered tool names returned by a remote model are immediately rejected.

---

## 2. Supported Provider Presets

In **Command Assistant (`F6`) -> AI Settings (`⚙`)**, you can select any preset or configure a custom OpenAI-compatible server:

| Provider ID | Label | Default Base URL | Example Model | API Key Required |
| :--- | :--- | :--- | :--- | :---: |
| `openai_compatible` | OpenAI-Compatible (Custom) | Custom URL | `gpt-4o-mini` | Yes |
| `openai` | OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | Yes |
| `openrouter` | OpenRouter | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | Yes |
| `gemini_openai` | Google Gemini (OpenAI Endpoint) | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` | Yes |
| `ollama` | Ollama (Local) | `http://localhost:11434/v1` | `llama3.1` | No |
| `lmstudio` | LM Studio (Local) | `http://localhost:1234/v1` | `local-model` | No |

Switching providers in the dialog updates defaults cleanly when fields are empty or still hold the previous preset's default URL/model, and preserves separate saved API keys per provider (`account_for_provider(provider_type)`).

---

## 3. Base URL Normalization & Endpoint Rules

`OpenAICompatibleProvider.validate_endpoint()` accepts either a Base URL or a full Chat Completions URL:

- `https://api.openai.com/v1` → normalized to `https://api.openai.com/v1/chat/completions`
- `http://localhost:11434/` → normalized to `http://localhost:11434/v1/chat/completions`
- `https://generativelanguage.googleapis.com/v1beta/openai` → normalized to `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`
- `https://openrouter.ai/api/v1/chat/completions` → kept as-is

Rejected endpoints (validated before saving or probing):
- Non-HTTP(S) schemes (e.g. `ftp://`), missing host, or whitespace/newlines in the URL.
- Legacy or incompatible endpoints ending in `/completions`, `/embeddings`, or `/images/generations`.

---

## 4. Credential Security & Persistence

- **OS Keyring Primary Storage**: API keys are stored via Python `keyring` (when available) under service `"PartoImageEditor"` and per-provider account IDs (e.g., `external_ai_api_key:openai`).
- **Restricted File Fallback**: When an OS keyring backend is unavailable, `CredentialStore` stores credentials in a user-local file outside preferences JSON with `0o600` file permissions and `0o700` directory permissions. Stale fallback file entries are cleaned up when keyring writes succeed.
- **UI Protection**:
  - The API key field uses password masking (`QLineEdit.Password`) by default with an explicit **Show / Hide** toggle button (`btn_toggle_key`).
  - Previously saved keys are never echoed back in plaintext; the input displays a masked hint placeholder (`sk-****...`).
  - Typing a new key updates only the selected provider's credential; clicking **Clear Key** removes the stored credential and prevents stale saved-key fallback during connection tests.
- **Preferences Persistence**: Non-secret preferences (`ai_enabled`, `provider_type`, `endpoint_url`, `model`, `timeout_seconds`) persist via `AIPreferencesStore` (`QSettings` or JSON) across restarts. Empty `endpoint_url` or `model` values are preserved instead of being silently overwritten.
- **Secret Redaction**: Diagnostic warnings on logger `parto.intent.ai` and UI error messages pass through `_sanitize_error()` / `mask_secret()` so API keys never appear in logs or dialogs.

---

## 5. Testing & Troubleshooting Connection Errors

Clicking **Test Connection** runs a real off-thread HTTP `POST` chat-completion probe (`max_tokens=5`, automatically retrying with `max_completion_tokens=5` if required by newer reasoning models) against the active form configuration—never reporting success merely because settings were saved.

Common classified errors shown in both English and Persian:

| Failure Condition | User-Facing Diagnostic |
| :--- | :--- |
| Empty or whitespace Base URL / wrong scheme | Clear validation error before sending network requests |
| Missing or invalid model name | Explicit prompt to enter a valid model identifier |
| Missing API key (remote provider) | Prompts user to enter a key or switch to Native Offline mode |
| HTTP `401` / `403` | Authentication failed: invalid or unauthorized API key |
| HTTP `400` / `404` / `422` with model error body | Unknown or unsupported model `'...'` |
| HTTP `404` / `405` (non-model) | Unsupported or incorrect endpoint URL / Base URL |
| HTTP `429` | Rate limit or quota exceeded; retry later |
| HTTP `5xx` | Provider server error |
| HTML page or malformed JSON response | Invalid response format (e.g., proxy/wrong Base URL returning HTML) |
| Socket timeout / `URLError` | Timeout duration or network failure details |
