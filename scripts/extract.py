import json
import logging
import re
from pathlib import Path
from typing import Any, cast

import pandas as pd


logger = logging.getLogger(__name__)
HTML_SUFFIXES = {".html", ".htm"}


def _as_record_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        return [payload]
    raise ValueError("Expected a JSON object or list of objects")


def load_json(input_path: Path | str) -> list[dict[str, Any]]:
    input_path = Path(input_path)
    logger.info("Loading source JSON from %s", input_path)
    with input_path.open("r", encoding="utf-8") as handle:
        items = _as_record_list(json.load(handle))
    logger.info("Loaded %s raw records", len(items))
    return items


def _extract_meta_content(text: str, key: str) -> str | None:
    patterns = [
        rf'<meta[^>]+property=["\']{re.escape(key)}["\'][^>]+content=["\'](.*?)["\']',
        rf'<meta[^>]+name=["\']{re.escape(key)}["\'][^>]+content=["\'](.*?)["\']',
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip()
    return None


def _iter_json_ld_candidates(text: str) -> list[dict[str, Any]]:
    matches = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    candidates: list[dict[str, Any]] = []
    for raw_block in matches:
        try:
            payload = json.loads(raw_block.strip())
        except json.JSONDecodeError:
            continue

        stack = [payload]
        while stack:
            current = stack.pop()
            if isinstance(current, list):
                stack.extend(current)
            elif isinstance(current, dict):
                graph = current.get("@graph")
                if isinstance(graph, list):
                    stack.extend(graph)
                candidates.append(current)
    return candidates


def _is_product_schema(candidate: dict[str, Any]) -> bool:
    schema_type = candidate.get("@type")
    if isinstance(schema_type, list):
        return "Product" in schema_type
    return isinstance(schema_type, str) and "Product" in schema_type


def _coerce_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _coerce_int(value: Any) -> int | None:
    number = _coerce_float(value)
    return int(number) if number is not None else None


def _extract_product_from_html(input_path: Path) -> dict[str, Any] | None:
    text = input_path.read_text(encoding="utf-8", errors="ignore")
    product_schema = next((item for item in _iter_json_ld_candidates(text) if _is_product_schema(item)), None)
    if product_schema is None:
        logger.warning("No Product schema found in HTML snapshot %s", input_path)
        return None

    brand = product_schema.get("brand")
    if isinstance(brand, dict):
        brand_name = brand.get("name")
    else:
        brand_name = brand

    offers = product_schema.get("offers") or {}
    if not isinstance(offers, dict):
        offers = {}
    rating = product_schema.get("aggregateRating") or {}
    if not isinstance(rating, dict):
        rating = {}

    title = product_schema.get("name") or _extract_meta_content(text, "og:title") or input_path.stem
    description = product_schema.get("description") or _extract_meta_content(text, "description")
    image = product_schema.get("image")
    if isinstance(image, list):
        image = image[0] if image else None

    return {
        "id": product_schema.get("sku") or input_path.stem,
        "title": title,
        "description": description,
        "category": None,
        "brand": brand_name,
        "price": _coerce_float(offers.get("price")),
        "currency": offers.get("priceCurrency"),
        "stock": None,
        "listed_at": None,
        "image_url": image,
        "attributes": {
            "theme": None,
            "type": None,
            "material": None,
        },
        "metrics": {
            "rating": _coerce_float(rating.get("ratingValue")),
            "reviews": _coerce_int(rating.get("reviewCount")),
        },
        "source_file": input_path.name,
        "source_type": "html_snapshot",
    }


def load_html(input_path: Path | str) -> list[dict[str, Any]]:
    input_path = Path(input_path)
    if input_path.is_dir():
        html_files = sorted({*input_path.rglob("*.html"), *input_path.rglob("*.htm")})
    else:
        html_files = [input_path]

    logger.info("Loading source HTML from %s", input_path)
    items = [item for path in html_files if (item := _extract_product_from_html(path)) is not None]

    if not items:
        raise ValueError(f"No product data could be extracted from HTML input: {input_path}")

    logger.info("Loaded %s product records from %s HTML file(s)", len(items), len(html_files))
    return items


def normalize_items(items: list[dict[str, Any]]) -> pd.DataFrame:
    df = pd.json_normalize(items, sep="_")
    logger.info("Normalized records into dataframe with %s rows and %s columns", len(df), len(df.columns))
    return df


def clean_items(df: pd.DataFrame) -> pd.DataFrame:
    rename_map = {
        "attributes_theme": "attr_theme",
        "attributes_type": "attr_type",
        "attributes_material": "attr_material",
        "metrics_rating": "metric_rating",
        "metrics_reviews": "metric_reviews",
    }
    df = df.rename(columns=rename_map)

    missing_columns: list[str] = []
    for column in ["title", "description", "category", "brand", "attr_theme", "attr_type", "attr_material"]:
        if column not in df.columns:
            df[column] = None
            missing_columns.append(column)

    if missing_columns:
        logger.debug("Added missing optional columns: %s", ", ".join(missing_columns))

    df["listed_at"] = pd.to_datetime(df.get("listed_at", pd.Series(dtype="datetime64[ns]")), utc=True, errors="coerce")

    text_columns = ["title", "description", "category", "brand", "attr_theme"]
    df["combined_text"] = df[text_columns].fillna("").agg(" ".join, axis=1)
    logger.info("Prepared extracted dataset with %s records", len(df))
    return df


def extract(input_path: Path | str) -> pd.DataFrame:
    input_path = Path(input_path)
    if input_path.is_dir() or input_path.suffix.lower() in HTML_SUFFIXES:
        items = load_html(input_path)
    else:
        items = load_json(input_path)
    df = normalize_items(items)
    return clean_items(df)
