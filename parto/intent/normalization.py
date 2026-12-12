# parto/intent/normalization.py
"""
Parto Multi-Layer Intent System — Layer 2: Bilingual Linguistic Normalization
Separates text normalization, language detection, Persian linguistic normalization,
English linguistic normalization, and mixed-language multi-clause processing behind
the unified InputNormalizer facade.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import re
from typing import List, Optional, Tuple
from .models import LanguageCode, NormalizedInput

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

_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
_DIM_RE = re.compile(r"(?<!\d)(\d{1,5})\s*(?:[xX×\*]|by|در)\s*(\d{1,5})(?!\d)")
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

# Inline Persian/mixed creation + rename chaining without explicit conjunction
_INLINE_RENAME_SPLIT_RE = re.compile(
    r"\s+(?=(?:اسمش\s+رو\s+بذار|نامش\s+رو\s+بذار|نامش\s+را\s+بگذار|rename\s+it\s+to)\b)",
    flags=re.IGNORECASE,
)


class TextNormalizer:
    """Base Unicode, numeral, punctuation, and whitespace normalizer."""

    @staticmethod
    def normalize(text: str) -> str:
        cleaned = _DIACRITICS_RE.sub("", text or "")
        translated = cleaned.translate(_CHAR_TRANSLATION)
        collapsed = re.sub(r"\s+", " ", translated).strip()
        return collapsed.lower()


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


class MixedLanguageProcessor:
    """Splits compound multi-clause EN/FA/mixed instructions while protecting compound idioms."""

    @classmethod
    def split_clauses(cls, normalized: str) -> List[str]:
        if not normalized:
            return []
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
        return base

    @classmethod
    def split_clauses(cls, normalized: str) -> List[str]:
        return MixedLanguageProcessor.split_clauses(normalized)

    @classmethod
    def normalize(cls, raw_text: str) -> NormalizedInput:
        raw = raw_text or ""
        lang = cls.detect_language(raw)
        norm = cls.normalize_chars(raw)

        dims: Optional[Tuple[int, int]] = None
        dim_match = _DIM_RE.search(norm)
        if dim_match:
            dims = (int(dim_match.group(1)), int(dim_match.group(2)))

        percentages = [float(m.group(1)) for m in _PCT_RE.finditer(norm)]
        numbers = [float(m.group(0)) for m in _NUM_RE.finditer(norm)]
        tokens = re.findall(r"[a-z0-9#_.]+|[\u0600-\u06FF]+", norm)
        clauses = cls.split_clauses(norm)

        return NormalizedInput(
            raw_text=raw,
            normalized_text=norm,
            language=lang,
            tokens=tokens,
            numbers=numbers,
            dimensions=dims,
            percentages=percentages,
            clauses=clauses,
        )
