import argparse
import asyncio
import json

from db import SessionLocal
from schemas import MarketplaceProductRecordRequest
from services.catalog_service import CatalogService


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Record a product by fetching it through a marketplace adapter.",
    )
    parser.add_argument("--marketplace", default="mercadolivre")
    parser.add_argument("--listing-id", required=True)
    parser.add_argument("--cost", required=True, type=float)
    parser.add_argument(
        "--competitor-price",
        action="append",
        type=float,
        default=[],
        help="Observed competitor price. Can be passed multiple times.",
    )
    parser.add_argument("--views-last-7d", type=int, default=0)
    parser.add_argument("--sales-last-30d", type=int, default=0)
    parser.add_argument("--conversion-rate", type=float, default=0.0)
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    payload = MarketplaceProductRecordRequest(
        marketplace=args.marketplace,
        listing_id=args.listing_id,
        cost=args.cost,
        competitor_prices=args.competitor_price,
        views_last_7d=args.views_last_7d,
        sales_last_30d=args.sales_last_30d,
        conversion_rate=args.conversion_rate,
    )
    session = SessionLocal()
    try:
        result = await CatalogService().record_product_from_marketplace(payload, session=session)
    finally:
        session.close()

    print(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
