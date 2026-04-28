from __future__ import annotations

import sys
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.mercadolivre_auth_service import MercadoLivreAuthService


class _FakeAsyncClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.headers: dict[str, str] = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def get(self, path):  # type: ignore[no-untyped-def]
        if not self._responses:
            raise AssertionError("No fake responses left for GET request.")
        return self._responses.pop(0)


def _httpx_response(status_code: int, payload: dict) -> httpx.Response:
    request = httpx.Request("GET", "https://api.mercadolibre.com/users/me")
    return httpx.Response(status_code, json=payload, request=request)


class MercadoLivreAuthStatusTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_returns_error_payload_when_refresh_fails(self) -> None:
        service = MercadoLivreAuthService()
        service.settings.mercadolivre_app_id = "123"
        service.settings.mercadolivre_client_secret = "secret"
        service.settings.mercadolivre_redirect_uri = "https://example.ngrok-free.app/auth/mercadolivre/callback"
        service.settings.mercadolivre_access_token = "expired-token"
        service.settings.mercadolivre_refresh_token = "refresh-token"
        service._probe_public_redirect = AsyncMock(return_value={})  # type: ignore[method-assign]
        service.refresh_access_token = AsyncMock(  # type: ignore[method-assign]
            side_effect=HTTPException(status_code=502, detail="refresh failed")
        )

        fake_client = _FakeAsyncClient(
            [
                _httpx_response(401, {"message": "invalid token"}),
            ]
        )

        with patch("services.mercadolivre_auth_service.httpx.AsyncClient", return_value=fake_client):
            status = await service.get_connection_status()

        self.assertFalse(status["connected"])
        self.assertIn("refreshing the access token", status["error"])
        self.assertIn("refresh failed", status["error"])


if __name__ == "__main__":
    unittest.main()
