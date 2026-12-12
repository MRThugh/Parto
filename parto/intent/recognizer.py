# parto/intent/recognizer.py
"""
Parto Multi-Layer Intent System — Layer 3: Deterministic Bilingual Intent Recognition
Maps normalized English, Persian, and mixed-language instructions into structured
RecognizedIntent candidates strictly bound to registered CapabilityRegistry entries.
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
    "white": "#FFFFFF", "سفید": "#FFFFFF",
    "yellow": "#FFD500", "زرد": "#FFD500",
    "orange": "#FF7700", "نارنجی": "#FF7700",
    "purple": "#8833FF", "بنفش": "#8833FF",
    "pink": "#FF55AA", "صورتی": "#FF55AA",
    "cyan": "#00CCEE", "فیروزه": "#00CCEE",
}

_FILTER_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("grayscale", ("grayscale", "greyscale", "black and white", "b&w", "bw", "سیاه سفید", "سیاه و سفید", "خاکستری")),
    ("sepia", ("sepia", "سپیا", "قدیمی", "نوستالژیک")),
    ("invert", ("invert color", "invert colors", "negative", "نگاتیو", "معکوس رنگ")),
    ("blur", ("blur", "gaussian", "تار", "محو", "بلور")),
    ("sharpen", ("sharpen", "تیز", "شارپ", "وضوح بیشتر")),
    ("edge_detect", ("edge detect", "edges", "find edges", "تشخیص لبه", "لبه ها", "لبه")),
    ("emboss", ("emboss", "برجسته")),
)


class IntentRecognizer:
    """Layer 3 processor: offline bilingual EN/FA/mixed rule & entity recognizer."""

    def recognize(self, norm: NormalizedInput) -> List[RecognizedIntent]:
        intents: List[RecognizedIntent] = []
        for clause in norm.clauses:
            clause_norm = InputNormalizer.normalize(clause)
            rec = self._recognize_clause(clause_norm, full_input=norm)
            if rec is not None:
                intents.append(rec)
        return intents

    def _recognize_clause(
        self,
        clause: NormalizedInput,
        full_input: NormalizedInput,
    ) -> Optional[RecognizedIntent]:
        txt = clause.normalized_text
        if not txt:
            return None

        has_anaphora = any(
            kw in txt
            for kw in (
                "همون لایه", "این لایه", "شفافیتش", "نامش", "اسمش", "حذفش", "تکثیرش",
                "that layer", "this layer", "same layer", "its opacity", "rename it", "delete it",
            )
        )

        # 1. History: Undo / Redo (must check before generic keywords)
        if any(kw in txt for kw in ("undo", "برگردون", "واگرد", "لغو آخرین", "برگرد عقب", "انجام نده")):
            return RecognizedIntent("cap.history.undo", {}, 0.95, txt)
        if any(kw in txt for kw in ("redo", "انجام دوباره", "دوباره انجام", "بازگردانی", "برگرد جلو")):
            return RecognizedIntent("cap.history.redo", {}, 0.95, txt)

        # 2. New Canvas / Document
        if any(kw in txt for kw in ("new canvas", "new document", "create canvas", "بوم جدید", "سند جدید", "ساخت بوم", "تصویر جدید")):
            dims = clause.dimensions or full_input.dimensions
            params: Dict[str, Any] = {}
            if dims:
                params["width"], params["height"] = dims
            elif len(clause.numbers) >= 2:
                params["width"] = int(clause.numbers[0])
                params["height"] = int(clause.numbers[1])
            return RecognizedIntent("cap.document.new", params, 0.92, txt)

        # 3. Document Info
        if any(kw in txt for kw in ("info", "dimensions", "how big", "size of image", "مشخصات", "ابعاد تصویر", "ابعاد عکس", "اطلاعات تصویر")):
            return RecognizedIntent("cap.document.info", {}, 0.9, txt)

        # 4. Background Removal
        if any(kw in txt for kw in ("remove background", "remove bg", "delete background", "حذف پس زمینه", "پاک کردن پس زمینه", "پس زمینه رو پاک")):
            params = {}
            if clause.numbers:
                params["tolerance"] = int(max(0, min(255, clause.numbers[0])))
            return RecognizedIntent("cap.image.remove_background", params, 0.95, txt)

        # 5. Selection operations (check invert selection before invert filter)
        if any(kw in txt for kw in ("select all", "انتخاب همه")):
            return RecognizedIntent("cap.selection.modify", {"mode": "all"}, 0.95, txt)
        if any(kw in txt for kw in ("deselect", "clear selection", "لغو انتخاب")):
            return RecognizedIntent("cap.selection.modify", {"mode": "deselect"}, 0.95, txt)
        if any(kw in txt for kw in ("invert selection", "معکوس انتخاب")):
            return RecognizedIntent("cap.selection.modify", {"mode": "invert"}, 0.95, txt)

        # 6. Layer Opacity
        if any(kw in txt for kw in ("opacity", "شفافیت", "اوپسیتی", "شفافیتش")):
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
                    confidence=0.6,
                    source_clause=txt,
                    needs_clarification=True,
                    clarification_en="What opacity percentage (0-100%) should be set?",
                    clarification_fa="شفافیت لایه را روی چند درصد (۰ تا ۱۰۰) تنظیم کنم؟",
                    anaphora_target=has_anaphora,
                )
            params = {"opacity_percent": pct}
            layer_ref = self._extract_layer_ref(txt, raw_text=full_input.raw_text)
            params.update(layer_ref)
            return RecognizedIntent("cap.layer.set_opacity", params, 0.93, txt, anaphora_target=has_anaphora)

        # 7. Layer Rename
        if any(kw in txt for kw in ("rename", "تغییر نام", "اسمش رو بذار", "نامش را", "اسم لایه")):
            new_name = self._extract_quoted_or_after(
                txt,
                ("rename layer to", "rename it to", "rename to", "rename", "تغییر نام به", "تغییر نام لایه به", "اسمش رو بذار", "نامش را بگذار", "به نام"),
                raw_text=full_input.raw_text,
            )
            if not new_name:
                return RecognizedIntent(
                    capability_id="cap.layer.rename",
                    confidence=0.6,
                    source_clause=txt,
                    needs_clarification=True,
                    clarification_en="What should the new layer name be?",
                    clarification_fa="نام جدید لایه چه باشد؟",
                    anaphora_target=has_anaphora,
                )
            return RecognizedIntent("cap.layer.rename", {"new_name": new_name}, 0.92, txt, anaphora_target=has_anaphora)

        # 8. Layer Visibility
        if any(kw in txt for kw in ("hide layer", "مخفی کن", "پنهان کن", "خاموش کن", "چشم لایه")):
            return RecognizedIntent("cap.layer.set_visibility", {"visible": False}, 0.92, txt, anaphora_target=has_anaphora)
        if any(kw in txt for kw in ("show layer", "unhide", "نشون بده", "نشان بده", "ظاهر کن", "روشن کن")):
            return RecognizedIntent("cap.layer.set_visibility", {"visible": True}, 0.92, txt, anaphora_target=has_anaphora)
        if any(kw in txt for kw in ("toggle visibility", "toggle layer", "تغییر نمایش لایه")):
            return RecognizedIntent("cap.layer.set_visibility", {"visible": None}, 0.9, txt, anaphora_target=has_anaphora)

        # 9. Layer Create / Duplicate / Delete / Move / Merge / Select
        if any(kw in txt for kw in ("merge down", "ادغام", "مرج")):
            return RecognizedIntent("cap.layer.merge_down", {}, 0.95, txt, anaphora_target=has_anaphora)
        if any(kw in txt for kw in ("duplicate layer", "duplicate it", "copy layer", "تکثیر لایه", "کپی لایه", "کپی از لایه", "تکثیرش")):
            return RecognizedIntent("cap.layer.duplicate", {}, 0.93, txt, anaphora_target=has_anaphora)
        if any(kw in txt for kw in ("delete layer", "remove layer", "delete it", "حذف لایه", "پاک کردن لایه", "لایه رو پاک", "حذفش کن")):
            return RecognizedIntent("cap.layer.delete", self._extract_layer_ref(txt, raw_text=full_input.raw_text), 0.93, txt, anaphora_target=has_anaphora)
        if any(kw in txt for kw in ("move layer up", "move up", "bring up", "ببر بالا", "انتقال به بالا", "لایه بالا")):
            return RecognizedIntent("cap.layer.move_up", {}, 0.92, txt, anaphora_target=has_anaphora)
        if any(kw in txt for kw in ("move layer down", "move down", "send down", "بیار پایین", "ببر پایین", "انتقال به پایین", "لایه پایین")):
            return RecognizedIntent("cap.layer.move_down", {}, 0.92, txt, anaphora_target=has_anaphora)
        if any(kw in txt for kw in ("new layer", "add layer", "create layer", "لایه جدید", "یه لایه بساز", "ساخت لایه", "اضافه کردن لایه")):
            name = self._extract_quoted_or_after(
                txt,
                ("named", "called", "به اسم", "به نام", "با نام"),
                raw_text=full_input.raw_text,
            )
            params = {"name": name} if name else {}
            return RecognizedIntent("cap.layer.create", params, 0.94, txt)
        if any(kw in txt for kw in ("select layer", "activate layer", "switch to layer", "انتخاب لایه", "برو روی لایه", "لایه رو انتخاب")):
            ref = self._extract_layer_ref(txt, raw_text=full_input.raw_text)
            if not ref:
                return RecognizedIntent(
                    capability_id="cap.layer.select",
                    confidence=0.6,
                    source_clause=txt,
                    needs_clarification=True,
                    clarification_en="Which layer index or name would you like to select?",
                    clarification_fa="کدام لایه (نام یا شماره) را انتخاب کنم؟",
                )
            return RecognizedIntent("cap.layer.select", ref, 0.9, txt)

        # 10. Transform: Rotate / Flip / Resize / Crop
        if any(kw in txt for kw in ("rotate", "turn", "بچرخون", "چرخش")):
            if "180" in txt or "۱۸۰" in txt:
                return RecognizedIntent("cap.transform.rotate", {"direction": "180"}, 0.95, txt)
            if any(k in txt for k in ("ccw", "left", "counter", "anticlockwise", "چپ", "پادساعتگرد")):
                return RecognizedIntent("cap.transform.rotate", {"direction": "ccw"}, 0.94, txt)
            if any(k in txt for k in ("cw", "right", "clockwise", "90", "راست", "ساعتگرد")):
                return RecognizedIntent("cap.transform.rotate", {"direction": "cw"}, 0.94, txt)
            # Default ambiguous rotate clarifies or proposes 90 CW
            return RecognizedIntent(
                capability_id="cap.transform.rotate",
                params={"direction": "cw"},
                confidence=0.72,
                source_clause=txt,
                needs_clarification=True,
                clarification_en="Which direction should I rotate: 90° clockwise, 90° counter-clockwise, or 180°?",
                clarification_fa="تصویر به کدام جهت بچرخد: ۹۰ درجه ساعتگرد، ۹۰ درجه پادساعتگرد یا ۱۸۰ درجه؟",
            )

        if any(kw in txt for kw in ("flip", "mirror", "قرینه", "برعکس افقی", "برعکس عمودی")):
            if any(k in txt for k in ("vertical", "vert", "عمودی")):
                return RecognizedIntent("cap.transform.flip", {"axis": "vertical"}, 0.94, txt)
            return RecognizedIntent("cap.transform.flip", {"axis": "horizontal"}, 0.92, txt)

        if any(kw in txt for kw in ("resize", "scale", "تغییر اندازه", "سایز تصویر", "اندازه تصویر", "اندازه رو")):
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
            return RecognizedIntent(
                capability_id="cap.transform.resize",
                confidence=0.6,
                source_clause=txt,
                needs_clarification=True,
                clarification_en="Please specify target dimensions (e.g. 800x600) or scale percentage (e.g. 50%).",
                clarification_fa="لطفاً ابعاد جدید (مثلاً 800x600) یا درصد تغییر اندازه (مثلاً 50%) را مشخص کنید.",
            )

        if any(kw in txt for kw in ("crop", "برش", "کراف", "کراپ")):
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

        # 11. Filters
        for filter_id, keywords in _FILTER_KEYWORDS:
            if any(kw in txt for kw in keywords):
                return RecognizedIntent("cap.filter.apply", {"filter_name": filter_id}, 0.92, txt)
        if "invert" in txt and "selection" not in txt:
            return RecognizedIntent("cap.filter.apply", {"filter_name": "invert"}, 0.9, txt)

        # 12. Color Adjustments
        if any(kw in txt for kw in ("brightness", "contrast", "saturation", "روشنایی", "نور", "کنتراست", "اشباع")):
            params: Dict[str, Any] = {}
            is_decrease = any(k in txt for k in ("decrease", "less", "darker", "lower", "reduce", "کاهش", "کم کن", "تیره"))
            delta = -0.25 if is_decrease else 0.25
            if clause.percentages:
                mag = clause.percentages[0] / 100.0
                delta = -mag if is_decrease else mag
            if "brightness" in txt or "روشنایی" in txt or "نور" in txt:
                params["brightness"] = max(0.1, round(1.0 + delta, 2))
            if "contrast" in txt or "کنتراست" in txt:
                params["contrast"] = max(0.1, round(1.0 + delta, 2))
            if "saturation" in txt or "اشباع" in txt:
                params["saturation"] = max(0.0, round(1.0 + delta, 2))
            return RecognizedIntent("cap.adjust.color", params, 0.88, txt)

        # 13. Brush Configuration
        if any(kw in txt for kw in ("brush", "eraser", "قلم", "براش", "پاک کن", "پاک‌کن")):
            params: Dict[str, Any] = {}
            if "eraser" in txt or "پاک کن" in txt or "پاک‌کن" in txt:
                params["is_eraser"] = True
            elif any(k in txt for k in ("paint mode", "حالت نقاشی", "نقاشی")):
                params["is_eraser"] = False
            hex_match = re.search(r"#[0-9a-f]{6}", txt)
            if hex_match:
                params["color"] = hex_match.group(0).upper()
            else:
                for cname, hexval in _COLOR_NAME_MAP.items():
                    if cname in txt:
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
        if any(kw in txt for kw in ("zoom", "بزرگنمایی", "کوچکنمایی", "زوم", "متناسب")):
            if any(k in txt for k in ("in", "بیشتر", "بزرگ")):
                return RecognizedIntent("cap.view.zoom", {"mode": "in"}, 0.92, txt)
            if any(k in txt for k in ("out", "کمتر", "کوچک")):
                return RecognizedIntent("cap.view.zoom", {"mode": "out"}, 0.92, txt)
            if any(k in txt for k in ("100", "actual", "واقعی", "۱۰۰")):
                return RecognizedIntent("cap.view.zoom", {"mode": "actual"}, 0.92, txt)
            return RecognizedIntent("cap.view.zoom", {"mode": "fit"}, 0.9, txt)

        return None

    @classmethod
    def _extract_layer_ref(cls, txt: str, raw_text: Optional[str] = None) -> Dict[str, Any]:
        # Match explicit layer index ("layer 2", "لایه 1", "لایه اول")
        if any(w in txt for w in ("اول", "first", "bottom", "زیرین")):
            return {"layer_index": 0}
        m = re.search(r"(?:layer|لایه)\s+(\d+)", txt)
        if m:
            return {"layer_index": int(m.group(1))}
        quoted = re.search(r"['\"«»]([^'\"«»]+)['\"«»]", txt)
        if quoted:
            return {"layer_name": cls._restore_case(quoted.group(1), raw_text)}
        return {}

    @staticmethod
    def _restore_case(extracted: str, raw_text: Optional[str]) -> str:
        if not raw_text:
            return extracted
        m = re.search(re.escape(extracted), raw_text, flags=re.IGNORECASE)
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
        trailing_stop_words = {"بساز", "کن", "بذار", "بگذار", "بده", "ایجاد", "درست"}
        for pref in prefixes:
            if pref in txt:
                tail = txt.split(pref, 1)[1].strip(" :.-")
                if tail:
                    words = tail.split()[:4]
                    while words and words[-1] in trailing_stop_words:
                        words.pop()
                    if words:
                        candidate = " ".join(words).strip()
                        return cls._restore_case(candidate, raw_text)
        return None
