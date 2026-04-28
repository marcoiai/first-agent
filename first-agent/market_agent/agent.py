import random
import re
from collections.abc import Iterable

from market_agent.config import get_settings
from market_agent.feedback_store import FeedbackStore
from market_agent.tools import brainstorm_next_steps, get_current_time

PROMPT_FAMILIES: dict[str, list[str]] = {
    "price-research": [
        "research the right price band for a marketplace listing before repricing",
        "compare competitor prices and define a safe market corridor for one product",
        "map floor, median, and premium price positions before changing an online listing",
    ],
    "pricing": [
        "recover margin on a listing that has views but weak conversion",
        "set a defensible price corridor for a marketplace listing with aggressive competitors",
        "decide whether to discount, bundle, or hold price on a slow-moving product",
    ],
    "catalog": [
        "rewrite a marketplace listing with stronger title, attributes, and trust signals",
        "audit a weak product page and improve title, hero image, and description priorities",
        "improve catalog quality for a listing that gets traffic but too many buyer doubts",
    ],
    "support": [
        "reduce repeated buyer questions with better replies and listing clarity",
        "build a faster buyer-support workflow for pre-sale and shipping questions",
        "turn recurring buyer objections into listing and FAQ improvements",
    ],
    "operations": [
        "prioritize which marketplace listings need attention first this week",
        "organize seller operations for stock, sync, and listing health checks",
        "audit marketplace operations to catch stock, pricing, and fulfillment risks early",
    ],
    "growth": [
        "increase store revenue through bundles, upsell logic, and better marketplace focus",
        "find the next growth moves for a marketplace catalog without destroying margin",
        "plan growth experiments for listings with traffic but uneven sales performance",
    ],
}

MENU_OPTIONS: list[tuple[str, str, str]] = [
    ("1", "price-research", "pesquisar preco"),
    ("2", "pricing", "definir estrategia de preco"),
    ("3", "catalog", "melhorar catalogo do anuncio"),
    ("4", "support", "responder comprador"),
    ("5", "operations", "operar a loja"),
    ("6", "growth", "crescer receita"),
]

FAMILY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "price-research": ("research", "repricing", "pesquisar", "comparar", "compare", "mercado", "market", "corridor", "band", "prices"),
    "pricing": ("price", "pricing", "margin", "margins", "discount", "competitor", "competitors", "conversion", "conversions"),
    "catalog": ("title", "attribute", "attributes", "catalog", "description", "listing", "photo", "photos", "seo", "clarity"),
    "support": ("buyer", "buyers", "question", "questions", "reply", "replies", "support", "chat", "message", "messages", "faq", "objection", "objections"),
    "operations": ("sync", "seller", "stock", "inventory", "ops", "operations", "fulfillment", "workflow", "prioritize", "priority", "audit", "attention", "weekly"),
    "growth": ("growth", "bundle", "bundles", "upsell", "upsells", "cross-sell", "campaign", "revenue", "gmv", "scale", "experiment", "experiments"),
}

API_FLOWS: dict[str, list[str]] = {
    "price-research": [
        "POST /operations/evaluate-marketplace-listing",
        "POST /agent/evaluate-listing",
    ],
    "pricing": [
        "POST /agent/evaluate-listing",
        "POST /operations/evaluate-direct-listing",
    ],
    "catalog": [
        "POST /agent/evaluate-listing",
        "POST /operations/evaluate-marketplace-listing",
    ],
    "support": [
        "POST /questions/reply",
    ],
    "operations": [
        "POST /operations/sync-seller-listings",
        "POST /operations/evaluate-marketplace-listing",
    ],
    "growth": [
        "POST /agent/evaluate-listing",
        "POST /operations/sync-seller-listings",
    ],
}

