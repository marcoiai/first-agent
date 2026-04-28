from __future__ import annotations

from fastapi import HTTPException

from schemas import (
    AutonomyAction,
    AutonomyRunRequest,
    AutonomyRunResponse,
    BuyerQuestionRequest,
    CatalogOptimization,
    ListingContext,
    ListingDecisionRequest,
    ListingWorkflowRequest,
    MonitoringSnapshot,
    PricingRecommendationRequest,
    StrategyExperiment,
)
from services.agent_service import AgentService
from services.marketplace_registry import get_marketplace_adapter
from services.pricing_service import PricingService
from services.question_service import QuestionService


class AutonomyService:
    def __init__(self) -> None:
        self.pricing_service = PricingService()
        self.agent_service = AgentService()
        self.question_service = QuestionService()

    async def run(self, payload: AutonomyRunRequest) -> AutonomyRunResponse:
        listing = await self._resolve_listing(payload)
        monitoring = self._build_monitoring_snapshot(listing)
        pricing = await self.pricing_service.recommend_price(
            PricingRecommendationRequest(
                listing=listing,
                min_margin_percent=payload.min_margin_percent,
                target_position=payload.target_position,
            ),
            session=None,
        )
        evaluation = await self.agent_service.evaluate_listing(
            ListingDecisionRequest(
                listing=listing,
                business_goal=payload.business_goal,
            ),
            session=None,
            precomputed_pricing=pricing,
        )

        buyer_reply = None
        if payload.buyer_question and payload.buyer_question.strip():
            buyer_reply = await self.question_service.answer_buyer(
                BuyerQuestionRequest(
                    listing=listing,
                    buyer_question=payload.buyer_question.strip(),
                    tone=payload.tone,
                ),
                session=None,
            )

        catalog = self._build_catalog_optimization(listing, monitoring, pricing)
        strategy_tests = self._build_strategy_tests(
            listing=listing,
            monitoring=monitoring,
            recommended_price=pricing.recommended_price,
            max_price_change_percent=payload.max_price_change_percent,
        )
        execution_plan = self._build_execution_plan(
            policy_mode=payload.policy_mode,
            listing=listing,
            monitoring=monitoring,
            recommended_price=pricing.recommended_price,
            buyer_reply_present=buyer_reply is not None,
            catalog=catalog,
        )
        warnings = self._build_warnings(payload, listing, monitoring, buyer_reply is not None)
        summary = self._build_summary(
            listing=listing,
            monitoring=monitoring,
            recommended_price=pricing.recommended_price,
            policy_mode=payload.policy_mode,
        )

        return AutonomyRunResponse(
            policy_mode=payload.policy_mode,
            summary=summary,
            listing=listing,
            monitoring=monitoring,
            pricing=pricing,
            evaluation=evaluation,
            buyer_reply=buyer_reply,
            catalog=catalog,
            strategy_tests=strategy_tests,
            execution_plan=execution_plan,
            warnings=warnings,
            source="autonomy-service",
        )

    async def _resolve_listing(self, payload: AutonomyRunRequest) -> ListingContext:
        if payload.listing is not None:
            listing = payload.listing
            updates: dict[str, object] = {}
            if payload.competitor_prices and not listing.competitor_prices:
                updates["competitor_prices"] = payload.competitor_prices
            if payload.views_last_7d and listing.views_last_7d == 0:
                updates["views_last_7d"] = payload.views_last_7d
            if payload.sales_last_30d and listing.sales_last_30d == 0:
                updates["sales_last_30d"] = payload.sales_last_30d
            if payload.conversion_rate and listing.conversion_rate == 0:
                updates["conversion_rate"] = payload.conversion_rate
            return listing.model_copy(update=updates) if updates else listing

        if not payload.listing_id:
            raise HTTPException(
                status_code=400,
                detail="Provide either 'listing' for a direct run or 'listing_id' for a marketplace-backed run.",
            )

        try:
            adapter = get_marketplace_adapter(payload.marketplace)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            item = await adapter.get_listing(payload.listing_id)
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc

        return adapter.to_listing_context(
            item,
            ListingWorkflowRequest(
                marketplace=payload.marketplace,
                listing_id=payload.listing_id,
                cost=payload.cost,
                competitor_prices=payload.competitor_prices,
                views_last_7d=payload.views_last_7d,
                sales_last_30d=payload.sales_last_30d,
                conversion_rate=payload.conversion_rate,
                business_goal=payload.business_goal,
            ),
        )

    def _build_monitoring_snapshot(self, listing: ListingContext) -> MonitoringSnapshot:
        market_anchor = (
            sum(listing.competitor_prices) / len(listing.competitor_prices)
            if listing.competitor_prices
            else listing.price
        )
        price_gap = ((listing.price - market_anchor) / market_anchor * 100) if market_anchor else 0.0
        current_margin = ((listing.price - listing.cost) / listing.price * 100) if listing.price else 0.0

        if listing.available_stock <= 3:
            stock_signal = "low"
        elif listing.available_stock >= 20:
            stock_signal = "high"
        else:
            stock_signal = "balanced"

        if listing.conversion_rate >= 0.05:
            conversion_signal = "strong"
        elif listing.conversion_rate >= 0.02:
            conversion_signal = "stable"
        elif listing.views_last_7d >= 100:
            conversion_signal = "weak"
        else:
            conversion_signal = "insufficient-data"

        alerts: list[str] = []
        opportunities: list[str] = []

        if listing.competitor_prices and price_gap > 5:
            alerts.append("Current price is materially above the observed competitor anchor.")
        if listing.competitor_prices and price_gap < -8 and current_margin < 15:
            alerts.append("Listing appears underpriced relative to the market while margin is already tight.")
        if listing.views_last_7d >= 100 and listing.conversion_rate < 0.02:
            alerts.append("Traffic is present, but conversion is weak enough to justify copy and offer tests.")
        if listing.available_stock >= 20 and listing.sales_last_30d <= 2:
            alerts.append("Stock is building faster than sell-through.")

        if stock_signal == "low" and current_margin > 18:
            opportunities.append("Low stock and healthy margin support a controlled price increase test.")
        if stock_signal == "high" and listing.sales_last_30d <= 2:
            opportunities.append("High stock suggests stronger offer framing or a sharper price position.")
        if not listing.competitor_prices:
            opportunities.append("No competitor data was provided, so the agent is anchoring from current listing economics.")
        else:
            opportunities.append("Competitor range is available, so repricing can stay inside a defended band.")

        if conversion_signal in {"weak", "insufficient-data"}:
            headline = "Protect margin, improve conversion signals, and watch the next 24-hour response."
        elif price_gap > 0:
            headline = "The listing can likely win more demand with a tighter price posture."
        else:
            headline = "The listing is positioned competitively; focus on trust signals and controlled experiments."

        return MonitoringSnapshot(
            market_anchor_price=round(market_anchor, 2),
            competitor_min_price=round(min(listing.competitor_prices), 2)
            if listing.competitor_prices
            else None,
            competitor_max_price=round(max(listing.competitor_prices), 2)
            if listing.competitor_prices
            else None,
            price_gap_percent=round(price_gap, 2),
            current_margin_percent=round(current_margin, 2),
            stock_signal=stock_signal,
            conversion_signal=conversion_signal,
            headline=headline,
            alerts=alerts,
            opportunities=opportunities,
        )

    def _build_catalog_optimization(
        self,
        listing: ListingContext,
        monitoring: MonitoringSnapshot,
        pricing,
    ) -> CatalogOptimization:
        brand = self._attribute_value(listing, "brand", "marca", "manufacturer", "fabricante")
        color = self._attribute_value(listing, "color", "cor")
        condition = self._attribute_value(listing, "condition", "condicao")
        warranty = self._attribute_value(listing, "warranty", "garantia")

        title_parts = [listing.title.strip()]
        for extra in [brand, color]:
            if extra and extra.lower() not in listing.title.lower():
                title_parts.append(str(extra))
        suggested_title = " | ".join(part for part in title_parts if part)[:120].rstrip(" |")

        bullet_points = [
            f"Positioned around {pricing.recommended_price:.2f} to stay competitive without breaking the margin floor.",
            f"Category fit: {listing.category}. Lead the first lines with the strongest differentiator and purchase confidence.",
            "State shipping speed, warranty, compatibility, and return expectations clearly in the first description block.",
        ]
        if color:
            bullet_points.append(f"Call out color or variation early so searchers immediately confirm the option: {color}.")
        if brand:
            bullet_points.append(f"Reinforce brand trust in the title and first bullet: {brand}.")

        faq_updates = [
            "Does it work with notebook/desktop or the main compatibility scenario for this listing?",
            "What ships in the box and how fast can it be dispatched?",
            "What warranty or return support does the buyer receive after purchase?",
        ]
        if warranty:
            faq_updates.append(f"Repeat the concrete warranty promise in FAQ form: {warranty}.")

        description = "\n".join(
            [
                f"{suggested_title}",
                "",
                "Why buyers should choose this listing:",
                f"- Market posture: {monitoring.headline}",
                f"- Suggested price zone: {pricing.recommended_price:.2f}",
                "- Emphasize trust signals such as warranty, shipping, compatibility, and after-sales support.",
                "- Remove ambiguity from the first screen so visitors can buy without asking basic questions first.",
            ]
        )

        title_rationale = [
            "Preserve the existing listing recognition while adding missing searchable differentiators.",
            "Move brand and variant clues closer to the top so searchers can self-qualify faster.",
            "Keep the title focused on conversion, not generic adjectives.",
        ]

        suggested_attributes = {}
        if brand:
            suggested_attributes["brand"] = str(brand)
        if color:
            suggested_attributes["color"] = str(color)
        if condition:
            suggested_attributes["condition"] = str(condition)
        if warranty:
            suggested_attributes["warranty"] = str(warranty)

        return CatalogOptimization(
            suggested_title=suggested_title or listing.title,
            title_rationale=title_rationale,
            description=description,
            bullet_points=bullet_points,
            faq_updates=faq_updates,
            suggested_attributes=suggested_attributes,
            source="heuristic",
        )

    def _build_strategy_tests(
        self,
        *,
        listing: ListingContext,
        monitoring: MonitoringSnapshot,
        recommended_price: float,
        max_price_change_percent: float,
    ) -> list[StrategyExperiment]:
        price_delta_cap = listing.price * (max_price_change_percent / 100)
        controlled_price = recommended_price
        if price_delta_cap > 0:
            controlled_price = max(
                listing.price - price_delta_cap,
                min(listing.price + price_delta_cap, recommended_price),
            )

        experiments = [
            StrategyExperiment(
                name="Controlled repricing window",
                hypothesis="A smaller move toward the recommended price will improve conversion without destabilizing margin.",
                change=(
                    f"Test a price near {controlled_price:.2f} for 24 hours, then compare conversion and gross margin "
                    f"against the current price of {listing.price:.2f}."
                ),
                success_metric="Higher conversion rate with no more than 2 points of margin loss.",
                guardrail="Rollback if margin drops below the minimum target or conversion does not improve in 24 hours.",
            ),
            StrategyExperiment(
                name="Trust-first copy refresh",
                hypothesis="Fewer buyer doubts on the first screen will reduce pre-sale questions and lift conversion.",
                change="Rewrite the first title and description block around compatibility, shipping, warranty, and what is included.",
                success_metric="Fewer repetitive questions and a measurable lift in add-to-cart or conversion rate.",
                guardrail="Keep core product claims unchanged unless they can be verified from catalog data.",
            ),
            StrategyExperiment(
                name="Offer framing test",
                hypothesis="A sharper offer presentation can increase click-through even before a deeper price move is needed.",
                change=(
                    "Test one stronger hook such as bundle value, dispatch speed, or a clearer guarantee message in the hero area."
                ),
                success_metric="Improved CTR or conversion with stable return and complaint rates.",
                guardrail="Avoid stacking too many changes at once so the winning driver remains measurable.",
            ),
        ]

        if monitoring.stock_signal == "low":
            experiments[0] = StrategyExperiment(
                name="Low-stock margin defense",
                hypothesis="Low stock justifies a moderate price increase without materially hurting demand.",
                change=(
                    f"Test a measured price increase toward {controlled_price:.2f} and monitor order velocity for 24 hours."
                ),
                success_metric="Margin lift with stable sales velocity.",
                guardrail="Stop the test if daily order rate falls sharply after the increase.",
            )

        return experiments

    def _build_execution_plan(
        self,
        *,
        policy_mode: str,
        listing: ListingContext,
        monitoring: MonitoringSnapshot,
        recommended_price: float,
        buyer_reply_present: bool,
        catalog: CatalogOptimization,
    ) -> list[AutonomyAction]:
        observed_status = {
            "observe": "observed",
            "suggest": "proposed",
            "auto": "simulated-auto",
        }[policy_mode]
        simulated = policy_mode == "auto"

        plan = [
            AutonomyAction(
                area="competitor_monitoring",
                status=observed_status,
                decision=(
                    f"Track market anchor near {monitoring.market_anchor_price:.2f} and current gap at {monitoring.price_gap_percent:.2f}%."
                ),
                reason="This creates the reference line for repricing and experiment selection.",
                simulated=False,
                requires_human_review=False,
            ),
            AutonomyAction(
                area="repricing",
                status=observed_status,
                decision=(
                    f"Move price from {listing.price:.2f} toward {recommended_price:.2f} within configured guardrails."
                ),
                reason="Price is the fastest controllable lever when the market anchor and current margin diverge.",
                simulated=simulated,
                requires_human_review=policy_mode != "auto",
            ),
            AutonomyAction(
                area="catalog_optimization",
                status=observed_status,
                decision=f"Refresh title toward '{catalog.suggested_title}'.",
                reason="Clearer search relevance and trust signals should reduce buyer hesitation.",
                simulated=simulated,
                requires_human_review=True,
            ),
            AutonomyAction(
                area="strategy_testing",
                status=observed_status,
                decision="Run the controlled repricing and copy tests as a staged sequence.",
                reason="Separating changes keeps attribution cleaner and reduces operational risk.",
                simulated=simulated,
                requires_human_review=policy_mode == "observe",
            ),
        ]

        if buyer_reply_present:
            plan.append(
                AutonomyAction(
                    area="buyer_reply",
                    status=observed_status,
                    decision="Send the prepared reply to the buyer conversation.",
                    reason="Fast response helps conversion and reveals missing FAQ topics for the listing.",
                    simulated=simulated,
                    requires_human_review=policy_mode != "auto",
                )
            )
        else:
            plan.append(
                AutonomyAction(
                    area="buyer_reply",
                    status="skipped",
                    decision="No buyer question was provided, so reply automation is idle for this run.",
                    reason="The buyer reply lane activates only when a concrete customer question is included.",
                    simulated=False,
                    requires_human_review=False,
                )
            )

        return plan

    def _build_warnings(
        self,
        payload: AutonomyRunRequest,
        listing: ListingContext,
        monitoring: MonitoringSnapshot,
        buyer_reply_present: bool,
    ) -> list[str]:
        warnings: list[str] = []
        if payload.policy_mode == "auto":
            warnings.append(
                "Auto mode is currently simulated. The agent prepares actions, but marketplace write APIs are not implemented yet."
            )
        if not listing.competitor_prices:
            warnings.append(
                "No competitor price list was supplied, so market monitoring is anchored to the current listing economics."
            )
        if monitoring.conversion_signal == "insufficient-data":
            warnings.append(
                "Conversion data is thin. Treat copy and pricing changes as small experiments, not final policy."
            )
        if not buyer_reply_present:
            warnings.append(
                "Buyer reply automation was skipped because this run did not include a buyer question."
            )
        return warnings

    def _build_summary(
        self,
        *,
        listing: ListingContext,
        monitoring: MonitoringSnapshot,
        recommended_price: float,
        policy_mode: str,
    ) -> str:
        return (
            f"The autonomy run for '{listing.title}' is in {policy_mode} mode. "
            f"Current price is {listing.price:.2f}, recommended price is {recommended_price:.2f}, "
            f"and the market posture is '{monitoring.headline}'"
        )

    def _attribute_value(self, listing: ListingContext, *keys: str) -> str | None:
        normalized = {str(key).lower(): value for key, value in listing.attributes.items()}
        for key in keys:
            value = normalized.get(key.lower())
            if value not in (None, "", [], {}):
                return str(value)
        return None
