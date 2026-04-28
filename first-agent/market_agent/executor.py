from __future__ import annotations

import subprocess
from pathlib import Path

from market_agent.config import get_settings

REQUIRED_INPUTS_BY_MODE: dict[str, tuple[str, ...]] = {
    "execute-direct": (
        "marketplace",
        "title",
        "listing_category",
        "price",
        "cost",
        "available_stock",
    ),
    "execute-marketplace": (
        "marketplace",
        "listing_id",
        "cost",
    ),
    "execute-sync": (
        "marketplace",
        "cost",
    ),
    "reply-buyer": (
        "marketplace",
        "title",
        "listing_category",
        "price",
        "cost",
        "available_stock",
        "buyer_question",
    ),
}


class MarketExecutor:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.backend_root = Path(self.settings.backend_path)
        self.backend_python = Path(self.settings.backend_python_path)

    def execute_direct_listing(
        self,
        *,
        marketplace: str,
        listing_id: str | None,
        title: str,
        category: str,
        price: float,
        cost: float,
        available_stock: int,
        competitor_prices: list[float],
        views_last_7d: int,
        sales_last_30d: int,
        conversion_rate: float,
        attributes: list[str],
        business_goal: str,
        no_db: bool,
    ) -> str:
        args = [
            "--marketplace",
            marketplace,
            "--title",
            title,
            "--category",
            category,
            "--price",
            str(price),
            "--cost",
            str(cost),
            "--available-stock",
            str(available_stock),
            "--views-last-7d",
            str(views_last_7d),
            "--sales-last-30d",
            str(sales_last_30d),
            "--conversion-rate",
            str(conversion_rate),
            "--business-goal",
            business_goal,
        ]
        if listing_id:
            args.extend(["--listing-id", listing_id])
        if no_db:
            args.append("--no-db")
        self._extend_repeated(args, "--competitor-price", competitor_prices)
        self._extend_repeated(args, "--attribute", attributes)
        return self._run_backend_script("run_direct_operator.py", args)

    def execute_marketplace_listing(
        self,
        *,
        marketplace: str,
        listing_id: str,
        cost: float,
        competitor_prices: list[float],
        views_last_7d: int,
        sales_last_30d: int,
        conversion_rate: float,
        business_goal: str,
        no_db: bool,
    ) -> str:
        args = [
            "--marketplace",
            marketplace,
            "--listing-id",
            listing_id,
            "--cost",
            str(cost),
            "--views-last-7d",
            str(views_last_7d),
            "--sales-last-30d",
            str(sales_last_30d),
            "--conversion-rate",
            str(conversion_rate),
            "--business-goal",
            business_goal,
        ]
        if no_db:
            args.append("--no-db")
        self._extend_repeated(args, "--competitor-price", competitor_prices)
        return self._run_backend_script("run_operator.py", args)

    def execute_seller_sync(
        self,
        *,
        marketplace: str,
        seller_id: str | None,
        cost: float,
        limit: int,
        competitor_prices: list[float],
        views_last_7d: int,
        sales_last_30d: int,
        conversion_rate: float,
        business_goal: str,
        no_db: bool,
    ) -> str:
        args = [
            "--marketplace",
            marketplace,
            "--cost",
            str(cost),
            "--limit",
            str(limit),
            "--views-last-7d",
            str(views_last_7d),
            "--sales-last-30d",
            str(sales_last_30d),
            "--conversion-rate",
            str(conversion_rate),
            "--business-goal",
            business_goal,
        ]
        if seller_id:
            args.extend(["--seller-id", seller_id])
        if no_db:
            args.append("--no-db")
        self._extend_repeated(args, "--competitor-price", competitor_prices)
        return self._run_backend_script("run_seller_sync.py", args)

    def reply_to_buyer(
        self,
        *,
        marketplace: str,
        listing_id: str | None,
        title: str,
        category: str,
        price: float,
        cost: float,
        available_stock: int,
        competitor_prices: list[float],
        views_last_7d: int,
        sales_last_30d: int,
        conversion_rate: float,
        attributes: list[str],
        buyer_question: str,
        tone: str,
        no_db: bool,
    ) -> str:
        args = [
            "--marketplace",
            marketplace,
            "--title",
            title,
            "--category",
            category,
            "--price",
            str(price),
            "--cost",
            str(cost),
            "--available-stock",
            str(available_stock),
            "--views-last-7d",
            str(views_last_7d),
            "--sales-last-30d",
            str(sales_last_30d),
            "--conversion-rate",
            str(conversion_rate),
            "--buyer-question",
            buyer_question,
            "--tone",
            tone,
        ]
        if listing_id:
            args.extend(["--listing-id", listing_id])
        if no_db:
            args.append("--no-db")
        self._extend_repeated(args, "--competitor-price", competitor_prices)
        self._extend_repeated(args, "--attribute", attributes)
        return self._run_backend_script("run_buyer_reply.py", args)

    def record_product(
        self,
        *,
        marketplace: str,
        listing_id: str | None,
        title: str,
        category: str,
        price: float,
        cost: float,
        available_stock: int,
        competitor_prices: list[float],
        views_last_7d: int,
        sales_last_30d: int,
        conversion_rate: float,
        attributes: list[str],
    ) -> str:
        args = [
            "--marketplace",
            marketplace,
            "--title",
            title,
            "--category",
            category,
            "--price",
            str(price),
            "--cost",
            str(cost),
            "--available-stock",
            str(available_stock),
            "--views-last-7d",
            str(views_last_7d),
            "--sales-last-30d",
            str(sales_last_30d),
            "--conversion-rate",
            str(conversion_rate),
        ]
        if listing_id:
            args.extend(["--listing-id", listing_id])
        self._extend_repeated(args, "--competitor-price", competitor_prices)
        self._extend_repeated(args, "--attribute", attributes)
        return self._run_backend_script("run_record_product.py", args)

    def record_marketplace_product(
        self,
        *,
        marketplace: str,
        listing_id: str,
        cost: float,
        competitor_prices: list[float],
        views_last_7d: int,
        sales_last_30d: int,
        conversion_rate: float,
    ) -> str:
        args = [
            "--marketplace",
            marketplace,
            "--listing-id",
            listing_id,
            "--cost",
            str(cost),
            "--views-last-7d",
            str(views_last_7d),
            "--sales-last-30d",
            str(sales_last_30d),
            "--conversion-rate",
            str(conversion_rate),
        ]
        self._extend_repeated(args, "--competitor-price", competitor_prices)
        return self._run_backend_script("run_record_marketplace_product.py", args)

    def execute_from_plan(
        self,
        *,
        execution_plan: dict[str, object],
        context: dict[str, object],
        business_goal: str,
    ) -> str:
        attempted_modes: list[tuple[str, list[str]]] = []
        for mode in (
            str(execution_plan.get("primary_mode", "")).strip(),
            str(execution_plan.get("fallback_mode", "")).strip(),
        ):
            if not mode:
                continue

            missing = self._missing_required_inputs(mode, context)
            if missing:
                attempted_modes.append((mode, missing))
                continue

            return self._execute_mode(mode, context=context, business_goal=business_goal)

        message_lines = ["Autonomous execution is blocked by missing inputs."]
        if attempted_modes:
            for mode, missing in attempted_modes:
                message_lines.append(f"- {mode}: missing {', '.join(missing)}")
        example_command = str(execution_plan.get("example_command", "")).strip()
        if example_command:
            message_lines.append(f"- Primary example: {example_command}")
        fallback_example = str(execution_plan.get("fallback_example_command", "")).strip()
        if fallback_example:
            message_lines.append(f"- Fallback example: {fallback_example}")
        raise RuntimeError("\n".join(message_lines))

    def _execute_mode(
        self,
        mode: str,
        *,
        context: dict[str, object],
        business_goal: str,
    ) -> str:
        if mode == "execute-direct":
            return self.execute_direct_listing(
                marketplace=str(context["marketplace"]),
                listing_id=self._optional_str(context.get("listing_id")),
                title=str(context["title"]),
                category=str(context["listing_category"]),
                price=float(context["price"]),
                cost=float(context["cost"]),
                available_stock=int(context["available_stock"]),
                competitor_prices=self._float_list(context.get("competitor_price")),
                views_last_7d=int(context.get("views_last_7d", 0) or 0),
                sales_last_30d=int(context.get("sales_last_30d", 0) or 0),
                conversion_rate=float(context.get("conversion_rate", 0.0) or 0.0),
                attributes=self._string_list(context.get("attribute")),
                business_goal=business_goal,
                no_db=bool(context.get("no_db", False)),
            )
        if mode == "execute-marketplace":
            return self.execute_marketplace_listing(
                marketplace=str(context["marketplace"]),
                listing_id=str(context["listing_id"]),
                cost=float(context["cost"]),
                competitor_prices=self._float_list(context.get("competitor_price")),
                views_last_7d=int(context.get("views_last_7d", 0) or 0),
                sales_last_30d=int(context.get("sales_last_30d", 0) or 0),
                conversion_rate=float(context.get("conversion_rate", 0.0) or 0.0),
                business_goal=business_goal,
                no_db=bool(context.get("no_db", False)),
            )
        if mode == "execute-sync":
            return self.execute_seller_sync(
                marketplace=str(context["marketplace"]),
                seller_id=self._optional_str(context.get("seller_id")),
                cost=float(context["cost"]),
                limit=int(context.get("limit", 10) or 10),
                competitor_prices=self._float_list(context.get("competitor_price")),
                views_last_7d=int(context.get("views_last_7d", 0) or 0),
                sales_last_30d=int(context.get("sales_last_30d", 0) or 0),
                conversion_rate=float(context.get("conversion_rate", 0.0) or 0.0),
                business_goal=business_goal,
                no_db=bool(context.get("no_db", False)),
            )
        if mode == "reply-buyer":
            return self.reply_to_buyer(
                marketplace=str(context["marketplace"]),
                listing_id=self._optional_str(context.get("listing_id")),
                title=str(context["title"]),
                category=str(context["listing_category"]),
                price=float(context["price"]),
                cost=float(context["cost"]),
                available_stock=int(context["available_stock"]),
                competitor_prices=self._float_list(context.get("competitor_price")),
                views_last_7d=int(context.get("views_last_7d", 0) or 0),
                sales_last_30d=int(context.get("sales_last_30d", 0) or 0),
                conversion_rate=float(context.get("conversion_rate", 0.0) or 0.0),
                attributes=self._string_list(context.get("attribute")),
                buyer_question=str(context["buyer_question"]),
                tone=self._optional_str(context.get("tone")) or "helpful",
                no_db=bool(context.get("no_db", False)),
            )
        raise RuntimeError(f"Unsupported autonomous execution mode: {mode}")

    def _run_backend_script(self, script_name: str, args: list[str]) -> str:
        if not self.backend_python.exists():
            raise RuntimeError(f"Backend Python not found at {self.backend_python}")

        script_path = self.backend_root / script_name
        if not script_path.exists():
            raise RuntimeError(f"Backend script not found: {script_path}")

        process = subprocess.run(
            [str(self.backend_python), str(script_path), *args],
            cwd=str(self.backend_root),
            capture_output=True,
            text=True,
        )
        if process.returncode != 0:
            stderr = process.stderr.strip() or "Unknown backend execution error."
            if "connection to server at" in stderr or "OperationalError" in stderr:
                raise RuntimeError(
                    "Backend execution reached the service layer, but the database connection failed. "
                    "Run again with --no-db if you only want the operational result without persistence."
                )
            raise RuntimeError(stderr)
        return process.stdout.strip()

    def _extend_repeated(self, args: list[str], flag: str, values: list[object]) -> None:
        for value in values:
            args.extend([flag, str(value)])

    def _missing_required_inputs(self, mode: str, context: dict[str, object]) -> list[str]:
        missing: list[str] = []
        for field in REQUIRED_INPUTS_BY_MODE.get(mode, ()):
            value = context.get(field)
            if value is None:
                missing.append(field)
                continue
            if isinstance(value, str) and not value.strip():
                missing.append(field)
        return missing

    def _optional_str(self, value: object) -> str | None:
        if value is None:
            return None
        normalized = str(value).strip()
        return normalized or None

    def _float_list(self, value: object) -> list[float]:
        if not value:
            return []
        return [float(item) for item in value if item is not None]

    def _string_list(self, value: object) -> list[str]:
        if not value:
            return []
        return [str(item) for item in value if str(item).strip()]
