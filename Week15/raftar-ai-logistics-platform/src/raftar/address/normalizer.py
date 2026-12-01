"""Deterministic text normalizer for messy Pakistani & Roman-Urdu Lahore addresses."""

from __future__ import annotations

import re

# Ordered regex replacements for abbreviations, Roman Urdu cues, and Lahore locality typos
_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    # House prefixes
    (re.compile(r"\b(?:h\s*#\s*|h\.?\s*no\.?\s*|ho\.?\s*no\.?\s*|house\s*#\s*|makan\s*(?:no\.?|#)?\s*|plot\s*(?:no\.?|#)?\s*)", re.I), "House "),
    # Roman Urdu post-positional street & landmark phrases (must run BEFORE generic gali/samne rules!)
    (re.compile(r"\b([A-Za-z0-9\-]+)\s+wali\s+gali\b", re.I), r"Street \1"),
    (re.compile(r"\bwali\s+gali\b", re.I), "Street"),
    (re.compile(r"([^,;()]+?)\s+\b(?:ke\s+samne|k\s+samne|k\s+samny|amne\s+samne)\b", re.I), r"Opposite \1"),
    (re.compile(r"([^,;()]+?)\s+\b(?:ke\s+paas|k\s+pas|ke\s+qareeb|k\s+qareeb|nazdeek)\b", re.I), r"Near \1"),
    (re.compile(r"([^,;()]+?)\s+\b(?:ke\s+peechay|k\s+pichay|pichli\s+side)\b", re.I), r"Behind \1"),
    # Street / Gali prefixes
    (re.compile(r"\b(?:st\.?\s*#\s*|st\.?\s*no\.?\s*|st\.?(?=\s*\d)|street\s*#\s*|gali\s*(?:no\.?|#)?\s*|lane\s*#\s*)", re.I), "Street "),
    # Block / Sector / Phase
    (re.compile(r"\b(?:blk\.?\s*#?\s*|block\s*#\s*)", re.I), "Block "),
    (re.compile(r"\b(?:sec\.?\s*#?\s*|sector\s*#\s*)", re.I), "Sector "),
    (re.compile(r"\b(?:ph\.?\s*#?\s*|phase\s*#\s*)(?=[0-9ivx]+\b)", re.I), "Phase "),
    # Spatial relation cues (English shorthand + Roman Urdu)
    (re.compile(r"\b(?:nr\.?|near\s+to|ke\s+paas|k\s+pas|ke\s+qareeb|k\s+qareeb|nazdeek)\b", re.I), "Near"),
    (re.compile(r"\b(?:opp\.?|ke\s+samne|k\s+samne|k\s+samny|amne\s+samne)\b", re.I), "Opposite"),
    (re.compile(r"\b(?:b/h|b/s|back\s*side\s*of|ke\s+peechay|k\s+pichay|pichli\s+side)\b", re.I), "Behind"),
    (re.compile(r"\b(?:adj\.?|beside|ke\s+saath)\b", re.I), "Near"),
    # Common landmark shorthand
    (re.compile(r"\bmsjd\b|\bmasjd\b", re.I), "Masjid"),
    (re.compile(r"\bmrkt\b|\bmkt\b", re.I), "Market"),
    (re.compile(r"\bhosp\b", re.I), "Hospital"),
    (re.compile(r"\bsch\b", re.I), "School"),
    (re.compile(r"\bchwk\b", re.I), "Chowk"),
    (re.compile(r"\brd\.?\b", re.I), "Road"),
    (re.compile(r"\bblvd\.?\b", re.I), "Boulevard"),
    # Lahore neighborhood canonicalization
    (re.compile(r"\b(?:jhr\s*twn|johar\s*twn|m\.?\s*a\.?\s*johar\s*town)\b", re.I), "Johar Town"),
    (re.compile(r"\b(?:glbrg|gulbrg)\b", re.I), "Gulberg"),
    (re.compile(r"\b(?:mdl\s*twn|model\s*twn)\b", re.I), "Model Town"),
    (re.compile(r"\b(?:ait|iqbal\s*twn|allama\s*iqbal\s*twn)\b", re.I), "Allama Iqbal Town"),
    (re.compile(r"\b(?:wapda\s*twn|wpda\s*town)\b", re.I), "Wapda Town"),
    (re.compile(r"\b(?:bhria\s*twn|bahria\s*twn)\b", re.I), "Bahria Town"),
    (re.compile(r"\b(?:grdn\s*twn|garden\s*twn)\b", re.I), "Garden Town"),
    (re.compile(r"\b(?:fsl\s*twn|faisal\s*twn)\b", re.I), "Faisal Town"),
    (re.compile(r"\b(?:twnshp|town\s*ship)\b", re.I), "Township"),
    (re.compile(r"\b(?:shdmn|shad\s*man)\b", re.I), "Shadman"),
    (re.compile(r"\b(?:smnbd|samnabad)\b", re.I), "Samanabad"),
    (re.compile(r"\b(?:mghlpura|mughal\s*pura)\b", re.I), "Mughalpura"),
    (re.compile(r"\b(?:g\.?\s*ravi|gulshan\s*ravi)\b", re.I), "Gulshan-e-Ravi"),
    (re.compile(r"\bcantt\.?\b", re.I), "Cantt"),
    (re.compile(r"\blhr\.?\b", re.I), "Lahore"),
]


def normalize_address(raw_text: str) -> str:
    """Clean and standardize a messy Pakistani/Lahore delivery address string."""
    if not raw_text:
        return ""
    text = raw_text.strip()
    # Replace slashes used as separators (except fraction/house codes like 14/B -> 14-B)
    text = re.sub(r"(\d+)\s*/\s*([A-Za-z0-9]+)", r"\1-\2", text)
    text = re.sub(r"[;|]+", ", ", text)

    for pattern, repl in _REPLACEMENTS:
        text = pattern.sub(repl, text)

    # Tidy comma spacing and duplicate spaces
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"(?:,\s*){2,}", ", ", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,.-")

    if "lahore" not in text.lower():
        text = f"{text}, Lahore"
    return text
