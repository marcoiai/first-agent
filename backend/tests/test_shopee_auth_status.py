from __future__ import annotations

import sys
from pathlib import Path
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.shopee_auth_service import ShopeeAuthService


class ShopeeAuthStatusTests(unittest.TestCase):
    def test_status_reports_missing_partner_config(self) -> None:
        service = ShopeeAuthService()
        service.settings.shopee_partner_id = None
        service.settings.shopee_partner_key = None
        service.settings.shopee_redirect_uri = None
        service.settings.shopee_shop_id = None
        service.settings.shopee_access_token = None
        service.settings.shopee_refresh_token = None

        status = service.get_connection_status()

        self.assertFalse(status["oauth_configured"])
        self.assertFalse(status["seller_api_ready"])
        self.assertIn("SHOPEE_PARTNER_ID", status["error"])
        self.assertIn("config-only mode", status["warning"])

    def test_status_reports_ready_when_partner_shop_and_tokens_are_present(self) -> None:
        service = ShopeeAuthService()
        service.settings.shopee_partner_id = "partner-id"
        service.settings.shopee_partner_key = "partner-key"
        service.settings.shopee_redirect_uri = "https://example.com/auth/shopee/callback"
        service.settings.shopee_shop_id = "123456"
        service.settings.shopee_access_token = "access-token"
        service.settings.shopee_refresh_token = "refresh-token"

        status = service.get_connection_status()

        self.assertTrue(status["oauth_configured"])
        self.assertTrue(status["seller_api_ready"])
        self.assertTrue(status["shop_id_present"])
        self.assertTrue(status["access_token_present"])
        self.assertTrue(status["refresh_token_present"])
        self.assertIsNone(status["error"])


if __name__ == "__main__":
    unittest.main()
