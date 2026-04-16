import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, inspect


logger = logging.getLogger(__name__)


def get_connection_url(db_url_or_path: str) -> str:
    if "://" in db_url_or_path:
        return db_url_or_path

    path = Path(db_url_or_path)
    if path.suffix == ".db":
        return f"sqlite:///{path.as_posix()}"

    raise ValueError("warehouse URL must be a SQLAlchemy URL or a .db file path")


def save_to_warehouse(
    df: pd.DataFrame,
    warehouse_url: str,
    theme_terms: list[str],
    use_ai: bool,
    *,
    status: str = "success",
    warning_count: int = 0,
    warning_message: str = "",
) -> None:
    connection_url = get_connection_url(warehouse_url)
    engine = create_engine(connection_url, future=True)

    try:
        df.to_sql("items", engine, if_exists="replace", index=False)

        run_data = {
            "run_id": [str(uuid.uuid4())],
            "run_time": [datetime.now(timezone.utc)],
            "item_count": [len(df)],
            "warehouse_url": [warehouse_url],
            "theme_terms": [", ".join(theme_terms)],
            "use_ai": [use_ai],
            "status": [status],
            "warning_count": [warning_count],
            "warning_message": [warning_message],
        }
        run_df = pd.DataFrame(run_data)
        try:
            run_df.to_sql("pipeline_runs", engine, if_exists="append", index=False)
        except Exception as exc:
            logger.warning("Recreating pipeline_runs table to apply updated metadata schema: %s", exc)
            run_df.to_sql("pipeline_runs", engine, if_exists="replace", index=False)
        logger.info("Saved %s items to warehouse %s", len(df), warehouse_url)
    finally:
        engine.dispose()


def load(
    df: pd.DataFrame,
    warehouse_url: str,
    theme_terms: list[str] | None,
    use_ai: bool,
    *,
    status: str = "success",
    warning_count: int = 0,
    warning_message: str = "",
) -> None:
    save_to_warehouse(
        df,
        warehouse_url,
        theme_terms or [],
        use_ai,
        status=status,
        warning_count=warning_count,
        warning_message=warning_message,
    )


def warehouse_is_ready(warehouse_url: str) -> bool:
    connection_url = get_connection_url(warehouse_url)
    engine = create_engine(connection_url, future=True)

    try:
        return "items" in inspect(engine).get_table_names()
    except Exception as exc:
        logger.warning("Warehouse readiness check failed for %s: %s", warehouse_url, exc)
        return False
    finally:
        engine.dispose()


def query_warehouse(warehouse_url: str, limit: int, min_score: float) -> pd.DataFrame:
    if not warehouse_is_ready(warehouse_url):
        logger.info("Warehouse is not ready yet for query: %s", warehouse_url)
        return pd.DataFrame()

    connection_url = get_connection_url(warehouse_url)
    engine = create_engine(connection_url, future=True)

    try:
        df = pd.read_sql_table("items", engine)
        if "relevance_score" not in df.columns:
            return pd.DataFrame(columns=df.columns)

        df = df[df["relevance_score"] >= min_score]
        return df.sort_values("relevance_score", ascending=False).head(limit)
    finally:
        engine.dispose()


def save_ranked_csv(df: pd.DataFrame, output_path: Path | str) -> None:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    logger.info("Saved CSV output to %s", output_path)


def telegram_notifications_enabled(bot_token: str | None, chat_id: str | None) -> bool:
    return bool(bot_token and chat_id)


def get_telegram_warning(bot_token: str | None, chat_id: str | None) -> str | None:
    if telegram_notifications_enabled(bot_token, chat_id):
        return None
    return "⚠️  Telegram notifications skipped: TELEGRAM_BOT_TOKEN and/or TELEGRAM_CHAT_ID is missing."


def notify_via_telegram(
    df: pd.DataFrame,
    bot_token: str | None,
    chat_id: str | None,
    top_n: int,
    message_prefix: str = "Top marketplace items:",
    warn_if_disabled: bool = False,
) -> bool:
    warning = get_telegram_warning(bot_token, chat_id)
    if warning:
        if warn_if_disabled:
            logger.warning(warning)
        return False

    assert bot_token is not None
    assert chat_id is not None

    try:
        send_telegram_message(df, bot_token, chat_id, top_n, message_prefix)
    except Exception as exc:
        logger.warning("Telegram notification failed: %s", exc)
        return False

    return True


def send_telegram_message(
    df: pd.DataFrame,
    bot_token: str,
    chat_id: str,
    top_n: int,
    message_prefix: str = "Top marketplace items:",
) -> None:
    if not bot_token or not chat_id:
        return

    top_rows = df.sort_values("relevance_score", ascending=False).head(top_n)
    lines = [message_prefix]
    for _, row in top_rows.iterrows():
        lines.append(f"- {row['title']} ({row['brand']}) — {row['relevance_score']:.1f}")

    text = "\n".join(lines)
    import requests

    response = requests.post(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        json={"chat_id": chat_id, "text": text},
        timeout=15,
    )
    response.raise_for_status()
    logger.info("Sent Telegram notification with %s items", len(top_rows))
