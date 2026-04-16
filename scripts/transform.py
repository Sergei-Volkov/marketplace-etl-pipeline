import logging
from math import log1p, sqrt

import openai
import pandas as pd

from scripts.utils import (
    build_language_patterns,
    build_regex_pattern,
    detect_text_language,
    extract_matched_query_terms,
)

logger = logging.getLogger(__name__)


def _numeric_series(df: pd.DataFrame, column: str, default: float = 0.0) -> pd.Series:
    if column not in df.columns:
        return pd.Series(default, index=df.index, dtype="float64")
    return pd.to_numeric(df[column], errors="coerce").fillna(default)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sqrt(sum(x * x for x in a))
    norm_b = sqrt(sum(y * y for y in b))
    if not norm_a or not norm_b:
        return 0.0
    return dot / (norm_a * norm_b)


def resolve_language_once(df: pd.DataFrame, theme_terms: list[str], language: str) -> str:
    requested = (language or "auto").lower()
    if requested in {"en", "ru", "multi"}:
        return requested

    sample_parts = list(theme_terms)
    for field in ["title", "description", "attr_theme", "category", "brand", "combined_text"]:
        if field in df.columns:
            sample_parts.extend(df[field].fillna("").astype(str).head(25).tolist())

    return detect_text_language(" ".join(sample_parts))


def score_relevance(df: pd.DataFrame, theme_terms: list[str], language: str) -> pd.DataFrame:
    df = df.copy()
    df["theme_match"] = 0.0
    df["detected_language"] = language

    logger.info(
        "Scoring %s records with language=%s and themes=%s",
        len(df),
        language,
        ", ".join(theme_terms) if theme_terms else "all",
    )

    fields = ["title", "description", "attr_theme", "category", "brand", "combined_text"]
    text_frame = df[[field for field in fields if field in df.columns]].fillna("").astype(str)
    df["matched_themes"] = text_frame.agg(" ".join, axis=1).apply(
        lambda text: ", ".join(extract_matched_query_terms(text, theme_terms))
    )

    if theme_terms:
        patterns = build_language_patterns(theme_terms, language)
        logger.debug("Built %s theme search patterns", len(patterns))
        combined_pattern = build_regex_pattern(patterns)
        mask = pd.Series(False, index=df.index)
        for field in fields:
            if field in df.columns:
                mask |= df[field].astype(str).str.contains(combined_pattern, case=False, regex=True, na=False)
        df["theme_match"] = mask.astype(float)

    rating_values = _numeric_series(df, "metric_rating")
    review_values = _numeric_series(df, "metric_reviews")
    price_values = _numeric_series(df, "price")

    df["rating_score"] = rating_values * 2.0
    df["review_score"] = review_values.apply(lambda value: log1p(float(value)) / 2.0)
    df["price_balance"] = price_values.apply(lambda price: max(0.0, 5.0 - abs(float(price) - 30.0) / 10.0))
    df["baseline_relevance"] = df["theme_match"] * 10.0 + df["rating_score"] + df["review_score"] + df["price_balance"]
    df["relevance_score"] = df["baseline_relevance"]
    logger.info("Baseline scoring complete for %s records", len(df))
    return df


def compute_ai_relevance_scores(
    df: pd.DataFrame,
    theme_terms: list[str],
    openai_api_key: str | None,
    ai_model: str,
) -> pd.DataFrame:
    df = df.copy()
    df["ai_score"] = 0.0

    if not theme_terms:
        logger.debug("Skipping AI scoring because no theme terms were provided.")
        return df

    if not openai_api_key:
        logger.info("AI scoring skipped because no API key is configured.")
        return df

    api_key = openai_api_key

    if df.empty:
        return df

    theme_query = " ".join(theme_terms)
    texts = df["combined_text"].fillna("").tolist()

    logger.info("Running AI scoring for %s records with model %s", len(df), ai_model)

    try:
        client = openai.OpenAI(api_key=api_key)
        theme_response = client.embeddings.create(input=[theme_query], model=ai_model)
        embeddings_response = client.embeddings.create(input=texts, model=ai_model)
        theme_embedding = theme_response.data[0].embedding
        df["ai_score"] = [
            _cosine_similarity(item.embedding, theme_embedding) * 10.0 for item in embeddings_response.data
        ]
    except Exception as exc:
        logger.warning("AI scoring skipped due to API error: %s", exc)
        df["ai_score"] = 0.0

    return df


def build_theme_mask(df: pd.DataFrame, theme_terms: list[str], language: str) -> pd.Series:
    if not theme_terms:
        return pd.Series([True] * len(df), index=df.index)

    patterns = build_language_patterns(theme_terms, language)
    if not patterns:
        return pd.Series([True] * len(df), index=df.index)

    combined_pattern = build_regex_pattern(patterns)
    fields = ["title", "description", "attr_theme", "category", "brand", "combined_text"]
    mask = pd.Series(False, index=df.index)
    for field in fields:
        if field in df.columns:
            mask |= df[field].astype(str).str.contains(combined_pattern, case=False, regex=True, na=False)
    return mask


def transform(
    df: pd.DataFrame,
    theme_terms: list[str] | None,
    use_ai: bool,
    ai_model: str,
    openai_api_key: str | None,
    language: str,
) -> pd.DataFrame:
    theme_terms = theme_terms or []
    effective_language = resolve_language_once(df, theme_terms, language)
    df = score_relevance(df, theme_terms, effective_language)

    if use_ai:
        df = compute_ai_relevance_scores(df, theme_terms, openai_api_key, ai_model)
        df["relevance_score"] = df["baseline_relevance"] + df["ai_score"]
        filtered_df = df.sort_values("relevance_score", ascending=False)
        matched_rows = len(filtered_df)
    else:
        df["ai_score"] = 0.0
        theme_mask = build_theme_mask(df, theme_terms, effective_language)
        filtered_df = df[theme_mask].sort_values("relevance_score", ascending=False)
        matched_rows = int(theme_mask.sum())

    logger.info(
        "Transform complete: input_rows=%s matched_rows=%s output_rows=%s use_ai=%s language=%s",
        len(df),
        matched_rows,
        len(filtered_df),
        use_ai,
        effective_language,
    )
    return filtered_df
