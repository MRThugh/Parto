# Parto — Native Intent Language & NLU Support Guide

**Applies to:** `parto/intent/` (`normalization.py`, `recognizer.py`, `context.py`, `conversation.py`, `models.py`)  
**Mode:** 100% Offline Deterministic NLU (no external AI or internet required)

---

## 1. Architecture Overview

Parto's Native Intent Engine understands **formal Persian**, **informal / conversational Persian**, **conversational English (including contractions)**, and **mixed Persian + English commands**, routing all recognized actions through the 9-layer pipeline:

```text
ConversationManager -> InputNormalizer -> IntentRecognizer -> ContextManager
-> CapabilityRegistry -> ActionPlanner -> PermissionValidator
-> ExecutionAdapter -> ResultVerifier
```

---

## 2. Linguistic Normalization (`parto/intent/normalization.py`)

Before classification runs, `InputNormalizer` executes four modular stages:

1. **`PersianLinguisticNormalizer`**:
   - Maps Arabic glyphs (`ي`, `ك`, `ة`, `ؤ`, `إ`, `أ`) to standard Persian (`ی`, `ک`, `ه`, `و`, `ا`) and strips Arabic diacritics (`\u064B-\u065F`, `\u0670`).
   - Converts Persian/Arabic numerals (`۰-۹`, `٠-٩`) to ASCII digits.
   - Normalizes ZWNJ (`\u200c`) spacing while preserving original casing/ZWNJ via `_restore_case()` for extracted layer names (e.g. `"پس‌زمینه"`).
   - Normalizes informal spoken contractions and enclitics:
     - `"اسمشو"` → `"اسمش رو"`, `"نامشو"` → `"نامش رو"`
     - `"روشنترش"` / `"روشن ترش"` → `"روشنترش"`, `"کوچیک"` / `"کوچیکش"` → `"کوچک"` / `"کوچکش"`
     - `"می خوام"` / `"می‌خوام"` → `"میخوام"`, `"می تونی"` → `"میتونی"`
     - Strips polite/conversational fillers (`"لطفاً"`, `"بی زحمت"`, `"اگه میشه"`, `"میشه"`).
2. **`EnglishLinguisticNormalizer`**:
   - Normalizes contractions (`"let's"` → `"let us"`, `"don't"` → `"do not"`, `"it's"` → `"it is"`, `"can't"` → `"can not"`).
   - Standardizes abbreviations (`"greyscale"` → `"grayscale"`, `"b&w"` / `"bw"` → `"black and white"`, `"dupe"` → `"duplicate"`, `"horiz"` → `"horizontal"`, `"vert"` → `"vertical"`, `"transparency"` → `"opacity"`).
3. **`MixedLanguageProcessor`**:
   - Detects `LanguageCode.EN`, `LanguageCode.FA`, or `LanguageCode.MIXED` across sentences.
   - Preserves compound actions (e.g. `"یه layer بساز و اسمشو بذار Sky"` or `"Create a new layer and rename it to Background"`) while splitting multi-step clauses cleanly.
4. **Entity Extraction**: Extracts integers/floats, percentages (`50%`, `۵۰ درصد`), and `WxH` dimensions (`1920x1080`, `۸۰۰×۶۰۰`).

---

## 3. Supported Command Variations

### Persian (Formal & Conversational)
- **Layers**: `"یه لایه جدید بساز"`, `"برام یه لایه تازه درست کن"`, `"یه لایه اضافه کن"`, `"لایه جدید می‌خوام"`, `"اسم این لایه رو عوض کن"`, `"اسمشو بذار پس‌زمینه"`, `"لایه بالایی رو مخفی کن"`, `"این لایه رو پاک کن"`, `"لایه قبلی رو نشان بده"`
- **Adjustments & Filters**: `"یکم روشن‌ترش کن"`, `"تیره‌ترش کن"`, `"تصویر رو سیاه سفید کن"`, `"کمی ماتش کن"`
- **Transforms**: `"اندازه عکس رو کوچیک کن"`, `"تصویر رو برش بده"`, `"برش بده"`, `"بچرخون به چپ"`, `"قرینه افقی"`
- **History**: `"این تغییر رو برگردون"`, `"دوباره انجامش بده"`

### English (Formal, Conversational & Contractions)
- **Layers**: `"Make me a new layer"`, `"Add another layer"`, `"Can you create a layer for me?"`, `"Let's rename this layer"`, `"Change its name to Background"`, `"Hide the top layer"`, `"Get rid of this layer"`, `"Move that layer down"`
- **Adjustments & Filters**: `"Make the image brighter"`, `"Make it a bit darker"`, `"Turn this into black and white"`
- **Transforms**: `"Make the image smaller"`, `"Rotate it 90 degrees"`, `"Flip vertically"`
- **History**: `"Undo that"`, `"Do it again"`

### Mixed Persian + English
- `"یه layer جدید بساز"`
- `"این لایه رو rename کن به Background"`
- `"brightness رو یکم بیشتر کن"`
- `"تصویر رو grayscale کن"`
- `"لایه رو hide کن"`
- `"سایز canvas رو تغییر بده"`
- `"یه layer بساز و اسمشو بذار Sky"`

---

## 4. Contextual & Anaphoric Resolution (`parto/intent/context.py`)

`ContextManager` tracks `active_layer_id`, `last_referenced_layer_id`, `previous_layer_id`, and `pending_clarification` across turns:

- **Positional References**: `"top layer"` / `"لایه بالایی"` → `layers[-1]`; `"bottom layer"` / `"لایه پایینی"` → `layers[0]`; `"previous layer"` / `"لایه قبلی"` → previously focused layer; `"this layer"` / `"این لایه"` → active layer.
- **Pronominal / Anaphoric Follow-ups**: `"Rename it to Sky"`, `"Set its opacity to 50%"`, `"Move that layer down"`, `"اسمشو بذار پس‌زمینه"`.
- **Safe Parameter Scoping**: Resolved `layer_index` targets are injected **only** into `_LAYER_TARGETABLE_CAPS` (`cap.layer.*`) so non-layer commands (e.g. `cap.adjust.color` from `"Make it brighter"`) never fail schema validation.
- **Full-Sentence Clarification Replies**: Answering a clarification prompt with either a bare value (`"پس‌زمینه"`) or a full sentence (`"اسمشو بذار پس‌زمینه"`, `"Change its name to Background"`) extracts the target parameter cleanly.

---

## 5. Confidence Gates, Unsupported Features & Ambiguity

- **High Confidence (`>= 0.80`)**: Executes non-destructive commands immediately via `HistoryManager.transaction()`.
- **Destructive Actions** (`cap.layer.delete`, `cap.layer.merge_down`, `cap.transform.crop`, `cap.document.new`): Always require explicit user confirmation (`AWAITING_CONFIRMATION`) before mutating the document.
- **Medium Confidence (`0.55 <= confidence < 0.80`)**: Explains Parto's interpretation and confidence percentage and requests confirmation before execution.
- **Unsupported Features**: Requests such as adding text layers, drop shadows, gradients, vector shapes, generative image synthesis, or PDF export are explicitly identified by `detect_unsupported()` and explained clearly in English or Persian instead of returning generic parse failures.
- **Vague Commands**: Unspecific inputs like `"درستش کن"` or `"fix it"` trigger `NEEDS_CLARIFICATION` with actionable examples.
