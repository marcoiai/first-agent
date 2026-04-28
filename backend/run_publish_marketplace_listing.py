import argparse
import asyncio
import json
from pathlib import Path

from schemas import MarketplaceListingPublishRequest
from services.catalog_service import CatalogService


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate or publish a new marketplace listing using a raw Mercado Livre item payload.",
    )
    parser.add_argument("--marketplace", default="mercadolivre")
    parser.add_argument(
        "--item-file",
        required=True,
        help="Path to a JSON file containing the raw item payload for POST /items.",
    )
    parser.add_argument(
        "--description-file",
        default=None,
        help="Optional path to a plain text file to POST to /items/{id}/description after publish.",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Only call Mercado Livre item validation without publishing the listing.",
    )
    parser.add_argument(
        "--skip-preflight-validation",
        action="store_true",
        help="Publish directly without calling /items/validate first.",
    )
    return parser.parse_args()


def load_json(path: str) -> dict:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Item payload file must contain a top-level JSON object.")
    return payload


def load_description(path: str | None) -> str | None:
    if not path:
        return None
    text = Path(path).read_text(encoding="utf-8").strip()
    return text or None


async def main() -> None:
    args = parse_args()
    payload = MarketplaceListingPublishRequest(
        marketplace=args.marketplace,
        item=load_json(args.item_file),
        description_plain_text=load_description(args.description_file),
        validate_before_publish=not args.skip_preflight_validation,
    )

    service = CatalogService()
    if args.validate_only:
        result = await service.validate_marketplace_listing(payload)
    else:
        result = await service.publish_marketplace_listing(payload)

    print(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
