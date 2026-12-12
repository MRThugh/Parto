# parto/intent/recognizer.py
"""
Parto Multi-Layer Intent System — Layer 3: Intelligent Offline Bilingual Intent Recognition
Multi-stage deterministic NLU pipeline running 100% offline with zero LLM dependency:
  Tokenization -> Controlled Fuzzy & Synonym Normalization -> Candidate Scoring ->
  Entity/Parameter Extraction -> Conflict & Ambiguity Detection -> Domain Routing.
Supports formal/informal Persian, English, Mixed language, Anaphora/Plural cues,
Classic Editor Control, Generative Create Mode, and Generative Edit/Inpaint Mode.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from difflib import SequenceMatcher
import re
from typing import Any, Dict, List, Optional, Tuple

from .knowledge_base import OfflineKnowledgeBase, get_knowledge_base
from .models import (
    AssistantDomainMode,
    NormalizedInput,
    ParameterProvenance,
    RecognizedIntent,
)
from .normalization import InputNormalizer


def _has_phrase(txt: str, tokens: List[str], phrase: str) -> bool:
    if " " in phrase:
        return phrase in txt
    return phrase in tokens or phrase in txt


def _has_any_phrase(txt: str, tokens: List[str], phrases: Tuple[str, ...]) -> bool:
    return any(_has_phrase(txt, tokens, p) for p in phrases)


def _fuzzy_contains(tokens: List[str], keywords: Tuple[str, ...], threshold: float = 0.84) -> Tuple[bool, float]:
    """Controlled fuzzy keyword match bounded to words of length >= 5 to prevent false positives."""
    best = 0.0
    for tok in tokens:
        if len(tok) < 5:
            continue
        for kw in keywords:
            if " " in kw or len(kw) < 5:
                continue
            if abs(len(tok) - len(kw)) > 2:
                continue
            ratio = SequenceMatcher(None, tok, kw).ratio()
            if ratio >= threshold and ratio > best:
                best = ratio
    return (best >= threshold), best


class IntentRecognizer:
    """Layer 3 processor: offline bilingual EN/FA/mixed semantic classifier & entity extractor."""

    def __init__(self, knowledge_base: Optional[OfflineKnowledgeBase] = None):
        self.kb = knowledge_base or get_knowledge_base()

    def recognize(
        self,
        norm: NormalizedInput,
        domain_mode: AssistantDomainMode = AssistantDomainMode.AUTO,
        has_selection: bool = False,
    ) -> List[RecognizedIntent]:
        intents: List[RecognizedIntent] = []
        for clause in norm.clauses:
            clause_norm = InputNormalizer.normalize(clause)
            rec = self._recognize_clause(
                clause_norm,
                full_input=norm,
                domain_mode=domain_mode,
                has_selection=has_selection,
            )
            if rec is not None:
                intents.append(rec)
        return intents

    @classmethod
    def detect_unsupported(cls, norm: NormalizedInput) -> Optional[Tuple[str, str]]:
        kb = get_knowledge_base()
        txt = norm.normalized_text
        tokens = norm.tokens
        for cues, msg_en, msg_fa in kb.UNSUPPORTED_FEATURES:
            if _has_any_phrase(txt, tokens, cues):
                return msg_en, msg_fa
        return None

    @classmethod
    def is_vague_request(cls, norm: NormalizedInput) -> bool:
        kb = get_knowledge_base()
        txt = norm.normalized_text.strip(" ?.!")
        return any(txt == v or txt.startswith(v + " ") or txt.endswith(" " + v) for v in kb.VAGUE_COMMANDS)

    @classmethod
    def is_help_request(cls, norm: NormalizedInput) -> bool:
        kb = get_knowledge_base()
        txt = norm.normalized_text.strip(" ?.!")
        return any(txt == h or h in txt for h in kb.HELP_QUERIES)

    @staticmethod
    def _detect_anaphora_and_role(txt: str) -> Tuple[bool, Optional[str]]:
        if any(
            k in txt
            for k in (
                "all layers", "every layer", "all of them",
                "همه لایه ها", "تمام لایه ها", "همه اونها", "همه اینها",
            )
        ):
            return True, "all"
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
        if re.search(r"\b(it|its|that)\b", txt):
            return True, "last_referenced"
        return False, None

    def _recognize_clause(
        self,
        clause: NormalizedInput,
        full_input: NormalizedInput,
        domain_mode: AssistantDomainMode = AssistantDomainMode.AUTO,
        has_selection: bool = False,
    ) -> Optional[RecognizedIntent]:
        txt = clause.normalized_text
        tokens = clause.tokens
        if not txt:
            return None

        # Respect explicit domain modes from the UI when appropriate
        if domain_mode == AssistantDomainMode.CREATE and not self._looks_like_pure_control_command(txt, tokens):
            return self._build_create_intent(clause, full_input)
        if domain_mode == AssistantDomainMode.EDIT and not self._looks_like_pure_control_command(txt, tokens):
            return self._build_edit_intent(clause, full_input, has_selection=has_selection)

        has_anaphora, anaphora_kind = self._detect_anaphora_and_role(txt)
        layer_ref = self._extract_layer_ref(txt, raw_text=full_input.raw_text)
        candidates: List[RecognizedIntent] = []

        def add_candidate(intent: RecognizedIntent) -> None:
            # Populate provenance automatically for user-extracted params
            for pk in intent.params:
                intent.param_provenance.setdefault(pk, ParameterProvenance.USER.value)
            candidates.append(intent)

        # 1. History: Undo / Redo
        if any(
            kw in txt
            for kw in (
                "undo", "revert", "step back", "go back",
                "برگردون", "برگردان", "واگرد", "لغو آخرین", "برگرد عقب", "عقب برگرد", "برگرد به قبل", "انجام نده",
            )
        ):
            add_candidate(RecognizedIntent("cap.history.undo", {}, 0.95, txt))
        if any(
            kw in txt
            for kw in (
                "redo", "do it again", "do that again", "repeat last", "reapply",
                "انجام دوباره", "دوباره انجام", "دوباره انجامش", "انجامش بده", "بازگردانی", "برگرد جلو", "از نو انجام",
            )
        ):
            add_candidate(RecognizedIntent("cap.history.redo", {}, 0.95, txt))

        # 2. Generative Inpaint / Edit detection (checked cleanly before generic layer create/filter)
        inpaint_cues = (
            "inpaint", "generative fill", "selected area", "selected region", "inside selection",
            "توی این قسمت انتخاب", "قسمت انتخاب شده", "ناحیه انتخاب", "بخش انتخاب", "بازسازی محدوده", "پر کردن انتخاب",
        )
        edit_gen_cues = (
            "turn the sky", "change the sky", "replace the sky", "into sunset", "sunset sky",
            "change the background to", "replace background with", "add a castle", "add snow",
            "آسمان عکس", "آسمان را", "آسمان رو به", "غروب تغییر", "پشت زمینه رو تغییر",
            "توی عکس اضافه کن", "تصویر را به سبک", "عکس رو به سبک", "ویرایش هوشمند",
        )
        if _has_any_phrase(txt, tokens, inpaint_cues):
            add_candidate(self._build_edit_intent(clause, full_input, has_selection=True, force_inpaint=True))
        elif _has_any_phrase(txt, tokens, edit_gen_cues):
            add_candidate(self._build_edit_intent(clause, full_input, has_selection=has_selection))

        # 3. Generative Image Creation (distinct from New Canvas / New Layer)
        has_layer_word = any(w in txt for w in ("layer", "لایه", "لیر"))
        has_canvas_word = any(w in txt for w in ("canvas", "document", "workspace", "بوم", "سند", "صفحه"))
        create_img_cues = self.kb.get_synonyms("create_image") + (
            "generate an image", "generate image", "generate a", "create an image",
            "text to image", "ai image", "تولید تصویر", "تولید عکس", "تصویر بساز", "عکس بساز",
        )
        has_create_img_cue = _has_any_phrase(txt, tokens, create_img_cues)
        if not has_layer_word and not has_canvas_word:
            # Detect creative Persian "یک/یه <موضوع> بساز" or "تصویری از <موضوع>" or English "generate ..."
            persian_creative = bool(
                re.search(r"(?:یه|یک|تصویر|عکس)\s+.+(?:بساز|بکش|خلق کن|طراحی کن|تولید کن)", txt)
            )
            english_creative = bool(
                re.search(r"\b(?:generate|imagine|render|paint|draw)\b\s+(?:a|an|the)?\s*[a-z]+", txt)
            )
            if (has_create_img_cue or persian_creative or english_creative) and not any(
                ex in txt for ex in ("selection", "layer", "pdf", "export", "text tool", "drop shadow", "متن اضافه")
            ):
                add_candidate(self._build_create_intent(clause, full_input))

        # 4. Background Removal (must precede generic delete & layer checks)
        bg_nouns = ("background", "پس زمینه", "پشت زمینه")
        bg_verbs = ("remove", "delete", "clear", "erase", "cut out", "strip", "transparent", "حذف", "پاک", "بردار", "برداشتن", "جدا", "شفاف")
        has_bg = any(n in txt for n in bg_nouns) or bool(re.search(r"\bbg\b", txt))
        if has_bg and any(v in txt for v in bg_verbs) and not any(r in txt for r in ("rename", "اسمش", "نامش", "به نام", "به اسم", "name to", "change the background to")):
            params: Dict[str, Any] = {}
            if clause.numbers:
                params["tolerance"] = int(max(0, min(255, clause.numbers[0])))
            add_candidate(RecognizedIntent("cap.image.remove_background", params, 0.95, txt))

        # 5. Selection operations
        if any(kw in txt for kw in ("select all", "انتخاب همه", "همه رو انتخاب", "کل تصویر رو انتخاب", "کل عکس رو انتخاب")):
            add_candidate(RecognizedIntent("cap.selection.modify", {"mode": "all"}, 0.95, txt))
        if any(kw in txt for kw in ("deselect", "clear selection", "unselect", "لغو انتخاب", "از انتخاب در بیار", "انتخاب رو بردار")):
            add_candidate(RecognizedIntent("cap.selection.modify", {"mode": "deselect"}, 0.95, txt))
        if any(kw in txt for kw in ("invert selection", "flip selection", "reverse selection", "معکوس انتخاب", "انتخاب معکوس", "برعکس کردن انتخاب")):
            add_candidate(RecognizedIntent("cap.selection.modify", {"mode": "invert"}, 0.95, txt))

        # 6. New Canvas / Document
        doc_nouns = ("canvas", "document", "workspace", "بوم", "سند", "صفحه")
        doc_verbs = ("new", "create", "make", "start", "blank", "جدید", "تازه", "ایجاد", "بساز", "درست کن", "میخوام")
        if (
            any(kw in txt for kw in ("new canvas", "new document", "create canvas", "blank canvas", "بوم جدید", "سند جدید", "ساخت بوم"))
            or (any(n in txt for n in doc_nouns) and any(v in txt for v in doc_verbs) and "size" not in txt and "سایز" not in txt and "اندازه" not in txt)
        ):
            dims = clause.dimensions or full_input.dimensions
            params = {}
            if dims:
                params["width"], params["height"] = dims
            elif len(clause.numbers) >= 2:
                params["width"] = int(clause.numbers[0])
                params["height"] = int(clause.numbers[1])
            add_candidate(RecognizedIntent("cap.document.new", params, 0.94, txt))

        # 7. Document Info
        if any(
            kw in txt
            for kw in (
                "info", "dimensions", "resolution", "how big", "what size", "size of image", "size of the image",
                "مشخصات", "ابعاد تصویر", "ابعاد عکس", "اطلاعات تصویر", "سایز عکس چنده", "اندازه عکس چنده", "اندازه تصویر چنده",
            )
        ):
            add_candidate(RecognizedIntent("cap.document.info", {}, 0.92, txt))

        # 8. Layer Opacity (exact + controlled fuzzy)
        opacity_syns = self.kb.get_synonyms("opacity")
        exact_op = any(kw in txt for kw in opacity_syns)
        fuzzy_op, op_ratio = (False, 0.0) if exact_op else _fuzzy_contains(tokens, ("opacity", "transparency", "شفافیت", "کدری"))
        if (exact_op or fuzzy_op) and not any(b in txt for b in ("brush", "قلم", "براش")):
            pct: Optional[float] = None
            if clause.percentages:
                pct = clause.percentages[0]
            elif clause.numbers:
                val = clause.numbers[0]
                pct = val * 100.0 if 0.0 < val < 1.0 else val
            elif "نصف" in txt or "half" in txt:
                pct = 50.0
            conf = 0.93 if exact_op else round(min(0.88, op_ratio), 2)
            if pct is None:
                add_candidate(
                    RecognizedIntent(
                        capability_id="cap.layer.set_opacity",
                        params=dict(layer_ref),
                        confidence=0.60,
                        source_clause=txt,
                        needs_clarification=True,
                        clarification_en="What opacity percentage (0-100%) should be set?",
                        clarification_fa="شفافیت لایه را روی چند درصد (۰ تا ۱۰۰) تنظیم کنم؟",
                        anaphora_target=has_anaphora,
                        anaphora_kind=anaphora_kind,
                    )
                )
            else:
                params = {"opacity_percent": pct, **layer_ref}
                add_candidate(
                    RecognizedIntent(
                        "cap.layer.set_opacity",
                        params,
                        conf,
                        txt,
                        anaphora_target=has_anaphora,
                        anaphora_kind=anaphora_kind,
                    )
                )

        # 9. Layer Rename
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
                add_candidate(
                    RecognizedIntent(
                        capability_id="cap.layer.rename",
                        params=dict(layer_ref),
                        confidence=0.60,
                        source_clause=txt,
                        needs_clarification=True,
                        clarification_en="What should the new layer name be?",
                        clarification_fa="نام جدید لایه چه باشد؟",
                        anaphora_target=has_anaphora,
                        anaphora_kind=anaphora_kind,
                    )
                )
            else:
                params = {"new_name": new_name, **layer_ref}
                add_candidate(
                    RecognizedIntent(
                        "cap.layer.rename",
                        params,
                        0.93,
                        txt,
                        anaphora_target=has_anaphora,
                        anaphora_kind=anaphora_kind,
                    )
                )

        # 10. Layer Visibility
        layer_or_eye = any(w in txt for w in ("layer", "لایه", "لیر", "eye", "چشم", "نمایش")) or has_anaphora or bool(layer_ref)
        hide_verbs = ("hide", "invisible", "turn off", "switch off", "mute", "مخفی", "پنهان", "قایم", "خاموش", "مخفیش", "غیب")
        show_verbs = ("show", "unhide", "reveal", "visible", "turn on", "switch on", "نشون", "نشان", "ظاهر", "آشکار", "روشن کن")
        if layer_or_eye and any(v in txt for v in hide_verbs):
            add_candidate(
                RecognizedIntent(
                    "cap.layer.set_visibility",
                    {"visible": False, **layer_ref},
                    0.93,
                    txt,
                    anaphora_target=has_anaphora,
                    anaphora_kind=anaphora_kind,
                )
            )
        elif layer_or_eye and any(v in txt for v in show_verbs) and "روشنتر" not in txt:
            add_candidate(
                RecognizedIntent(
                    "cap.layer.set_visibility",
                    {"visible": True, **layer_ref},
                    0.93,
                    txt,
                    anaphora_target=has_anaphora,
                    anaphora_kind=anaphora_kind,
                )
            )
        elif any(kw in txt for kw in ("toggle visibility", "toggle layer", "تغییر نمایش لایه")):
            add_candidate(
                RecognizedIntent(
                    "cap.layer.set_visibility",
                    {"visible": None, **layer_ref},
                    0.91,
                    txt,
                    anaphora_target=has_anaphora,
                    anaphora_kind=anaphora_kind,
                )
            )

        # 11. Layer Merge / Duplicate / Delete / Move / Create / Select
        if any(kw in txt for kw in ("merge down", "merge layer", "flatten layer", "ادغام", "مرج", "یکی کن")) and (
            "layer" in txt or "لایه" in txt or "down" in txt or "پایین" in txt or "مرج" in txt or "ادغام" in txt
        ):
            add_candidate(RecognizedIntent("cap.layer.merge_down", {}, 0.94, txt, anaphora_target=has_anaphora, anaphora_kind=anaphora_kind))

        if any(kw in txt for kw in ("duplicate", "clone", "copy layer", "copy this layer", "copy that layer", "make a copy", "تکثیر", "کپی لایه", "کپی از لایه", "تکثیرش", "کپیش", "دوتا کن")):
            add_candidate(RecognizedIntent("cap.layer.duplicate", dict(layer_ref), 0.93, txt, anaphora_target=has_anaphora, anaphora_kind=anaphora_kind))

        delete_verbs = ("delete", "remove", "drop", "trash", "discard", "get rid of", "erase", "حذف", "پاک کن", "پاکش", "حذفش", "بنداز دور", "از بین ببر")
        delete_targets = ("layer", "لایه", "لیر", "حذفش", "پاکش", "this", "that", "it", "این", "اون", "همون")
        has_delete_verb = _has_any_phrase(txt, tokens, delete_verbs) and "drop shadow" not in txt
        has_delete_target = any(
            (t in tokens if t.isascii() and " " not in t else (t in tokens or t in txt))
            for t in delete_targets
        )
        if has_delete_verb and has_delete_target and not has_bg:
            add_candidate(
                RecognizedIntent(
                    "cap.layer.delete",
                    dict(layer_ref),
                    0.93,
                    txt,
                    anaphora_target=has_anaphora,
                    anaphora_kind=anaphora_kind,
                )
            )

        move_verbs = ("move", "bring", "send", "shift", "raise", "lower", "ببر", "بیار", "انتقال", "بکش")
        if any(v in txt for v in move_verbs) and any(d in txt for d in ("up", "higher", "above", "بالا", "بالاتر")) and (layer_or_eye or "move up" in txt or "ببر بالا" in txt):
            add_candidate(RecognizedIntent("cap.layer.move_up", dict(layer_ref), 0.92, txt, anaphora_target=has_anaphora, anaphora_kind=anaphora_kind))
        if any(v in txt for v in move_verbs) and any(d in txt for d in ("down", "lower", "below", "پایین", "پایینتر")) and (layer_or_eye or "move down" in txt or "بیار پایین" in txt or "ببر پایین" in txt):
            add_candidate(RecognizedIntent("cap.layer.move_down", dict(layer_ref), 0.92, txt, anaphora_target=has_anaphora, anaphora_kind=anaphora_kind))

        has_layer_noun = any(w in tokens or w in txt for w in ("layer", "لایه", "لیر"))
        create_cues = (
            "new", "add", "create", "make", "another", "extra", "insert", "want", "need",
            "جدید", "تازه", "اضافه", "بساز", "ایجاد", "درست کن", "میخوام", "بذار", "بزن",
        )
        if has_layer_noun and any(c in txt for c in create_cues) and not any(
            ex in txt for ex in ("select", "انتخاب", "delete", "حذف", "پاک", "hide", "مخفی", "show", "نشون", "rename", "اسمش")
        ):
            name = self._extract_quoted_or_after(
                txt,
                ("named", "called", "with name", "به اسم", "به نام", "با نام"),
                raw_text=full_input.raw_text,
            )
            params = {"name": name} if name else {}
            add_candidate(RecognizedIntent("cap.layer.create", params, 0.94, txt))

        if any(kw in txt for kw in ("select layer", "activate layer", "switch to layer", "go to layer", "pick layer", "انتخاب لایه", "برو روی لایه", "لایه رو انتخاب", "بریم روی لایه")) or (
            has_layer_noun and any(v in txt for v in ("select", "activate", "switch to", "انتخاب", "فعال کن", "برو روی"))
        ):
            if not layer_ref:
                add_candidate(
                    RecognizedIntent(
                        capability_id="cap.layer.select",
                        confidence=0.60,
                        source_clause=txt,
                        needs_clarification=True,
                        clarification_en="Which layer index or name would you like to select?",
                        clarification_fa="کدام لایه (نام یا شماره) را انتخاب کنم؟",
                    )
                )
            else:
                add_candidate(RecognizedIntent("cap.layer.select", layer_ref, 0.91, txt))

        # 12. Filters
        matched_filter = False
        for filter_id, keywords in self.kb.FILTER_KEYWORDS:
            if any(kw in txt for kw in keywords):
                add_candidate(RecognizedIntent("cap.filter.apply", {"filter_name": filter_id}, 0.93, txt))
                matched_filter = True
                break
        if not matched_filter:
            fuzzy_f, f_ratio = _fuzzy_contains(tokens, ("grayscale", "sepia", "sharpen", "invert", "emboss", "gaussian"), threshold=0.80)
            if fuzzy_f:
                for filter_id, keywords in self.kb.FILTER_KEYWORDS:
                    cand_words = (filter_id,) + tuple(k for k in keywords if " " not in k and len(k) >= 5)
                    if any(SequenceMatcher(None, tok, cw).ratio() >= 0.80 for tok in tokens if len(tok) >= 5 for cw in cand_words):
                        add_candidate(RecognizedIntent("cap.filter.apply", {"filter_name": filter_id}, round(f_ratio, 2), txt))
                        matched_filter = True
                        break
        if not matched_filter and "invert" in txt and "selection" not in txt:
            add_candidate(RecognizedIntent("cap.filter.apply", {"filter_name": "invert"}, 0.90, txt))

        # 13. Color Adjustments
        adj_cues = (
            "brightness", "brighter", "brighten", "lighter", "lighten", "darker", "darken", "dimmer", "exposure",
            "contrast", "contrasty", "saturation", "saturate", "vivid", "vibrant", "desaturate", "sharpness", "clarity",
            "روشنایی", "نور", "روشنتر", "روشنترش", "تیرهتر", "تیرهترش", "تاریک", "تیره",
            "کنتراست", "تضاد", "اشباع", "پررنگ", "کمرنگ", "کم رنگ", "وضوح",
        )
        fuzzy_adj, _ = _fuzzy_contains(tokens, ("brightness", "contrast", "saturation", "sharpness"))
        if any(kw in txt for kw in adj_cues) or fuzzy_adj:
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
            if not params and fuzzy_adj:
                params["brightness"] = max(0.1, round(1.0 + delta, 2))

            add_candidate(
                RecognizedIntent(
                    "cap.adjust.color",
                    params,
                    0.91,
                    txt,
                    anaphora_target=has_anaphora,
                    anaphora_kind=anaphora_kind,
                )
            )

        # 14. Transform: Rotate / Flip / Resize / Crop
        is_turn_into = bool(re.search(r"\bturn\b.*\binto\b", txt))
        fuzzy_rot, _ = _fuzzy_contains(tokens, ("rotate", "چرخش"))
        if any(kw in txt for kw in ("rotate", "spin", "بچرخون", "بچرخان", "چرخش", "دور بزن")) or ("turn" in tokens and not is_turn_into) or fuzzy_rot:
            if "180" in txt:
                add_candidate(RecognizedIntent("cap.transform.rotate", {"direction": "180"}, 0.95, txt))
            elif any(k in txt for k in ("ccw", "left", "counter", "anticlockwise", "چپ", "پادساعتگرد")):
                add_candidate(RecognizedIntent("cap.transform.rotate", {"direction": "ccw"}, 0.94, txt))
            elif any(k in txt for k in ("cw", "right", "clockwise", "90", "راست", "ساعتگرد")):
                add_candidate(RecognizedIntent("cap.transform.rotate", {"direction": "cw"}, 0.94, txt))
            else:
                add_candidate(
                    RecognizedIntent(
                        capability_id="cap.transform.rotate",
                        params={"direction": "cw"},
                        confidence=0.72,
                        source_clause=txt,
                        needs_clarification=True,
                        clarification_en="Which direction should I rotate: 90° clockwise, 90° counter-clockwise, or 180°?",
                        clarification_fa="تصویر به کدام جهت بچرخد: ۹۰ درجه ساعتگرد، ۹۰ درجه پادساعتگرد یا ۱۸۰ درجه؟",
                    )
                )

        if any(kw in txt for kw in ("flip", "mirror", "قرینه", "آینه", "برعکس افقی", "برعکس عمودی")):
            if any(k in txt for k in ("vertical", "vert", "عمودی")):
                add_candidate(RecognizedIntent("cap.transform.flip", {"axis": "vertical"}, 0.94, txt))
            else:
                add_candidate(RecognizedIntent("cap.transform.flip", {"axis": "horizontal"}, 0.92, txt))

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
                add_candidate(RecognizedIntent("cap.transform.resize", {"width": dims[0], "height": dims[1]}, 0.95, txt))
            elif "نصف" in txt or "half" in txt:
                add_candidate(RecognizedIntent("cap.transform.resize", {"scale_percent": 50.0}, 0.92, txt))
            elif "دو برابر" in txt or "double" in txt:
                add_candidate(RecognizedIntent("cap.transform.resize", {"scale_percent": 200.0}, 0.92, txt))
            elif clause.percentages:
                add_candidate(RecognizedIntent("cap.transform.resize", {"scale_percent": clause.percentages[0]}, 0.92, txt))
            elif len(clause.numbers) >= 2:
                add_candidate(RecognizedIntent("cap.transform.resize", {"width": int(clause.numbers[0]), "height": int(clause.numbers[1])}, 0.90, txt))
            elif len(clause.numbers) == 1 and any(k in txt for k in ("width", "عرض", "پهنا")):
                add_candidate(
                    RecognizedIntent(
                        capability_id="cap.transform.resize",
                        params={"width": int(clause.numbers[0])},
                        confidence=0.72,
                        source_clause=txt,
                        needs_clarification=True,
                        clarification_en="Please specify the target height (or leave scale percentage) to complete resize.",
                        clarification_fa="لطفاً ارتفاع جدید را برای تغییر اندازه مشخص کنید.",
                    )
                )
            elif len(clause.numbers) == 1 and any(k in txt for k in ("height", "ارتفاع", "طول")):
                add_candidate(
                    RecognizedIntent(
                        capability_id="cap.transform.resize",
                        params={"height": int(clause.numbers[0])},
                        confidence=0.72,
                        source_clause=txt,
                        needs_clarification=True,
                        clarification_en="Please specify the target width to complete resize.",
                        clarification_fa="لطفاً عرض جدید را برای تغییر اندازه مشخص کنید.",
                    )
                )
            elif any(k in txt for k in ("smaller", "shrink", "کوچک", "کوچکش", "کوچکتر", "کوچکترش")):
                add_candidate(RecognizedIntent("cap.transform.resize", {"scale_percent": 75.0}, 0.88, txt))
            elif any(k in txt for k in ("larger", "bigger", "enlarge", "بزرگتر", "بزرگترش", "بزرگش")):
                add_candidate(RecognizedIntent("cap.transform.resize", {"scale_percent": 125.0}, 0.88, txt))
            else:
                add_candidate(
                    RecognizedIntent(
                        capability_id="cap.transform.resize",
                        confidence=0.60,
                        source_clause=txt,
                        needs_clarification=True,
                        clarification_en="Please specify target dimensions (e.g. 800x600) or scale percentage (e.g. 50%).",
                        clarification_fa="لطفاً ابعاد جدید (مثلاً 800x600) یا درصد تغییر اندازه (مثلاً 50%) را مشخص کنید.",
                    )
                )

        if any(kw in txt for kw in ("crop", "trim", "برش", "کراف", "کراپ")):
            if len(clause.numbers) >= 4:
                x1, y1, x2, y2 = [int(v) for v in clause.numbers[:4]]
                add_candidate(RecognizedIntent("cap.transform.crop", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}, 0.93, txt))
            else:
                add_candidate(
                    RecognizedIntent(
                        capability_id="cap.transform.crop",
                        confidence=0.60,
                        source_clause=txt,
                        needs_clarification=True,
                        clarification_en="Please specify crop bounds: x1 y1 x2 y2 (e.g. crop 10 10 200 200).",
                        clarification_fa="لطفاً مختصات برش را مشخص کنید: x1 y1 x2 y2 (مثلاً برش 10 10 200 200).",
                    )
                )

        # 15. Brush Configuration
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
                for cname, hexval in self.kb.COLOR_NAME_MAP.items():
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
                add_candidate(RecognizedIntent("cap.brush.configure", params, 0.89, txt))

        # 16. Zoom / View (token-safe check to avoid 'فیت' matching inside 'شفافیت')
        zoom_tokens = {"zoom", "magnify", "زوم", "بزرگنمایی", "کوچکنمایی", "متناسب", "فیت"}
        if any(t in tokens for t in zoom_tokens) or any(p in txt for p in ("بزرگنمایی", "کوچکنمایی", "zoom in", "zoom out", "zoom fit")):
            if any(k in tokens or k in txt for k in ("zoom in", "بیشتر", "بزرگ", "نزدیک")) or "in" in tokens:
                add_candidate(RecognizedIntent("cap.view.zoom", {"mode": "in"}, 0.92, txt))
            elif any(k in tokens or k in txt for k in ("zoom out", "کمتر", "کوچک", "دور")) or "out" in tokens:
                add_candidate(RecognizedIntent("cap.view.zoom", {"mode": "out"}, 0.92, txt))
            elif any(k in tokens or k in txt for k in ("100", "actual", "واقعی")):
                add_candidate(RecognizedIntent("cap.view.zoom", {"mode": "actual"}, 0.92, txt))
            else:
                add_candidate(RecognizedIntent("cap.view.zoom", {"mode": "fit"}, 0.90, txt))

        # 17. Dynamic user/extension IntentRules registered on OfflineKnowledgeBase
        for rule in getattr(self.kb, "custom_rules", ()):
            if rule.exclude_if_any and _has_any_phrase(txt, tokens, rule.exclude_if_any):
                continue
            phrases = rule.phrases_en + rule.phrases_fa
            if phrases and _has_any_phrase(txt, tokens, phrases):
                if not rule.required_any or _has_any_phrase(txt, tokens, rule.required_any):
                    add_candidate(
                        RecognizedIntent(
                            capability_id=rule.capability_id,
                            params={},
                            confidence=rule.base_score,
                            source_clause=txt,
                            domain_mode=rule.domain_mode,
                        )
                    )

        if not candidates:
            return None

        # Rank candidates by confidence and detect close ambiguity when multiple distinct capabilities compete
        candidates.sort(key=lambda c: c.confidence, reverse=True)
        top = candidates[0]
        distinct_alts: List[Tuple[str, float]] = []
        seen_cids = {top.capability_id}
        for c in candidates[1:]:
            if c.capability_id not in seen_cids:
                seen_cids.add(c.capability_id)
                distinct_alts.append((c.capability_id, c.confidence))

        if distinct_alts and (top.confidence - distinct_alts[0][1]) <= 0.05 and top.confidence < 0.92:
            top.needs_clarification = True
            top.alternatives = distinct_alts[:3]
            top.clarification_en = "Your request matched multiple possible operations. Please pick one:"
            top.clarification_fa = "درخواست شما با چند عملیات مطابقت دارد. لطفاً یکی را انتخاب کنید:"

        return top

    def _looks_like_pure_control_command(self, txt: str, tokens: List[str]) -> bool:
        return any(
            k in tokens or k in txt
            for k in ("undo", "redo", "برگردون", "واگرد", "انجام دوباره")
        )

    def _build_create_intent(self, clause: NormalizedInput, full_input: NormalizedInput) -> RecognizedIntent:
        txt = clause.normalized_text
        raw_creative = full_input.preserved_prompt or clause.preserved_prompt or clause.raw_text
        prompt = self._extract_creative_prompt(raw_creative, is_create=True)

        params: Dict[str, Any] = {}
        provenance: Dict[str, str] = {}

        if prompt:
            params["prompt"] = prompt
            provenance["prompt"] = ParameterProvenance.USER.value

        ar_spec = self.kb.detect_aspect_ratio(txt) or (
            (clause.aspect_ratio, 1024, 1024) if clause.aspect_ratio else None
        )
        if ar_spec:
            params["aspect_ratio"] = ar_spec[0]
            provenance["aspect_ratio"] = ParameterProvenance.USER.value
            res_str = f"{ar_spec[1]}x{ar_spec[2]}"
            if res_str in ("512x512", "1024x1024", "1344x768", "768x1344", "1152x896"):
                params["resolution"] = res_str
                provenance["resolution"] = ParameterProvenance.USER.value

        if clause.dimensions:
            w, h = clause.dimensions
            dim_s = f"{w}x{h}"
            if dim_s in ("512x512", "1024x1024", "1344x768", "768x1344", "1152x896"):
                params["resolution"] = dim_s
                provenance["resolution"] = ParameterProvenance.USER.value

        style = self.kb.detect_style(txt)
        if style:
            params["style"] = style
            provenance["style"] = ParameterProvenance.USER.value

        if any(k in txt for k in ("new document", "as document", "سند جدید", "در سند جدید")):
            params["target_mode"] = "new_document"
            provenance["target_mode"] = ParameterProvenance.USER.value

        if not prompt or len(prompt.strip()) < 2:
            return RecognizedIntent(
                capability_id="cap.image.generate",
                params=params,
                confidence=0.72,
                source_clause=txt,
                needs_clarification=True,
                clarification_en="Please describe the image you want to generate (subject, style, aspect ratio).",
                clarification_fa="لطفاً تصویر موردنظرتان را توصیف کنید (موضوع، سبک، نسبت تصویر).",
                param_provenance=provenance,
                domain_mode=AssistantDomainMode.CREATE.value,
            )

        return RecognizedIntent(
            capability_id="cap.image.generate",
            params=params,
            confidence=0.94,
            source_clause=txt,
            param_provenance=provenance,
            domain_mode=AssistantDomainMode.CREATE.value,
        )

    def _build_edit_intent(
        self,
        clause: NormalizedInput,
        full_input: NormalizedInput,
        has_selection: bool = False,
        force_inpaint: bool = False,
    ) -> RecognizedIntent:
        txt = clause.normalized_text
        raw_creative = full_input.preserved_prompt or clause.preserved_prompt or clause.raw_text
        prompt = self._extract_creative_prompt(raw_creative, is_create=False)

        inpaint_cues = (
            "inpaint", "generative fill", "selected area", "selected region", "inside selection",
            "قسمت انتخاب", "ناحیه انتخاب", "بخش انتخاب", "بازسازی محدوده", "پر کردن انتخاب",
        )
        use_inpaint = force_inpaint or has_selection or any(c in txt for c in inpaint_cues)
        cid = "cap.image.inpaint" if use_inpaint else "cap.image.edit"

        params: Dict[str, Any] = {}
        provenance: Dict[str, str] = {}
        if prompt:
            params["prompt"] = prompt
            provenance["prompt"] = ParameterProvenance.USER.value

        style = self.kb.detect_style(txt)
        if style and not use_inpaint:
            params["style"] = style
            provenance["style"] = ParameterProvenance.USER.value

        if not use_inpaint:
            params["use_selection"] = bool(has_selection)
            provenance["use_selection"] = ParameterProvenance.CONTEXT.value

        if not prompt or len(prompt.strip()) < 2:
            return RecognizedIntent(
                capability_id=cid,
                params=params,
                confidence=0.70,
                source_clause=txt,
                needs_clarification=True,
                clarification_en="Describe what visual change you want on the image or selection.",
                clarification_fa="توضیح دهید چه تغییری روی تصویر یا محدوده انتخابی اعمال شود.",
                param_provenance=provenance,
                domain_mode=AssistantDomainMode.EDIT.value,
            )

        return RecognizedIntent(
            capability_id=cid,
            params=params,
            confidence=0.92,
            source_clause=txt,
            param_provenance=provenance,
            domain_mode=AssistantDomainMode.EDIT.value,
        )

    def _extract_creative_prompt(self, raw_creative: str, is_create: bool = True) -> str:
        text = (raw_creative or "").strip(" .!؟،")
        if not text:
            return ""
        low = text.lower()
        if is_create:
            for pref in sorted(self.kb.CREATE_PREFIXES_EN + self.kb.CREATE_PREFIXES_FA, key=len, reverse=True):
                if low.startswith(pref):
                    text = text[len(pref):].strip(" :.-،")
                    low = text.lower()
                    break
            for suf in self.kb.CREATE_SUFFIXES_FA:
                if text.endswith(" " + suf) or text == suf:
                    text = text[: len(text) - len(suf)].strip(" .،")
                    break
            # Strip trailing standalone aspect ratio cue like "16:9" without destroying descriptive wording
            text = re.sub(r"(?:\s+in\s+|\s+with\s+|\s+با\s+نسبت\s+|\s+)?(1:1|16:9|9:16|4:3|3:2|2:3)\s*$", "", text, flags=re.IGNORECASE).strip(" ,.،")

        # Do not return bare generic words as a prompt
        generic_empty = {
            "image", "picture", "photo", "تصویر", "عکس", "یک عکس", "یه عکس",
            "یه تصویر", "یک تصویر", "edit", "ویرایش", "بازسازی",
        }
        if text.lower() in generic_empty:
            return ""
        return text

    @classmethod
    def _extract_layer_ref(cls, txt: str, raw_text: Optional[str] = None) -> Dict[str, Any]:
        kb = get_knowledge_base()
        for word, idx in kb.PERSIAN_ORDINALS.items():
            if re.search(rf"(?:layer|لایه|لیر)\s+{word}\b", txt):
                return {"layer_index": idx}
        m = re.search(r"(?:layer|لایه|لیر)\s+(\d+)", txt)
        if m:
            return {"layer_index": int(m.group(1))}
        quoted = re.search(r"['\"«»]([^'\"«»]+)['\"«»]", txt)
        if quoted:
            return {"layer_name": cls._restore_case(quoted.group(1), raw_text)}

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
