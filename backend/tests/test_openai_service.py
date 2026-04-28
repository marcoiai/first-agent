from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.openai_service import (
    get_openai_client,
    get_openai_unavailability_reason,
    is_ai_enabled,
    is_openai_available,
    is_openai_configured,
)


class OpenAIServiceTests(unittest.TestCase):
    def test_ai_enabled_flag_can_disable_client_even_when_configured(self) -> None:
        settings = SimpleNamespace(
            ai_enabled=False,
            openai_api_key="test-key",
            openai_base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            openai_api_style="chat_completions",
            openai_model="gemini-2.5-flash-lite",
        )

        with patch("services.openai_service.get_settings", return_value=settings):
            self.assertFalse(is_ai_enabled())
            self.assertTrue(is_openai_configured())
            self.assertFalse(is_openai_available())
            self.assertEqual(
                get_openai_unavailability_reason(),
                "AI usage is disabled by AI_ENABLED=false.",
            )
            self.assertIsNone(get_openai_client())


if __name__ == "__main__":
    unittest.main()
