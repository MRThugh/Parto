# parto/intent/normalization.py
"""
Parto Multi-Layer Intent System — Layer 2: Language Detection & Input Normalization
Handles English, Persian, and mixed inputs; normalizes Arabic/Persian character variants,
converts Persian/Arabic numerals to ASCII digits, and extracts dimensions/percentages.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import re
from typing import List, Optional, Tuple
from .models import LanguageCode, NormalizedInput

# Arabic -> standard Persian character normalization map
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
    # Half-space / Arabic punctuation -> normalized spaces/ASCII punctuation
    "\u200c": " ",
    "\u200f": "",
    "\u200e": "",
    "،": ",",
    "؛": ";",
    "؟": "?",
    "٪": "%",
})

_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
_DIM_RE = re.compile(r"(?<!\d)(\d{1,5})\s*(?:[xX×\*]|by|در)\s*(\d{1,5})(?!\d)")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|pct|درصد)")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_PROTECTED_PHRASES = (
    ("سیاه و سفید", "__BW_FA__"),
    ("رنگ و نور", "__COLOR_LIGHT_FA__"),
    ("چپ و راست", "__LR_FA__"),
    ("بالا و پایین", "__TB_FA__"),
    ("black and white", "__BW_EN__"),
)

_CLAUSE_SPLIT_RE = re.compile(
    r"(?:\s*;\s*|\s+then\s+|\s+and\s+then\s+|\s+and\s+(?=[a-z\u0600-\u06FF])|\s+و\s+بعد\s+|\s+بعدش\s+|\s+سپس\s+|(?<=[\u0600-\u06FFA-Za-z0-9%])\s+و\s+(?=[\u0600-\u06FFA-Za-z]))",
    flags=re.IGNORECASE,
)


class InputNormalizer:
    """Layer 2 processor: normalizes bilingual EN/FA user instructions."""

    @staticmethod
    def detect_language(text: str) -> LanguageCode:
        has_fa = bool(_PERSIAN_CHAR_RE.search(text))
        has_en = bool(_LATIN_CHAR_RE.search(text))
        if has_fa and has_en:
            return LanguageCode.MIXED
        if has_fa:
            return LanguageCode.FA
        if has_en:
            return LanguageCode.EN
        return LanguageCode.UNKNOWN

    @staticmethod
    def normalize_chars(text: str) -> str:
        translated = text.translate(_CHAR_TRANSLATION)
        # Collapse whitespace and lowercase Latin characters
        collapsed = re.sub(r"\s+", " ", translated).strip()
        return collapsed.lower()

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
                restored = s.strip(" ,.")
                for phrase, token in _PROTECTED_PHRASES:
                    restored = restored.replace(token, phrase)
                if restored:
                    final_clauses.append(restored)
        return final_clauses or [normalized]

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
