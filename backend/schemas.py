from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


AgentScope = Literal[
    "autonomy",
    "pricing",
    "evaluation",
    "buyer_reply",
    "marketplace_listing",
    "seller_sync",
]

AGENT_SCOPE_VALUES: tuple[str, ...] = (
    "autonomy",
    "pricing",
    "evaluation",
    "buyer_reply",
    "marketplace_listing",
    "seller_sync",
)


class ListingContext(BaseModel):
    marketplace: str = "mercadolivre"
    listing_id: str | None = None
    title: str
    category: str
    price: float = Field(gt=0)
    cost: float = Field(ge=0)
    available_stock: int = Field(ge=0)
    competitor_prices: list[float] = Field(default_factory=list)
    views_last_7d: int = Field(default=0, ge=0)
    sales_last_30d: int = Field(default=0, ge=0)
    conversion_rate: float = Field(default=0.0, ge=0.0)
    attributes: dict[str, Any] = Field(default_factory=dict)


class PricingRecommendationRequest(BaseModel):
    listing: ListingContext
    min_margin_percent: float = Field(default=10.0, ge=0.0)
    target_position: str = Field(default="competitive")


class PricingRecommendation(BaseModel):
    recommended_price: float
    expected_margin_percent: float
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: list[str]
    source: str


class ListingDecisionRequest(BaseModel):
    listing: ListingContext
    business_goal: str = "maximize_profit_and_engagement"


class ListingDecisionResponse(BaseModel):
    summary: str
    actions: list[str]
    risks: list[str]
    pricing: PricingRecommendation
    source: str


class ProductRecordRequest(BaseModel):
    listing: ListingContext


class MarketplaceProductRecordRequest(BaseModel):
    marketplace: str = "mercadolivre"
    listing_id: str
    cost: float = Field(ge=0)
    competitor_prices: list[float] = Field(default_factory=list)
    views_last_7d: int = Field(default=0, ge=0)
    sales_last_30d: int = Field(default=0, ge=0)
    conversion_rate: float = Field(default=0.0, ge=0.0)


class ProductRecordResponse(BaseModel):
    snapshot_id: str
    marketplace: str
    listing_id: str | None = None
    title: str
    category: str
    price: float
    cost: float
    available_stock: int
    source: str = "database"


class MarketplaceListingPublishRequest(BaseModel):
    marketplace: str = "mercadolivre"
    item: dict[str, Any]
    description_plain_text: str | None = None
    validate_before_publish: bool = True


class MarketplaceListingDraftRequest(BaseModel):
    marketplace: str = "mercadolivre"
    item: dict[str, Any]
    description_plain_text: str | None = None
    notes: str | None = None
    refinement_origin: str | None = None


class MarketplaceCapturedSourceItem(BaseModel):
    source_url: str
    title: str | None = None
    image_url: str | None = None
    source_page_url: str | None = None
    source_page_title: str | None = None


class MarketplaceIdeaDraftRequest(BaseModel):
    marketplace: str = "mercadolivre"
    product_idea: str = Field(min_length=2)
    price_research_marketplace: str = "aliexpress"
    price_research_query: str | None = None
    price_research_url: str | None = None
    price_research_limit: int = Field(default=8, ge=3, le=20)
    captured_source_items: list[MarketplaceCapturedSourceItem] = Field(default_factory=list)
    item: dict[str, Any] = Field(default_factory=dict)
    description_plain_text: str | None = None
    notes: str | None = None


class MarketplaceListingDraftAttributeSuggestion(BaseModel):
    name: str
    value: str


class MarketplaceListingDraftResponse(BaseModel):
    marketplace: str
    source: str
    title: str
    description_plain_text: str
    draft_item: dict[str, Any]
    suggested_attributes: list[MarketplaceListingDraftAttributeSuggestion] = Field(default_factory=list)
    rationale: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    blocking_issues: list[str] = Field(default_factory=list)
    preflight: dict[str, Any] | None = None
    conditional_preflight: dict[str, Any] | None = None
    catalog_lookup: dict[str, Any] | None = None
    gtin_decision_source: str | None = None
    gtin_analysis: dict[str, Any] | None = None


class MarketplaceIdeaPriceAnalysis(BaseModel):
    marketplace: str
    query: str
    source: str
    search_url: str | None = None
    currency_id: str | None = None
    category_id: str | None = None
    category_name: str | None = None
    sample_count: int = 0
    average_price: float | None = None
    median_price: float | None = None
    min_price: float | None = None
    max_price: float | None = None
    suggested_price: float | None = None
    example_titles: list[str] = Field(default_factory=list)
    sample_urls: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class MarketplaceIdeaDraftResponse(BaseModel):
    marketplace: str
    product_idea: str
    market_analysis: MarketplaceIdeaPriceAnalysis | None = None
    draft: MarketplaceListingDraftResponse


