# Parto — Native Intent Language & NLU Support Guide

**Applies to:** `parto/intent/` (`normalization.py`, `knowledge_base.py`, `recognizer.py`, `context.py`, `clarification.py`, `conversation.py`, `models.py`)  
**Mode:** 100% Offline Deterministic NLU (no external AI or internet required)

---

## 1. Architecture Overview

Parto's Native Intent Engine understands **formal Persian**, **informal / conversational Persian**, **conversational English (including contractions and common typos)**, and **mixed Persian + English commands**, routing all recognized actions through the 9-layer pipeline:

```text
ConversationManager -> InputNormalizer -> IntentRecognizer (+ OfflineKnowledgeBase)
-> ContextManager -> UniversalClarificationEngine -> CapabilityRegistry
-> ActionPlanner -> PermissionValidator -> ExecutionAdapter -> ResultVerifier
```

The assistant supports four explicit or automatic domain modes (`AssistantDomainMode`):
- `AUTO`: Dynamically routes between image editing, generative creation, and capability/help Q&A.
- `EDIT`: Prioritizes non-destructive layer/transform/filter/adjustment commands and AI-assisted edits/inpaints.
- `CREATE`: Routes generative descriptions cleanly into `cap.image.generate` with preserved creative prompts.
- `CHAT`: Answers capability discovery and workflow guidance questions without mutating the document.

---

## 2. Linguistic Normalization (`parto/intent/normalization.py`)

Before classification runs, `InputNormalizer` executes modular bilingual normalization while safeguarding creative text prompts:

1. **Persian & Arabic Script Normalization**:
   - Maps Arabic glyphs (`ي`, `ك`, `ة`, `ؤ`, `إ`, `أ`) to standard Persian (`ی`, `ک`, `ه`, `و`, `ا`) and strips Arabic diacritics (`\u064B-\u065F`, `\u0670`).
   - Converts Persian/Arabic numerals (`۰-۹`, `٠-٩`) to ASCII digits.
   - Normalizes ZWNJ (`\u200c`) spacing while preserving protected multi-word compounds (`سیاه و سفید`, `کاهش نویز`, `لایه‌های قبلی`, etc.) and restoring original casing/ZWNJ for extracted layer names.
   - Normalizes informal spoken contractions and enclitics (`"اسمشو"` → `"اسمش رو"`, `"روشن‌ترش"` / `"روشن ترش"`, `"شفافیتش"`, `"می‌خوام"`, etc.) and strips conversational fillers.
2. **English Normalization & Typo Tolerance**:
   - Normalizes contractions (`"let's"` → `"let us"`, `"don't"` → `"do not"`, `"it's"` → `"it is"`).
   - Standardizes aliases (`"greyscale"` → `"grayscale"`, `"b&w"` → `"black and white"`, `"dupe"` → `"duplicate"`, `"transparency"` → `"opacity"`).
   - Supports bounded fuzzy keyword matching (`_fuzzy_contains` / `OfflineKnowledgeBase`) for common misspellings such as `"gausian"` → `"gaussian"` or `"opactiy"` → `"opacity"` while enforcing token boundaries so substrings like Persian `"شفافیتش"` never accidentally match `"فیت"` (`zoom fit`).
3. **Creative Prompt Preservation (`creative_prompt`)**:
   - Generative descriptions (`cap.image.generate`, `cap.image.edit`, `cap.image.inpaint`) retain descriptive phrasing, lighting, artistic style, and ZWNJ integrity inside `NormalizedInput.creative_prompt` instead of stripping adjectives/modifiers.
4. **Entity Extraction**: Extracts integers/floats, percentages (`50%`, `۵۰ درصد`, `۵۰٪`), aspect ratios (`16:9`, `1:1`), and `WxH` dimensions (`1920x1080`, `۸۰۰×۶۰۰`) as well as single-axis dimensions (`resize width to 640`).

---

## 3. Supported Command Variations & Extensibility

### Persian (Formal & Conversational)
- **Layers**: `"یه لایه جدید بساز"`, `"اسم این لایه رو عوض کن"`, `"اسمشو بذار پس‌زمینه"`, `"لایه بالایی رو مخفی کن"`, `"همه لایه‌ها رو مخفی کن"`, `"این لایه رو پاک کن"`, `"لایه قبلی رو نشان بده"`
- **Adjustments & Filters**: `"شفافیتش رو ۵۰٪ کن"`, `"یکم روشن‌ترش کن"`, `"تیره‌ترش کن"`, `"تصویر رو سیاه سفید کن"`, `"کمی ماتش کن"`
- **Transforms**: `"اندازه عکس رو کوچیک کن"`, `"تصویر رو برش بده"`, `"بچرخون به چپ"`, `"قرینه افقی"`
- **Generative / Help**: `"یه تصویر سینمایی از کوهستان بساز"`, `"این بخش انتخاب‌شده رو بازسازی کن"`, `"چه کارهایی می‌تونی انجام بدی؟"`

### English (Formal, Conversational & Mixed)
- **Layers & Ops**: `"Add another layer"`, `"Rename it to Sky"`, `"Hide all layers"`, `"Make it brighter"`, `"apply gausian filter"`, `"resize width to 640"`, `"Undo that"`
- **Mixed Persian + English**: `"یه layer جدید بساز و اسمشو بذار Sky"`, `"این لایه رو rename کن به Background"`, `"تصویر رو grayscale کن"`

### Extensible Offline Knowledge Base (`parto/intent/knowledge_base.py`)
`OfflineKnowledgeBase` stores modular rules (`IntentRule`), synonym clusters, compound expressions, and typo maps, and allows runtime registration of custom rules/synonyms (`add_custom_rule()`, `add_synonym()`) used directly by `IntentRecognizer`.

---

## 4. Contextual Resolution, Plural Anaphora & Clarification Forms

- **Contextual & Plural Anaphora (`parto/intent/context.py`)**:
  - Singular references (`"this layer"`, `"previous layer"`, `"لایه بالایی"`, `"لایه قبلی"`, `"همون لایه"`, `"شفافیتش"`) resolve via `active_layer_id`, `previous_layer_id`, and `last_referenced_layer_id`.
  - Plural anaphora (`"all layers"`, `"hide all layers"`, `"همه لایه‌ها"`, `target_scope="all"`) cleanly expands into scoped multi-step operations across the layer stack.
- **Universal Clarification Engine (`parto/intent/clarification.py`)**:
  - When required parameters are missing or ambiguous (e.g. `"resize width to 640"` missing `height`, `"opacity"` missing `opacity`, or `"create image"` missing `prompt`), Parto builds a single inline `ClarificationForm` showing **only** unresolved fields, preserving already-supplied parameters (`ParameterProvenance.USER`) and exposing source badges (`user`, `context`, `default`, `form`).
  - Users can reply either by submitting the inline interactive form (`submit_clarification_form`) or via free-text follow-up (`"40%"`, `"پس‌زمینه"`).
- **Session Control & Disk Persistence (`parto/intent/conversation.py`, `parto/intent/persistence.py`)**:
  - Multi-session management (`create_session`, `switch_session`, `rename_session`, `delete_session`) persists full conversation history, context snapshots, pending confirmation plans, active `ClarificationForm` state, and staged preview metadata cleanly via `JsonConversationRepository` (schema v2 with v0/v1 migration, atomic replace, `.bak` recovery, and secret scrubbing), preserving unfinished clarifications across application restarts.
  - `edit_and_rerun(message_index, new_text, ...)` lets users revise an earlier turn and re-execute cleanly.