FAMILY_ACTIONS: dict[str, list[str]] = {
    "price-research": [
        "Collect competitor prices and separate low outliers from realistic market anchors.",
        "Map a safe floor, target band, and premium ceiling before changing the listing.",
        "Only move into a new price position after checking the resulting margin and stock pressure.",
    ],
    "pricing": [
        "Map the price floor, ideal margin, and competitor spread before changing price.",
        "Test one price move at a time and watch 24-hour conversion, not just clicks.",
        "Protect profitable listings from reactive discounting unless stock pressure is real.",
    ],
    "catalog": [
        "Tighten the title around product type, brand, and the main differentiator.",
        "Promote trust signals early: shipping, warranty, condition, and return terms.",
        "Use recurring buyer doubts to rewrite the description and attributes.",
    ],
    "support": [
        "Turn the repeated question into a reusable answer and a listing-copy improvement.",
        "Respond with clear shipping, warranty, compatibility, and stock language.",
        "Track which objections are blocking purchase so support can guide catalog fixes.",
    ],
    "operations": [
        "Rank listings by commercial risk: low stock, weak conversion, and price drift.",
        "Batch routine audits so pricing, stock, and catalog checks happen on one cadence.",
        "Sync seller listings first where traffic exists but execution quality is slipping.",
    ],
    "growth": [
        "Prioritize experiments on listings that already have attention before expanding catalog.",
        "Bundle or upsell only where margin and buyer intent justify the extra complexity.",
        "Use small controlled experiments and keep a close eye on contribution margin.",
    ],
}

FAMILY_RISKS: dict[str, list[str]] = {
    "price-research": [
        "Competitor snapshots can be stale or distorted by promotions, bundles, and low-quality sellers.",
        "Choosing a price band from bad comparables can push the listing into the wrong market position.",
    ],
    "pricing": [
        "Lowering price without a margin guardrail can raise revenue while hurting profit.",
        "Competitor price snapshots can be noisy, especially in fast-moving categories.",
    ],
    "catalog": [
        "A stronger title without matching attributes can still hurt trust and search quality.",
        "Better images alone will not fix a listing if offer terms remain unclear.",
    ],
    "support": [
        "Fast replies that are vague will still create repeated objections.",
        "If support learns something important and listing copy stays stale, the same question returns.",
    ],
    "operations": [
        "A sync workflow without prioritization can waste time on low-impact listings.",
        "Inventory or fulfillment gaps can undo good pricing and catalog decisions.",
    ],
    "growth": [
        "Growth experiments can hide margin erosion if the scorecard is only top-line sales.",
        "Bundling weak products into healthy listings can spread poor performance.",
    ],
}

FAMILY_METRICS: dict[str, list[str]] = {
    "price-research": [
        "market median price",
        "price spread between floor and premium sellers",
        "margin percent at each candidate price",
    ],
    "pricing": [
        "conversion rate",
        "gross margin percent",
        "views to sales ratio",
    ],
    "catalog": [
        "search impressions",
        "click-through rate",
        "buyer question volume",
    ],
    "support": [
        "reply time",
        "repeat-question rate",
        "question-to-order rate",
    ],
    "operations": [
        "stockout rate",
        "listings reviewed per cycle",
        "high-risk listings resolved",
    ],
    "growth": [
        "GMV",
        "contribution margin",
        "bundle or upsell attach rate",
    ],
}

FAMILY_SUMMARIES: dict[str, str] = {
    "price-research": "Treat this as a price-research problem: understand the market band first, then decide where the listing should sit.",
    "pricing": "Treat this as a pricing control problem: protect margin, then test for conversion lift with clear guardrails.",
    "catalog": "Treat this as a listing-quality problem: stronger clarity and trust signals should do the heavy lifting.",
    "support": "Treat this as a buyer-confidence problem: faster and clearer answers should also feed catalog improvements.",
    "operations": "Treat this as an operational prioritization problem: focus effort on the listings that create the biggest commercial drag.",
    "growth": "Treat this as a growth experiment problem: push for revenue gains only where economics stay healthy.",
}

