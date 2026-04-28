import base64
import hashlib
import json
from ipaddress import ip_address
from pathlib import Path
import secrets
import time
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import HTTPException

from config import get_settings


class MercadoLivreAuthService:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.env_path = Path(__file__).resolve().parent.parent / ".env"
        self.pkce_store_path = Path(__file__).resolve().parent.parent / ".mercadolivre_pkce.json"
        self.pkce_ttl_seconds = 900

    def _require_oauth_config(self) -> None:
        missing = []
        if not self.settings.mercadolivre_app_id or self._looks_like_placeholder(
            self.settings.mercadolivre_app_id
        ):
            missing.append("MERCADOLIVRE_APP_ID")
        if not self.settings.mercadolivre_client_secret or self._looks_like_placeholder(
            self.settings.mercadolivre_client_secret
        ):
            missing.append("MERCADOLIVRE_CLIENT_SECRET")
        if not self.settings.mercadolivre_redirect_uri or self._looks_like_placeholder(
            self.settings.mercadolivre_redirect_uri
        ):
            missing.append("MERCADOLIVRE_REDIRECT_URI")
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Missing Mercado Livre OAuth config: {', '.join(missing)}",
            )

    def _looks_like_placeholder(self, value: str | None) -> bool:
        if not value:
            return True
        normalized = value.strip().lower()
        return (
            normalized.startswith("seu_")
            or normalized.startswith("your_")
            or "your_domain" in normalized
            or "seu-ngrok" in normalized
        )

    def build_authorization_url(self, state: str | None = None) -> str:
        self._require_oauth_config()
        params = {
            "response_type": "code",
            "client_id": self.settings.mercadolivre_app_id,
            "redirect_uri": self.settings.mercadolivre_redirect_uri,
        }
        if self.settings.mercadolivre_use_pkce:
            state = state or secrets.token_urlsafe(24)
            code_verifier = secrets.token_urlsafe(64)
            self._remember_pkce_verifier(state, code_verifier)
            params["state"] = state
            params["code_challenge"] = self._build_code_challenge(code_verifier)
            params["code_challenge_method"] = "S256"
        elif state:
            params["state"] = state
        return f"{self.settings.mercadolivre_auth_base}/authorization?{urlencode(params)}"

    def is_oauth_configured(self) -> bool:
        return bool(
            self.settings.mercadolivre_app_id
            and self.settings.mercadolivre_client_secret
            and self.settings.mercadolivre_redirect_uri
            and not self._looks_like_placeholder(self.settings.mercadolivre_app_id)
            and not self._looks_like_placeholder(self.settings.mercadolivre_client_secret)
            and not self._looks_like_placeholder(self.settings.mercadolivre_redirect_uri)
        )

    async def _token_request(self, payload: dict) -> dict:
        async with httpx.AsyncClient(timeout=self.settings.request_timeout_seconds) as client:
            try:
                response = await client.post(
                    f"{self.settings.mercadolivre_api_base}/oauth/token",
                    data=payload,
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Accept": "application/json",
                    },
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = exc.response.text or str(exc)
                raise HTTPException(
                    status_code=502,
                    detail=f"Mercado Livre token exchange failed: {detail}",
                ) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Mercado Livre token exchange request failed: {exc}",
                ) from exc
        return response.json()

    def _load_pkce_store(self) -> dict[str, dict[str, str | float]]:
        if not self.pkce_store_path.exists():
            return {}
        try:
            raw_payload = json.loads(self.pkce_store_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw_payload, dict):
            return {}

        now = time.time()
        cleaned_store: dict[str, dict[str, str | float]] = {}
        for state, payload in raw_payload.items():
            if not isinstance(state, str) or not isinstance(payload, dict):
                continue
            code_verifier = payload.get("code_verifier")
            expires_at = payload.get("expires_at")
            if not isinstance(code_verifier, str) or not isinstance(expires_at, (int, float)):
                continue
            if float(expires_at) <= now:
                continue
            cleaned_store[state] = {
                "code_verifier": code_verifier,
                "expires_at": float(expires_at),
            }

        if cleaned_store != raw_payload:
            self._write_pkce_store(cleaned_store)
        return cleaned_store

    def _write_pkce_store(self, store: dict[str, dict[str, str | float]]) -> None:
        self.pkce_store_path.write_text(
            json.dumps(store, separators=(",", ":"), sort_keys=True),
            encoding="utf-8",
        )

    def _remember_pkce_verifier(self, state: str, code_verifier: str) -> None:
        store = self._load_pkce_store()
        store[state] = {
            "code_verifier": code_verifier,
            "expires_at": time.time() + self.pkce_ttl_seconds,
        }
        while len(store) > 64:
            oldest_state = min(
                store,
                key=lambda current_state: float(store[current_state]["expires_at"]),
            )
            store.pop(oldest_state, None)
        self._write_pkce_store(store)

    def _take_pkce_verifier(self, state: str) -> str | None:
        store = self._load_pkce_store()
        payload = store.pop(state, None)
        self._write_pkce_store(store)
        if not payload:
            return None
        code_verifier = payload.get("code_verifier")
        return code_verifier if isinstance(code_verifier, str) else None

    def _build_public_health_probe_url(self, redirect_uri: str | None) -> str | None:
        if not redirect_uri:
            return None
        parsed = urlparse(redirect_uri)
        if not parsed.scheme or not parsed.netloc:
            return None

        host = (parsed.hostname or "").strip().lower()
        if not host or host == "localhost" or host.endswith(".local"):
            return None

        try:
            parsed_ip = ip_address(host)
        except ValueError:
            parsed_ip = None
        if parsed_ip and (parsed_ip.is_loopback or parsed_ip.is_private):
            return None

        return f"{parsed.scheme}://{parsed.netloc}/health"

    async def _probe_public_redirect(self, redirect_uri: str | None) -> dict[str, object]:
        probe = {
            "redirect_uri_public_probe_url": None,
            "redirect_uri_public_reachable": None,
            "redirect_uri_public_status_code": None,
            "redirect_uri_public_error": None,
        }
        if not redirect_uri:
            return probe

        parsed = urlparse(redirect_uri)
        if parsed.scheme.lower() != "https":
            probe["redirect_uri_public_reachable"] = False
            probe["redirect_uri_public_error"] = (
                "Redirect URI must use HTTPS and be publicly reachable by Mercado Livre."
            )
            return probe

        probe_url = self._build_public_health_probe_url(redirect_uri)
        if not probe_url:
            probe["redirect_uri_public_reachable"] = False
            probe["redirect_uri_public_error"] = (
                "Redirect URI host is local/private. Expose this backend through a public HTTPS URL "
                "and register that exact callback URL in Mercado Livre."
            )
            return probe

        probe["redirect_uri_public_probe_url"] = probe_url
        timeout_seconds = min(self.settings.request_timeout_seconds, 5.0)
        async with httpx.AsyncClient(
            timeout=timeout_seconds,
            follow_redirects=True,
            headers={"Accept": "application/json"},
        ) as client:
            try:
                response = await client.get(probe_url)
            except httpx.HTTPError as exc:
                probe["redirect_uri_public_reachable"] = False
                probe["redirect_uri_public_error"] = (
                    f"Public callback probe failed for {probe_url}: {exc}"
                )
                return probe

        probe["redirect_uri_public_status_code"] = response.status_code
        ngrok_error_code = response.headers.get("ngrok-error-code")
        if response.is_success:
            probe["redirect_uri_public_reachable"] = True
            return probe

        probe["redirect_uri_public_reachable"] = False
        if ngrok_error_code:
            probe["redirect_uri_public_error"] = (
                f"Public callback tunnel returned {ngrok_error_code}. Make sure the tunnel is online "
                "and forwarding to this backend."
            )
            return probe

        probe["redirect_uri_public_error"] = (
            f"Public callback probe returned HTTP {response.status_code} for {probe_url}."
        )
        return probe

    def _build_code_challenge(self, code_verifier: str) -> str:
        digest = hashlib.sha256(code_verifier.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=")

    async def exchange_code(self, code: str, state: str | None = None) -> dict:
        self._require_oauth_config()
        payload = {
            "grant_type": "authorization_code",
            "client_id": self.settings.mercadolivre_app_id,
            "client_secret": self.settings.mercadolivre_client_secret,
            "code": code,
            "redirect_uri": self.settings.mercadolivre_redirect_uri,
        }
        if self.settings.mercadolivre_use_pkce:
            if not state:
                raise HTTPException(
                    status_code=400,
                    detail="Mercado Livre did not return the OAuth state. Start the connect flow again.",
                )
            code_verifier = self._take_pkce_verifier(state)
            if not code_verifier:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "The Mercado Livre authorization session expired before the callback arrived. "
                        "Start the connect flow again and finish it in the same browser."
                    ),
                )
            payload["code_verifier"] = code_verifier
        return await self._token_request(payload)

    async def refresh_access_token(self, refresh_token: str | None = None, persist: bool = True) -> dict:
        self._require_oauth_config()
        token_to_use = refresh_token or self.settings.mercadolivre_refresh_token
        if not token_to_use:
            raise HTTPException(
                status_code=400,
                detail="Mercado Livre refresh token is missing. Complete the OAuth flow first.",
            )

        payload = {
            "grant_type": "refresh_token",
            "client_id": self.settings.mercadolivre_app_id,
            "client_secret": self.settings.mercadolivre_client_secret,
            "refresh_token": token_to_use,
        }
        token_data = await self._token_request(payload)
        if persist:
            self.persist_tokens(token_data)
        return token_data

    def persist_tokens(self, token_data: dict) -> Path:
        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        if not access_token:
            raise HTTPException(
                status_code=400,
                detail="Mercado Livre token payload did not include access_token.",
            )

        lines: list[str] = []
        if self.env_path.exists():
            lines = self.env_path.read_text(encoding="utf-8").splitlines()

        updates = {
            "MERCADOLIVRE_ACCESS_TOKEN": access_token,
            "MERCADOLIVRE_REFRESH_TOKEN": refresh_token or "",
        }

        for key, value in updates.items():
            replacement = f"{key}={value}"
            for index, line in enumerate(lines):
                if line.startswith(f"{key}="):
                    lines[index] = replacement
                    break
            else:
                lines.append(replacement)

        output = "\n".join(lines).rstrip() + "\n"
        self.env_path.write_text(output, encoding="utf-8")

        self.settings.mercadolivre_access_token = access_token
        self.settings.mercadolivre_refresh_token = refresh_token
        return self.env_path

    async def get_connection_status(self) -> dict:
        status = {
            "oauth_configured": self.is_oauth_configured(),
            "pkce_enabled": bool(self.settings.mercadolivre_use_pkce),
            "redirect_uri": self.settings.mercadolivre_redirect_uri,
            "redirect_uri_public_probe_url": None,
            "redirect_uri_public_reachable": None,
            "redirect_uri_public_status_code": None,
            "redirect_uri_public_error": None,
            "access_token_present": bool(self.settings.mercadolivre_access_token),
            "refresh_token_present": bool(self.settings.mercadolivre_refresh_token),
            "connected": False,
            "account_id": None,
            "nickname": None,
            "error": None,
        }

        if not status["oauth_configured"]:
            missing = []
            if not self.settings.mercadolivre_app_id:
                missing.append("MERCADOLIVRE_APP_ID")
            if not self.settings.mercadolivre_client_secret:
                missing.append("MERCADOLIVRE_CLIENT_SECRET")
            if not self.settings.mercadolivre_redirect_uri:
                missing.append("MERCADOLIVRE_REDIRECT_URI")
            status["error"] = f"Missing OAuth config: {', '.join(missing)}"
            return status

        status.update(await self._probe_public_redirect(self.settings.mercadolivre_redirect_uri))

        access_token = self.settings.mercadolivre_access_token
        if not access_token:
            status["error"] = "Mercado Livre access token is not configured yet."
            return status

        async with httpx.AsyncClient(
            base_url=self.settings.mercadolivre_api_base,
            timeout=self.settings.request_timeout_seconds,
            headers={"Accept": "application/json"},
        ) as client:
            client.headers["Authorization"] = f"Bearer {access_token}"
            try:
                response = await client.get("/users/me")
                if response.status_code in {401, 403} and self.settings.mercadolivre_refresh_token:
                    try:
                        token_data = await self.refresh_access_token(persist=True)
                    except HTTPException as exc:
                        detail = exc.detail
                        if isinstance(detail, dict):
                            detail_text = (
                                str(detail.get("message") or detail.get("summary") or detail)
                            ).strip()
                        else:
                            detail_text = str(detail).strip()
                        status["error"] = (
                            "Mercado Livre auth check failed while refreshing the access token: "
                            f"{detail_text or 'unknown refresh error'}"
                        )
                        return status
                    refreshed_access_token = token_data.get("access_token")
                    if refreshed_access_token:
                        client.headers["Authorization"] = f"Bearer {refreshed_access_token}"
                        response = await client.get("/users/me")
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = exc.response.text or str(exc)
                status["error"] = f"Mercado Livre auth check failed: {detail}"
                return status
            except httpx.HTTPError as exc:
                status["error"] = f"Mercado Livre auth check failed: {exc}"
                return status

        payload = response.json()
        status["connected"] = True
        status["account_id"] = payload.get("id")
        status["nickname"] = payload.get("nickname")
        return status
