from datetime import datetime

import pandas as pd
from airflow.sdk import dag, task

from scripts.config import build_env_config, emit_config_warnings
from scripts.extract import extract
from scripts.load import (
    get_telegram_warning,
    load,
    notify_via_telegram,
    save_ranked_csv,
    telegram_notifications_enabled,
)
from scripts.transform import transform

CONFIG = build_env_config(output_name="ranked_items.csv")
emit_config_warnings(CONFIG)


@dag(
    schedule="@monthly",
    start_date=datetime(2026, 5, 1),
    catchup=False,
    tags=["marketplace", "de", "monthly"],
    default_args={"owner": "airflow"},
)
def marketplace_monthly():
    """Monthly marketplace data pipeline with explicit Extract → Transform → Load stages."""

    @task(task_id="extract_marketplace_data")
    def extract_task() -> pd.DataFrame:
        """Extract: Load and normalize JSON marketplace data."""
        return extract(CONFIG.input_path)

    @task(task_id="transform_marketplace_data")
    def transform_task(raw_data) -> pd.DataFrame:
        """Transform: Score, filter by themes, and optionally apply AI semantic scoring."""
        return transform(
            raw_data,
            theme_terms=CONFIG.theme_terms,
            use_ai=CONFIG.use_ai,
            ai_model=CONFIG.ai_model,
            openai_api_key=CONFIG.openai_api_key,
            language=CONFIG.language,
        )

    @task(task_id="load_to_warehouse")
    def load_task(transformed_data) -> None:
        """Load: Write transformed data to warehouse and track pipeline run."""
        load(
            transformed_data,
            warehouse_url=CONFIG.warehouse_url,
            theme_terms=CONFIG.theme_terms,
            use_ai=CONFIG.use_ai,
        )

    @task(task_id="export_to_csv")
    def export_task(transformed_data) -> None:
        """Export: Save ranked results to CSV for analysis."""
        save_ranked_csv(transformed_data, CONFIG.output_path)

    @task.short_circuit(task_id="should_send_telegram")
    def should_send_telegram() -> bool:
        """Decide whether Telegram notification should run."""
        enabled = telegram_notifications_enabled(CONFIG.telegram_bot_token, CONFIG.telegram_chat_id)
        if not enabled:
            warning = get_telegram_warning(CONFIG.telegram_bot_token, CONFIG.telegram_chat_id)
            if warning:
                print(warning)
        return enabled

    @task(task_id="send_telegram_notification")
    def telegram_task(transformed_data) -> None:
        """Notify: Send top N results via Telegram bot."""
        notify_via_telegram(
            df=transformed_data,
            bot_token=CONFIG.telegram_bot_token,
            chat_id=CONFIG.telegram_chat_id,
            top_n=CONFIG.telegram_top_n,
        )

    # Pipeline: Extract → Transform → Load → Export → Notify (optional Telegram)
    raw_df = extract_task()
    transformed_df = transform_task(raw_df)
    load_done = load_task(transformed_df)
    export_done = export_task(transformed_df)
    telegram_gate = should_send_telegram()
    telegram_notification = telegram_task(transformed_df)

    load_done >> export_done
    export_done >> telegram_gate >> telegram_notification


dag = marketplace_monthly()
