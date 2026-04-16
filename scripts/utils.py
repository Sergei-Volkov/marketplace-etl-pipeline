import re
from collections.abc import Iterable
from functools import lru_cache

try:
    from langdetect import LangDetectException, detect
except ImportError:  # pragma: no cover
    LangDetectException = Exception
    detect = None

try:
    import spacy
except ImportError:  # pragma: no cover
    spacy = None

_LANGUAGE_MODELS = {
    "en": "en_core_web_sm",
    "ru": "ru_core_news_sm",
}


@lru_cache(maxsize=len(_LANGUAGE_MODELS))
def load_spacy_model(language: str) -> object | None:
    """Load a small spaCy model for the requested language once per process."""
    if spacy is None:
        return None

    model_name = _LANGUAGE_MODELS.get(language)
    if not model_name:
        return None

    try:
        return spacy.load(model_name)
    except OSError:
        return None


def detect_text_language(text: str) -> str:
    """Detect the dominant language mode for mixed marketplace text."""
    normalized = " ".join((text or "").split())
    if not normalized:
        return "en"

    has_cyrillic = bool(re.search(r"[А-Яа-яЁё]", normalized))
    has_latin = bool(re.search(r"[A-Za-z]", normalized))

    if has_cyrillic and has_latin:
        return "multi"
    if has_cyrillic:
        return "ru"
    if has_latin:
        if detect is not None:
            try:
                detected = detect(normalized)
                if detected == "ru":
                    return "ru"
            except LangDetectException:
                pass
        return "en"
    return "en"


def resolve_language_modes(language: str, sample_text: str = "") -> tuple[str, ...]:
    requested = (language or "auto").lower()
    if requested in _LANGUAGE_MODELS:
        return (requested,)
    if requested == "multi":
        return ("ru", "en")

    detected = detect_text_language(sample_text)
    if detected == "multi":
        return ("ru", "en")
    return (detected,)


def normalize_theme_terms(theme_terms: Iterable[str]) -> set[str]:
    return {cleaned for term in theme_terms if (cleaned := " ".join((term or "").strip().lower().split()))}


def extract_matched_query_terms(text: str, theme_terms: Iterable[str] | None = None) -> list[str]:
    """Return the user-provided theme terms that appear literally in the text after normalization."""
    normalized_text = " ".join((text or "").strip().lower().split())
    if not normalized_text:
        return []

    requested = normalize_theme_terms(theme_terms or [])
    return sorted(term for term in requested if term in normalized_text)


def build_language_patterns(theme_terms: Iterable[str], language: str, sample_text: str = "") -> set[str]:
    """Build search patterns for theme terms using language-specific normalization."""
    terms = normalize_theme_terms(theme_terms)
    if not terms:
        return terms

    active_languages = resolve_language_modes(language, sample_text)
    nlps = {active_language: load_spacy_model(active_language) for active_language in active_languages}

    seed_terms = list(terms)
    for normalized in seed_terms:
        for active_language in active_languages:
            nlp = nlps.get(active_language)
            if nlp is not None:
                try:
                    doc = nlp(normalized)
                    for token in doc:
                        lemma = token.lemma_.strip().lower()
                        if lemma and lemma != normalized:
                            terms.add(lemma)
                except Exception:
                    terms.update(_fallback_variants(normalized, active_language))
            else:
                terms.update(_fallback_variants(normalized, active_language))

    return terms


def _fallback_variants(term: str, language: str) -> set[str]:
    variants: set[str] = set()

    if language == "ru":
        if term.endswith("ы") or term.endswith("и"):
            variants.add(term[:-1])
        if term.endswith("а") or term.endswith("я"):
            variants.add(term[:-1])
        if term.endswith("ов") or term.endswith("ев"):
            variants.add(term[:-2])
    else:
        if term.endswith("ies"):
            variants.add(term[:-3] + "y")
        elif term.endswith("s") and not term.endswith("ss"):
            variants.add(term[:-1])
        else:
            variants.add(term + "s")

    return variants


def build_regex_pattern(patterns: Iterable[str]) -> str:
    escaped = [re.escape(pattern) for pattern in patterns if pattern]
    return "|".join(escaped)
