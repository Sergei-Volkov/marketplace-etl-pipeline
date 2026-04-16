import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from scripts.cli import run_pipeline
from scripts.config import PipelineConfig, build_env_config
from scripts.extract import extract
from scripts.load import load, notify_via_telegram, query_warehouse, warehouse_is_ready
from scripts.transform import transform
from scripts.utils import normalize_theme_terms


class DummyConnection:
    def __init__(self, *, uri: str | None = None, password: str | None = None, extra: dict | None = None) -> None:
        self._uri = uri
        self.password = password
        self.extra_dejson = extra or {}
        self.login = None
        self.host = None

    def get_uri(self) -> str:
        if self._uri is None:
            raise ValueError("No URI configured")
        return self._uri


class TestConfigAndTransform(unittest.TestCase):
    def test_airflow_fallbacks_are_used_for_runtime_config(self) -> None:
        def fake_variable(key: str):
            return {
                "OPENAI_API_KEY": "variable-openai-key",
                "TELEGRAM_CHAT_ID": "123456",
            }.get(key)

        def fake_connection(conn_id: str):
            if conn_id == "warehouse_db":
                return DummyConnection(uri="postgresql://user:pass@db.example/warehouse")
            if conn_id == "telegram_default":
                return DummyConnection(password="telegram-token", extra={"chat_id": "123456"})
            return None

        with patch.dict("os.environ", {"SKIP_LOCAL_DOTENV": "1"}, clear=True):
            with patch("scripts.config._get_airflow_variable", side_effect=fake_variable, create=True):
                with patch("scripts.config._get_airflow_connection", side_effect=fake_connection, create=True):
                    config = build_env_config()

        self.assertEqual(config.openai_api_key, "variable-openai-key")
        self.assertEqual(config.warehouse_url, "postgresql://user:pass@db.example/warehouse")
        self.assertEqual(config.telegram_bot_token, "telegram-token")
        self.assertEqual(config.telegram_chat_id, "123456")

    def test_invalid_numeric_env_values_fall_back_to_safe_defaults(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "SKIP_LOCAL_DOTENV": "1",
                "TELEGRAM_TOP_N": "oops",
                "LIMIT": "bad",
                "MIN_SCORE": "not-a-number",
            },
            clear=False,
        ):
            config = build_env_config()

        self.assertEqual(config.telegram_top_n, 10)
        self.assertEqual(config.limit, 100)
        self.assertEqual(config.min_score, 0.0)

    def test_build_env_config_loads_local_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            env_file = root / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "USE_AI=true",
                        "OPENAI_API_KEY=test-dotenv-key",
                        "THEME_TERMS=Madoka,Homura",
                        "LANGUAGE=auto",
                        "TELEGRAM_BOT_TOKEN=bot-token",
                        "TELEGRAM_CHAT_ID=12345",
                    ]
                ),
                encoding="utf-8",
            )

            with patch.dict("os.environ", {}, clear=True):
                config = build_env_config(root=root)

        self.assertTrue(config.use_ai)
        self.assertEqual(config.openai_api_key, "test-dotenv-key")
        self.assertEqual(config.theme_terms, ["Madoka", "Homura"])
        self.assertEqual(config.telegram_bot_token, "bot-token")
        self.assertEqual(config.telegram_chat_id, "12345")

    def test_theme_match_contributes_to_relevance_score(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "title": "Madoka figure",
                    "description": "collectible anime figure",
                    "attr_theme": "Madoka Magica",
                    "category": "Collectibles",
                    "brand": "Otaku",
                    "combined_text": "Madoka figure collectible anime figure",
                    "metric_rating": 0,
                    "metric_reviews": 0,
                    "price": 30,
                }
            ]
        )

        result = transform(
            df,
            theme_terms=["Madoka"],
            use_ai=False,
            ai_model="text-embedding-3-small",
            openai_api_key=None,
            language="en",
        )

        row = result.iloc[0]
        self.assertEqual(float(row["theme_match"]), 1.0)
        self.assertAlmostEqual(float(row["relevance_score"]), 15.0, places=3)

    def test_auto_language_supports_mixed_russian_and_english_terms(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "title": "Фигурка Сильваны Windrunner",
                    "description": "Коллекционная figure по World of Warcraft",
                    "attr_theme": None,
                    "category": "Коллекционные фигурки",
                    "brand": "Funko",
                    "combined_text": "Фигурка Сильваны Windrunner коллекционная figure по World of Warcraft",
                    "metric_rating": 0,
                    "metric_reviews": 0,
                    "price": 30,
                }
            ]
        )

        result = transform(
            df,
            theme_terms=["Сильвана", "Warcraft"],
            use_ai=False,
            ai_model="text-embedding-3-small",
            openai_api_key=None,
            language="auto",
        )

        row = result.iloc[0]
        self.assertEqual(row["detected_language"], "multi")
        self.assertEqual(float(row["theme_match"]), 1.0)

    def test_normalize_theme_terms_only_normalizes_user_input(self) -> None:
        normalized = normalize_theme_terms([" варкрафт ", "Хомура", "WoW"])

        self.assertEqual(normalized, {"варкрафт", "хомура", "wow"})

    def test_ai_semantic_mode_keeps_rows_without_exact_lexical_match(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "title": "Sylvanas Windrunner poster",
                    "description": "Fantasy game wall art",
                    "attr_theme": None,
                    "category": "Posters",
                    "brand": "Janime",
                    "combined_text": "Sylvanas Windrunner poster fantasy game wall art",
                    "metric_rating": 0,
                    "metric_reviews": 0,
                    "price": 30,
                }
            ]
        )

        class _EmbeddingItem:
            def __init__(self, embedding):
                self.embedding = embedding

        class _Response:
            def __init__(self, embeddings):
                self.data = [_EmbeddingItem(item) for item in embeddings]

        mock_client = type("MockClient", (), {})()
        mock_client.embeddings = type("Embeddings", (), {})()
        mock_client.embeddings.create = lambda input, model: _Response([[1.0, 0.0]] * len(input))

        with patch("scripts.transform.openai.OpenAI", return_value=mock_client):
            result = transform(
                df,
                theme_terms=["Сильвана"],
                use_ai=True,
                ai_model="text-embedding-3-small",
                openai_api_key="test-key",
                language="auto",
            )

        self.assertEqual(len(result), 1)
        self.assertGreater(float(result.iloc[0]["ai_score"]), 0.0)

    def test_run_pipeline_allows_processed_output_without_ai(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_path = Path(tmp_dir) / "test.csv"
            db_path = Path(tmp_dir) / "warehouse.db"
            config = PipelineConfig(
                input_path=Path("data/sample_marketplace.json"),
                warehouse_url=str(db_path),
                theme_terms=None,
                output_path=output_path,
                use_ai=False,
                ai_model="text-embedding-3-small",
                openai_api_key=None,
                telegram_bot_token=None,
                telegram_chat_id=None,
                telegram_top_n=10,
                language="auto",
                limit=100,
                min_score=0.0,
            )

            result = run_pipeline(config)

        self.assertEqual(len(result), 3)

    def test_extract_supports_saved_ozon_html_snapshots(self) -> None:
        html = """
        <html>
          <head>
            <script type="application/ld+json">
              {
                "@context": "https://schema.org",
                "@type": "Product",
                "name": "Homura Akemi Figure",
                "description": "Madoka Magica collectible figure",
                "sku": "sku-123",
                "brand": {"@type": "Brand", "name": "AnimeStore"},
                "image": "https://example.com/item.jpg",
                "aggregateRating": {"ratingValue": 4.8, "reviewCount": 321},
                "offers": {"price": 42.5, "priceCurrency": "USD"}
              }
            </script>
          </head>
          <body></body>
        </html>
        """

        with tempfile.TemporaryDirectory() as tmp_dir:
            html_path = Path(tmp_dir) / "item.html"
            html_path.write_text(html, encoding="utf-8")

            result = extract(html_path)

        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]["title"], "Homura Akemi Figure")
        self.assertEqual(result.iloc[0]["brand"], "AnimeStore")
        self.assertEqual(float(result.iloc[0]["price"]), 42.5)
        self.assertEqual(float(result.iloc[0]["metric_reviews"]), 321.0)

    def test_load_and_query_round_trip_with_sqlite(self) -> None:
        df = pd.DataFrame(
            [
                {"title": "A", "brand": "B1", "relevance_score": 12.0},
                {"title": "C", "brand": "B2", "relevance_score": 8.0},
            ]
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "warehouse.db"
            load(df, str(db_path), ["Madoka"], use_ai=False)

            self.assertTrue(warehouse_is_ready(str(db_path)))

            result = query_warehouse(str(db_path), limit=1, min_score=10.0)
            self.assertEqual(len(result), 1)
            self.assertEqual(result.iloc[0]["title"], "A")

    def test_notify_via_telegram_returns_false_on_send_error(self) -> None:
        df = pd.DataFrame([{"title": "A", "brand": "B1", "relevance_score": 12.0}])

        with patch("scripts.load.send_telegram_message", side_effect=RuntimeError("network down")):
            sent = notify_via_telegram(df, "token", "chat", top_n=1)

        self.assertFalse(sent)

    def test_run_metadata_is_written_with_status_fields(self) -> None:
        df = pd.DataFrame(
            [
                {"title": "A", "brand": "B1", "relevance_score": 12.0},
                {"title": "C", "brand": "B2", "relevance_score": 8.0},
            ]
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "warehouse.db"
            load(df, str(db_path), ["Madoka"], use_ai=False)
            runs = pd.read_sql_table("pipeline_runs", f"sqlite:///{db_path.as_posix()}")

        self.assertIn("status", runs.columns)
        self.assertIn("warning_count", runs.columns)
        self.assertEqual(runs.iloc[0]["status"], "success")


if __name__ == "__main__":
    unittest.main()
