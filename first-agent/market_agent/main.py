import argparse

from market_agent.agent import FirstAgent
from market_agent.executor import MarketExecutor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the market operations agent.")
    parser.add_argument("goal", nargs="?", help="Operational goal or store scenario to give to the agent.")
    parser.add_argument("--auto", action="store_true", help="Let the agent suggest an online-store workflow automatically.")
    parser.add_argument("--write", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--target", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--seed", default=None, help="Optional seed for deterministic auto-brief selection.")
    parser.add_argument(
        "--category",
        default=None,
        help="Prefer an operational family for auto mode: price-research, pricing, catalog, support, operations, growth.",
    )
    parser.add_argument("--show-last", action="store_true", help="Show the last stored market-operation brief.")
    parser.add_argument("--write-last", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--approve-last", action="store_true", help="Mark the last workflow as approved.")
    parser.add_argument("--reject-last", action="store_true", help="Mark the last workflow as rejected.")
    parser.add_argument("--menu", action="store_true", help="Show the numbered operations menu.")
    parser.add_argument("--suggest", action="store_true", help="Show prompt suggestion families for store operations.")
    parser.add_argument("--family", default=None, help="Optional suggestion family for --suggest.")
    parser.add_argument("--record-product", action="store_true", help="Record a product/listing snapshot in the backend database.")
    parser.add_argument("--record-marketplace-product", action="store_true", help="Record a product by fetching it through a marketplace adapter.")
    parser.add_argument("--execute-direct", action="store_true", help="Execute direct listing evaluation through the backend.")
    parser.add_argument("--execute-marketplace", action="store_true", help="Execute marketplace listing evaluation through the backend.")
    parser.add_argument("--execute-sync", action="store_true", help="Execute seller sync through the backend.")
    parser.add_argument("--reply-buyer", action="store_true", help="Execute buyer-question reply through the backend.")
    parser.add_argument(
        "--auto-execute",
        "--autonomous",
        dest="auto_execute",
        action="store_true",
        help="Let the agent choose and run the recommended backend workflow when enough inputs are present.",
    )
    parser.add_argument("--marketplace", default="mercadolivre", help="Marketplace adapter to use during execution.")
    parser.add_argument("--listing-id", default=None, help="Listing id for direct or marketplace execution.")
    parser.add_argument("--seller-id", default=None, help="Seller id for sync execution.")
    parser.add_argument("--title", default=None, help="Listing title for direct execution or buyer reply.")
    parser.add_argument("--listing-category", default=None, help="Listing category for direct execution or buyer reply.")
    parser.add_argument("--price", type=float, default=None, help="Listing price for direct execution or buyer reply.")
    parser.add_argument("--cost", type=float, default=None, help="Listing cost for execution.")
    parser.add_argument("--available-stock", type=int, default=None, help="Available stock for direct execution or buyer reply.")
    parser.add_argument("--competitor-price", action="append", type=float, default=[], help="Competitor price. Can be used multiple times.")
    parser.add_argument("--views-last-7d", type=int, default=0)
    parser.add_argument("--sales-last-30d", type=int, default=0)
    parser.add_argument("--conversion-rate", type=float, default=0.0)
    parser.add_argument("--attribute", action="append", default=[], help="Listing attribute in key=value format. Can be used multiple times.")
    parser.add_argument("--business-goal", default="maximize_profit_and_engagement")
    parser.add_argument("--limit", type=int, default=10, help="Listing sync limit for --execute-sync.")
    parser.add_argument("--buyer-question", default=None, help="Buyer question text for --reply-buyer.")
    parser.add_argument("--tone", default="helpful", help="Reply tone for --reply-buyer.")
    parser.add_argument("--no-db", action="store_true", help="Execute without persisting to the backend database.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    agent = FirstAgent()
    executor = MarketExecutor()
    if args.approve_last and args.reject_last:
        raise SystemExit("Use only one of --approve-last or --reject-last.")
    if args.write or args.write_last or args.target:
        raise SystemExit(
            "Write mode was removed in market-agent. This branch now focuses on operating an online store, "
            "not writing generated games into entert2."
        )
    execution_flags = [
        args.record_product,
        args.record_marketplace_product,
        args.execute_direct,
        args.execute_marketplace,
        args.execute_sync,
        args.reply_buyer,
    ]
    if sum(1 for flag in execution_flags if flag) > 1:
        raise SystemExit("Use only one execution mode at a time.")
    if args.auto_execute and any(execution_flags):
        raise SystemExit("Use either --auto-execute or one explicit execution mode, not both.")
    if args.record_product:
        require_args(args, "title", "listing_category", "price", "cost", "available_stock")
        if args.no_db:
            raise SystemExit("--record-product requires database persistence, so it cannot be used with --no-db.")
        print(
            executor.record_product(
                marketplace=args.marketplace,
                listing_id=args.listing_id,
                title=args.title,
                category=args.listing_category,
                price=args.price,
                cost=args.cost,
                available_stock=args.available_stock,
                competitor_prices=args.competitor_price,
                views_last_7d=args.views_last_7d,
                sales_last_30d=args.sales_last_30d,
                conversion_rate=args.conversion_rate,
                attributes=args.attribute,
            )
        )
        return
    if args.record_marketplace_product:
        require_args(args, "listing_id", "cost")
        if args.no_db:
            raise SystemExit("--record-marketplace-product requires database persistence, so it cannot be used with --no-db.")
        print(
            executor.record_marketplace_product(
                marketplace=args.marketplace,
                listing_id=args.listing_id,
                cost=args.cost,
                competitor_prices=args.competitor_price,
                views_last_7d=args.views_last_7d,
                sales_last_30d=args.sales_last_30d,
                conversion_rate=args.conversion_rate,
            )
        )
        return
    if args.execute_direct:
        require_args(args, "title", "listing_category", "price", "cost", "available_stock")
        print(
            executor.execute_direct_listing(
                marketplace=args.marketplace,
                listing_id=args.listing_id,
                title=args.title,
                category=args.listing_category,
                price=args.price,
                cost=args.cost,
                available_stock=args.available_stock,
                competitor_prices=args.competitor_price,
                views_last_7d=args.views_last_7d,
                sales_last_30d=args.sales_last_30d,
                conversion_rate=args.conversion_rate,
                attributes=args.attribute,
                business_goal=args.business_goal,
                no_db=args.no_db,
            )
        )
        return
    if args.execute_marketplace:
        require_args(args, "listing_id", "cost")
        print(
            executor.execute_marketplace_listing(
                marketplace=args.marketplace,
                listing_id=args.listing_id,
                cost=args.cost,
                competitor_prices=args.competitor_price,
                views_last_7d=args.views_last_7d,
                sales_last_30d=args.sales_last_30d,
                conversion_rate=args.conversion_rate,
                business_goal=args.business_goal,
                no_db=args.no_db,
            )
        )
        return
    if args.execute_sync:
        require_args(args, "cost")
        print(
            executor.execute_seller_sync(
                marketplace=args.marketplace,
                seller_id=args.seller_id,
                cost=args.cost,
                limit=args.limit,
                competitor_prices=args.competitor_price,
                views_last_7d=args.views_last_7d,
                sales_last_30d=args.sales_last_30d,
                conversion_rate=args.conversion_rate,
                business_goal=args.business_goal,
                no_db=args.no_db,
            )
        )
        return
    if args.reply_buyer:
        require_args(
            args,
            "title",
            "listing_category",
            "price",
            "cost",
            "available_stock",
            "buyer_question",
        )
        print(
            executor.reply_to_buyer(
                marketplace=args.marketplace,
                listing_id=args.listing_id,
                title=args.title,
                category=args.listing_category,
                price=args.price,
                cost=args.cost,
                available_stock=args.available_stock,
                competitor_prices=args.competitor_price,
                views_last_7d=args.views_last_7d,
                sales_last_30d=args.sales_last_30d,
                conversion_rate=args.conversion_rate,
                attributes=args.attribute,
                buyer_question=args.buyer_question,
                tone=args.tone,
                no_db=args.no_db,
            )
        )
        return
    if args.menu:
        print(agent.show_menu())
        return
    if args.suggest:
        print(agent.show_suggestions(args.family))
        return
    if args.show_last:
        print(agent.show_last_generation())
        return
    if args.approve_last:
        print(agent.record_feedback("approved"))
        return
    if args.reject_last:
        print(agent.record_feedback("rejected"))
        return
    if args.auto and args.write:
        raise SystemExit("Write mode was removed in market-agent.")
    if args.auto:
        payload = agent.generate_auto(seed=args.seed, category=args.category)
    else:
        if not args.goal:
            raise SystemExit("An operational goal is required unless you use --auto.")
        payload = agent.generate(args.goal)
    print(str(payload.get("response_text", "")))

    if args.auto_execute:
        execution_plan = payload.get("execution_plan")
        if not isinstance(execution_plan, dict) or not execution_plan:
            raise SystemExit("No execution plan is available for autonomous execution.")

        business_goal = args.business_goal
        if business_goal == "maximize_profit_and_engagement":
            business_goal = str(payload.get("goal", business_goal))

        try:
            execution_output = executor.execute_from_plan(
                execution_plan=execution_plan,
                context=build_execution_context(args),
                business_goal=business_goal,
            )
        except RuntimeError as error:
            print("\nAutonomous execution:")
            print(str(error))
            return

        print("\nAutonomous execution:")
        print(execution_output)


def require_args(args: argparse.Namespace, *names: str) -> None:
    missing = [name for name in names if getattr(args, name) is None]
    if missing:
        formatted = ", ".join(f"--{name.replace('_', '-')}" for name in missing)
        raise SystemExit(f"Missing required arguments for this execution mode: {formatted}")


def build_execution_context(args: argparse.Namespace) -> dict[str, object]:
    return {
        "marketplace": args.marketplace,
        "listing_id": args.listing_id,
        "seller_id": args.seller_id,
        "title": args.title,
        "listing_category": args.listing_category,
        "price": args.price,
        "cost": args.cost,
        "available_stock": args.available_stock,
        "competitor_price": args.competitor_price,
        "views_last_7d": args.views_last_7d,
        "sales_last_30d": args.sales_last_30d,
        "conversion_rate": args.conversion_rate,
        "attribute": args.attribute,
        "limit": args.limit,
        "buyer_question": args.buyer_question,
        "tone": args.tone,
        "no_db": args.no_db,
    }


if __name__ == "__main__":
    main()
