from html import escape

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from services.mercadolivre_auth_service import MercadoLivreAuthService
from services.shopee_auth_service import ShopeeAuthService


class MercadoLivreAuthorizationUrlResponse(BaseModel):
    authorization_url: str


class MercadoLivreTokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str | None = None
    expires_in: int | None = None
    scope: str | None = None
    user_id: int | None = None
    persisted: bool = False
    persisted_env_path: str | None = None


class MercadoLivreStatusResponse(BaseModel):
    oauth_configured: bool
    pkce_enabled: bool
    redirect_uri: str | None = None
    redirect_uri_public_probe_url: str | None = None
    redirect_uri_public_reachable: bool | None = None
    redirect_uri_public_status_code: int | None = None
    redirect_uri_public_error: str | None = None
    access_token_present: bool
    refresh_token_present: bool
    connected: bool
    account_id: int | None = None
    nickname: str | None = None
    error: str | None = None


class ShopeeStatusResponse(BaseModel):
    api_base: str
    api_version: str
    partner_id_present: bool
    partner_key_present: bool
    redirect_uri: str | None = None
    redirect_uri_present: bool
    shop_id: str | None = None
    shop_id_present: bool
    access_token_present: bool
    refresh_token_present: bool
    oauth_configured: bool
    seller_api_ready: bool
    warning: str | None = None
    error: str | None = None


router = APIRouter(prefix="/auth", tags=["auth"])
service = MercadoLivreAuthService()
shopee_service = ShopeeAuthService()


def _callback_html(title: str, message: str, tone: str = "ok") -> HTMLResponse:
    colors = {
        "ok": "#36c4a4",
        "warn": "#facc15",
        "bad": "#fb7185",
    }
    accent = colors.get(tone, colors["ok"])
    safe_title = escape(title)
    safe_message = escape(message)
    html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <title>{safe_title}</title>
    <style>
      body {{
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        background: #08141d;
        color: #e6f0f5;
        display: grid;
        place-items: center;
        min-height: 100vh;
        margin: 0;
      }}
      .card {{
        max-width: 640px;
        padding: 28px;
        border-radius: 20px;
        background: rgba(13, 34, 48, 0.96);
        border: 1px solid rgba(148, 163, 184, 0.18);
      }}
      h1 {{
        margin-top: 0;
        color: {accent};
      }}
      code {{
        display: block;
        margin-top: 12px;
        padding: 12px;
        border-radius: 12px;
        background: rgba(8, 20, 29, 0.8);
        overflow-wrap: anywhere;
      }}
      a {{ color: #36c4a4; }}
    </style>
  </head>
  <body>
    <div class="card">
      <h1>{safe_title}</h1>
      <p>{safe_message}</p>
      <p><a href="/admin#home">Go back to the admin</a></p>
      <code>Expected redirect URI: {escape(service.settings.mercadolivre_redirect_uri or "not configured")}</code>
    </div>
  </body>
</html>"""
    return HTMLResponse(content=html)


@router.get("/mercadolivre/url", response_model=MercadoLivreAuthorizationUrlResponse)
async def mercadolivre_authorization_url(
    state: str | None = Query(default=None),
) -> MercadoLivreAuthorizationUrlResponse:
    return MercadoLivreAuthorizationUrlResponse(
        authorization_url=service.build_authorization_url(state=state),
    )


@router.get("/mercadolivre", include_in_schema=False)
async def mercadolivre_entry(
    state: str | None = Query(default=None),
) -> RedirectResponse:
    return RedirectResponse(url=service.build_authorization_url(state=state), status_code=307)


@router.get("/mercadolivre/connect", include_in_schema=False)
async def mercadolivre_connect(
    state: str | None = Query(default=None),
) -> RedirectResponse:
    return RedirectResponse(url=service.build_authorization_url(state=state), status_code=307)


@router.get("/mercadolivre/status", response_model=MercadoLivreStatusResponse)
async def mercadolivre_status() -> MercadoLivreStatusResponse:
    return MercadoLivreStatusResponse.model_validate(await service.get_connection_status())


@router.get("/shopee/status", response_model=ShopeeStatusResponse)
async def shopee_status() -> ShopeeStatusResponse:
    return ShopeeStatusResponse.model_validate(shopee_service.get_connection_status())


@router.get("/mercadolivre/callback", response_model=None)
async def mercadolivre_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    persist: bool = Query(default=True),
) -> Response:
    accepts_html = "text/html" in request.headers.get("accept", "").lower()
    if error:
        detail = error_description or error
        message = (
            f"Mercado Livre returned an OAuth error: {detail}. "
            "If this mentions redirect_uri, update the exact redirect URI in the Mercado Livre app settings and try again."
        )
        if accepts_html:
            return _callback_html("Mercado Livre connection failed", message, tone="bad")
        raise HTTPException(status_code=400, detail=message)

    if not code:
        message = (
            "Mercado Livre did not return an authorization code. "
            "Start the connect flow again and complete the login/consent page."
        )
        if accepts_html:
            return _callback_html("Mercado Livre connection incomplete", message, tone="warn")
        raise HTTPException(status_code=400, detail=message)

    try:
        token_data = await service.exchange_code(code, state=state)
    except HTTPException as exc:
        if accepts_html:
            return _callback_html("Mercado Livre connection failed", str(exc.detail), tone="bad")
        raise

    persisted_env_path = None
    if persist:
        persisted_env_path = str(service.persist_tokens(token_data))
    payload = {
        **token_data,
        "persisted": persist,
        "persisted_env_path": persisted_env_path,
    }

    if accepts_html:
        nickname = None
        try:
            status = await service.get_connection_status()
            nickname = status.get("nickname")
        except HTTPException:
            nickname = None
        success_message = (
            f"Mercado Livre connected as {nickname}."
            if nickname
            else "Mercado Livre connected successfully."
        )
        response = _callback_html(success_message, "Your tokens were received and stored. Returning to the admin now.")
        response.headers["Refresh"] = "2; url=/admin#home"
        return response

    return MercadoLivreTokenResponse.model_validate(payload)
