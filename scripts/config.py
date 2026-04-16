import importlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, TypeVar


logger = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_local_dotenv(base_root: Path) -> None:
    """Load repo-local .env values unless explicitly disabled."""
    if (os.getenv("SKIP_LOCAL_DOTENV") or "").lower() in {"1", "true", "yes"}:
        return

    env_path = base_root / ".env"
    if not env_path.exists():
        return

    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue

            key, value = stripped.split("=", 1)
            key = key.strip()
            if not key:
                continue

            cleaned_value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, cleaned_value)
    except OSError as exc:
        logger.debug("Unable to load local .env file at %s: %s", env_path, exc)


def _airflow_secrets_enabled() -> bool:
    """Only probe Airflow secrets when running inside an Airflow-style environment."""
    if (os.getenv("USE_AIRFLOW_SECRETS") or "").lower() in {"1", "true", "yes"}:
        return True

    if os.getenv("AIRFLOW__CORE__EXECUTOR") or os.getenv("AIRFLOW__CORE__DAGS_FOLDER"):
        return True

    return any(key.startswith(("AIRFLOW_CONN_", "AIRFLOW_VAR_")) for key in os.environ)


def _get_airflow_variable(name: str) -> str | None:
    """Read a runtime setting from Airflow Variables when available."""
    if not _airflow_secrets_enabled():
        return None

    try:
        airflow_models = importlib.import_module("airflow.models")
        variable_model = getattr(airflow_models, "Variable", None)
        if variable_model is None:
            return None
        value = variable_model.get(name, default_var=None)
    except Exception:
        return None

    if value in (None, ""):
        return None
    return str(value)


def _get_airflow_connection(conn_id: str) -> Any | None:
    """Read an Airflow Connection when available."""
    if not _airflow_secrets_enabled():
        return None

    try:
        airflow_base = importlib.import_module("airflow.hooks.base")
        base_hook = getattr(airflow_base, "BaseHook", None)
        if base_hook is None:
            return None
        return base_hook.get_connection(conn_id)
    except Exception:
        return None


def _get_runtime_setting(name: str, default: str | None = None) -> str | None:
    """Resolve config from env first, then Airflow Variables, then default."""
    value = os.getenv(name)
    if value not in (None, ""):
        return value

    value = _get_airflow_variable(name)
    if value not in (None, ""):
        return value

    return default


NumberT = TypeVar("NumberT", int, float)


def _get_number_setting(name: str, default: NumberT, caster: Callable[[str], NumberT], label: str) -> NumberT:
    value = _get_runtime_setting(name)
    if value in (None, ""):
        return default

    try:
        return caster(value)
    except (TypeError, ValueError):
        logger.warning("Invalid %s for %s=%r; using default %s.", label, name, value, default)
        return default


@dataclass(slots=True)
class PipelineConfig:
    input_path: Path
    warehouse_url: str
    theme_terms: list[str] | None
    output_path: Path
    use_ai: bool
    ai_model: str
    openai_api_key: str | None
    telegram_bot_token: str | None
    telegram_chat_id: str | None
    telegram_top_n: int
    language: str
    limit: int
    min_score: float


def build_env_config(root: Path | None = None, *, output_name: str = "results.csv") -> PipelineConfig:
    base_root = root or REPO_ROOT
    _load_local_dotenv(base_root)
    theme_terms_env = _get_runtime_setting("THEME_TERMS")
    theme_terms = [term.strip() for term in theme_terms_env.split(",") if term.strip()] if theme_terms_env else None

    warehouse_url = _get_runtime_setting("WAREHOUSE_URL")
    if not warehouse_url:
        warehouse_connection = _get_airflow_connection("warehouse_db")
        warehouse_url = warehouse_connection.get_uri() if warehouse_connection else None
    if not warehouse_url:
        warehouse_url = f"sqlite:///{(base_root / 'warehouse.db').as_posix()}"

    openai_api_key = _get_runtime_setting("OPENAI_API_KEY")
    if not openai_api_key:
        openai_connection = _get_airflow_connection("openai_default")
        if openai_connection is not None:
            extras = getattr(openai_connection, "extra_dejson", {}) or {}
            openai_api_key = openai_connection.password or extras.get("api_key")

    telegram_bot_token = _get_runtime_setting("TELEGRAM_BOT_TOKEN")
    telegram_chat_id = _get_runtime_setting("TELEGRAM_CHAT_ID")
    if not telegram_bot_token or not telegram_chat_id:
        telegram_connection = _get_airflow_connection("telegram_default")
        if telegram_connection is not None:
            extras = getattr(telegram_connection, "extra_dejson", {}) or {}
            telegram_bot_token = telegram_bot_token or telegram_connection.password or extras.get("bot_token")
            telegram_chat_id = (
                telegram_chat_id or telegram_connection.login or extras.get("chat_id") or extras.get("default_chat_id")
            )

    return PipelineConfig(
        input_path=base_root / "data" / "sample_marketplace.json",
        warehouse_url=warehouse_url,
        theme_terms=theme_terms,
        output_path=base_root / "output" / output_name,
        use_ai=(_get_runtime_setting("USE_AI", "false") or "false").lower() in {"1", "true", "yes"},
        ai_model=_get_runtime_setting("AI_MODEL", "text-embedding-3-small") or "text-embedding-3-small",
        openai_api_key=openai_api_key,
        telegram_bot_token=telegram_bot_token,
        telegram_chat_id=telegram_chat_id,
        telegram_top_n=_get_number_setting("TELEGRAM_TOP_N", 10, int, "integer"),
        language=_get_runtime_setting("LANGUAGE", "auto") or "auto",
        limit=_get_number_setting("LIMIT", 100, int, "integer"),
        min_score=_get_number_setting("MIN_SCORE", 0.0, float, "float"),
    )


def get_config_warnings(config: PipelineConfig) -> list[str]:
    warnings: list[str] = []

    if config.use_ai and not config.openai_api_key:
        warnings.append(
            "⚠️  AI scoring is enabled but OPENAI_API_KEY is not set. The pipeline will continue without AI scoring."
        )

    if bool(config.telegram_bot_token) != bool(config.telegram_chat_id):
        warnings.append("⚠️  Telegram notifications disabled: set both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")

    return warnings


def emit_config_warnings(config: PipelineConfig) -> None:
    for warning in get_config_warnings(config):
        logger.warning(warning)
