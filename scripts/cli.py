import argparse
import logging
import os
from pathlib import Path

import pandas as pd

from scripts.config import PipelineConfig, build_env_config, emit_config_warnings
from scripts.extract import extract
from scripts.load import load, notify_via_telegram, query_warehouse, save_ranked_csv, warehouse_is_ready
from scripts.transform import transform

logger = logging.getLogger(__name__)


def get_default_log_level() -> str:
    level = (os.getenv("LOG_LEVEL") or "INFO").upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        return "INFO"
    return level


def setup_logging(level: str) -> None:
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=numeric_level, format="%(levelname)s:%(name)s:%(message)s", force=True)


def validate_ai_requirements(config: PipelineConfig) -> None:
    if config.use_ai and not config.openai_api_key:
        logger.warning("AI semantic scoring was requested but OPENAI_API_KEY is not configured; continuing without AI.")
    if config.use_ai and not config.theme_terms:
        logger.warning("AI semantic scoring was requested without theme terms; continuing with processed output only.")


def run_pipeline(config: PipelineConfig) -> pd.DataFrame:
    validate_ai_requirements(config)
    logger.info(
        "Starting ETL run: input=%s output=%s warehouse=%s themes=%s language=%s use_ai=%s",
        config.input_path,
        config.output_path,
        config.warehouse_url,
        ", ".join(config.theme_terms) if config.theme_terms else "all",
        config.language,
        config.use_ai,
    )
    df_extracted = extract(config.input_path)
    df_transformed = transform(
        df_extracted,
        config.theme_terms,
        config.use_ai,
        config.ai_model,
        config.openai_api_key,
        config.language,
    )

    telegram_sent = notify_via_telegram(
        df_transformed,
        config.telegram_bot_token,
        config.telegram_chat_id,
        config.telegram_top_n,
        warn_if_disabled=True,
    )

    warning_messages: list[str] = []
    if config.use_ai and not config.openai_api_key:
        warning_messages.append("AI scoring requested but no OPENAI_API_KEY was configured")
    if config.use_ai and not config.theme_terms:
        warning_messages.append("AI scoring requested but no theme terms were provided")
    if not telegram_sent:
        warning_messages.append("Telegram notification skipped or failed")

    status = "success" if not warning_messages else "success_with_warnings"
    load(
        df_transformed,
        config.warehouse_url,
        config.theme_terms,
        config.use_ai,
        status=status,
        warning_count=len(warning_messages),
        warning_message="; ".join(warning_messages),
    )
    save_ranked_csv(df_transformed, config.output_path)

    logger.info(
        "Run summary: status=%s rows_out=%s ai_enabled=%s telegram_sent=%s warnings=%s output=%s",
        status,
        len(df_transformed),
        config.use_ai,
        telegram_sent,
        len(warning_messages),
        config.output_path,
    )

    return df_transformed


def run_query(config: PipelineConfig) -> pd.DataFrame:
    logger.info(
        "Starting query run: warehouse=%s limit=%s min_score=%s output=%s",
        config.warehouse_url,
        config.limit,
        config.min_score,
        config.output_path,
    )
    if not warehouse_is_ready(config.warehouse_url):
        logger.warning("Warehouse is not initialized yet. Run ETL mode first to load data.")
        df = pd.DataFrame()
        save_ranked_csv(df, config.output_path)
        return df

    df = query_warehouse(config.warehouse_url, config.limit, config.min_score)
    if df.empty:
        logger.info("No items matched the current query filters.")

    save_ranked_csv(df, config.output_path)
    return df


def build_config(args: argparse.Namespace) -> PipelineConfig:
    return PipelineConfig(
        input_path=args.input_path,
        warehouse_url=args.warehouse_url,
        theme_terms=args.theme_terms,
        output_path=args.output_path,
        use_ai=args.use_ai,
        ai_model=args.ai_model,
        openai_api_key=args.openai_api_key,
        telegram_bot_token=args.telegram_bot_token,
        telegram_chat_id=args.telegram_chat_id,
        telegram_top_n=args.telegram_top_n,
        language=args.language,
        limit=args.limit,
        min_score=args.min_score,
    )


def parse_args() -> argparse.Namespace:
    setup_logging(get_default_log_level())
    default_config = build_env_config()
    default_log_level = get_default_log_level()
    parser = argparse.ArgumentParser(prog="marketplace_pipeline")
    parser.add_argument("mode", choices=["etl", "query"], help="Run mode.")
    parser.add_argument(
        "--input",
        dest="input_path",
        type=Path,
        default=default_config.input_path,
        help="Path to input JSON file.",
    )
    parser.add_argument(
        "--warehouse-url",
        default=default_config.warehouse_url,
        help="SQLAlchemy warehouse URL or SQLite file path.",
    )
    parser.add_argument(
        "--theme",
        dest="theme_terms",
        nargs="*",
        default=default_config.theme_terms,
        help="Theme keywords to filter and rank; falls back to THEME_TERMS env var.",
    )
    parser.add_argument(
        "--language",
        default=default_config.language,
        choices=["auto", "en", "ru"],
        help="Language mode for theme analysis; use auto for mixed Russian/English marketplace text.",
    )
    parser.add_argument(
        "--output",
        dest="output_path",
        type=Path,
        default=default_config.output_path,
        help="CSV output path.",
    )
    parser.add_argument(
        "--use-ai",
        action=argparse.BooleanOptionalAction,
        default=default_config.use_ai,
        help="Enable optional AI semantic scoring for marketplace analysis.",
    )
    parser.add_argument(
        "--ai-model",
        default=default_config.ai_model,
        help="OpenAI embedding model used for AI relevance scoring.",
    )
    parser.add_argument(
        "--openai-api-key",
        default=default_config.openai_api_key,
        help="OpenAI API key for optional AI semantic scoring.",
    )
    parser.add_argument(
        "--telegram-bot-token",
        default=default_config.telegram_bot_token,
        help="Telegram bot token for sending notifications; falls back to TELEGRAM_BOT_TOKEN env var.",
    )
    parser.add_argument(
        "--telegram-chat-id",
        default=default_config.telegram_chat_id,
        help="Telegram chat ID for sending notifications; falls back to TELEGRAM_CHAT_ID env var.",
    )
    parser.add_argument(
        "--telegram-top-n",
        type=int,
        default=default_config.telegram_top_n,
        help="Number of top items to send via Telegram notification.",
    )
    parser.add_argument("--limit", type=int, default=default_config.limit, help="Max items to return.")
    parser.add_argument(
        "--min-score",
        type=float,
        default=default_config.min_score,
        help="Minimum relevance score filter.",
    )
    parser.add_argument(
        "--log-level",
        default=default_log_level,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity for the current run; falls back to LOG_LEVEL env var.",
    )

    return parser.parse_args()


def main() -> None:
    try:
        args = parse_args()
        config = build_config(args)
        setup_logging(args.log_level)

        if args.mode == "etl":
            emit_config_warnings(config)
            output_df = run_pipeline(config)
            logger.info("Wrote %s items to %s", len(output_df), config.output_path)
            print(f"Wrote {len(output_df)} items to {config.output_path}")
        elif args.mode == "query":
            df = run_query(config)
            if not df.empty:
                print(df.to_string(index=False))
    except ValueError as exc:
        logger.error(str(exc))
        raise SystemExit(2) from exc