EXECUTION_MODES: dict[str, dict[str, object]] = {
    "execute-direct": {
        "label": "direct listing evaluation",
        "backend_flow": "POST /operations/evaluate-direct-listing",
        "required_inputs": ["marketplace", "title", "listing_category", "price", "cost", "available_stock"],
        "optional_inputs": [
            "listing_id",
            "competitor_price",
            "views_last_7d",
            "sales_last_30d",
            "conversion_rate",
            "attribute",
            "business_goal",
            "no_db",
        ],
        "example_command": (
            "./run.sh --execute-direct --no-db "
            "--marketplace manual "
            '--title "Mouse Gamer USB" '
            '--listing-category "perifericos" '
            "--price 129.9 --cost 70 --available-stock 12"
        ),
        "best_for": "manual tests or cases where you have listing details but not a marketplace listing id",
    },
    "execute-marketplace": {
        "label": "marketplace listing evaluation",
        "backend_flow": "POST /operations/evaluate-marketplace-listing",
        "required_inputs": ["marketplace", "listing_id", "cost"],
        "optional_inputs": [
            "competitor_price",
            "views_last_7d",
            "sales_last_30d",
            "conversion_rate",
            "business_goal",
            "no_db",
        ],
        "example_command": (
            "./run.sh --execute-marketplace "
            "--marketplace mercadolivre "
            "--listing-id MLB123456 --cost 70"
        ),
        "best_for": "real listing reviews when you already know the marketplace listing id",
    },
    "execute-sync": {
        "label": "seller sync workflow",
        "backend_flow": "POST /operations/sync-seller-listings",
        "required_inputs": ["marketplace", "cost"],
        "optional_inputs": [
            "seller_id",
            "limit",
            "competitor_price",
            "views_last_7d",
            "sales_last_30d",
            "conversion_rate",
            "business_goal",
            "no_db",
        ],
        "example_command": (
            "./run.sh --execute-sync "
            "--marketplace mercadolivre --seller-id YOUR_SELLER_ID "
            "--cost 70 --limit 10"
        ),
        "best_for": "portfolio-level reviews, weekly seller operations, and prioritization across many listings",
    },
    "reply-buyer": {
        "label": "buyer reply workflow",
        "backend_flow": "POST /questions/reply",
        "required_inputs": [
            "marketplace",
            "title",
            "listing_category",
            "price",
            "cost",
            "available_stock",
            "buyer_question",
        ],
        "optional_inputs": [
            "listing_id",
            "competitor_price",
            "views_last_7d",
            "sales_last_30d",
            "conversion_rate",
            "attribute",
            "tone",
            "no_db",
        ],
        "example_command": (
            "./run.sh --reply-buyer --no-db "
            "--marketplace manual "
            '--title "Mouse Gamer USB" '
            '--listing-category "perifericos" '
            "--price 129.9 --cost 70 --available-stock 12 "
            '--buyer-question "Esse mouse funciona em notebook?" --tone helpful'
        ),
        "best_for": "buyer-question handling and support workflows that need a reply plus listing context",
    },
}

FAMILY_ALIASES = {
    "1": "price-research",
    "2": "pricing",
    "3": "catalog",
    "4": "support",
    "5": "operations",
    "6": "growth",
    "price research": "price-research",
    "price-research": "price-research",
    "price_research": "price-research",
    "pesquisar-preco": "price-research",
    "pesquisar_preco": "price-research",
    "pesquisa-preco": "price-research",
    "pesquisa_preco": "price-research",
    "research": "price-research",
    "listing": "catalog",
    "listings": "catalog",
    "catalogo": "catalog",
    "suporte": "support",
    "support": "support",
    "pricing": "pricing",
    "price": "pricing",
    "preco": "pricing",
    "precos": "pricing",
    "operations": "operations",
    "operacoes": "operations",
    "ops": "operations",
    "growth": "growth",
    "crescimento": "growth",
}

FAMILY_INFERENCE_PRIORITY: tuple[str, ...] = (
    "pricing",
    "price-research",
    "support",
    "operations",
    "growth",
    "catalog",
)

STOPWORDS = {
    "a",
    "an",
    "and",
    "for",
    "from",
    "how",
    "in",
    "into",
    "my",
    "of",
    "on",
    "online",
    "or",
    "our",
    "store",
    "the",
    "to",
    "with",
}

LISTING_LEVEL_FAMILIES = {"price-research", "pricing", "catalog"}
PORTFOLIO_SIGNALS = (
    "portfolio",
    "portfolio-level",
    "seller",
    "sellers",
    "store",
    "catalog",
    "catalogo",
    "all listings",
    "many listings",
    "weekly",
    "sync",
    "prioritize",
    "prioritise",
)
BUYER_SIGNALS = ("buyer", "buyers", "question", "questions", "reply", "replies", "support", "chat", "message")


