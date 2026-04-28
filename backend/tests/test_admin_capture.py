from __future__ import annotations

import sys
from pathlib import Path
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.admin import router as admin_router


class AdminCaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(admin_router)
        self.client = TestClient(app)

    def test_admin_index_busts_static_asset_cache(self) -> None:
        response = self.client.get("/admin")

        self.assertEqual(response.status_code, 200)
        self.assertIn("/admin/static/app.js?v=", response.text)
        self.assertIn("/admin/static/styles.css?v=", response.text)
        self.assertIn("no-store", response.headers.get("cache-control", ""))
        self.assertIn("Configure seller API credentials", response.text)
        self.assertIn("refreshShopeeAuthButton", response.text)
        self.assertIn("Shopee Category Attributes JSON", response.text)
        self.assertIn("Load Shopee Category Attributes", response.text)

    def test_capture_accepts_form_urlencoded_without_python_multipart(self) -> None:
        response = self.client.post(
            "/admin/capture",
            data={"payload": '{"kind":"ml-agent-browser-capture","products":[]}'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Loading browser capture into the admin", response.text)
        self.assertIn("sessionStorage.setItem", response.text)

    def test_capture_accepts_json_body(self) -> None:
        response = self.client.post(
            "/admin/capture",
            json={"kind": "ml-agent-browser-capture", "products": []},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Loading browser capture into the admin", response.text)
        self.assertIn("sessionStorage.setItem", response.text)


if __name__ == "__main__":
    unittest.main()
