"""Fuzzy person/title matching.

Cross-referencing an Amazon byline against a Goodreads author page is the step
most likely to produce a wrong row, so matching is deliberately conservative:
we score a candidate and let the caller apply a threshold rather than returning
a bare boolean.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

# Byline noise Amazon likes to append.
_SUFFIXES = {
    "phd", "ph d", "md", "jr", "sr", "ii", "iii", "iv", "esq", "mba", "rn",
    "dds", "dvm", "cfa", "mfa",
}
_TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof", "professor", "sir", "dame", "rev"}

_NON_NAME_BYLINES = {
    "various", "various authors", "anonymous", "unknown", "editors",
    "the editors", "staff", "collective",
}


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_name(name: str) -> str:
    """Lowercase, de-accent, drop honorifics/suffixes, collapse punctuation.

    'Dr. J.K. Rowling, PhD' and 'J. K. Rowling' both normalize to 'j k rowling'.
    """
    if not name:
        return ""
    text = strip_accents(name).lower()
    text = re.sub(r"\b(and|with|&)\b", " ", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    tokens = [t for t in text.split() if t]
    tokens = [t for t in tokens if t not in _TITLES and t not in _SUFFIXES]
    return " ".join(tokens)


def is_person_name(name: str) -> bool:
    """False for placeholder bylines that are not worth cross-referencing."""
    norm = normalize_name(name)
    if not norm or norm in _NON_NAME_BYLINES:
        return False
    # A byline of a single initial ("J") is not resolvable.
    return len(norm.replace(" ", "")) > 2


def split_byline(byline: str) -> list[str]:
    """Split 'Jane Doe and John Roe' / 'Jane Doe, John Roe' into names."""
    if not byline:
        return []
    parts = re.split(r"\s*(?:,|;|&|\band\b|\bwith\b)\s*", byline, flags=re.IGNORECASE)
    return [p.strip() for p in parts if p.strip()]


def name_similarity(a: str, b: str) -> float:
    """0.0-1.0 similarity between two personal names.

    Handles the ways the same author is written across sites: initials vs full
    given name, middle names present on one side only, and 'Last, First' order.

    The surname is treated as an identity key rather than a fuzzy field. Plain
    character similarity rates 'Patterson'/'Peterson' at 0.94 and
    'Connelly'/'Donnelly' at 0.85 — different authors that a fuzzy surname would
    happily merge. Since a wrong contact row is worse than a missing one, a
    surname that does not match exactly (after de-accenting and de-punctuating)
    caps the score well below any usable threshold.
    """
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0

    ta, tb = na.split(), nb.split()

    # "JK Rowling" vs "J. K. Rowling" — same letters, different spacing.
    if na.replace(" ", "") == nb.replace(" ", ""):
        return 0.97

    # "Rowling, J K" vs "J K Rowling"
    if sorted(ta) == sorted(tb):
        return 0.97

    if ta[-1] != tb[-1]:
        # Different surnames. Keep a small non-zero signal for ranking, but
        # deliberately below every match threshold in the codebase.
        return round(min(0.7, SequenceMatcher(None, na, nb).ratio() * 0.7), 3)

    given_a, given_b = ta[:-1], tb[:-1]
    if not given_a or not given_b:
        # Surname-only byline ("Doe") against a full name.
        return 0.75

    if _given_names_compatible(given_a, given_b):
        return 0.93

    # Middle name present on one side only: 'john ronald tolkien' / 'john tolkien'
    short, long_ = sorted((given_a, given_b), key=len)
    if all(tok in long_ for tok in short):
        return 0.9

    given_ratio = SequenceMatcher(None, " ".join(given_a), " ".join(given_b)).ratio()
    return round(0.5 + 0.4 * given_ratio, 3)


def _given_names_compatible(a: list[str], b: list[str]) -> bool:
    """True when given names differ only by initialisation.

    'j k' vs 'joanne kathleen' -> True. 'j k' vs 'm l' -> False.
    """
    # Expand 'jk' written without spaces into ['j', 'k'] for comparison.
    ea = _expand_initials(a)
    eb = _expand_initials(b)
    if len(ea) != len(eb):
        return False
    for x, y in zip(ea, eb):
        if x == y:
            continue
        if len(x) == 1 or len(y) == 1:
            if x[0] != y[0]:
                return False
        else:
            return False
    return True


def _expand_initials(tokens: list[str]) -> list[str]:
    out: list[str] = []
    for tok in tokens:
        # 'jk' -> ['j', 'k'] but 'jane' stays whole.
        if len(tok) <= 3 and tok.isalpha() and tok not in _VOWELY_SHORT_NAMES:
            out.extend(list(tok))
        else:
            out.append(tok)
    return out


# Short given names that must not be exploded into initials.
_VOWELY_SHORT_NAMES = {
    "ana", "amy", "ann", "ben", "bob", "dan", "eve", "ian", "ivy", "jan",
    "jim", "joe", "jon", "kim", "lee", "leo", "lou", "max", "meg", "pam",
    "pat", "ray", "rob", "ron", "roy", "sam", "sue", "tim", "tom", "wes",
    "zoe", "ada", "abe", "eli", "gus", "hal", "kit", "may", "nat", "ned",
    "rae", "ted", "vic", "walt", "will", "jack", "jane", "john", "mary",
}


def normalize_title(title: str) -> str:
    """Strip series/edition chrome so two spellings of a book compare equal."""
    if not title:
        return ""
    text = strip_accents(title).lower()
    # Drop parenthetical/bracketed series and format notes.
    text = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", text)
    # Drop trailing subtitle after a colon — Amazon keeps it, Goodreads often not.
    text = text.split(":")[0]
    text = re.sub(r"\b(a novel|a memoir|kindle edition|paperback|hardcover)\b", " ", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"^\s*(the|a|an)\s+", "", text)
    return " ".join(text.split())


def title_similarity(a: str, b: str) -> float:
    na, nb = normalize_title(a), normalize_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.92
    return SequenceMatcher(None, na, nb).ratio()


def best_title_match(title: str, candidates: list[str]) -> tuple[str, float]:
    """Return the closest candidate title and its score."""
    best, best_score = "", 0.0
    for cand in candidates:
        score = title_similarity(title, cand)
        if score > best_score:
            best, best_score = cand, score
    return best, best_score