class MarketplaceSourceImportRequest(BaseModel):
    marketplace: str = "mercadolivre"
    source_url: str
    item: dict[str, Any] = Field(default_factory=dict)
    description_plain_text: str | None = None
    notes: str | None = None


class MarketplaceSourceImportResponse(BaseModel):
    marketplace: str
    source_url: str
    extracted: dict[str, Any]
    draft: MarketplaceListingDraftResponse


class MarketplaceListingPublishResponse(BaseModel):
    marketplace: str
    validate_only: bool
    validation_passed: bool
    validation: dict[str, Any] | None = None
    validation_error: dict[str, Any] | None = None
    listing: dict[str, Any] | None = None
    description: dict[str, Any] | None = None
    normalized_item: dict[str, Any] | None = None
    preflight: dict[str, Any] | None = None
    conditional_preflight: dict[str, Any] | None = None
    catalog_lookup: dict[str, Any] | None = None
    gtin_decision_source: str | None = None
    gtin_analysis: dict[str, Any] | None = None
    force_publish_attempted: bool = False


class BuyerQuestionRequest(BaseModel):
    listing: ListingContext
    buyer_question: str = Field(min_length=3)
    tone: str = "helpful"


class BuyerQuestionResponse(BaseModel):
    reply: str
    follow_up_actions: list[str]
    source: str


class MonitoringSnapshot(BaseModel):
    market_anchor_price: float
    competitor_min_price: float | None = None
    competitor_max_price: float | None = None
    price_gap_percent: float
    current_margin_percent: float
    stock_signal: str
    conversion_signal: str
    headline: str
    alerts: list[str]
    opportunities: list[str]


class CatalogOptimization(BaseModel):
    suggested_title: str
    title_rationale: list[str]
    description: str
    bullet_points: list[str]
    faq_updates: list[str]
    suggested_attributes: dict[str, str] = Field(default_factory=dict)
    source: str


class StrategyExperiment(BaseModel):
    name: str
    hypothesis: str
    change: str
    success_metric: str
    guardrail: str


class AutonomyAction(BaseModel):
    area: str
    status: str
    decision: str
    reason: str
    simulated: bool = False
    requires_human_review: bool = False


class HealthResponse(BaseModel):
    status: str
    database: str
    ai_enabled: bool
    openai_configured: bool
    openai_available: bool
    learning_record_count: int = 0
    latest_learning_recorded_at: str | None = None


class ListingWorkflowRequest(BaseModel):
    marketplace: str = "mercadolivre"
    listing_id: str
    cost: float = Field(ge=0)
    competitor_prices: list[float] = Field(default_factory=list)
    views_last_7d: int = Field(default=0, ge=0)
    sales_last_30d: int = Field(default=0, ge=0)
    conversion_rate: float = Field(default=0.0, ge=0.0)
    business_goal: str = "maximize_profit_and_engagement"


class ListingWorkflowResponse(BaseModel):
    listing: ListingContext
    evaluation: ListingDecisionResponse


class DirectListingWorkflowRequest(BaseModel):
    listing: ListingContext
    business_goal: str = "maximize_profit_and_engagement"


class SellerSyncRequest(BaseModel):
    marketplace: str = "mercadolivre"
    seller_id: str | None = None
    cost: float = Field(ge=0)
    competitor_prices: list[float] = Field(default_factory=list)
    views_last_7d: int = Field(default=0, ge=0)
    sales_last_30d: int = Field(default=0, ge=0)
    conversion_rate: float = Field(default=0.0, ge=0.0)
    business_goal: str = "maximize_profit_and_engagement"
    limit: int = Field(default=10, ge=1, le=100)


class SellerSyncResponse(BaseModel):
    marketplace: str
    seller_id: str | None = None
    synced_count: int
    results: list[ListingWorkflowResponse]


class MarketplaceGtinScanRequest(BaseModel):
    marketplace: str = "mercadolivre"
    seller_id: str | None = None
    listing_ids: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    captured_source_items: list[MarketplaceCapturedSourceItem] = Field(default_factory=list)
    category_id: str | None = None
    limit: int = Field(default=20, ge=1, le=100)


class MarketplaceGtinScanItem(BaseModel):
    listing_id: str | None = None
    source_url: str | None = None
    title: str
    category_id: str | None = None
    category_name: str | None = None
    category_prediction_source: str | None = None
    category_candidates: list[str] = Field(default_factory=list)
    status: Literal[
        "gtin_present",
        "try_without_gtin",
        "catalog_candidate_found",
        "real_gtin_required",
        "review_needed",
    ]
    summary: str
    recommended_action: str
    has_gtin: bool = False
    has_empty_gtin_reason: bool = False
    gtin_related_attributes: list[str] = Field(default_factory=list)
    required_attributes: list[str] = Field(default_factory=list)
    conditional_attributes: list[str] = Field(default_factory=list)
    missing_required_attributes: list[str] = Field(default_factory=list)
    missing_conditional_attributes: list[str] = Field(default_factory=list)
    hints: list[str] = Field(default_factory=list)
    conditional_preflight: dict[str, Any] | None = None
    catalog_lookup: dict[str, Any] | None = None
    gtin_decision_source: str | None = None


