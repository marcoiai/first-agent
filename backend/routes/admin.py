import base64
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse


ADMIN_ROOT = Path(__file__).resolve().parent.parent / "webadmin"
ADMIN_STATIC_DIR = ADMIN_ROOT / "static"

router = APIRouter(tags=["admin"])


def _admin_asset_version() -> str:
    tracked_files = [
        ADMIN_ROOT / "index.html",
        ADMIN_STATIC_DIR / "app.js",
        ADMIN_STATIC_DIR / "styles.css",
    ]
    latest_mtime_ns = max(
        int(path.stat().st_mtime_ns)
        for path in tracked_files
        if path.exists()
    )
    return str(latest_mtime_ns)


@router.get("/admin", include_in_schema=False)
@router.get("/admin/", include_in_schema=False)
async def admin_index() -> HTMLResponse:
    html = (ADMIN_ROOT / "index.html").read_text(encoding="utf-8")
    asset_version = _admin_asset_version()
    html = html.replace(
        "/admin/static/styles.css",
        f"/admin/static/styles.css?v={asset_version}",
    )
    html = html.replace(
        "/admin/static/app.js",
        f"/admin/static/app.js?v={asset_version}",
    )
    return HTMLResponse(
        content=html,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@router.post("/admin/capture", include_in_schema=False)
async def admin_capture(
    request: Request,
) -> HTMLResponse:
    raw_body = await request.body()
    content_type = str(request.headers.get("content-type") or "").lower()
    payload = ""

    if "application/json" in content_type:
        payload = raw_body.decode("utf-8", errors="replace")
    else:
        parsed = parse_qs(raw_body.decode("utf-8", errors="replace"), keep_blank_values=True)
        payload_values = parsed.get("payload") or []
        if payload_values:
            payload = str(payload_values[0] or "")

    if not payload.strip():
        raise HTTPException(
            status_code=400,
            detail={
                "summary": "Browser capture payload is missing.",
                "message": "The admin capture endpoint did not receive a usable payload.",
                "hints": [
                    "Refresh /admin and recreate the bookmarklet before trying again.",
                    "If the problem continues, use Copy Bookmarklet and replace the old bookmark manually.",
                ],
                "issues": [],
            },
        )

    payload_base64 = base64.b64encode(payload.encode("utf-8")).decode("ascii")
    html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Loading capture...</title>
  </head>
  <body>
    <p>Loading browser capture into the admin...</p>
    <script>
      try {{
        const raw = atob("{payload_base64}");
        const bytes = Uint8Array.from(raw, (char) => char.charCodeAt(0));
        const decodedPayload = new TextDecoder().decode(bytes);
        sessionStorage.setItem("ml-agent-browser-capture", decodedPayload);
      }} catch (error) {{
        console.error("Could not store browser capture in sessionStorage.", error);
      }}
      window.location.replace("/admin#home");
    </script>
  </body>
</html>"""
    return HTMLResponse(content=html)
