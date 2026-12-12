# parto/intent/recognizer.py
"""
Parto Multi-Layer Intent System — Layer 3: Deterministic Bilingual Intent Recognition
Supports formal & conversational Persian, formal & conversational English,
mixed Persian+English instructions, positional/anaphoric layer references,
entity/parameter extraction, confidence evaluation, and unsupported-feature detection.
Works 100% offline with zero network calls.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import re
from typing import Any, Dict, List, Optional, Tuple
from .models import LanguageCode, NormalizedInput, RecognizedIntent
from .normalization import InputNormalizer

_COLOR_NAME_MAP: Dict[str, str] = {
    "red": "#FF0000", "قرمز": "#FF0000", "سرخ": "#FF0000",
    "green": "#00CC44", "سبز": "#00CC44",
    "blue": "#0066FF", "ابی": "#0066FF", "آبی": "#0066FF",
    "black": "#000000", "سیاه": "#000000", "مشکی": "#000000",
    "white": "#FFFFFF", "سفید": "#FFFFFF", "سپید": "#FFFFFF",
    "yellow": "#FFD500", "زرد": "#FFD500",
    "orange": "#FF7700", "نارنجی": "#FF7700",
    "purple": "#8833FF", "بنفش": "#8833FF",
    "pink": "#FF55AA", "صورتی": "#FF55AA",
    "cyan": "#00CCEE", "فیروزه": "#00CCEE",
}

_FILTER_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "grayscale",
        (
            "grayscale", "greyscale", "black and white", "black & white", "b&w", "b/w", "bw",
            "monochrome", "سیاه سفید", "سیاه و سفید", "خاکستری", "تک رنگ", "بی رنگ",
        ),
    ),
    ("sepia", ("sepia", "سپیا", "قدیمی", "قدیمیش", "نوستالژیک")),
    ("invert", ("invert color", "invert colors", "negative", "نگاتیو", "نگاتیوش", "معکوس رنگ", "معکوسش")),
    ("blur", ("blur", "blurry", "gaussian", "تار", "تارش", "محو", "محوش", "بلور", "بلورش")),
    ("sharpen", ("sharpen", "crisp", "تیز", "تیزش", "شارپ", "شارپش", "وضوح بیشتر")),
    ("edge_detect", ("edge detect", "edges", "find edges", "تشخیص لبه", "لبه ها", "لبه")),
    ("emboss", ("emboss", "برجسته", "برجسته‌اش", "برجسته اش")),
)

_PERSIAN_ORDINALS: Dict[str, int] = {
    "اول": 0, "یکم": 0, "نخست": 0,
    "دوم": 1,
    "سوم": 2,
    "چهارم": 3,
    "پنجم": 4,
    "ششم": 5,
    "هفتم": 6,
    "هشتم": 7,
}

_UNSUPPORTED_FEATURES: Tuple[Tuple[Tuple[str, ...], str, str], ...] = (
    (
        ("export", "save as pdf", "pdf", "psd", "svg export", "print", "خروجی pdf", "فایل pdf", "خروجی بگیر", "پرینت", "چاپ"),
        "Exporting or printing directly via the Intent Assistant is not currently supported in Parto's Capability Registry. Use File -> Export.",
        "خروجی گرفتن یا چاپ مستقیم از طریق دستیار دستوری در قابلیت‌های فعلی پارتو پشتیبانی نمی‌شود. لطفاً از منوی فایل -> برون‌بری استفاده کنید.",
    ),
    (
        ("add text", "text tool", "type tool", "insert text", "font", "متن اضافه", "نوشته اضافه", "تایپ کن", "متن بذار", "فونت"),
        "Text layers and typography tools are not currently supported in Parto's Capability Registry.",
        "لایه‌های متنی و ابزار تایپوگرافی در قابلیت‌های فعلی پارتو پشتیبانی نمی‌شوند.",
    ),
    (
        ("gradient", "drop shadow", "draw circle", "draw rectangle", "vector", "magic wand", "lasso", "clone stamp", "liquify",
         "گرادیانت", "سایه بنداز", "سایه دار", "دایره بکش", "مستطیل بکش", "وکتور", "عصای جادویی", "کمند"),
        "Vector shapes, gradients, drop shadows, and advanced selection/retouch tools are not currently supported in Parto's Capability Registry.",
        "اشکال برداری، گرادیانت، سایه، و ابزارهای پیشرفته انتخاب/رتوش در قابلیت‌های فعلی پارتو پشتیبانی نمی‌شوند.",
    ),
    (
        ("generate image", "ai image", "text to image", "draw a cat", "draw a dog", "تولید تصویر", "عکس بساز از متن"),
        "Generative text-to-image synthesis is not supported. Parto's assistant only executes registered image-editing capabilities.",
        "تولید تصویر از متن پشتیبانی نمی‌شود. دستیار پارتو تنها عملیات ثبت‌شده ویرایش تصویر را اجرا می‌کند.",
    ),
)

_VAGUE_COMMANDS: Tuple[str, ...] = (
    "fix it", "fix this", "do something", "change it", "edit this", "make it better", "improve it",
    "درستش کن", "یه کاری بکن", "یه کاری کن", "تغییرش بده", "بهترش کن", "ویرایشش کن", "عوضش کن",
)


def _has_word(tokens: List[str], word: str) -> bool:
    return word in tokens


def _has_any_phrase(txt: str, tokens: List[str], phrases: Tuple[str, ...]) -> bool:
    for p in phrases:
        if " " in p:
            if p in txt:
                return True
        elif p in tokens or p in txt:
            return True
    return False


class IntentRecognizer:
    """Layer 3 processor: offline bilingual EN/FA/mixed semantic classifier & entity extractor."""

    def recognize(self, norm: NormalizedInput) -> List[RecognizedIntent]:
        intents: List[RecognizedIntent] = []
        for clause in norm.clauses:
            clause_norm = InputNormalizer.normalize(clause)
            rec = self._recognize_clause(clause_norm, full_input=norm)
            if rec is not None:
                intents.append(rec)
        return intents

    @staticmethod
    def detect_unsupported(norm: NormalizedInput) -> Optional[Tuple[str, str]]:
        txt = norm.normalized_text
        tokens = norm.tokens
        for cues, msg_en, msg_fa in _UNSUPPORTED_FEATURES:
            if _has_any_phrase(txt, tokens, cues):
                return msg_en, msg_fa
        return None

    @staticmethod
    def is_vague_request(norm: NormalizedInput) -> bool:
        txt = norm.normalized_text.strip(" ?.!")
        return any(txt == v or txt.startswith(v + " ") or txt.endswith(" " + v) for v in _VAGUE_COMMANDS)

    @staticmethod
    def _detect_anaphora_and_role(txt: str) -> Tuple[bool, Optional[str]]:
        if any(k in txt for k in ("top layer", "upper layer", "highest layer", "لایه بالایی", "بالاترین لایه", "لایه رویی", "لایه آخر")):
            return True, "top"
        if any(k in txt for k in ("bottom layer", "lowest layer", "first layer", "لایه پایینی", "پایین‌ترین لایه", "پایینترین لایه", "لایه زیرین", "لایه اول")):
            return True, "bottom"
        if any(k in txt for k in ("previous layer", "prior layer", "لایه قبلی")):
            return True, "previous"
        if any(k in txt for k in ("this layer", "current layer", "active layer", "این لایه", "لایه فعلی")):
            return True, "active"
        if any(
            k in txt
            for k in (
                "that layer", "same layer", "its opacity", "its name", "rename it", "delete it",
                "hide it", "show it", "duplicate it", "copy it", "move it", "make it", "set its",
                "همون لایه", "همان لایه", "اون لایه", "شفافیتش", "کدریش", "نامش", "اسمش",
                "حذفش", "پاکش", "تکثیرش", "کپیش", "مخفیش", "روشنترش", "تیرهترش", "بزرگترش", "کوچکش",
            )
        ):
            return True, "last_referenced"
        # Standalone "it" / "that" / "this" in follow-up pronoun phrasing
        if re.search(r"\b(it|its|that)\b", txt):
            return True, "last_referenced"
        return False, None

    def _recognize_clause(
        self,
        clause: NormalizedInput,
        full_input: NormalizedInput,
    ) -> Optional[RecognizedIntent]:
        txt = clause.normalized_text
        tokens = clause.tokens
        if not txt:
            return None

        has_anaphora, anaphora_kind = self._detect_anaphora_and_role(txt)
        layer_ref = self._extract_layer_ref(txt, raw_text=full_input.raw_text)

        # 1. History: Undo / Redo
        if any(
            kw in txt
            for kw in (
                "undo", "revert", "step back", "go back",
                "برگردون", "برگردان", "واگرد", "لغو آخرین", "برگرد عقب", "عقب برگرد", "برگرد به قبل", "انجام نده",
            )
        ):
            return RecognizedIntent("cap.history.undo", {}, 0.95, txt)
        if any(
            kw in txt
            for kw in (
                "redo", "do it again", "do that again", "repeat last", "reapply",
                "انجام دوباره", "دوباره انجام", "دوباره انجامش", "انجامش بده", "بازگردانی", "برگرد جلو", "از نو انجام",
            )
        ):
            return RecognizedIntent("cap.history.redo", {}, 0.95, txt)

        # 2. Background Removal (must precede generic remove/delete & layer checks)
        bg_nouns = ("background", "پس زمینه", "پشت زمینه")
        bg_verbs = ("remove", "delete", "clear", "erase", "cut out", "strip", "transparent", "حذف", "پاک", "بردار", "برداشتن", "جدا", "شفاف")
        has_bg = any(n in txt for n in bg_nouns) or bool(re.search(r"\bbg\b", txt))
        if has_bg and any(v in txt for v in bg_verbs) and not any(r in txt for r in ("rename", "اسمش", "نامش", "به نام", "به اسم", "name to")):
            params: Dict[str, Any] = {}
            if clause.numbers:
                params["tolerance"] = int(max(0, min(255, clause.numbers[0])))
            return RecognizedIntent("cap.image.remove_background", params, 0.95, txt)

        # 3. Selection operations (precede invert filter)
        if any(kw in txt for kw in ("select all", "انتخاب همه", "همه رو انتخاب", "کل تصویر رو انتخاب", "کل عکس رو انتخاب")):
            return RecognizedIntent("cap.selection.modify", {"mode": "all"}, 0.95, txt)
        if any(kw in txt for kw in ("deselect", "clear selection", "unselect", "لغو انتخاب", "از انتخاب در بیار", "انتخاب رو بردار")):
            return RecognizedIntent("cap.selection.modify", {"mode": "deselect"}, 0.95, txt)
        if any(kw in txt for kw in ("invert selection", "flip selection", "reverse selection", "معکوس انتخاب", "انتخاب معکوس", "برعکس کردن انتخاب")):
            return RecognizedIntent("cap.selection.modify", {"mode": "invert"}, 0.95, txt)

        # 4. New Canvas / Document
        doc_nouns = ("canvas", "document", "workspace", "بوم", "سند", "صفحه")
        doc_verbs = ("new", "create", "make", "start", "blank", "جدید", "تازه", "ایجاد", "بساز", "درست کن", "میخوام")
        if (
            any(kw in txt for kw in ("new canvas", "new document", "create canvas", "blank canvas", "بوم جدید", "سند جدید", "ساخت بوم", "تصویر جدید", "عکس جدید"))
            or (any(n in txt for n in doc_nouns) and any(v in txt for v in doc_verbs) and "size" not in txt and "سایز" not in txt and "اندازه" not in txt)
        ):
            dims = clause.dimensions or full_input.dimensions
            params = {}
            if dims:
                params["width"], params["height"] = dims
            elif len(clause.numbers) >= 2:
                params["width"] = int(clause.numbers[0])
                params["height"] = int(clause.numbers[1])
            return RecognizedIntent("cap.document.new", params, 0.93, txt)

        # 5. Document Info
        if any(
            kw in txt
            for kw in (
                "info", "dimensions", "resolution", "how big", "what size", "size of image", "size of the image",
                "مشخصات", "ابعاد تصویر", "ابعاد عکس", "اطلاعات تصویر", "سایز عکس چنده", "اندازه عکس چنده", "اندازه تصویر چنده",
            )
        ):
            return RecognizedIntent("cap.document.info", {}, 0.9, txt)

        # 6. Layer Opacity
        if any(kw in txt for kw in ("opacity", "شفافیت", "کدری", "اوپسیتی", "اپسیتی", "شفافیتش", "کدریش")) and not any(
            b in txt for b in ("brush", "قلم", "براش")
        ):
            pct: Optional[float] = None
            if clause.percentages:
                pct = clause.percentages[0]
            elif clause.numbers:
                val = clause.numbers[0]
                pct = val * 100.0 if 0.0 < val < 1.0 else val
            elif "نصف" in txt or "half" in txt:
                pct = 50.0
            if pct is None:
                return RecognizedIntent(
                    capability_id="cap.layer.set_opacity",
                    params=dict(layer_ref),
                    confidence=0.6,
                    source_clause=txt,
                    needs_clarification=True,
                    clarification_en="What opacity percentage (0-100%) should be set?",
                    clarification_fa="شفافیت لایه را روی چند درصد (۰ تا ۱۰۰) تنظیم کنم؟",
                    anaphora_target=has_anaphora,
                    anaphora_kind=anaphora_kind,
                )
            params = {"opacity_percent": pct}
            params.update(layer_ref)
            return RecognizedIntent(
                "cap.layer.set_opacity",
                params,
                0.93,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )

        # 7. Layer Rename (check before generic layer create unless explicit create verbs present without rename cues)
        rename_cues = (
            "rename", "change name", "change its name", "change the name", "set name", "set its name",
            "call it", "name it", "تغییر نام", "اسمش رو", "نامش رو", "نامش را",
            "اسم لایه", "اسم این لایه", "نام لایه", "نام این لایه",
        )
        has_rename_cue = any(kw in txt for kw in rename_cues) or (
            any(w in txt for w in ("اسم", "نام")) and any(v in txt for v in ("عوض کن", "تغییر بده", "بذار", "بگذار"))
        )
        if has_rename_cue:
            new_name = self._extract_quoted_or_after(
                txt,
                (
                    "rename this layer to", "rename that layer to", "rename layer to", "rename it to",
                    "change its name to", "change the name to", "change name to", "set its name to",
                    "set name to", "call it", "name it", "rename to", "rename کن به",
                    "تغییر نام لایه به", "تغییر نام به", "عوض کن به",
                    "اسمش رو بذار", "اسمش رو بگذار", "نامش رو بذار", "نامش را بگذار",
                    "اسمش به", "نامش به", "به نام", "به اسم", "rename",
                ),
                raw_text=full_input.raw_text,
            )
            non_rename_targets = {
                "this", "that", "it", "layer", "this layer", "that layer", "the layer",
                "current layer", "active layer", "این", "اون", "همون", "این لایه",
                "اون لایه", "همون لایه", "لایه", "نام لایه", "اسم لایه",
            }
            if new_name and new_name.strip().lower() in non_rename_targets:
                new_name = None
            if not new_name:
                return RecognizedIntent(
                    capability_id="cap.layer.rename",
                    params=dict(layer_ref),
                    confidence=0.6,
                    source_clause=txt,
                    needs_clarification=True,
                    clarification_en="What should the new layer name be?",
                    clarification_fa="نام جدید لایه چه باشد؟",
                    anaphora_target=has_anaphora,
                    anaphora_kind=anaphora_kind,
                )
            params = {"new_name": new_name}
            params.update(layer_ref)
            return RecognizedIntent(
                "cap.layer.rename",
                params,
                0.93,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )

        # 8. Layer Visibility (flexible word order; never confuse comparative روشنتر with روشن کن)
        layer_or_eye = any(w in txt for w in ("layer", "لایه", "لیر", "eye", "چشم", "نمایش")) or has_anaphora or bool(layer_ref)
        hide_verbs = ("hide", "invisible", "turn off", "switch off", "mute", "مخفی", "پنهان", "قایم", "خاموش", "مخفیش", "غیب")
        show_verbs = ("show", "unhide", "reveal", "visible", "turn on", "switch on", "نشون", "نشان", "ظاهر", "آشکار", "روشن کن")
        if layer_or_eye and any(v in txt for v in hide_verbs):
            return RecognizedIntent(
                "cap.layer.set_visibility",
                {"visible": False, **layer_ref},
                0.93,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )
        if layer_or_eye and any(v in txt for v in show_verbs) and "روشنتر" not in txt:
            return RecognizedIntent(
                "cap.layer.set_visibility",
                {"visible": True, **layer_ref},
                0.93,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )
        if any(kw in txt for kw in ("toggle visibility", "toggle layer", "تغییر نمایش لایه")):
            return RecognizedIntent(
                "cap.layer.set_visibility",
                {"visible": None, **layer_ref},
                0.9,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )

        # 9. Layer Merge / Duplicate / Delete / Move Up & Down / Create / Select
        if any(kw in txt for kw in ("merge down", "merge layer", "flatten layer", "ادغام", "مرج", "یکی کن")) and (
            "layer" in txt or "لایه" in txt or "down" in txt or "پایین" in txt or "مرج" in txt or "ادغام" in txt
        ):
            return RecognizedIntent("cap.layer.merge_down", {}, 0.94, txt, anaphora_target=has_anaphora, anaphora_kind=anaphora_kind)

        if any(kw in txt for kw in ("duplicate", "clone", "copy layer", "copy this layer", "copy that layer", "make a copy", "تکثیر", "کپی لایه", "کپی از لایه", "تکثیرش", "کپیش", "دوتا کن")):
            return RecognizedIntent("cap.layer.duplicate", dict(layer_ref), 0.93, txt, anaphora_target=has_anaphora, anaphora_kind=anaphora_kind)

        delete_verbs = ("delete", "remove", "drop", "trash", "discard", "get rid of", "erase", "حذف", "پاک کن", "پاکش", "حذفش", "بنداز دور", "از بین ببر")
        delete_targets = ("layer", "لایه", "لیر", "حذفش", "پاکش", "this", "that", "it", "این", "اون", "همون")
        has_delete_verb = (
            _has_any_phrase(txt, tokens, delete_verbs)
            and "drop shadow" not in txt
        )
        has_delete_target = any(
            (t in tokens if t.isascii() and " " not in t else (t in tokens or t in txt))
            for t in delete_targets
        )
        if has_delete_verb and has_delete_target and not has_bg:
            return RecognizedIntent(
                "cap.layer.delete",
                dict(layer_ref),
                0.93,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )

        move_verbs = ("move", "bring", "send", "shift", "raise", "lower", "ببر", "بیار", "انتقال", "بکش")
        if (any(v in txt for v in move_verbs) and any(d in txt for d in ("up", "higher", "above", "بالا", "بالاتر")) and (layer_or_eye or "move up" in txt or "ببر بالا" in txt)):
            return RecognizedIntent(
                "cap.layer.move_up",
                dict(layer_ref),
                0.92,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )
        if (any(v in txt for v in move_verbs) and any(d in txt for d in ("down", "lower", "below", "پایین", "پایینتر")) and (layer_or_eye or "move down" in txt or "بیار پایین" in txt or "ببر پایین" in txt)):
            return RecognizedIntent(
                "cap.layer.move_down",
                dict(layer_ref),
                0.92,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )

        # Layer Create: flexible bilingual object + action detection
        has_layer_noun = any(w in tokens or w in txt for w in ("layer", "لایه", "لیر"))
        create_cues = (
            "new", "add", "create", "make", "another", "extra", "insert", "want", "need",
            "جدید", "تازه", "اضافه", "بساز", "ایجاد", "درست کن", "میخوام", "بذار", "بزن",
        )
        if has_layer_noun and any(c in txt for c in create_cues) and not any(
            ex in txt for ex in ("select", "انتخاب", "delete", "حذف", "پاک", "hide", "مخفی", "show", "نشون")
        ):
            name = self._extract_quoted_or_after(
                txt,
                ("named", "called", "with name", "به اسم", "به نام", "با نام"),
                raw_text=full_input.raw_text,
            )
            params = {"name": name} if name else {}
            return RecognizedIntent("cap.layer.create", params, 0.94, txt)

        if any(kw in txt for kw in ("select layer", "activate layer", "switch to layer", "go to layer", "pick layer", "انتخاب لایه", "برو روی لایه", "لایه رو انتخاب", "بریم روی لایه")) or (
            has_layer_noun and any(v in txt for v in ("select", "activate", "switch to", "انتخاب", "فعال کن", "برو روی"))
        ):
            if not layer_ref:
                return RecognizedIntent(
                    capability_id="cap.layer.select",
                    confidence=0.6,
                    source_clause=txt,
                    needs_clarification=True,
                    clarification_en="Which layer index or name would you like to select?",
                    clarification_fa="کدام لایه (نام یا شماره) را انتخاب کنم؟",
                )
            return RecognizedIntent("cap.layer.select", layer_ref, 0.9, txt)

        # 10. Filters (check BEFORE rotate so "turn into black and white" matches grayscale)
        for filter_id, keywords in _FILTER_KEYWORDS:
            if any(kw in txt for kw in keywords):
                return RecognizedIntent("cap.filter.apply", {"filter_name": filter_id}, 0.93, txt)
        if "invert" in txt and "selection" not in txt:
            return RecognizedIntent("cap.filter.apply", {"filter_name": "invert"}, 0.9, txt)

        # 11. Color Adjustments (supports comparative Persian/English: روشنترش کن، brighter, یکم بیشتر کن)
        adj_cues = (
            "brightness", "brighter", "brighten", "lighter", "lighten", "darker", "darken", "dimmer", "exposure",
            "contrast", "contrasty", "saturation", "saturate", "vivid", "vibrant", "desaturate", "sharpness", "clarity",
            "روشنایی", "نور", "روشنتر", "روشنترش", "تیرهتر", "تیرهترش", "تاریک", "تیره",
            "کنتراست", "تضاد", "اشباع", "پررنگ", "کمرنگ", "کم رنگ", "وضوح",
        )
        if any(kw in txt for kw in adj_cues):
            params: Dict[str, Any] = {}
            is_decrease = any(
                k in txt
                for k in (
                    "decrease", "less", "darker", "darken", "dimmer", "lower", "reduce", "desaturate",
                    "کاهش", "کم کن", "کمتر", "تیرهتر", "تیرهترش", "تیره", "تاریک", "کمرنگ", "کم رنگ",
                )
            )
            if any(m in txt for m in ("یکم", "یه ذره", "کمی", "اندکی", "a bit", "a little", "slightly")):
                mag = 0.15
            elif any(m in txt for m in ("خیلی", "زیاد", "a lot", "much", "way more")):
                mag = 0.45
            else:
                mag = 0.25

            if clause.percentages:
                mag = clause.percentages[0] / 100.0
            delta = -mag if is_decrease else mag

            if any(k in txt for k in ("brightness", "brighter", "brighten", "lighter", "lighten", "darker", "darken", "dimmer", "exposure", "روشنایی", "نور", "روشنتر", "روشنترش", "تیرهتر", "تیرهترش", "تاریک", "تیره")):
                params["brightness"] = max(0.1, round(1.0 + delta, 2))
            if any(k in txt for k in ("contrast", "contrasty", "کنتراست", "تضاد")):
                params["contrast"] = max(0.1, round(1.0 + delta, 2))
            if any(k in txt for k in ("saturation", "saturate", "vivid", "vibrant", "desaturate", "اشباع", "پررنگ", "کمرنگ", "کم رنگ")):
                params["saturation"] = max(0.0, round(1.0 + delta, 2))
            if any(k in txt for k in ("sharpness", "clarity", "وضوح")):
                params["sharpness"] = max(0.0, round(1.0 + delta, 2))

            return RecognizedIntent(
                "cap.adjust.color",
                params,
                0.9,
                txt,
                anaphora_target=has_anaphora,
                anaphora_kind=anaphora_kind,
            )

        # 12. Transform: Rotate / Flip / Resize / Crop
        is_turn_into = bool(re.search(r"\bturn\b.*\binto\b", txt))
        if any(kw in txt for kw in ("rotate", "spin", "بچرخون", "بچرخان", "چرخش", "دور بزن")) or ("turn" in tokens and not is_turn_into):
            if "180" in txt:
                return RecognizedIntent("cap.transform.rotate", {"direction": "180"}, 0.95, txt)
            if any(k in txt for k in ("ccw", "left", "counter", "anticlockwise", "چپ", "پادساعتگرد")):
                return RecognizedIntent("cap.transform.rotate", {"direction": "ccw"}, 0.94, txt)
            if any(k in txt for k in ("cw", "right", "clockwise", "90", "راست", "ساعتگرد")):
                return RecognizedIntent("cap.transform.rotate", {"direction": "cw"}, 0.94, txt)
            return RecognizedIntent(
                capability_id="cap.transform.rotate",
                params={"direction": "cw"},
                confidence=0.72,
                source_clause=txt,
                needs_clarification=True,
                clarification_en="Which direction should I rotate: 90° clockwise, 90° counter-clockwise, or 180°?",
                clarification_fa="تصویر به کدام جهت بچرخد: ۹۰ درجه ساعتگرد، ۹۰ درجه پادساعتگرد یا ۱۸۰ درجه؟",
            )

        if any(kw in txt for kw in ("flip", "mirror", "قرینه", "آینه", "برعکس افقی", "برعکس عمودی")):
            if any(k in txt for k in ("vertical", "vert", "عمودی")):
                return RecognizedIntent("cap.transform.flip", {"axis": "vertical"}, 0.94, txt)
            return RecognizedIntent("cap.transform.flip", {"axis": "horizontal"}, 0.92, txt)

        is_brush_or_zoom = any(k in txt for k in ("brush", "قلم", "براش", "zoom", "زوم", "بزرگنمایی", "کوچکنمایی"))
        resize_cues = (
            "resize", "scale", "shrink", "smaller", "enlarge", "bigger", "larger",
            "تغییر اندازه", "تغییر سایز", "سایز تصویر", "سایز عکس", "سایز canvas",
            "اندازه تصویر", "اندازه عکس", "اندازه رو", "سایز رو",
            "کوچک", "کوچکش", "کوچکتر", "کوچکترش", "بزرگتر", "بزرگترش", "بزرگش",
        )
        if not is_brush_or_zoom and (any(kw in txt for kw in resize_cues) or ("سایز" in txt and "تغییر" in txt)):
            dims = clause.dimensions
            if dims:
                return RecognizedIntent("cap.transform.resize", {"width": dims[0], "height": dims[1]}, 0.95, txt)
            if "نصف" in txt or "half" in txt:
                return RecognizedIntent("cap.transform.resize", {"scale_percent": 50.0}, 0.92, txt)
            if "دو برابر" in txt or "double" in txt:
                return RecognizedIntent("cap.transform.resize", {"scale_percent": 200.0}, 0.92, txt)
            if clause.percentages:
                return RecognizedIntent("cap.transform.resize", {"scale_percent": clause.percentages[0]}, 0.92, txt)
            if len(clause.numbers) >= 2:
                return RecognizedIntent("cap.transform.resize", {"width": int(clause.numbers[0]), "height": int(clause.numbers[1])}, 0.9, txt)
            if any(k in txt for k in ("smaller", "shrink", "کوچک", "کوچکش", "کوچکتر", "کوچکترش")):
                return RecognizedIntent("cap.transform.resize", {"scale_percent": 75.0}, 0.88, txt)
            if any(k in txt for k in ("larger", "bigger", "enlarge", "بزرگتر", "بزرگترش", "بزرگش")):
                return RecognizedIntent("cap.transform.resize", {"scale_percent": 125.0}, 0.88, txt)
            return RecognizedIntent(
                capability_id="cap.transform.resize",
                confidence=0.6,
                source_clause=txt,
                needs_clarification=True,
                clarification_en="Please specify target dimensions (e.g. 800x600) or scale percentage (e.g. 50%).",
                clarification_fa="لطفاً ابعاد جدید (مثلاً 800x600) یا درصد تغییر اندازه (مثلاً 50%) را مشخص کنید.",
            )

        if any(kw in txt for kw in ("crop", "trim", "برش", "کراف", "کراپ")):
            if len(clause.numbers) >= 4:
                x1, y1, x2, y2 = [int(v) for v in clause.numbers[:4]]
                return RecognizedIntent("cap.transform.crop", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}, 0.93, txt)
            return RecognizedIntent(
                capability_id="cap.transform.crop",
                confidence=0.6,
                source_clause=txt,
                needs_clarification=True,
                clarification_en="Please specify crop bounds: x1 y1 x2 y2 (e.g. crop 10 10 200 200).",
                clarification_fa="لطفاً مختصات برش را مشخص کنید: x1 y1 x2 y2 (مثلاً برش 10 10 200 200).",
            )

        # 13. Brush Configuration
        if any(kw in txt for kw in ("brush", "pen", "pencil", "eraser", "قلم", "براش", "پاک کن")):
            params = {}
            if "eraser" in txt or "پاک کن" in txt:
                params["is_eraser"] = True
            elif any(k in txt for k in ("paint mode", "حالت نقاشی", "نقاشی")):
                params["is_eraser"] = False
            hex_match = re.search(r"#[0-9a-f]{6}", txt)
            if hex_match:
                params["color"] = hex_match.group(0).upper()
            else:
                for cname, hexval in _COLOR_NAME_MAP.items():
                    if cname in tokens or cname in txt:
                        params["color"] = hexval
                        break
            if any(k in txt for k in ("size", "اندازه", "سایز")) and clause.numbers:
                params["size"] = int(clause.numbers[0])
            elif "hardness" in txt or "سختی" in txt:
                if clause.percentages or clause.numbers:
                    params["hardness_percent"] = float((clause.percentages or clause.numbers)[0])
            elif ("opacity" in txt or "شفافیت" in txt) and (clause.percentages or clause.numbers):
                params["opacity_percent"] = float((clause.percentages or clause.numbers)[0])
            elif clause.numbers and not params:
                params["size"] = int(clause.numbers[0])
            if params:
                return RecognizedIntent("cap.brush.configure", params, 0.88, txt)

        # 14. Zoom / View
        if any(kw in txt for kw in ("zoom", "magnify", "بزرگنمایی", "کوچکنمایی", "زوم", "متناسب", "فیت")):
            if any(k in txt for k in ("in", "بیشتر", "بزرگ", "نزدیک")):
                return RecognizedIntent("cap.view.zoom", {"mode": "in"}, 0.92, txt)
            if any(k in txt for k in ("out", "کمتر", "کوچک", "دور")):
                return RecognizedIntent("cap.view.zoom", {"mode": "out"}, 0.92, txt)
            if any(k in txt for k in ("100", "actual", "واقعی")):
                return RecognizedIntent("cap.view.zoom", {"mode": "actual"}, 0.92, txt)
            return RecognizedIntent("cap.view.zoom", {"mode": "fit"}, 0.9, txt)

        return None

    @classmethod
    def _extract_layer_ref(cls, txt: str, raw_text: Optional[str] = None) -> Dict[str, Any]:
        for word, idx in _PERSIAN_ORDINALS.items():
            if re.search(rf"(?:layer|لایه|لیر)\s+{word}\b", txt):
                return {"layer_index": idx}
        m = re.search(r"(?:layer|لایه|لیر)\s+(\d+)", txt)
        if m:
            return {"layer_index": int(m.group(1))}
        quoted = re.search(r"['\"«»]([^'\"«»]+)['\"«»]", txt)
        if quoted:
            return {"layer_name": cls._restore_case(quoted.group(1), raw_text)}

        # Match explicit unquoted "layer <Name>" / "لایه <Name>" when not a grammar/role word
        non_name_words = {
            "up", "down", "above", "below", "to", "by", "in", "on", "of", "for", "with", "and", "then",
            "new", "this", "that", "the", "top", "upper", "bottom", "lower", "first", "previous", "prior",
            "active", "current", "named", "called", "visibility", "opacity", "rename", "delete", "hide", "show",
            "رو", "را", "به", "از", "در", "با", "و", "که", "جدید", "تازه", "این", "اون", "همون", "همان",
            "فعلی", "قبلی", "بالا", "بالایی", "پایین", "پایینی", "زیرین", "رویی", "آخر", "اول", "بساز",
            "کن", "بذار", "بده", "عوض", "پاک", "حذف", "مخفی", "پنهان", "نشون", "نشان", "شفافیت", "انتخاب",
        }
        m_name = re.search(r"(?:layer|لایه|لیر)\s+([a-z0-9_\-\u0600-\u06FF]+)", txt)
        if m_name:
            cand = m_name.group(1).strip()
            if cand and cand not in non_name_words and not cand.isdigit():
                return {"layer_name": cls._restore_case(cand, raw_text)}
        return {}

    @staticmethod
    def _restore_case(extracted: str, raw_text: Optional[str]) -> str:
        if not raw_text:
            return extracted
        parts = [re.escape(p) for p in extracted.split() if p]
        if not parts:
            return extracted
        pattern = r"[\s\u200c]+".join(parts)
        m = re.search(pattern, raw_text, flags=re.IGNORECASE)
        return m.group(0) if m else extracted

    @classmethod
    def _extract_quoted_or_after(
        cls,
        txt: str,
        prefixes: Tuple[str, ...],
        raw_text: Optional[str] = None,
    ) -> Optional[str]:
        quoted = re.search(r"['\"«»]([^'\"«»]+)['\"«»]", txt)
        if quoted:
            val = quoted.group(1).strip()
            if val:
                return cls._restore_case(val, raw_text)
        trailing_stop_words = {
            "بساز", "کن", "بذار", "بگذار", "بده", "ایجاد", "درست",
            "لطفا", "please", "now", "رو", "را", "تغییر", "عوض",
        }
        leading_stop_words = {"به", "رو", "را", "to", "as"}
        for pref in prefixes:
            if pref in txt:
                tail = txt.split(pref, 1)[1].strip(" :.-?!")
                if tail:
                    words = tail.split()[:5]
                    while words and words[0] in leading_stop_words:
                        words.pop(0)
                    while words and words[-1] in trailing_stop_words:
                        words.pop()
                    if words:
                        candidate = " ".join(words).strip()
                        return cls._restore_case(candidate, raw_text)
        return None
