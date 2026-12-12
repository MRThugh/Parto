# parto/intent/normalization.py
"""
Parto Multi-Layer Intent System — Layer 2: Bilingual Linguistic Normalization
Separates text normalization, language detection, Persian linguistic normalization,
English linguistic normalization, controlled typo correction, aspect-ratio/entity
extraction, creative-prompt preservation, and mixed-language multi-clause processing
behind the unified InputNormalizer facade.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import re
from typing import Dict, List, Optional, Tuple
from .knowledge_base import OfflineKnowledgeBase, get_knowledge_base
from .models import AssistantDomainMode, LanguageCode, NormalizedInput

# Arabic / Persian character & numeral normalization map
_CHAR_TRANSLATION = str.maketrans({
    "ي": "ی",
    "ى": "ی",
    "ك": "ک",
    "ة": "ه",
    "ۀ": "ه",
    "أ": "ا",
    "إ": "ا",
    "ؤ": "و",
    "ئ": "ی",
    # Persian digits
    "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
    "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
    # Eastern Arabic digits
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
    "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
    # Half-space / directional marks / Arabic punctuation
    "\u200c": " ",
    "\u200f": "",
    "\u200e": "",
    "\u0640": "",  # tatweel / kashida
    "،": ",",
    "؛": ";",
    "؟": "?",
    "٪": "%",
})

# Preserves ZWNJ and original casing for creative image generation prompts
_PROMPT_SAFE_TRANSLATION = str.maketrans({
    "ي": "ی",
    "ك": "ک",
    "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
    "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
    "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
    "\u200f": "",
    "\u200e": "",
})

_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
_DIM_RE = re.compile(r"(?<!\d)(\d{1,5})\s*(?:[xX×\*]|by|در)\s*(\d{1,5})(?!\d)")
_RATIO_RE = re.compile(r"(?<!\d)(1:1|16:9|9:16|4:3|3:2|2:3)(?!\d)")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|pct|درصد)")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")

_PROTECTED_PHRASES: Tuple[Tuple[str, str], ...] = (
    ("سیاه و سفید", "__BW_FA__"),
    ("سیاه سفید", "__BWS_FA__"),
    ("رنگ و نور", "__COLOR_LIGHT_FA__"),
    ("روشنایی و کنتراست", "__BC_FA__"),
    ("چپ و راست", "__LR_FA__"),
    ("بالا و پایین", "__TB_FA__"),
    ("black and white", "__BW_EN__"),
    ("black & white", "__BWA_EN__"),
    ("brightness and contrast", "__BC_EN__"),
    ("brightness & contrast", "__BCA_EN__"),
)

_CLAUSE_SPLIT_RE = re.compile(
    r"(?:\s*;\s*"
    r"|\s+and\s+then\s+"
    r"|\s+after\s+that\s+"
    r"|\s+then\s+"
    r"|\s+and\s+(?=[a-z\u0600-\u06FF])"
    r"|\s+و\s+بعد\s+"
    r"|\s+بعدش\s+"
    r"|\s+سپس\s+"
    r"|(?<=[\u0600-\u06FFA-Za-z0-9%])\s+و\s+(?=[\u0600-\u06FFA-Za-z]))",
    flags=re.IGNORECASE,
)

_INLINE_RENAME_SPLIT_RE = re.compile(
    r"\s+(?=(?:اسمش\s+رو\s+بذار|نامش\s+رو\s+بذار|نامش\s+را\s+بگذار|rename\s+it\s+to)\b)",
    flags=re.IGNORECASE,
)

# Cues indicating creative image generation where "and" / "و" belongs inside prompt description
_IMAGE_GEN_WHOLE_PROMPT_CUES: Tuple[str, ...] = (
    "generate image", "generate an image", "generate a photo", "generate a picture",
    "create an image", "create a photo", "create an artwork", "make an image",
    "make a picture", "text to image", "تصویر بساز", "عکس بساز", "تولید تصویر",
    "تولید عکس", "یه تصویر از", "یک تصویر از", "یه عکس از", "یک عکس از",
    "یه تصویر", "یه عکس",
)


class TextNormalizer:
    """Base Unicode, numeral, punctuation, and whitespace normalizer."""

    @staticmethod
    def normalize(text: str) -> str:
        cleaned = _DIACRITICS_RE.sub("", text or "")
        translated = cleaned.translate(_CHAR_TRANSLATION)
        collapsed = re.sub(r"\s+", " ", translated).strip()
        return collapsed.lower()

    @staticmethod
    def preserve_creative_text(text: str) -> str:
        """Normalize Arabic digits/variants lightly while preserving casing and ZWNJ."""
        cleaned = _DIACRITICS_RE.sub("", text or "")
        translated = cleaned.translate(_PROMPT_SAFE_TRANSLATION)
        return re.sub(r"\s+", " ", translated).strip()


class LanguageDetector:
    """Detects English, Persian, or Mixed bilingual utterances."""

    @staticmethod
    def detect(text: str) -> LanguageCode:
        has_fa = bool(_PERSIAN_CHAR_RE.search(text or ""))
        has_en = bool(_LATIN_CHAR_RE.search(text or ""))
        if has_fa and has_en:
            return LanguageCode.MIXED
        if has_fa:
            return LanguageCode.FA
        if has_en:
            return LanguageCode.EN
        return LanguageCode.UNKNOWN


class PersianLinguisticNormalizer:
    """Normalizes informal Persian contractions, suffix pronouns, spacing, and colloquial variants."""

    _REPLACEMENTS: Tuple[Tuple[re.Pattern[str], str], ...] = (
        (re.compile(r"\bمی\s+خوام\b|\bمی\s+خواهم\b|\bمیخواهم\b"), "میخوام"),
        (re.compile(r"\bمی\s+شه\b|\bمی\s+شود\b|\bمیشود\b"), "میشه"),
        (re.compile(r"\bنمی\s+شه\b|\bنمی\s+شود\b|\bنمیشود\b"), "نمیشه"),
        (re.compile(r"\bاسمشو\b|\bاسم\s+شو\b"), "اسمش رو"),
        (re.compile(r"\bنامشو\b|\bنام\s+شو\b"), "نامش رو"),
        (re.compile(r"\bاندازشو\b|\bاندازه\s+شو\b"), "اندازه اش رو"),
        (re.compile(r"\bسایزشو\b|\bسایز\s+شو\b"), "سایزش رو"),
        (re.compile(r"\bشفافیتشو\b"), "شفافیتش رو"),
        (re.compile(r"\bروشن\s+ترش\b"), "روشنترش"),
        (re.compile(r"\bروشن\s+تر\b"), "روشنتر"),
        (re.compile(r"\bتیره\s+ترش\b"), "تیرهترش"),
        (re.compile(r"\bتیره\s+تر\b"), "تیرهتر"),
        (re.compile(r"\bبزرگ\s+ترش\b"), "بزرگترش"),
        (re.compile(r"\bبزرگ\s+تر\b"), "بزرگتر"),
        (re.compile(r"\bکوچیک\s+ترش\b|\bکوچک\s+ترش\b"), "کوچکترش"),
        (re.compile(r"\bکوچیک\s+تر\b|\bکوچک\s+تر\b|\bکوچیکتر\b"), "کوچکتر"),
        (re.compile(r"(?<![\u0600-\u06FF])کوچیک(?![\u0600-\u06FF])"), "کوچک"),
        (re.compile(r"(?<![\u0600-\u06FF])کوچیکش(?![\u0600-\u06FF])"), "کوچکش"),
        (re.compile(r"\bبیش\s+تر\b"), "بیشتر"),
        (re.compile(r"\bکم\s+تر\b"), "کمتر"),
        (re.compile(r"\bبالا\s+تر\b"), "بالاتر"),
        (re.compile(r"\bپایین\s+تر\b"), "پایینتر"),
        (re.compile(r"\bپس‌زمینه\b"), "پس زمینه"),
        (re.compile(r"\bبک\s+گراند\b|\bبکگراند\b"), "پس زمینه"),
        (re.compile(r"\bآینده\s+نگر\b"), "آینده نگر"),
    )

    @classmethod
    def normalize(cls, text: str) -> str:
        out = text
        for pattern, repl in cls._REPLACEMENTS:
            out = pattern.sub(repl, out)
        return re.sub(r"\s+", " ", out).strip()


class EnglishLinguisticNormalizer:
    """Expands casual English contractions and standardizes editing abbreviations."""

    _REPLACEMENTS: Tuple[Tuple[re.Pattern[str], str], ...] = (
        (re.compile(r"\blet['’]s\b"), "let us"),
        (re.compile(r"\bdon['’]t\b"), "do not"),
        (re.compile(r"\bcan['’]t\b"), "can not"),
        (re.compile(r"\bwon['’]t\b"), "will not"),
        (re.compile(r"\bit['’]s\b"), "it is"),
        (re.compile(r"\bthat['’]s\b"), "that is"),
        (re.compile(r"\bwhat['’]s\b"), "what is"),
        (re.compile(r"\bi['’]d\b"), "i would"),
        (re.compile(r"\bi['’]ll\b"), "i will"),
        (re.compile(r"\bi['’]m\b"), "i am"),
        (re.compile(r"\byou['’]ve\b"), "you have"),
        (re.compile(r"\bwe['’]re\b"), "we are"),
        (re.compile(r"\bgreyscale\b"), "grayscale"),
        (re.compile(r"\bb&w\b|\bb/w\b"), "black and white"),
        (re.compile(r"\bhoriz\b"), "horizontal"),
        (re.compile(r"\bvert\b"), "vertical"),
        (re.compile(r"\bdupe\b"), "duplicate"),
        (re.compile(r"\btransparency\b"), "opacity"),
    )

    @classmethod
    def normalize(cls, text: str) -> str:
        out = text
        for pattern, repl in cls._REPLACEMENTS:
            out = pattern.sub(repl, out)
        return re.sub(r"\s+", " ", out).strip()


class ControlledTypoNormalizer:
    """Applies bounded typo corrections strictly to known command keywords."""

    @classmethod
    def normalize(cls, text: str, kb: Optional[OfflineKnowledgeBase] = None) -> Tuple[str, Dict[str, str]]:
        knowledge = kb or get_knowledge_base()
        corrections: Dict[str, str] = {}
        out = text
        # Multi-word typos first (e.g. "شفا فیت")
        for wrong, right in knowledge.CONTROLLED_TYPOS.items():
            if " " in wrong and wrong in out:
                out = out.replace(wrong, right)
                corrections[wrong] = right

        tokens = out.split(" ")
        fixed_tokens: List[str] = []
        for tok in tokens:
            stripped = tok.strip(",.?!:;")
            if stripped in knowledge.CONTROLLED_TYPOS:
                right = knowledge.CONTROLLED_TYPOS[stripped]
                corrections[stripped] = right
                fixed_tokens.append(tok.replace(stripped, right))
            else:
                fixed_tokens.append(tok)
        return " ".join(fixed_tokens), corrections


class MixedLanguageProcessor:
    """Splits compound multi-clause EN/FA/mixed instructions while protecting compound idioms and creative prompts."""

    @classmethod
    def split_clauses(cls, normalized: str) -> List[str]:
        if not normalized:
            return []
        # Protect creative image generation prompts from being split on descriptive "and" / "و"
        if any(cue in normalized for cue in _IMAGE_GEN_WHOLE_PROMPT_CUES) and ";" not in normalized:
            return [normalized]

        protected = normalized
        for phrase, token in _PROTECTED_PHRASES:
            protected = protected.replace(phrase, token)

        parts = [c.strip(" ,.") for c in _CLAUSE_SPLIT_RE.split(protected) if c and c.strip(" ,.")]
        final_clauses: List[str] = []
        for part in parts:
            sub = re.split(r",\s+(?=[A-Za-z\u0600-\u06FF])", part)
            for s in sub:
                for inline_part in _INLINE_RENAME_SPLIT_RE.split(s):
                    restored = inline_part.strip(" ,.")
                    for phrase, token in _PROTECTED_PHRASES:
                        restored = restored.replace(token, phrase)
                    if restored:
                        final_clauses.append(restored)
        return final_clauses or [normalized]


class InputNormalizer:
    """Layer 2 processor facade: normalizes bilingual EN/FA/mixed user instructions."""

    @staticmethod
    def detect_language(text: str) -> LanguageCode:
        return LanguageDetector.detect(text)

    @staticmethod
    def normalize_chars(text: str) -> str:
        base = TextNormalizer.normalize(text)
        base = PersianLinguisticNormalizer.normalize(base)
        base = EnglishLinguisticNormalizer.normalize(base)
        base, _ = ControlledTypoNormalizer.normalize(base)
        return base

    @classmethod
    def split_clauses(cls, normalized: str) -> List[str]:
        return MixedLanguageProcessor.split_clauses(normalized)

    @staticmethod
    def detect_domain_hint(normalized: str) -> AssistantDomainMode:
        if any(cue in normalized for cue in _IMAGE_GEN_WHOLE_PROMPT_CUES):
            return AssistantDomainMode.CREATE
        if any(
            cue in normalized
            for cue in (
                "inpaint", "generative fill", "آسمان عکس", "در پس زمینه اضافه",
                "قسمت انتخاب", "تبدیل کن به", "replace the", "add a castle",
            )
        ):
            return AssistantDomainMode.EDIT
        return AssistantDomainMode.AUTO

    @classmethod
    def normalize(cls, raw_text: str) -> NormalizedInput:
        raw = raw_text or ""
        lang = cls.detect_language(raw)
        base = TextNormalizer.normalize(raw)
        base = PersianLinguisticNormalizer.normalize(base)
        base = EnglishLinguisticNormalizer.normalize(base)
        norm, corrections = ControlledTypoNormalizer.normalize(base)

        preserved_prompt = TextNormalizer.preserve_creative_text(raw)

        dims: Optional[Tuple[int, int]] = None
        dim_match = _DIM_RE.search(norm)
        if dim_match:
            dims = (int(dim_match.group(1)), int(dim_match.group(2)))

        aspect_ratio: Optional[str] = None
        ratio_match = _RATIO_RE.search(norm)
        if ratio_match:
            aspect_ratio = ratio_match.group(1)
        else:
            ar_spec = get_knowledge_base().detect_aspect_ratio(norm)
            if ar_spec:
                aspect_ratio = ar_spec[0]

        percentages = [float(m.group(1)) for m in _PCT_RE.finditer(norm)]
        numbers = [float(m.group(0)) for m in _NUM_RE.finditer(norm)]
        tokens = re.findall(r"[a-z0-9#_.]+|[\u0600-\u06FF]+", norm)
        clauses = cls.split_clauses(norm)
        domain_hint = cls.detect_domain_hint(norm)

        return NormalizedInput(
            raw_text=raw,
            normalized_text=norm,
            language=lang,
            tokens=tokens,
            numbers=numbers,
            dimensions=dims,
            percentages=percentages,
            clauses=clauses,
            aspect_ratio=aspect_ratio,
            preserved_prompt=preserved_prompt,
            typo_corrections=corrections,
            detected_domain=domain_hint,
        )