class FirstAgent:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.client = self._build_client()
        self.feedback_store = FeedbackStore(
            self.settings.feedback_store_path,
            self.settings.last_generation_path,
        )

    def _build_client(self):
        if not self.settings.openai_api_key:
            return None
        try:
            from openai import OpenAI
        except ModuleNotFoundError:
            return None
        return OpenAI(api_key=self.settings.openai_api_key)

    def generate(self, goal: str, family_override: str | None = None) -> dict[str, object]:
        normalized_goal = goal.strip()
        family = self._normalize_family(family_override) if family_override else self._infer_family(normalized_goal)
        next_steps = brainstorm_next_steps(normalized_goal, family=family)
        brief = self._build_brief(normalized_goal, family, next_steps)
        response_text = self._format_brief(brief)
        source = "heuristic"

        if self.client is not None:
            try:
                response_text = self._model_response(brief, next_steps)
                source = "openai"
            except Exception:
                source = "heuristic"

        payload = {
            **brief,
            "source": source,
            "response_text": response_text,
            "generated_at": get_current_time(),
        }
        storage_warning = self.feedback_store.record_run(payload)
        if storage_warning:
            payload["storage_warning"] = storage_warning
            payload["response_text"] = f"{response_text}\n\nPersistence warning:\n- {storage_warning}"
        return payload

    def run(self, goal: str, family_override: str | None = None) -> str:
        payload = self.generate(goal, family_override=family_override)
        return str(payload.get("response_text", ""))

    def generate_auto(self, seed: str | None = None, category: str | None = None) -> dict[str, object]:
        family = self._pick_family(category)
        goal = self._choose_prompt(family, seed)
        return self.generate(goal, family_override=family)

    def auto_run(self, seed: str | None = None, category: str | None = None) -> str:
        payload = self.generate_auto(seed=seed, category=category)
        return str(payload.get("response_text", ""))

    def auto_run_for_category(self, category: str, seed: str | None = None) -> str:
        return self.auto_run(seed=seed, category=category)

    def record_feedback(self, outcome: str, workflow_name: str | None = None) -> str:
        target = self.feedback_store.record_feedback(outcome, workflow_name=workflow_name)
        return (
            f"Recorded {outcome} for {target.get('workflow_name') or target.get('game_name') or 'last workflow'}.\n"
            f"Family: {target.get('family') or target.get('engine_name') or 'operations'}\n"
            f"Goal: {target.get('goal') or target.get('idea') or '-'}"
        )

    def show_last_generation(self) -> str:
        last_run = self.feedback_store.get_last_run()
        if not last_run:
            return "No stored market operation brief found yet."

        lines = [
            f"Goal: {last_run.get('goal', '-')}",
            f"Workflow: {last_run.get('workflow_name', '-')}",
            f"Family: {last_run.get('family', '-')}",
            f"Source: {last_run.get('source', '-')}",
            f"Summary: {last_run.get('summary', '-')}",
        ]

        actions = last_run.get("actions") or []
        if actions:
            lines.append("Actions:")
            lines.extend(f"- {action}" for action in actions)

        risks = last_run.get("risks") or []
        if risks:
            lines.append("Risks:")
            lines.extend(f"- {risk}" for risk in risks)

        metrics = last_run.get("metrics") or []
        if metrics:
            lines.append("Metrics:")
            lines.extend(f"- {metric}" for metric in metrics)

        execution_plan = last_run.get("execution_plan") or {}
        if execution_plan:
            lines.append("Execution plan:")
            lines.extend(self._format_execution_plan_lines(execution_plan))

        api_flows = last_run.get("api_flows") or []
        if api_flows:
            lines.append("API flows:")
            lines.extend(f"- {flow}" for flow in api_flows)

        return "\n".join(lines)

    def show_suggestions(self, family: str | None = None) -> str:
        normalized_family = self._normalize_family(family) if family else None
        if family and normalized_family not in PROMPT_FAMILIES:
            available = ", ".join(self.list_suggestion_families())
            return f"No suggestion family named '{family}'. Available families: {available}"

        families = [normalized_family] if normalized_family else list(PROMPT_FAMILIES)
        lines: list[str] = []
        for family_name in families:
            lines.append(f"[{family_name}]")
            lines.extend(f"- {prompt}" for prompt in PROMPT_FAMILIES[family_name])
            lines.append("")
        return "\n".join(lines).strip()

    def show_menu(self) -> str:
        lines = ["[menu]"]
        for number, family, label in MENU_OPTIONS:
            lines.append(f"{number}. {label} ({family})")
        return "\n".join(lines)

    def list_suggestion_families(self) -> list[str]:
        return sorted(PROMPT_FAMILIES.keys())

    def _build_brief(self, goal: str, family: str, next_steps: Iterable[str]) -> dict:
        workflow_name = self._workflow_name(goal, family)
        summary = f"{FAMILY_SUMMARIES[family]} Goal: {goal}."
        execution_plan = self._build_execution_plan(goal, family)
        return {
            "goal": goal,
            "workflow_name": workflow_name,
            "family": family,
            "summary": summary,
            "actions": FAMILY_ACTIONS[family],
            "risks": FAMILY_RISKS[family],
            "metrics": FAMILY_METRICS[family],
            "api_flows": API_FLOWS[family],
            "execution_plan": execution_plan,
            "next_steps": list(next_steps),
        }

    def _format_brief(self, brief: dict) -> str:
        lines = [
            f"Workflow: {brief['workflow_name']}",
            f"Family: {brief['family']}",
            f"Summary: {brief['summary']}",
            "Priority actions:",
            *[f"- {action}" for action in brief["actions"]],
            "Risks:",
            *[f"- {risk}" for risk in brief["risks"]],
            "Metrics to watch:",
            *[f"- {metric}" for metric in brief["metrics"]],
            "Recommended API flows:",
            *[f"- {flow}" for flow in brief["api_flows"]],
            "Execution plan:",
            *self._format_execution_plan_lines(brief["execution_plan"]),
            "Next steps:",
            *[f"- {step}" for step in brief["next_steps"]],
        ]
        return "\n".join(lines)

    def _model_response(self, brief: dict, next_steps: Iterable[str]) -> str:
        response = self.client.responses.create(
            model=self.settings.openai_model,
            input=[
                {
                    "role": "system",
                    "content": (
                        "You are a marketplace operations agent for an online store. "
                        "Focus on pricing, catalog quality, buyer support, seller operations, and growth. "
                        "Do not mention game generation, Vue components, or writing into another repo. "
                        "Respond with concise sections: Summary, Priority actions, Risks, Metrics to watch, Recommended API flows."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Operational goal: {brief['goal']}\n"
                        f"Inferred family: {brief['family']}\n"
                        f"Draft summary: {brief['summary']}\n"
                        f"Draft actions: {brief['actions']}\n"
                        f"Draft risks: {brief['risks']}\n"
                        f"Draft metrics: {brief['metrics']}\n"
                        f"Available backend flows: {brief['api_flows']}\n"
                        f"Draft execution plan: {brief['execution_plan']}\n"
                        f"Practical next steps already identified: {list(next_steps)}"
                    ),
                },
            ],
        )
        output = response.output_text.strip()
        execution_lines = self._format_execution_plan_lines(brief["execution_plan"])
        if execution_lines:
            return f"{output}\nExecution plan:\n" + "\n".join(execution_lines)
        return output

    def _pick_family(self, category: str | None = None) -> str:
        if category:
            normalized = self._normalize_family(category)
            if normalized not in PROMPT_FAMILIES:
                available = ", ".join(self.list_suggestion_families())
                raise ValueError(f"Unknown category '{category}'. Available categories: {available}")
            return normalized

        feedback = self.feedback_store.get_feedback()
        family_stats = feedback.get("families", {})
        return min(
            PROMPT_FAMILIES.keys(),
            key=lambda family: (
                family_stats.get(family, {}).get("approved", 0) + family_stats.get(family, {}).get("rejected", 0),
                family_stats.get(family, {}).get("rejected", 0) - family_stats.get(family, {}).get("approved", 0),
                family,
            ),
        )

    def _choose_prompt(self, family: str, seed: str | None = None) -> str:
        prompts = PROMPT_FAMILIES[family]
        randomizer = random.Random(seed or family)
        return randomizer.choice(prompts)

    def _infer_family(self, goal: str) -> str:
        normalized_goal = goal.lower()
        direct_match = FAMILY_ALIASES.get(normalized_goal.strip())
        if direct_match:
            return direct_match

        scored: list[tuple[int, str]] = []
        for family, keywords in FAMILY_KEYWORDS.items():
            score = sum(1 for keyword in keywords if self._contains_signal(normalized_goal, keyword))
            scored.append((score, family))
        best_score = max((score for score, _family in scored), default=0)
        if best_score > 0:
            best_families = {family for score, family in scored if score == best_score}
            for family in FAMILY_INFERENCE_PRIORITY:
                if family in best_families:
                    return family
        return "operations"

    def _normalize_family(self, family: str) -> str:
        return FAMILY_ALIASES.get(family.strip().lower(), family.strip().lower())

    def _contains_signal(self, normalized_goal: str, signal: str) -> bool:
        escaped_signal = re.escape(signal.lower())
        return re.search(rf"(?<![a-z0-9]){escaped_signal}(?![a-z0-9])", normalized_goal) is not None

    def _workflow_name(self, goal: str, family: str) -> str:
        tokens = [
            token.capitalize()
            for token in re.findall(r"[A-Za-z0-9]+", goal)
            if token.lower() not in STOPWORDS
        ]
        base = "".join(tokens[:6])
        if not base:
            base = family.capitalize()
        return f"{base}Workflow"

    def _build_execution_plan(self, goal: str, family: str) -> dict[str, object]:
        primary_mode, fallback_mode = self._recommended_modes(goal, family)
        primary_details = EXECUTION_MODES[primary_mode]
        fallback_details = EXECUTION_MODES[fallback_mode] if fallback_mode else None
        return {
            "primary_mode": primary_mode,
            "primary_label": primary_details["label"],
            "primary_backend_flow": primary_details["backend_flow"],
            "required_inputs": list(primary_details["required_inputs"]),
            "optional_inputs": list(primary_details["optional_inputs"]),
            "best_for": primary_details["best_for"],
            "example_command": primary_details["example_command"],
            "fallback_mode": fallback_mode,
            "fallback_label": fallback_details["label"] if fallback_details else "",
            "fallback_backend_flow": fallback_details["backend_flow"] if fallback_details else "",
            "fallback_best_for": fallback_details["best_for"] if fallback_details else "",
            "fallback_example_command": fallback_details["example_command"] if fallback_details else "",
        }

    def _recommended_modes(self, goal: str, family: str) -> tuple[str, str | None]:
        normalized_goal = goal.lower()
        if self._contains_any_signal(normalized_goal, BUYER_SIGNALS) or family == "support":
            return "reply-buyer", "execute-direct"
        if family == "operations" or self._contains_any_signal(normalized_goal, PORTFOLIO_SIGNALS):
            return "execute-sync", "execute-marketplace"
        if family == "growth" and self._contains_any_signal(normalized_goal, PORTFOLIO_SIGNALS):
            return "execute-sync", "execute-marketplace"
        if family in LISTING_LEVEL_FAMILIES or family == "growth":
            return "execute-marketplace", "execute-direct"
        return "execute-marketplace", "execute-direct"

    def _format_execution_plan_lines(self, execution_plan: dict[str, object]) -> list[str]:
        primary_mode = str(execution_plan.get("primary_mode", "")).strip()
        if not primary_mode:
            return []

        required_inputs = execution_plan.get("required_inputs") or []
        optional_inputs = execution_plan.get("optional_inputs") or []
        lines = [
            f"- Primary mode: {execution_plan.get('primary_mode')} ({execution_plan.get('primary_label')})",
            f"- Backend flow: {execution_plan.get('primary_backend_flow')}",
            f"- Best when: {execution_plan.get('best_for')}",
            f"- Gather first: {', '.join(str(item) for item in required_inputs)}",
        ]
        if optional_inputs:
            lines.append(f"- Helpful extras: {', '.join(str(item) for item in optional_inputs)}")
        example_command = str(execution_plan.get("example_command", "")).strip()
        if example_command:
            lines.append(f"- Example command: {example_command}")

        fallback_mode = str(execution_plan.get("fallback_mode", "")).strip()
        if fallback_mode:
            lines.append(
                f"- Fallback mode: {fallback_mode} ({execution_plan.get('fallback_label')})"
            )
            lines.append(f"- Fallback best when: {execution_plan.get('fallback_best_for')}")
            fallback_command = str(execution_plan.get("fallback_example_command", "")).strip()
            if fallback_command:
                lines.append(f"- Fallback example: {fallback_command}")

        return lines

    def _contains_any_signal(self, normalized_goal: str, signals: Iterable[str]) -> bool:
        return any(self._contains_signal(normalized_goal, signal) for signal in signals)
