import sys
import unittest
from unittest.mock import patch

from scripts.cli import parse_args


class TestCliEnvDefaults(unittest.TestCase):
    def test_use_ai_env_default_is_honored(self) -> None:
        with patch.dict("os.environ", {"USE_AI": "true"}, clear=False):
            with patch.object(sys, "argv", ["marketplace_pipeline", "etl"]):
                args = parse_args()
        self.assertTrue(args.use_ai)

    def test_theme_terms_env_default_is_honored(self) -> None:
        with patch.dict("os.environ", {"THEME_TERMS": "Magica,Accessory"}, clear=False):
            with patch.object(sys, "argv", ["marketplace_pipeline", "etl"]):
                args = parse_args()
        self.assertEqual(args.theme_terms, ["Magica", "Accessory"])


if __name__ == "__main__":
    unittest.main()
