from __future__ import annotations

import sys
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.auth import router as auth_router


class AuthRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(auth_router)
        self.client = TestClient(app)

    def test_bare_mercadolivre_path_redirects_to_authorization_flow(self) -> None:
        with patch("routes.auth.service.build_authorization_url", return_value="https://example.com/oauth") as build_url:
            response = self.client.get("/auth/mercadolivre?state=demo-state", follow_redirects=False)

        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], "https://example.com/oauth")
        build_url.assert_called_once_with(state="demo-state")

    def test_shopee_status_route_returns_config_payload(self) -> None:
        with patch(
            "routes.auth.shopee_service.get_connection_status",
            return_value={
                "api_base": "https://partner.shopeemobile.com",
                "api_version": "v2",
                "partner_id_present": True,
                "partner_key_present": True,
                "redirect_uri": "https://example.com/auth/shopee/callback",
                "redirect_uri_present": True,
                "shop_id": "12345",
                "shop_id_present": True,
                "access_token_present": False,
                "refresh_token_present": True,
                "oauth_configured": True,
                "seller_api_ready": True,
                "warning": "config-only",
                "error": None,
            },
        ):
            response = self.client.get("/auth/shopee/status")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["oauth_configured"])
        self.assertTrue(payload["seller_api_ready"])
        self.assertEqual(payload["shop_id"], "12345")


if __name__ == "__main__":
    unittest.main()