class MarketplaceGtinScanResponse(BaseModel):
    marketplace: str
    seller_id: str | None = None
    scanned_count: int
    results: list[MarketplaceGtinScanItem]


class MarketplaceGtinScanJobResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    created_at: datetime
    updated_at: datetime
    completed_count: int = 0
    total_count: int = 0
    result: MarketplaceGtinScanResponse | None = None
    result_preview: MarketplaceGtinScanResponse | None = None
    preview_results_omitted: int = 0
    error: Any | None = None


class AutonomyRunRequest(BaseModel):
    listing: ListingContext | None = None
    marketplace: str = "mercadolivre"
    listing_id: str | None = None
    cost: float = Field(default=0, ge=0)
    competitor_prices: list[float] = Field(default_factory=list)
    views_last_7d: int = Field(default=0, ge=0)
    sales_last_30d: int = Field(default=0, ge=0)
    conversion_rate: float = Field(default=0.0, ge=0.0)
    business_goal: str = "maximize_profit_and_engagement"
    buyer_question: str | None = None
    tone: str = "helpful"
    policy_mode: Literal["observe", "suggest", "auto"] = "suggest"
    min_margin_percent: float = Field(default=10.0, ge=0.0)
    target_position: str = "competitive"
    max_price_change_percent: float = Field(default=8.0, ge=0.0)


class AutonomyRunResponse(BaseModel):
    policy_mode: Literal["observe", "suggest", "auto"]
    summary: str
    listing: ListingContext
    monitoring: MonitoringSnapshot
    pricing: PricingRecommendation
    evaluation: ListingDecisionResponse
    buyer_reply: BuyerQuestionResponse | None = None
    catalog: CatalogOptimization
    strategy_tests: list[StrategyExperiment]
    execution_plan: list[AutonomyAction]
    warnings: list[str]
    source: str


class WebhookAckResponse(BaseModel):
    status: str
    provider: str


class AgentProfileBase(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = ""
    system_prompt: str = Field(min_length=12)
    business_goal: str = "maximize_profit_and_engagement"
    tone: str = "helpful"
    policy_mode: Literal["observe", "suggest", "auto"] = "suggest"
    min_margin_percent: float = Field(default=10.0, ge=0.0)
    target_position: str = "competitive"
    max_price_change_percent: float = Field(default=8.0, ge=0.0)
    enabled: bool = True
    active_scopes: list[AgentScope] = Field(default_factory=list)


class AgentProfileCreate(AgentProfileBase):
    is_active: bool = False


class AgentProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = None
    system_prompt: str | None = Field(default=None, min_length=12)
    business_goal: str | None = None
    tone: str | None = None
    policy_mode: Literal["observe", "suggest", "auto"] | None = None
    min_margin_percent: float | None = Field(default=None, ge=0.0)
    target_position: str | None = None
    max_price_change_percent: float | None = Field(default=None, ge=0.0)
    enabled: bool | None = None
    active_scopes: list[AgentScope] | None = None
    is_active: bool | None = None


class AgentProfileResponse(AgentProfileBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AgentProfileActivationRequest(BaseModel):
    scopes: list[AgentScope] = Field(default_factory=list)


class ListingSnapshotRecordResponse(BaseModel):
    id: str
    marketplace: str
    external_listing_id: str | None = None
    title: str
    category: str
    current_price: float
    cost: float
    available_stock: int
    created_at: datetime
    updated_at: datetime


class PricingDecisionRecordResponse(BaseModel):
    id: str
    listing_snapshot_id: str
    marketplace: str
    listing_title: str
    external_listing_id: str | None = None
    recommended_price: float
    expected_margin_percent: float
    confidence: float
    source: str
    target_position: str
    min_margin_percent: float
    created_at: datetime


class ListingEvaluationRecordResponse(BaseModel):
    id: str
    listing_snapshot_id: str
    marketplace: str
    listing_title: str
    external_listing_id: str | None = None
    business_goal: str
    summary: str
    pricing_source: str
    source: str
    created_at: datetime


class BuyerQuestionLogRecordResponse(BaseModel):
    id: str
    listing_snapshot_id: str
    marketplace: str
    listing_title: str
    external_listing_id: str | None = None
    buyer_question: str
    tone: str
    reply: str
    source: str
    created_at: datetime
