from config import get_settings


class ShopeeAuthService:
    def __init__(self) -> None:
        self.settings = get_settings()

    def _looks_like_placeholder(self, value: str | None) -> bool:
        if not value:
            return True
        normalized = value.strip().lower()
        return (
            normalized.startswith("seu_")
            or normalized.startswith("your_")
            or normalized.startswith("example_")
            or "your_domain" in normalized
        )

    def _is_present(self, value: str | None) -> bool:
        return bool(value and not self._looks_like_placeholder(value))

    def get_connection_status(self) -> dict[str, object]:
        partner_id_present = self._is_present(self.settings.shopee_partner_id)
        partner_key_present = self._is_present(self.settings.shopee_partner_key)
        redirect_uri_present = self._is_present(self.settings.shopee_redirect_uri)
        shop_id_present = self._is_present(self.settings.shopee_shop_id)
        access_token_present = self._is_present(self.settings.shopee_access_token)
        refresh_token_present = self._is_present(self.settings.shopee_refresh_token)

        oauth_configured = partner_id_present and partner_key_present and redirect_uri_present
        seller_api_ready = oauth_configured and shop_id_present and (
            access_token_present or refresh_token_present
        )

        error = None
        if not oauth_configured:
            missing = []
            if not partner_id_present:
                missing.append("SHOPEE_PARTNER_ID")
            if not partner_key_present:
                missing.append("SHOPEE_PARTNER_KEY")
            if not redirect_uri_present:
                missing.append("SHOPEE_REDIRECT_URI")
            error = f"Missing Shopee partner config: {', '.join(missing)}"
        elif not shop_id_present:
            error = "Set SHOPEE_SHOP_ID to bind the seller API config to a specific shop."
        elif not access_token_present and not refresh_token_present:
            error = (
                "Set SHOPEE_ACCESS_TOKEN and/or SHOPEE_REFRESH_TOKEN to let the backend use the "
                "configured Shopee seller account when the write-side integration is implemented."
            )

        warning = (
            "Shopee seller API integration is in config-only mode right now. This status checks "
            "whether partner credentials, shop id, and tokens are loaded, but the admin does not "
            "run a live Shopee OAuth or publish flow yet."
        )

        return {
            "api_base": self.settings.shopee_api_base,
            "api_version": self.settings.shopee_api_version,
            "partner_id_present": partner_id_present,
            "partner_key_present": partner_key_present,
            "redirect_uri": self.settings.shopee_redirect_uri,
            "redirect_uri_present": redirect_uri_present,
            "shop_id": self.settings.shopee_shop_id,
            "shop_id_present": shop_id_present,
            "access_token_present": access_token_present,
            "refresh_token_present": refresh_token_present,
            "oauth_configured": oauth_configured,
            "seller_api_ready": seller_api_ready,
            "warning": warning,
            "error": error,
        }
