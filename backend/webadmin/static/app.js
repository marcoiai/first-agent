const resultConsole = document.getElementById("resultConsole");
const resultMeta = document.getElementById("resultMeta");
const resultSummary = document.getElementById("resultSummary");
const refreshHealthButton = document.getElementById("refreshHealthButton");
const loadDemoButton = document.getElementById("loadDemoButton");
const toggleJsonButton = document.getElementById("toggleJsonButton");
const copyResponseButton = document.getElementById("copyResponseButton");
const clearResponseButton = document.getElementById("clearResponseButton");
const connectMeliButton = document.getElementById("connectMeliButton");
const refreshMeliAuthButton = document.getElementById("refreshMeliAuthButton");
const refreshShopeeAuthButton = document.getElementById("refreshShopeeAuthButton");
const newAgentButton = document.getElementById("newAgentButton");
const refreshAgentsButton = document.getElementById("refreshAgentsButton");
const saveAgentButton = document.getElementById("saveAgentButton");
const applyAgentDefaultsButton = document.getElementById("applyAgentDefaultsButton");
const activateAgentButton = document.getElementById("activateAgentButton");
const deleteAgentButton = document.getElementById("deleteAgentButton");
const pageLinks = Array.from(document.querySelectorAll(".sideRailNav a[data-page]"));
const adminPages = Array.from(document.querySelectorAll(".adminPage"));
const refreshSnapshotsButton = document.getElementById("refreshSnapshotsButton");
const refreshPricingButton = document.getElementById("refreshPricingButton");
const refreshEvaluationsButton = document.getElementById("refreshEvaluationsButton");
const refreshBuyerRepliesButton = document.getElementById("refreshBuyerRepliesButton");
const captureBookmarkletLink = document.getElementById("captureBookmarkletLink");
const copyCaptureBookmarkletButton = document.getElementById("copyCaptureBookmarkletButton");
const clearCapturedProductsButton = document.getElementById("clearCapturedProductsButton");
const captureMeta = document.getElementById("captureMeta");
const capturePreview = document.getElementById("capturePreview");
const captureListenerStatus = document.getElementById("captureListenerStatus");
const captureListenerDetail = document.getElementById("captureListenerDetail");
const marketplaceDraftRefinementStatus = document.getElementById("marketplaceDraftRefinementStatus");
const marketplaceDraftRefinementDetail = document.getElementById("marketplaceDraftRefinementDetail");
const marketplacePublishHint = document.getElementById("marketplacePublishHint");

const manualListingForm = document.getElementById("manualListingForm");
const marketplaceListingForm = document.getElementById("marketplaceListingForm");
const marketplacePublishForm = document.getElementById("marketplacePublishForm");
const sellerSyncForm = document.getElementById("sellerSyncForm");
const gtinScanForm = document.getElementById("gtinScanForm");
const autonomyForm = document.getElementById("autonomyForm");
const quickAutonomyForm = document.getElementById("quickAutonomyForm");
const agentProfileForm = document.getElementById("agentProfileForm");
const agentProfileMeta = document.getElementById("agentProfileMeta");
const agentList = document.getElementById("agentList");
const snapshotsMeta = document.getElementById("snapshotsMeta");
const pricingMeta = document.getElementById("pricingMeta");
const evaluationsMeta = document.getElementById("evaluationsMeta");
const buyerRepliesMeta = document.getElementById("buyerRepliesMeta");
const snapshotsTableBody = document.getElementById("snapshotsTableBody");
const pricingTableBody = document.getElementById("pricingTableBody");
const evaluationsTableBody = document.getElementById("evaluationsTableBody");
const buyerRepliesTableBody = document.getElementById("buyerRepliesTableBody");
const meliAuthMeta = document.getElementById("meliAuthMeta");
const meliRedirectMeta = document.getElementById("meliRedirectMeta");
const shopeeAuthMeta = document.getElementById("shopeeAuthMeta");
const shopeeRedirectMeta = document.getElementById("shopeeRedirectMeta");

let lastRenderedText = "No response yet.";
let lastResultPayload = "No response yet.";
let resultJsonVisible = false;
let agentProfiles = [];
let selectedAgentId = null;
let capturedSourceItems = [];
let capturedSourceContext = null;
const validPageIds = new Set(adminPages.map((page) => page.dataset.page));
const CAPTURE_WINDOW_NAME_PREFIX = "ml-agent-capture:";
const CAPTURE_SESSION_STORAGE_KEY = "ml-agent-browser-capture";
const CAPTURE_MESSAGE_KIND = "ml-agent-browser-capture";
const CAPTURE_ACK_MESSAGE_KIND = "ml-agent-browser-capture-ack";
const MARKETPLACE_DRAFT_SESSION_STORAGE_KEY = "ml-agent-marketplace-draft";
const AGENT_SCOPE_OPTIONS = [
  { value: "autonomy", label: "Autonomy" },
  { value: "pricing", label: "Pricing" },
  { value: "evaluation", label: "Evaluation" },
  { value: "buyer_reply", label: "Buyer Reply" },
  { value: "marketplace_listing", label: "Marketplace Listing" },
  { value: "seller_sync", label: "Seller Sync" },
];
const MARKETPLACE_IMPORT_TRACKED_FIELDS = [
  "item_payload",
  "description_plain_text",
  "notes",
];
const PUBLISH_IMPLEMENTED_MARKETPLACES = new Set(["mercadolivre"]);

const DEFAULT_AGENT_SYSTEM_PROMPT =
  "You are an autonomous marketplace operations agent. Protect contribution margin, improve conversion, keep buyer communication helpful, and prefer reversible changes.";

const recordTableConfigs = {
  snapshots: {
    url: "/records/snapshots",
    button: refreshSnapshotsButton,
    meta: snapshotsMeta,
    body: snapshotsTableBody,
    emptyMessage: "No listing snapshots yet.",
    columns: 8,
  },
  pricing: {
    url: "/records/pricing-decisions",
    button: refreshPricingButton,
    meta: pricingMeta,
    body: pricingTableBody,
    emptyMessage: "No pricing decisions yet.",
    columns: 8,
  },
  evaluations: {
    url: "/records/evaluations",
    button: refreshEvaluationsButton,
    meta: evaluationsMeta,
    body: evaluationsTableBody,
    emptyMessage: "No listing evaluations yet.",
    columns: 7,
  },
  buyerReplies: {
    url: "/records/buyer-question-logs",
    button: refreshBuyerRepliesButton,
    meta: buyerRepliesMeta,
    body: buyerRepliesTableBody,
    emptyMessage: "No buyer reply logs yet.",
    columns: 7,
  },
};

function normalizePageId(value) {
  const pageId = (value || "").replace(/^#/, "");
  return validPageIds.has(pageId) ? pageId : "home";
}

function renderCurrentPage(pageId) {
  for (const page of adminPages) {
    const isActive = page.dataset.page === pageId;
    page.classList.toggle("adminPageActive", isActive);
    page.hidden = !isActive;
  }

  for (const link of pageLinks) {
    const isActive = link.dataset.page === pageId;
    link.classList.toggle("navActive", isActive);
    if (isActive) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  }

  window.scrollTo(0, 0);
}

function setCurrentPage(pageId) {
  const normalized = normalizePageId(pageId);
  if (window.location.hash !== `#${normalized}`) {
    window.location.hash = normalized;
    return;
  }
  renderCurrentPage(normalized);
}

function syncCurrentPageFromHash() {
  renderCurrentPage(normalizePageId(window.location.hash));
}

function canonicalizeCapturedProductUrl(rawUrl) {
  try {
    const resolved = new URL(String(rawUrl || "").trim(), window.location.href);
    const scheme = resolved.protocol;
    const host = resolved.host;
    const normalizedHost = host.toLowerCase();
    const path = resolved.pathname || "/";
    const lowerPath = path.toLowerCase();

    if (normalizedHost.includes("aliexpress.")) {
      const match = path.match(/(\/item\/\d+\.html)/i);
      return match ? `${scheme}//${host}${match[1]}` : null;
    }
    if (normalizedHost.includes("shopee.")) {
      const match = lowerPath.match(/(\/product\/\d+\/\d+)/i);
      if (match) {
        return `${scheme}//${host}${match[1]}`;
      }
      const seoMatch = path.match(/-i\.(\d+)\.(\d+)/i);
      if (seoMatch) {
        return `${scheme}//${host}/product/${seoMatch[1]}/${seoMatch[2]}`;
      }
      return null;
    }
    if (normalizedHost.includes("amazon.")) {
      const match =
        path.match(/(\/dp\/[A-Z0-9]{10})/i) || path.match(/(\/gp\/product\/[A-Z0-9]{10})/i);
      return match ? `${scheme}//${host}${match[1]}` : null;
    }
    if (
      normalizedHost.includes("mercadolivre.") ||
      normalizedHost.includes("mercadolibre.") ||
      normalizedHost.includes("mercadolib.")
    ) {
      const match = path.match(/(\/MLB-\d+)/i);
      if (match) {
        return `${scheme}//${host}${match[1]}`;
      }
      const itemId = (url.searchParams.get("item_id") || "").trim();
      if (/^ML[A-Z]*\d+$/i.test(itemId)) {
        return `${scheme}//${host}/${itemId.toUpperCase()}`;
      }
      if (lowerPath.startsWith("/p/")) {
        return `${scheme}//${host}${path}`;
      }
      if (lowerPath.includes("/up/")) {
        return `${scheme}//${host}${path}`;
      }
      return null;
    }
    if (normalizedHost.includes("shein.") && lowerPath.includes("/item/")) {
      return `${scheme}//${host}${path}`;
    }
    if (normalizedHost.includes("temu.") && (lowerPath.includes("goods.html") || lowerPath.includes("-g-"))) {
      return `${scheme}//${host}${path}`;
    }
    return null;
  } catch {
    return null;
  }
}

function normalizeCapturedSourceItems(items) {
  if (!Array.isArray(items)) {
    return [];
  }
  const deduped = [];
  const seen = new Set();
  for (const item of items) {
    if (!item || typeof item !== "object") {
      continue;
    }
    const sourceUrl = canonicalizeCapturedProductUrl(item.source_url || item.url);
    if (!sourceUrl || seen.has(sourceUrl)) {
      continue;
    }
    deduped.push({
      source_url: sourceUrl,
      title: String(item.title || "").trim() || null,
      image_url: String(item.image_url || "").trim() || null,
      source_page_url: String(item.source_page_url || "").trim() || null,
      source_page_title: String(item.source_page_title || "").trim() || null,
    });
    seen.add(sourceUrl);
  }
  return deduped;
}

function updateCaptureMeta() {
  if (!captureMeta) {
    return;
  }
  if (!capturedSourceItems.length) {
    captureMeta.textContent =
      "No browser capture loaded yet. The GTIN scanner will still accept pasted URLs normally.";
    return;
  }
  const contextParts = [];
  if (capturedSourceContext?.source_page_title) {
    contextParts.push(capturedSourceContext.source_page_title);
  }
  if (capturedSourceContext?.source_page_url) {
    contextParts.push(capturedSourceContext.source_page_url);
  }
  captureMeta.textContent =
    `${capturedSourceItems.length} captured product URL${capturedSourceItems.length === 1 ? "" : "s"} ` +
    `loaded into GTIN Scanner${contextParts.length ? ` from ${contextParts.join(" • ")}` : ""}.`;
}

function renderCapturePreview() {
  if (!capturePreview) {
    return;
  }
  capturePreview.replaceChildren();
  if (!capturedSourceItems.length) {
    capturePreview.hidden = true;
    return;
  }

  const previewItems = capturedSourceItems.slice(0, 8);
  for (const item of previewItems) {
    const wrapper = document.createElement("div");
    wrapper.className = "capturePreviewItem";

    const title = document.createElement("div");
    title.className = "capturePreviewTitle";
    title.textContent = item.title || "Captured product";

    const url = document.createElement("div");
    url.className = "capturePreviewUrl";
    url.textContent = item.source_url;

    wrapper.appendChild(title);
    wrapper.appendChild(url);
    capturePreview.appendChild(wrapper);
  }

  if (capturedSourceItems.length > previewItems.length) {
    const more = document.createElement("div");
    more.className = "capturePreviewMore";
    more.textContent = `${capturedSourceItems.length - previewItems.length} more captured product URL${capturedSourceItems.length - previewItems.length === 1 ? "" : "s"} not shown in the preview.`;
    capturePreview.appendChild(more);
  }

  capturePreview.hidden = false;
}

function setCaptureListenerState(status, detail) {
  if (captureListenerStatus) {
    captureListenerStatus.textContent =
      status === "received"
        ? "Capture Received"
        : status === "ready"
          ? "Listener Ready"
          : "Listener Loading";
    captureListenerStatus.classList.remove("captureStatusOk", "captureStatusWarn");
    captureListenerStatus.classList.add(
      status === "loading" ? "captureStatusWarn" : "captureStatusOk",
    );
  }
  if (captureListenerDetail) {
    captureListenerDetail.textContent = detail;
  }
}

function clearCapturedSourceItems({ preserveSourceUrls = true } = {}) {
  capturedSourceItems = [];
  capturedSourceContext = null;
  if (!preserveSourceUrls && gtinScanForm) {
    gtinScanForm.elements.namedItem("source_urls").value = "";
  }
  updateCaptureMeta();
  renderCapturePreview();
}

function applyCapturedSourceItems(payload) {
  const normalizedItems = normalizeCapturedSourceItems(payload?.products);
  if (!normalizedItems.length) {
    setResult("Browser capture did not find supported product links.", {
      error:
        "Open a marketplace page with visible product cards or a supported direct product page before running the bookmarklet.",
    });
    return;
  }

  capturedSourceItems = normalizedItems;
  capturedSourceContext = {
    source_page_url: String(payload?.source_page_url || "").trim() || null,
    source_page_title: String(payload?.source_page_title || "").trim() || null,
    captured_at: String(payload?.captured_at || "").trim() || null,
  };
  gtinScanForm.elements.namedItem("marketplace").value = "mercadolivre";
  gtinScanForm.elements.namedItem("source_urls").value = normalizedItems
    .map((item) => item.source_url)
    .join("\n");
  gtinScanForm.elements.namedItem("listing_ids").value = "";
  const currentLimit = readNumber(gtinScanForm, "limit", 20);
  if (currentLimit < normalizedItems.length) {
    gtinScanForm.elements.namedItem("limit").value = String(Math.min(normalizedItems.length, 100));
  }
  updateCaptureMeta();
  renderCapturePreview();
  setCurrentPage("home");
  gtinScanForm.elements.namedItem("source_urls").focus();
  setResult("Browser capture imported to GTIN Scanner.", {
    response: {
      summary: `Captured ${normalizedItems.length} visible product URL${normalizedItems.length === 1 ? "" : "s"} and loaded them into GTIN Scanner.`,
      source_page_title: capturedSourceContext.source_page_title,
      source_page_url: capturedSourceContext.source_page_url,
      captured_count: normalizedItems.length,
      listing_ids_cleared: true,
      sample_urls: normalizedItems.slice(0, 10).map((item) => item.source_url),
    },
  });
}

function consumeCapturedSourceItemsFromSessionStorage() {
  try {
    const rawPayload = sessionStorage.getItem(CAPTURE_SESSION_STORAGE_KEY);
    if (!rawPayload) {
      return;
    }
    sessionStorage.removeItem(CAPTURE_SESSION_STORAGE_KEY);
    const payload = JSON.parse(rawPayload);
    applyCapturedSourceItems(payload);
    setCaptureListenerState(
      "received",
      "A browser capture was loaded into this admin tab from the capture handoff page.",
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setResult("Browser capture could not be loaded from session storage.", { error: message });
  }
}

function handleBrowserCaptureMessage(event) {
  if (!isPlainObject(event.data) || event.data.kind !== CAPTURE_MESSAGE_KIND) {
    return;
  }
  applyCapturedSourceItems(event.data.payload);
  setCaptureListenerState(
    "received",
    "A browser capture was received in this admin tab and loaded into GTIN Scanner.",
  );
  try {
    if (event.source && typeof event.source.postMessage === "function") {
      event.source.postMessage({ kind: CAPTURE_ACK_MESSAGE_KIND }, "*");
    }
  } catch {
    // Best-effort acknowledgement only.
  }
}

function captureProductsBookmarkletRunner(adminUrl) {
  const captureEndpoint = adminUrl.replace(/\/admin(?:#.*)?$/, "/admin/capture");
  const targetName = "ml-agent-browser-capture";
  const popup = window.open("about:blank", targetName);
  if (!popup) {
    window.alert("The capture popup was blocked. Allow popups for this page and try again.");
    return;
  }
  try {
    popup.document.open();
    popup.document.write(
      "<!doctype html><title>Preparing capture...</title><body style=\"font-family:sans-serif;padding:24px;line-height:1.4\"><p>Preparing browser capture...</p><p>Waiting a few seconds for the marketplace page to finish loading visible products.</p></body>",
    );
    popup.document.close();
  } catch {
    // Best-effort loading message only.
  }

  function clean(value) {
    return String(value || "").replace(/\s+/g, " ").trim();
  }

  function wait(milliseconds) {
    return new Promise((resolve) => {
      window.setTimeout(resolve, milliseconds);
    });
  }

  function canonicalize(rawUrl) {
    try {
      const resolved = new URL(String(rawUrl || "").trim(), window.location.href);
      const scheme = resolved.protocol;
      const host = resolved.host;
      const normalizedHost = host.toLowerCase();
      const path = resolved.pathname || "/";
      const lowerPath = path.toLowerCase();

      if (normalizedHost.includes("aliexpress.")) {
        const match = path.match(/(\/item\/\d+\.html)/i);
        return match ? `${scheme}//${host}${match[1]}` : null;
      }
      if (normalizedHost.includes("shopee.")) {
        const match = lowerPath.match(/(\/product\/\d+\/\d+)/i);
        if (match) {
          return `${scheme}//${host}${match[1]}`;
        }
        const seoMatch = path.match(/-i\.(\d+)\.(\d+)/i);
        if (seoMatch) {
          return `${scheme}//${host}/product/${seoMatch[1]}/${seoMatch[2]}`;
        }
        return null;
      }
      if (normalizedHost.includes("amazon.")) {
        const match =
          path.match(/(\/dp\/[A-Z0-9]{10})/i) || path.match(/(\/gp\/product\/[A-Z0-9]{10})/i);
        return match ? `${scheme}//${host}${match[1]}` : null;
      }
      if (
        normalizedHost.includes("mercadolivre.") ||
        normalizedHost.includes("mercadolibre.") ||
        normalizedHost.includes("mercadolib.")
      ) {
        const match = path.match(/(\/MLB-\d+)/i);
        if (match) {
          return `${scheme}//${host}${match[1]}`;
        }
        const itemId = (url.searchParams.get("item_id") || "").trim();
        if (/^ML[A-Z]*\d+$/i.test(itemId)) {
          return `${scheme}//${host}/${itemId.toUpperCase()}`;
        }
        if (lowerPath.startsWith("/p/")) {
          return `${scheme}//${host}${path}`;
        }
        if (lowerPath.includes("/up/")) {
          return `${scheme}//${host}${path}`;
        }
        return null;
      }
      if (normalizedHost.includes("shein.") && lowerPath.includes("/item/")) {
        return `${scheme}//${host}${path}`;
      }
      if (normalizedHost.includes("temu.") && (lowerPath.includes("goods.html") || lowerPath.includes("-g-"))) {
        return `${scheme}//${host}${path}`;
      }
      return null;
    } catch {
      return null;
    }
  }

  function titleFor(anchor) {
    const direct = clean(anchor.getAttribute("title") || anchor.getAttribute("aria-label") || anchor.textContent);
    if (direct) {
      return direct;
    }
    const card = anchor.closest("article, li, div");
    if (!card) {
      return "";
    }
    const heading = card.querySelector("h1, h2, h3, h4, [title], [aria-label]");
    if (!heading) {
      return "";
    }
    return clean(heading.getAttribute("title") || heading.getAttribute("aria-label") || heading.textContent);
  }

  function imageFor(anchor) {
    const card = anchor.closest("article, li, div") || anchor.parentElement;
    const image = (card && card.querySelector("img[src]")) || anchor.querySelector("img[src]");
    return image ? clean(image.currentSrc || image.src) : "";
  }

  function currentPageTitle() {
    const selectors = [
      "meta[property='og:title']",
      "meta[name='twitter:title']",
      "meta[name='title']",
      "h1",
      "[data-testid='product-title']",
      "[itemprop='name']",
    ];
    for (const selector of selectors) {
      const element = document.querySelector(selector);
      if (!element) {
        continue;
      }
      const value =
        "content" in element
          ? clean(element.getAttribute("content"))
          : clean(element.textContent || "");
      if (value) {
        return value;
      }
    }
    return clean(document.title);
  }

  function currentPageImage() {
    const selectors = [
      "meta[property='og:image']",
      "meta[name='twitter:image']",
      "img[src]",
    ];
    for (const selector of selectors) {
      const element = document.querySelector(selector);
      if (!element) {
        continue;
      }
      if (selector.startsWith("meta")) {
        const content = clean(element.getAttribute("content"));
        if (content) {
          return content;
        }
        continue;
      }
      const src = clean(element.currentSrc || element.src || "");
      if (src) {
        return src;
      }
    }
    return "";
  }

  function collectProducts() {
    const products = [];
    const seen = Object.create(null);
    const sourcePageUrl = window.location.href;
    const sourcePageTitle = currentPageTitle();
    const currentProductUrl = canonicalize(sourcePageUrl);
    if (currentProductUrl) {
      seen[currentProductUrl] = true;
      products.push({
        source_url: currentProductUrl,
        title: sourcePageTitle,
        image_url: currentPageImage(),
        source_page_url: sourcePageUrl,
        source_page_title: sourcePageTitle,
      });
    }

    const anchors = Array.prototype.slice.call(document.querySelectorAll("a[href]"));
    for (const anchor of anchors) {
      const sourceUrl = canonicalize(anchor.href);
      if (!sourceUrl || seen[sourceUrl]) {
        continue;
      }
      seen[sourceUrl] = true;
      products.push({
        source_url: sourceUrl,
        title: titleFor(anchor),
        image_url: imageFor(anchor),
        source_page_url: sourcePageUrl,
        source_page_title: sourcePageTitle,
      });
      if (products.length >= 60) {
        break;
      }
    }
    return products;
  }

  async function collectProductsWithWait() {
    const currentProductUrl = canonicalize(window.location.href);
    const minimumCount = currentProductUrl ? 1 : 3;
    const startedAt = Date.now();
    const maxWaitMilliseconds = 6500;
    let bestProducts = [];

    while (Date.now() - startedAt < maxWaitMilliseconds) {
      const products = collectProducts();
      if (products.length > bestProducts.length) {
        bestProducts = products;
      }
      const hasCurrentPageTitle = Boolean(currentPageTitle());
      if (products.length >= minimumCount && (!currentProductUrl || hasCurrentPageTitle)) {
        return products;
      }
      await wait(700);
    }

    return bestProducts.length ? bestProducts : collectProducts();
  }

  (async () => {
    const products = await collectProductsWithWait();
    if (!products.length) {
      try {
        popup.close();
      } catch {
        // Ignore popup close issues.
      }
      window.alert(
        "No supported product links were found after waiting for the page to load. Wait until the marketplace page finishes rendering, then run the bookmarklet again.",
      );
      return;
    }

    const payload = {
      kind: "ml-agent-browser-capture",
      captured_at: new Date().toISOString(),
      source_page_url: window.location.href,
      source_page_title: currentPageTitle(),
      products,
    };
    const form = document.createElement("form");
    form.method = "POST";
    form.action = captureEndpoint;
    form.target = targetName;
    form.style.display = "none";

    const payloadField = document.createElement("textarea");
    payloadField.name = "payload";
    payloadField.value = JSON.stringify(payload);
    form.appendChild(payloadField);

    document.body.appendChild(form);
    form.submit();
    window.setTimeout(() => {
      form.remove();
    }, 0);
  })();
}

function buildCaptureBookmarkletUrl() {
  const adminUrl = `${window.location.origin}/admin`;
  const runnerSource = captureProductsBookmarkletRunner
    .toString()
    .replace(/\n\s*/g, " ");
  return `javascript:(${runnerSource})(${JSON.stringify(adminUrl)})`;
}

function refreshCaptureBookmarkletUi() {
  if (!captureBookmarkletLink) {
    return;
  }
  const bookmarklet = buildCaptureBookmarkletUrl();
  captureBookmarkletLink.href = bookmarklet;
  captureBookmarkletLink.title =
    "Drag this bookmarklet to your bookmarks bar, then run it while viewing a marketplace page.";
}

function consumeCapturedSourceItemsFromWindowName() {
  const rawWindowName = String(window.name || "");
  if (!rawWindowName.startsWith(CAPTURE_WINDOW_NAME_PREFIX)) {
    return;
  }
  window.name = "";
  try {
    const payload = JSON.parse(rawWindowName.slice(CAPTURE_WINDOW_NAME_PREFIX.length));
    applyCapturedSourceItems(payload);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setResult("Browser capture could not be loaded.", { error: message });
  }
}

function readText(form, name) {
  return form.elements.namedItem(name)?.value?.trim() ?? "";
}

function readOptionalText(form, name) {
  const value = readText(form, name);
  return value || undefined;
}

function normalizeMarketplaceName(value) {
  const normalized = String(value || "").trim().toLowerCase();
  if (normalized === "meli" || normalized === "mercado_livre") {
    return "mercadolivre";
  }
  return normalized;
}

function formatMarketplaceName(value) {
  const normalized = normalizeMarketplaceName(value);
  if (normalized === "mercadolivre") {
    return "Mercado Livre";
  }
  if (normalized === "shopee") {
    return "Shopee";
  }
  if (normalized === "fake") {
    return "Fake";
  }
  return String(value || "").trim() || "Unknown marketplace";
}

function readMarketplacePublishTarget() {
  return normalizeMarketplaceName(readText(marketplacePublishForm, "marketplace") || "mercadolivre");
}

function ensureMarketplacePublishSupported({ marketplace, actionLabel }) {
  const normalized = normalizeMarketplaceName(marketplace);
  if (PUBLISH_IMPLEMENTED_MARKETPLACES.has(normalized)) {
    return;
  }
  throw new Error(
    `${formatMarketplaceName(marketplace)} ${actionLabel} is not implemented yet. ` +
      `You can still use this target selection for draft/source-import context, but validate/save publishing currently only works for Mercado Livre.`,
  );
}

function updateMarketplacePublishUi() {
  if (!marketplacePublishForm) {
    return;
  }

  const marketplace = readMarketplacePublishTarget();
  const marketplaceLabel = formatMarketplaceName(marketplace);
  const publishSupported = PUBLISH_IMPLEMENTED_MARKETPLACES.has(marketplace);
  const validateCheckbox = getMarketplacePublishField("validate_before_publish");
  const validateButton = document.querySelector('[data-action="marketplace-validate-listing"]');
  const publishButton = document.querySelector('[data-action="marketplace-publish-listing"]');
  const saveButton = document.querySelector('[data-action="marketplace-create-listing"]');
  const loadShopeeAttributesButton = document.querySelector('[data-action="marketplace-load-category-attributes"]');

  if (marketplacePublishHint) {
    marketplacePublishHint.textContent = publishSupported
      ? "Choose the target marketplace here. If you paste a Shopee URL into Source Product URL, the app imports Shopee as the source and builds a draft for the selected target. End-to-end validate/save publishing is currently implemented only for Mercado Livre, and unsupported targets will stop early with a clear message."
      : marketplace === "shopee"
        ? "Shopee is currently draft-only in this admin. Paste the category attribute metadata JSON into Shopee Category Attributes JSON and click Load Shopee Category Attributes before drafting if you want the payload to include safe attribute_list entries."
        : `${marketplaceLabel} is currently draft-only in this admin. Source import, Draft Generic Idea, Copy URL To Draft, and Draft With Agent still build a local ${marketplaceLabel} payload, but real ${marketplaceLabel} validation and publish integration are not implemented yet.`;
  }

  if (validateCheckbox) {
    validateCheckbox.disabled = !publishSupported;
    if (!publishSupported) {
      validateCheckbox.checked = false;
    }
  }

  for (const button of [validateButton, publishButton, saveButton]) {
    if (!(button instanceof HTMLButtonElement)) {
      continue;
    }
    button.disabled = !publishSupported;
    button.title = publishSupported
      ? ""
      : `${marketplaceLabel} validate/publish integration is not implemented yet. Draft actions still work locally.`;
  }

  if (loadShopeeAttributesButton instanceof HTMLButtonElement) {
    const shopeeMetadataSupported = marketplace === "shopee";
    loadShopeeAttributesButton.disabled = !shopeeMetadataSupported;
    loadShopeeAttributesButton.title = shopeeMetadataSupported
      ? ""
      : "Load Shopee Category Attributes is only used for Shopee drafts.";
  }

  if (!publishSupported && marketplaceDraftRefinementStatus?.textContent === "IDLE") {
    setMarketplaceDraftRefinementTrace(
      "DRAFT ONLY",
      `${marketplaceLabel} target uses local draft generation only. Validate, Publish Current Payload, and Save Listing To Target Marketplace stay disabled until real integration is added.`,
      "warn",
    );
  } else if (publishSupported && marketplaceDraftRefinementStatus?.textContent === "DRAFT ONLY") {
    setMarketplaceDraftRefinementTrace(
      "IDLE",
      "Draft endpoint trace is idle until Draft With Agent, Copy URL To Draft, Validate Listing Payload, or Save Listing To Target Marketplace runs.",
      "warn",
    );
  }
}

function readChecked(form, name) {
  return Boolean(form.elements.namedItem(name)?.checked);
}

function readNumber(form, name, fallback = 0) {
  const raw = readText(form, name);
  if (!raw) return fallback;
  const parsed = Number(raw);
  if (Number.isNaN(parsed)) {
    throw new Error(`Field '${name}' must be a valid number.`);
  }
  return parsed;
}

function parseNumberList(raw) {
  return raw
    .split(/[\n,]+/)
    .map((value) => value.trim())
    .filter(Boolean)
    .map((value) => {
      const parsed = Number(value);
      if (Number.isNaN(parsed)) {
        throw new Error(`Competitor price '${value}' is not a valid number.`);
      }
      return parsed;
    });
}

function parseAttributes(raw) {
  const attributes = {};
  const lines = raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);

  for (const line of lines) {
    const separator = line.indexOf("=");
    if (separator <= 0) {
      throw new Error(`Attribute '${line}' must use key=value format.`);
    }
    const key = line.slice(0, separator).trim();
    const value = line.slice(separator + 1).trim();
    if (!key || !value) {
      throw new Error(`Attribute '${line}' must include both key and value.`);
    }
    attributes[key] = value;
  }

  return attributes;
}

function parseJsonObject(raw, fieldName) {
  const trimmed = raw.trim();
  if (!trimmed) {
    throw new Error(`${fieldName} is required.`);
  }

  let parsed;
  try {
    parsed = JSON.parse(trimmed);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    throw new Error(`${fieldName} must be valid JSON. ${message}`);
  }

  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error(`${fieldName} must be a JSON object.`);
  }

  return parsed;
}

function parseOptionalJsonObject(raw, fieldName) {
  const trimmed = raw.trim();
  if (!trimmed) {
    return {};
  }
  return parseJsonObject(trimmed, fieldName);
}

function looksLikeShopeeCategoryAttributeDefinition(value) {
  if (!isPlainObject(value)) {
    return false;
  }
  return [
    "attribute_id",
    "id",
    "name",
    "attribute_name",
    "display_name",
    "allowed_values",
    "values",
    "attribute_value_list",
    "allow_free_text",
    "allow_custom_value",
  ].some((key) => key in value);
}

function findShopeeCategoryAttributeList(value, depth = 0) {
  if (depth > 4) {
    return null;
  }
  if (Array.isArray(value)) {
    const normalized = value.filter((item) => isPlainObject(item));
    if (
      normalized.length > 0 &&
      normalized.every((item) => looksLikeShopeeCategoryAttributeDefinition(item))
    ) {
      return normalized;
    }
    for (const entry of value) {
      const nested = findShopeeCategoryAttributeList(entry, depth + 1);
      if (nested) {
        return nested;
      }
    }
    return null;
  }
  if (!isPlainObject(value)) {
    return null;
  }

  for (const key of [
    "category_attribute_requirements",
    "category_attributes",
    "shopee_category_attributes",
    "attributes",
    "data",
    "response",
    "result",
  ]) {
    const nested = findShopeeCategoryAttributeList(value[key], depth + 1);
    if (nested) {
      return nested;
    }
  }

  for (const nestedValue of Object.values(value)) {
    const nested = findShopeeCategoryAttributeList(nestedValue, depth + 1);
    if (nested) {
      return nested;
    }
  }
  return null;
}

function parseShopeeCategoryAttributesJson(raw) {
  const trimmed = raw.trim();
  if (!trimmed) {
    return [];
  }

  let parsed;
  try {
    parsed = JSON.parse(trimmed);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    throw new Error(`Shopee Category Attributes JSON must be valid JSON. ${message}`);
  }

  const attributes = findShopeeCategoryAttributeList(parsed);
  if (!attributes || !attributes.length) {
    throw new Error(
      "Shopee Category Attributes JSON must contain an array of attribute definitions with fields like attribute_id, name, allowed_values, or allow_free_text.",
    );
  }
  return attributes.map((attribute) => ({ ...attribute }));
}

function resolveShopeeCategoryAttributesForManualLoad() {
  const rawMetadata = readText(marketplacePublishForm, "shopee_category_attributes");
  if (rawMetadata) {
    return parseShopeeCategoryAttributesJson(rawMetadata);
  }

  const currentItemPayload = parseOptionalJsonObject(
    readText(marketplacePublishForm, "item_payload"),
    "Item payload JSON",
  );
  const embeddedAttributes =
    findShopeeCategoryAttributeList(currentItemPayload.category_attribute_requirements) ||
    findShopeeCategoryAttributeList(currentItemPayload.category_attributes) ||
    findShopeeCategoryAttributeList(currentItemPayload.shopee_category_attributes);
  if (embeddedAttributes && embeddedAttributes.length) {
    return embeddedAttributes.map((attribute) => ({ ...attribute }));
  }

  throw new Error(
    "Paste Shopee Category Attributes JSON first, or include category_attribute_requirements inside Item Payload JSON. This button currently loads pasted metadata into the payload; it does not fetch category attributes from Shopee API yet.",
  );
}

function mergeShopeeCategoryAttributesIntoItemPayload(itemPayload) {
  const marketplace = readMarketplacePublishTarget();
  if (marketplace !== "shopee") {
    return itemPayload;
  }

  const rawMetadata = readText(marketplacePublishForm, "shopee_category_attributes");
  const categoryAttributes = parseShopeeCategoryAttributesJson(rawMetadata);
  if (!categoryAttributes.length) {
    return itemPayload;
  }

  const nextPayload = isPlainObject(itemPayload) ? { ...itemPayload } : {};
  nextPayload.category_attribute_requirements = categoryAttributes;
  delete nextPayload.category_attributes;
  delete nextPayload.shopee_category_attributes;
  return nextPayload;
}

function describeMarketplaceDraftOrigin(origin) {
  switch (origin) {
    case "idea-draft":
      return "Draft Generic Idea";
    case "manual-draft":
      return "Draft With Agent";
    case "create-flow-initial-draft":
      return "Save Listing initial draft";
    case "source-import":
      return "Copy URL To Draft refinement";
    case "validation":
      return "Validate Listing Payload refinement";
    case "publish":
      return "Publish Current Payload refinement";
    default:
      return origin ? `${origin} draft refinement` : "draft refinement";
  }
}

function setMarketplaceDraftRefinementTrace(state, detail, tone = "warn") {
  if (marketplaceDraftRefinementStatus) {
    marketplaceDraftRefinementStatus.textContent = state;
    marketplaceDraftRefinementStatus.classList.remove(
      "captureStatusOk",
      "captureStatusWarn",
      "captureStatusBad",
    );
    marketplaceDraftRefinementStatus.classList.add(
      tone === "ok" ? "captureStatusOk" : tone === "bad" ? "captureStatusBad" : "captureStatusWarn",
    );
  }
  if (marketplaceDraftRefinementDetail) {
    marketplaceDraftRefinementDetail.textContent = detail;
  }
}

function buildMarketplaceDraftSessionState() {
  return {
    marketplace: readText(marketplacePublishForm, "marketplace") || "mercadolivre",
    validate_before_publish: readChecked(marketplacePublishForm, "validate_before_publish"),
    product_idea: readText(marketplacePublishForm, "product_idea"),
    price_research_marketplace: readText(marketplacePublishForm, "price_research_marketplace"),
    price_research_url: readText(marketplacePublishForm, "price_research_url"),
    source_url: readText(marketplacePublishForm, "source_url"),
    item_payload: readText(marketplacePublishForm, "item_payload"),
    shopee_category_attributes: readText(marketplacePublishForm, "shopee_category_attributes"),
    description_plain_text: readText(marketplacePublishForm, "description_plain_text"),
    notes: readText(marketplacePublishForm, "notes"),
    import_tracking: Object.fromEntries(
      MARKETPLACE_IMPORT_TRACKED_FIELDS.map((fieldName) => {
        const field = getMarketplacePublishField(fieldName);
        return [
          fieldName,
          {
            origin: String(field?.dataset?.importOrigin || "").trim() || null,
            source_url: String(field?.dataset?.importSourceUrl || "").trim() || null,
          },
        ];
      }),
    ),
  };
}

function persistMarketplaceDraftSessionState() {
  try {
    sessionStorage.setItem(
      MARKETPLACE_DRAFT_SESSION_STORAGE_KEY,
      JSON.stringify(buildMarketplaceDraftSessionState()),
    );
  } catch (error) {
    console.warn("Could not persist marketplace draft session state.", error);
  }
}

function restoreMarketplaceDraftSessionState() {
  try {
    const rawState = sessionStorage.getItem(MARKETPLACE_DRAFT_SESSION_STORAGE_KEY);
    if (!rawState) {
      return false;
    }
    const state = JSON.parse(rawState);
    if (!isPlainObject(state)) {
      return false;
    }

    const fieldMap = {
      marketplace: "marketplace",
      product_idea: "product_idea",
      price_research_marketplace: "price_research_marketplace",
      price_research_url: "price_research_url",
      source_url: "source_url",
      item_payload: "item_payload",
      shopee_category_attributes: "shopee_category_attributes",
      description_plain_text: "description_plain_text",
      notes: "notes",
    };
    for (const [stateKey, fieldName] of Object.entries(fieldMap)) {
      const field = getMarketplacePublishField(fieldName);
      if (!field) {
        continue;
      }
      field.value = typeof state[stateKey] === "string" ? state[stateKey] : "";
    }

    const validateField = getMarketplacePublishField("validate_before_publish");
    if (validateField) {
      validateField.checked = Boolean(state.validate_before_publish);
    }

    if (isPlainObject(state.import_tracking)) {
      for (const fieldName of MARKETPLACE_IMPORT_TRACKED_FIELDS) {
        const tracking = state.import_tracking[fieldName];
        if (isPlainObject(tracking) && (tracking.origin || tracking.source_url)) {
          markMarketplaceImportFieldOrigin(
            fieldName,
            String(tracking.origin || "").trim(),
            String(tracking.source_url || "").trim(),
          );
        } else {
          clearMarketplaceImportFieldOrigin(fieldName);
        }
      }
    }

    return true;
  } catch (error) {
    console.warn("Could not restore marketplace draft session state.", error);
    return false;
  }
}

function normalizeMarketplaceImportSourceUrl(value) {
  return canonicalizeCapturedProductUrl(value) || String(value || "").trim();
}

function getMarketplacePublishField(name) {
  return marketplacePublishForm?.elements?.namedItem(name) || null;
}

function markMarketplaceImportFieldOrigin(name, origin, sourceUrl = "") {
  const field = getMarketplacePublishField(name);
  if (!field || !("dataset" in field)) {
    return;
  }
  field.dataset.importOrigin = origin;
  field.dataset.importSourceUrl = normalizeMarketplaceImportSourceUrl(sourceUrl);
}

function clearMarketplaceImportFieldOrigin(name) {
  const field = getMarketplacePublishField(name);
  if (!field || !("dataset" in field)) {
    return;
  }
  delete field.dataset.importOrigin;
  delete field.dataset.importSourceUrl;
}

function markMarketplaceImportAutoState(origin, sourceUrl = "") {
  for (const fieldName of MARKETPLACE_IMPORT_TRACKED_FIELDS) {
    markMarketplaceImportFieldOrigin(fieldName, origin, sourceUrl);
  }
  persistMarketplaceDraftSessionState();
}

function shouldReuseMarketplaceImportField(name, currentSourceUrl) {
  const field = getMarketplacePublishField(name);
  if (!field || !("dataset" in field)) {
    return true;
  }
  const origin = String(field.dataset.importOrigin || "").trim();
  if (!origin) {
    return true;
  }
  if (origin === "demo") {
    return false;
  }
  const trackedSourceUrl = normalizeMarketplaceImportSourceUrl(field.dataset.importSourceUrl || "");
  const normalizedCurrentSourceUrl = normalizeMarketplaceImportSourceUrl(currentSourceUrl);
  if (!trackedSourceUrl || !normalizedCurrentSourceUrl) {
    return false;
  }
  return trackedSourceUrl === normalizedCurrentSourceUrl;
}

function initializeMarketplaceImportFieldTracking() {
  for (const fieldName of MARKETPLACE_IMPORT_TRACKED_FIELDS) {
    const field = getMarketplacePublishField(fieldName);
    if (!field || field.dataset.importTrackingReady === "true") {
      continue;
    }
    const resetOrigin = () => clearMarketplaceImportFieldOrigin(fieldName);
    field.addEventListener("input", resetOrigin);
    field.addEventListener("change", resetOrigin);
    field.dataset.importTrackingReady = "true";
  }
}

function initializeMarketplaceDraftSessionPersistence() {
  if (!marketplacePublishForm || marketplacePublishForm.dataset.sessionPersistenceReady === "true") {
    return;
  }

  const persist = () => persistMarketplaceDraftSessionState();
  const fields = Array.from(marketplacePublishForm.elements || []);
  for (const field of fields) {
    if (!field || typeof field.addEventListener !== "function") {
      continue;
    }
    field.addEventListener("input", persist);
    field.addEventListener("change", persist);
  }
  marketplacePublishForm.dataset.sessionPersistenceReady = "true";
}

function buildListingContext(form) {
  return {
    marketplace: readText(form, "marketplace") || "manual",
    listing_id: readOptionalText(form, "listing_id") ?? null,
    title: readText(form, "title"),
    category: readText(form, "category"),
    price: readNumber(form, "price"),
    cost: readNumber(form, "cost"),
    available_stock: readNumber(form, "available_stock"),
    competitor_prices: parseNumberList(readText(form, "competitor_prices")),
    views_last_7d: readNumber(form, "views_last_7d"),
    sales_last_30d: readNumber(form, "sales_last_30d"),
    conversion_rate: readNumber(form, "conversion_rate"),
    attributes: parseAttributes(readText(form, "attributes")),
  };
}

function buildManualPayload(action) {
  const selectedProfile =
    action === "pricing-recommendation"
      ? getPreferredAgentProfile("pricing")
      : action === "buyer-reply"
        ? getPreferredAgentProfile("buyer_reply")
        : getPreferredAgentProfile("evaluation");
  const listing = buildListingContext(manualListingForm);

  if (action === "pricing-recommendation") {
    return {
      url: "/pricing/recommendation",
      method: "POST",
      body: {
        listing,
        min_margin_percent: readNumber(
          manualListingForm,
          "min_margin_percent",
          selectedProfile?.min_margin_percent ?? 10,
        ),
        target_position:
          readText(manualListingForm, "target_position") ||
          selectedProfile?.target_position ||
          "competitive",
      },
    };
  }

  if (action === "agent-evaluation") {
    return {
      url: "/agent/evaluate-listing",
      method: "POST",
      body: {
        listing,
        business_goal:
          readText(manualListingForm, "business_goal") ||
          selectedProfile?.business_goal ||
          "maximize_profit_and_engagement",
      },
    };
  }

  if (action === "direct-workflow") {
    return {
      url: "/operations/evaluate-direct-listing",
      method: "POST",
      body: {
        listing,
        business_goal:
          readText(manualListingForm, "business_goal") ||
          selectedProfile?.business_goal ||
          "maximize_profit_and_engagement",
      },
    };
  }

  if (action === "buyer-reply") {
    const buyerQuestion = readText(manualListingForm, "buyer_question");
    if (!buyerQuestion) {
      throw new Error("Buyer question is required for buyer reply.");
    }
    return {
      url: "/questions/reply",
      method: "POST",
      body: {
        listing,
        buyer_question: buyerQuestion,
        tone: readText(manualListingForm, "tone") || selectedProfile?.tone || "helpful",
      },
    };
  }

  throw new Error(`Unknown manual action: ${action}`);
}

function buildMarketplacePayload() {
  const selectedProfile = getPreferredAgentProfile("marketplace_listing");
  return {
    url: "/operations/evaluate-marketplace-listing",
    method: "POST",
    body: {
      marketplace: readText(marketplaceListingForm, "marketplace") || "mercadolivre",
      listing_id: readText(marketplaceListingForm, "listing_id"),
      cost: readNumber(marketplaceListingForm, "cost"),
      competitor_prices: parseNumberList(
        readText(marketplaceListingForm, "competitor_prices"),
      ),
      views_last_7d: readNumber(marketplaceListingForm, "views_last_7d"),
      sales_last_30d: readNumber(marketplaceListingForm, "sales_last_30d"),
      conversion_rate: readNumber(marketplaceListingForm, "conversion_rate"),
      business_goal:
        readText(marketplaceListingForm, "business_goal") ||
        selectedProfile?.business_goal ||
        "maximize_profit_and_engagement",
    },
  };
}

function buildMarketplacePublishPayload(action) {
  const marketplace = readMarketplacePublishTarget();
  ensureMarketplacePublishSupported({
    marketplace,
    actionLabel: action === "marketplace-validate-listing" ? "validation" : "publish",
  });
  const parsedItemPayload = parseJsonObject(
    readText(marketplacePublishForm, "item_payload"),
    "Item payload JSON",
  );
  const body = {
    marketplace,
    item: mergeShopeeCategoryAttributesIntoItemPayload(parsedItemPayload),
    description_plain_text:
      readOptionalText(marketplacePublishForm, "description_plain_text") ?? null,
    validate_before_publish: readChecked(marketplacePublishForm, "validate_before_publish"),
  };

  if (action === "marketplace-validate-listing") {
    return {
      url: "/catalog/validate-marketplace-listing",
      method: "POST",
      body,
    };
  }

  if (action === "marketplace-publish-listing") {
    return {
      url: "/catalog/publish-marketplace-listing",
      method: "POST",
      body,
    };
  }

  throw new Error(`Unknown marketplace publish action: ${action}`);
}

function buildMarketplaceDraftPayload({ notesOverride, refinementOrigin } = {}) {
  const marketplace = readMarketplacePublishTarget();
  const parsedItemPayload = parseJsonObject(
    readText(marketplacePublishForm, "item_payload"),
    "Item payload JSON",
  );
  return {
    url: "/catalog/draft-marketplace-listing",
    method: "POST",
    body: {
      marketplace,
      item: mergeShopeeCategoryAttributesIntoItemPayload(parsedItemPayload),
      description_plain_text:
        readOptionalText(marketplacePublishForm, "description_plain_text") ?? null,
      notes:
        notesOverride === undefined
          ? (readOptionalText(marketplacePublishForm, "notes") ?? null)
          : notesOverride,
      refinement_origin: refinementOrigin ?? null,
    },
  };
}

function buildMarketplaceIdeaDraftPayload() {
  const productIdea = readText(marketplacePublishForm, "product_idea");
  if (!productIdea) {
    throw new Error("Product Idea / Search Term is required to draft a generic listing.");
  }
  const marketplace = readMarketplacePublishTarget();
  const normalizedCapturedItems = normalizeCapturedSourceItems(capturedSourceItems);
  const parsedItemPayload = parseOptionalJsonObject(
    readText(marketplacePublishForm, "item_payload"),
    "Item payload JSON",
  );
  return {
    url: "/catalog/draft-marketplace-idea",
    method: "POST",
    body: {
      marketplace,
      product_idea: productIdea,
      price_research_marketplace:
        readText(marketplacePublishForm, "price_research_marketplace") || "aliexpress",
      price_research_url:
        readOptionalText(marketplacePublishForm, "price_research_url") ?? null,
      captured_source_items: normalizedCapturedItems,
      item: mergeShopeeCategoryAttributesIntoItemPayload(parsedItemPayload),
      description_plain_text:
        readOptionalText(marketplacePublishForm, "description_plain_text") ?? null,
      notes: readOptionalText(marketplacePublishForm, "notes") ?? null,
    },
  };
}

function buildMarketplaceImportPayload() {
  const sourceUrl = readText(marketplacePublishForm, "source_url");
  if (!sourceUrl) {
    throw new Error("Source Product URL is required to import from another marketplace.");
  }
  const marketplace = readMarketplacePublishTarget();
  const itemPayloadText = readText(marketplacePublishForm, "item_payload");
  const itemPayload = shouldReuseMarketplaceImportField("item_payload", sourceUrl)
    ? parseOptionalJsonObject(itemPayloadText, "Item payload JSON")
    : {};
  const mergedItemPayload = mergeShopeeCategoryAttributesIntoItemPayload(itemPayload);
  const descriptionPlainText = shouldReuseMarketplaceImportField("description_plain_text", sourceUrl)
    ? (readOptionalText(marketplacePublishForm, "description_plain_text") ?? null)
    : null;
  const notes = shouldReuseMarketplaceImportField("notes", sourceUrl)
    ? (readOptionalText(marketplacePublishForm, "notes") ?? null)
    : null;
  return {
    url: "/catalog/import-marketplace-source",
    method: "POST",
    body: {
      marketplace,
      source_url: sourceUrl,
      item: mergedItemPayload,
      description_plain_text: descriptionPlainText,
      notes,
    },
  };
}

function applyMarketplaceDraftToForm(draft) {
  if (!isPlainObject(draft)) {
    return;
  }
  if (draft.draft_item) {
    const nextPayload = isPlainObject(draft.draft_item) ? { ...draft.draft_item } : draft.draft_item;
    if (isPlainObject(nextPayload) && typeof draft.title === "string" && draft.title.trim()) {
      nextPayload.title = draft.title.trim();
    }
    if (
      isPlainObject(nextPayload) &&
      !nextPayload.category_id &&
      isPlainObject(draft.preflight) &&
      typeof draft.preflight.category_id === "string" &&
      draft.preflight.category_id.trim()
    ) {
      nextPayload.category_id = draft.preflight.category_id.trim();
    }
    marketplacePublishForm.elements.namedItem("item_payload").value = JSON.stringify(
      nextPayload,
      null,
      2,
    );
  }
  if (typeof draft.description_plain_text === "string") {
    marketplacePublishForm.elements.namedItem("description_plain_text").value =
      draft.description_plain_text;
  }
  markMarketplaceImportAutoState(
    "draft",
    readText(marketplacePublishForm, "source_url"),
  );
  persistMarketplaceDraftSessionState();
}

function extractMarketplaceNormalizedItem(result) {
  if (!isPlainObject(result)) {
    return null;
  }
  if (isPlainObject(result.normalized_item)) {
    return result.normalized_item;
  }
  if (isPlainObject(result.detail) && isPlainObject(result.detail.normalized_item)) {
    return result.detail.normalized_item;
  }
  if (isPlainObject(result.response)) {
    if (isPlainObject(result.response.normalized_item)) {
      return result.response.normalized_item;
    }
    if (isPlainObject(result.response.detail) && isPlainObject(result.response.detail.normalized_item)) {
      return result.response.detail.normalized_item;
    }
  }
  return null;
}

function applyMarketplaceNormalizedItemToForm(result, origin = "validation") {
  const normalizedItem = extractMarketplaceNormalizedItem(result);
  if (!isPlainObject(normalizedItem)) {
    return false;
  }
  marketplacePublishForm.elements.namedItem("item_payload").value = JSON.stringify(
    normalizedItem,
    null,
    2,
  );
  markMarketplaceImportAutoState(
    origin,
    readText(marketplacePublishForm, "source_url"),
  );
  persistMarketplaceDraftSessionState();
  return true;
}

function applyMarketplaceImportToForm(result) {
  if (!isPlainObject(result)) {
    return;
  }
  if (result.source_url) {
    marketplacePublishForm.elements.namedItem("source_url").value = result.source_url;
  }
  if (isPlainObject(result.draft)) {
    applyMarketplaceDraftToForm(result.draft);
  }
  markMarketplaceImportAutoState("source-import", result.source_url || "");
  persistMarketplaceDraftSessionState();
}

function loadShopeeCategoryAttributesIntoItemPayload() {
  const marketplace = readMarketplacePublishTarget();
  if (marketplace !== "shopee") {
    throw new Error("Load Shopee Category Attributes is only available when Target Marketplace is shopee.");
  }

  const categoryAttributes = resolveShopeeCategoryAttributesForManualLoad();
  const currentItemPayload = parseOptionalJsonObject(
    readText(marketplacePublishForm, "item_payload"),
    "Item payload JSON",
  );
  const mergedPayload = {
    ...currentItemPayload,
    category_attribute_requirements: categoryAttributes,
  };
  delete mergedPayload.category_attributes;
  delete mergedPayload.shopee_category_attributes;
  const attributeCount = categoryAttributes.length;

  const shopeeAttributesField = marketplacePublishForm.elements.namedItem("shopee_category_attributes");
  if (shopeeAttributesField) {
    shopeeAttributesField.value = JSON.stringify(categoryAttributes, null, 2);
  }

  marketplacePublishForm.elements.namedItem("item_payload").value = JSON.stringify(
    mergedPayload,
    null,
    2,
  );
  persistMarketplaceDraftSessionState();
  setResult("Shopee category attributes loaded into Item Payload JSON.", {
    response: {
      summary: `Loaded ${attributeCount} Shopee category attribute definition(s) into category_attribute_requirements. Draft actions will now carry that metadata forward.`,
      category_attribute_requirements: mergedPayload.category_attribute_requirements,
    },
  });
}

function applyMarketplaceIdeaDraftToForm(result) {
  if (!isPlainObject(result)) {
    return;
  }
  if (typeof result.product_idea === "string") {
    marketplacePublishForm.elements.namedItem("product_idea").value = result.product_idea;
  }
  if (typeof result.market_analysis?.marketplace === "string") {
    marketplacePublishForm.elements.namedItem("price_research_marketplace").value =
      result.market_analysis.marketplace;
  }
  if (typeof result.market_analysis?.search_url === "string") {
    marketplacePublishForm.elements.namedItem("price_research_url").value =
      result.market_analysis.search_url;
  }
  if (isPlainObject(result.draft)) {
    applyMarketplaceDraftToForm(result.draft);
  }
  persistMarketplaceDraftSessionState();
}

function buildMarketplaceValidationFeedbackNote(result, origin = "validation") {
  const baseNotes = readOptionalText(marketplacePublishForm, "notes") ?? null;
  const detail = isPlainObject(result?.detail)
    ? result.detail
    : isPlainObject(result?.response?.detail)
      ? result.response.detail
      : null;
  if (!isPlainObject(detail)) {
    return baseNotes;
  }

  const summary = String(detail.summary || detail.message || "").trim();
  const hints = Array.isArray(detail.hints)
    ? detail.hints.map((hint) => String(hint || "").trim()).filter(Boolean)
    : [];
  const issues = Array.isArray(detail.issues)
    ? detail.issues
        .map((issue) => {
          if (!isPlainObject(issue)) {
            return "";
          }
          const field = String(issue.field || "").trim();
          const message = String(issue.message || "").trim();
          return [field, message].filter(Boolean).join(": ");
        })
        .filter(Boolean)
    : [];

  const feedbackLines = [
    `Auto feedback after ${origin}:`,
    summary || "Mercado Livre rejected the previous payload.",
    ...hints.slice(0, 4).map((hint) => `Hint: ${hint}`),
    ...issues.slice(0, 4).map((issue) => `Issue: ${issue}`),
  ].filter(Boolean);

  if (!feedbackLines.length) {
    return baseNotes;
  }

  const feedbackBlock = feedbackLines.join("\n");
  if (!baseNotes) {
    return feedbackBlock;
  }
  if (baseNotes.includes(feedbackBlock)) {
    return baseNotes;
  }
  return `${baseNotes}\n\n${feedbackBlock}`;
}

async function rerunMarketplaceDraftFromCurrentForm({ button, origin, feedbackResult } = {}) {
  const originLabel = describeMarketplaceDraftOrigin(origin);
  setMarketplaceDraftRefinementTrace(
    "RUNNING",
    `Calling /catalog/draft-marketplace-listing for ${originLabel} at ${new Date().toLocaleTimeString()}.`,
    "warn",
  );
  const request = buildMarketplaceDraftPayload({
    notesOverride: buildMarketplaceValidationFeedbackNote(feedbackResult, origin),
    refinementOrigin: origin,
  });
  const result = await requestJson({
    ...request,
    label: "Marketplace draft refinement",
    button,
    showResults: false,
  });
  if (result) {
    applyMarketplaceDraftToForm(result);
    setMarketplaceDraftRefinementTrace(
      "DONE",
      `/catalog/draft-marketplace-listing completed for ${originLabel} at ${new Date().toLocaleTimeString()}.`,
      "ok",
    );
  } else {
    setMarketplaceDraftRefinementTrace(
      "FAILED",
      `/catalog/draft-marketplace-listing did not return a draft for ${originLabel}. Check backend logs or the Network tab.`,
      "bad",
    );
  }
  return result;
}

function buildAutonomyPayload() {
  const selectedProfile = getPreferredAgentProfile("autonomy");
  const title = readText(autonomyForm, "title");
  const category = readText(autonomyForm, "category");
  const priceRaw = readText(autonomyForm, "price");
  const costRaw = readText(autonomyForm, "cost");
  const stockRaw = readText(autonomyForm, "available_stock");
  const buyerQuestion = readOptionalText(autonomyForm, "buyer_question");
  const listingId = readOptionalText(autonomyForm, "listing_id");
  const hasDirectListing = Boolean(title || category || priceRaw || costRaw || stockRaw);

  if (hasDirectListing && (!title || !category || !priceRaw || !costRaw || !stockRaw)) {
    throw new Error(
      "Direct autonomous runs require title, category, price, cost, and available stock.",
    );
  }

  if (!hasDirectListing && !listingId) {
    throw new Error(
      "Autonomous runs require either direct listing fields or a marketplace listing id.",
    );
  }

  const body = {
    marketplace: readText(autonomyForm, "marketplace") || "mercadolivre",
    listing_id: listingId ?? null,
    cost: readNumber(autonomyForm, "cost"),
    competitor_prices: parseNumberList(readText(autonomyForm, "competitor_prices")),
    views_last_7d: readNumber(autonomyForm, "views_last_7d"),
    sales_last_30d: readNumber(autonomyForm, "sales_last_30d"),
    conversion_rate: readNumber(autonomyForm, "conversion_rate"),
    business_goal:
      readText(autonomyForm, "business_goal") ||
      selectedProfile?.business_goal ||
      "maximize_profit_and_engagement",
    buyer_question: buyerQuestion,
    tone: readText(autonomyForm, "tone") || selectedProfile?.tone || "helpful",
    policy_mode: readText(autonomyForm, "policy_mode") || selectedProfile?.policy_mode || "suggest",
    min_margin_percent: readNumber(
      autonomyForm,
      "min_margin_percent",
      selectedProfile?.min_margin_percent ?? 10,
    ),
    target_position:
      readText(autonomyForm, "target_position") ||
      selectedProfile?.target_position ||
      "competitive",
    max_price_change_percent: readNumber(
      autonomyForm,
      "max_price_change_percent",
      selectedProfile?.max_price_change_percent ?? 8,
    ),
  };

  if (hasDirectListing) {
    body.listing = buildListingContext(autonomyForm);
  }

  return {
    url: "/autonomy/run",
    method: "POST",
    body,
  };
}

function buildQuickAutonomyPayload() {
  const selectedProfile = getPreferredAgentProfile("autonomy");
  const listingId = readOptionalText(quickAutonomyForm, "listing_id");
  const title = readOptionalText(quickAutonomyForm, "title");
  const priceText = readOptionalText(quickAutonomyForm, "price");
  const costText = readOptionalText(quickAutonomyForm, "cost");
  const stockText = readOptionalText(quickAutonomyForm, "available_stock");
  const category = readOptionalText(quickAutonomyForm, "category") || "general";
  const marketplace = readText(quickAutonomyForm, "marketplace") || "manual";

  if (!listingId && !title) {
    throw new Error("Quick autonomy needs at least a title or a listing id.");
  }

  const body = {
    marketplace,
    listing_id: listingId ?? null,
    cost: readNumber(quickAutonomyForm, "cost", 0),
    competitor_prices: [],
    views_last_7d: 0,
    sales_last_30d: 0,
    conversion_rate: 0,
    business_goal:
      selectedProfile?.business_goal || "maximize_profit_and_engagement",
    tone: selectedProfile?.tone || "helpful",
    policy_mode: selectedProfile?.policy_mode || "suggest",
    min_margin_percent: selectedProfile?.min_margin_percent ?? 10,
    target_position: selectedProfile?.target_position || "competitive",
    max_price_change_percent: selectedProfile?.max_price_change_percent ?? 8,
  };

  if (!listingId || marketplace === "manual") {
    if (!title || !priceText || !costText) {
      throw new Error("Quick direct runs need title, price, and cost.");
    }
    body.listing = {
      marketplace: "manual",
      listing_id: listingId ?? null,
      title,
      category,
      price: readNumber(quickAutonomyForm, "price"),
      cost: readNumber(quickAutonomyForm, "cost"),
      available_stock: readNumber(quickAutonomyForm, "available_stock", 10),
      competitor_prices: [],
      views_last_7d: 0,
      sales_last_30d: 0,
      conversion_rate: 0,
      attributes: {},
    };
  }

  return {
    url: "/autonomy/run",
    method: "POST",
    body,
  };
}

function buildSellerSyncPayload() {
  const selectedProfile = getPreferredAgentProfile("seller_sync");
  const sellerId = readOptionalText(sellerSyncForm, "seller_id");
  return {
    url: "/operations/sync-seller-listings",
    method: "POST",
    body: {
      marketplace: readText(sellerSyncForm, "marketplace") || "mercadolivre",
      seller_id: sellerId ?? null,
      cost: readNumber(sellerSyncForm, "cost"),
      limit: readNumber(sellerSyncForm, "limit", 10),
      competitor_prices: parseNumberList(readText(sellerSyncForm, "competitor_prices")),
      views_last_7d: readNumber(sellerSyncForm, "views_last_7d"),
      sales_last_30d: readNumber(sellerSyncForm, "sales_last_30d"),
      conversion_rate: readNumber(sellerSyncForm, "conversion_rate"),
      business_goal:
        readText(sellerSyncForm, "business_goal") ||
        selectedProfile?.business_goal ||
        "maximize_profit_and_engagement",
    },
  };
}

function buildGtinScanPayload() {
  const rawListingIds = readText(gtinScanForm, "listing_ids")
    .split(/\r?\n/)
    .map((value) => value.trim())
    .filter(Boolean);
  const typedSourceUrls = readText(gtinScanForm, "source_urls")
    .split(/\r?\n/)
    .map((value) => value.trim())
    .filter(Boolean);
  const capturedFallbackSourceUrls = normalizeCapturedSourceItems(capturedSourceItems).map(
    (item) => item.source_url,
  );
  const sourceUrls = typedSourceUrls.length ? typedSourceUrls : capturedFallbackSourceUrls;
  const activeSourceUrlSet = new Set(sourceUrls);
  const activeCapturedSourceItems = capturedSourceItems.filter((item) =>
    item && typeof item === "object" && activeSourceUrlSet.has(String(item.source_url || "").trim()),
  );
  const listingIds = activeCapturedSourceItems.length ? [] : rawListingIds;

  return {
    url: "/operations/scan-seller-gtin",
    method: "POST",
    body: {
      marketplace: readText(gtinScanForm, "marketplace") || "mercadolivre",
      seller_id: readOptionalText(gtinScanForm, "seller_id") ?? null,
      listing_ids: listingIds,
      source_urls: sourceUrls,
      captured_source_items: activeCapturedSourceItems,
      category_id: readOptionalText(gtinScanForm, "category_id") ?? null,
      limit: readNumber(gtinScanForm, "limit", 20),
    },
  };
}

function defaultAgentDraft() {
  return {
    id: "",
    name: "",
    description: "",
    system_prompt: DEFAULT_AGENT_SYSTEM_PROMPT,
    business_goal: "maximize_profit_and_engagement",
    tone: "helpful",
    policy_mode: "suggest",
    min_margin_percent: 10,
    target_position: "competitive",
    max_price_change_percent: 8,
    enabled: true,
    is_active: false,
    active_scopes: [],
  };
}

function getSelectedAgentProfile() {
  return agentProfiles.find((item) => item.id === selectedAgentId) || null;
}

function getActiveAgentProfile(scope) {
  return (
    agentProfiles.find((profile) =>
      Array.isArray(profile.active_scopes) &&
      profile.active_scopes.includes(scope) &&
      profile.enabled !== false,
    ) || null
  );
}

function getPreferredAgentProfile(scope) {
  return getActiveAgentProfile(scope) || getSelectedAgentProfile() || null;
}

function readAgentScopeSelection() {
  return Array.from(agentProfileForm.querySelectorAll('input[name="active_scopes"]:checked')).map(
    (element) => element.value,
  );
}

function formatAgentScopeLabel(scope) {
  return AGENT_SCOPE_OPTIONS.find((item) => item.value === scope)?.label || scope;
}

function formatAgentScopes(scopes) {
  if (!Array.isArray(scopes) || scopes.length === 0) {
    return "no scopes";
  }
  return scopes.map((scope) => formatAgentScopeLabel(scope)).join(", ");
}

function formatAgentUpdatedAt(value) {
  if (!value) {
    return "Unknown";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return "Unknown";
  }
  return parsed.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatTimestamp(value) {
  if (!value) {
    return "Unknown";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return "Unknown";
  }
  return parsed.toLocaleString([], {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatMoney(value) {
  const parsed = Number(value);
  if (Number.isNaN(parsed)) {
    return "-";
  }
  return parsed.toFixed(2);
}

function formatPercent(value) {
  const parsed = Number(value);
  if (Number.isNaN(parsed)) {
    return "-";
  }
  return `${parsed.toFixed(1)}%`;
}

function truncateText(value, maxLength = 120) {
  if (!value) {
    return "-";
  }
  return value.length > maxLength ? `${value.slice(0, maxLength - 1)}...` : value;
}

function listingLabel(record) {
  if (!record) {
    return "-";
  }
  return record.external_listing_id
    ? `${record.listing_title || record.title} (${record.external_listing_id})`
    : record.listing_title || record.title || "-";
}

function createDataCell(value, className = "") {
  const cell = document.createElement("td");
  if (className) {
    cell.className = className;
  }
  cell.textContent = value;
  return cell;
}

function renderRecordRows(body, rows, columns, rowBuilder, emptyMessage) {
  body.innerHTML = "";
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = columns;
    cell.className = "dataTableEmpty";
    cell.textContent = emptyMessage;
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }

  for (const rowData of rows) {
    const row = rowBuilder(rowData);
    body.appendChild(row);
  }
}

function fillAgentProfileForm(profile) {
  const draft = profile || defaultAgentDraft();
  agentProfileForm.elements.namedItem("agent_id").value = draft.id || "";
  agentProfileForm.elements.namedItem("name").value = draft.name || "";
  agentProfileForm.elements.namedItem("description").value = draft.description || "";
  agentProfileForm.elements.namedItem("system_prompt").value =
    draft.system_prompt || DEFAULT_AGENT_SYSTEM_PROMPT;
  agentProfileForm.elements.namedItem("business_goal").value =
    draft.business_goal || "maximize_profit_and_engagement";
  agentProfileForm.elements.namedItem("tone").value = draft.tone || "helpful";
  agentProfileForm.elements.namedItem("policy_mode").value = draft.policy_mode || "suggest";
  agentProfileForm.elements.namedItem("min_margin_percent").value = String(
    draft.min_margin_percent ?? 10,
  );
  agentProfileForm.elements.namedItem("target_position").value =
    draft.target_position || "competitive";
  agentProfileForm.elements.namedItem("max_price_change_percent").value = String(
    draft.max_price_change_percent ?? 8,
  );
  agentProfileForm.elements.namedItem("enabled").checked = draft.enabled !== false;
  const checkedScopes = new Set(Array.isArray(draft.active_scopes) ? draft.active_scopes : []);
  agentProfileForm.querySelectorAll('input[name="active_scopes"]').forEach((element) => {
    element.checked = checkedScopes.has(element.value);
  });
}

function syncAgentButtons() {
  const hasSelection = Boolean(selectedAgentId);
  activateAgentButton.disabled = !hasSelection;
  deleteAgentButton.disabled = !hasSelection;
  applyAgentDefaultsButton.disabled = !hasSelection;
  saveAgentButton.textContent = hasSelection ? "Update Agent" : "Save Agent";
}

function selectAgent(profileId) {
  selectedAgentId = profileId;
  const profile = agentProfiles.find((item) => item.id === profileId) || null;
  fillAgentProfileForm(profile);
  syncAgentButtons();
  renderAgentProfiles();
  if (profile) {
    agentProfileMeta.textContent = profile.is_active
      ? `Selected ${profile.name}. Active for ${formatAgentScopes(profile.active_scopes)}.`
      : `Selected ${profile.name}. No active scopes assigned.`;
  }
}

function clearAgentSelection() {
  selectedAgentId = null;
  fillAgentProfileForm(null);
  syncAgentButtons();
  renderAgentProfiles();
  agentProfileMeta.textContent =
    "Fill out the form to create a new persistent agent profile.";
}

function renderAgentProfiles() {
  agentList.innerHTML = "";

  if (!agentProfiles.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 7;
    cell.className = "agentEmptyState";
    cell.textContent = "No agent profiles saved yet.";
    row.appendChild(cell);
    agentList.appendChild(row);
    return;
  }

  for (const profile of agentProfiles) {
    const row = document.createElement("tr");
    row.className = [
      "agentRow",
      profile.id === selectedAgentId ? "agentRowSelected" : "",
      profile.is_active ? "agentRowActive" : "",
      profile.enabled ? "" : "agentRowDisabled",
    ]
      .filter(Boolean)
      .join(" ");
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-pressed", profile.id === selectedAgentId ? "true" : "false");

    const nameCell = document.createElement("td");
    const nameBlock = document.createElement("div");
    nameBlock.className = "agentNameBlock";
    const name = document.createElement("div");
    name.className = "agentName";
    name.textContent = profile.name;
    const description = document.createElement("div");
    description.className = "agentRowDescription";
    description.textContent =
      profile.description || profile.system_prompt.slice(0, 110) || "No description provided.";
    nameBlock.appendChild(name);
    nameBlock.appendChild(description);
    nameCell.appendChild(nameBlock);

    const statusCell = document.createElement("td");
    statusCell.className = "agentStatusCell";
    if (profile.is_active) {
      const activeBadge = document.createElement("span");
      activeBadge.className = "agentBadge";
      activeBadge.textContent = "Scoped";
      statusCell.appendChild(activeBadge);
    }
    const enabledBadge = document.createElement("span");
    enabledBadge.className = profile.enabled ? "agentBadge agentBadgeMuted" : "agentBadge agentBadgeDanger";
    enabledBadge.textContent = profile.enabled ? "Enabled" : "Disabled";
    statusCell.appendChild(enabledBadge);

    const modeCell = document.createElement("td");
    modeCell.textContent = profile.policy_mode;

    const scopesCell = document.createElement("td");
    if (Array.isArray(profile.active_scopes) && profile.active_scopes.length) {
      scopesCell.className = "agentScopesCell";
      for (const scope of profile.active_scopes) {
        const badge = document.createElement("span");
        badge.className = "agentBadge agentBadgeScope";
        badge.textContent = formatAgentScopeLabel(scope);
        scopesCell.appendChild(badge);
      }
    } else {
      scopesCell.className = "agentScopesCell agentScopesEmpty";
      scopesCell.textContent = "None";
    }

    const goalCell = document.createElement("td");
    goalCell.className = "agentGoalCell";
    goalCell.textContent = profile.business_goal;

    const toneCell = document.createElement("td");
    toneCell.textContent = profile.tone;

    const updatedCell = document.createElement("td");
    updatedCell.className = "agentUpdatedCell";
    updatedCell.textContent = formatAgentUpdatedAt(profile.updated_at);

    row.appendChild(nameCell);
    row.appendChild(statusCell);
    row.appendChild(scopesCell);
    row.appendChild(modeCell);
    row.appendChild(goalCell);
    row.appendChild(toneCell);
    row.appendChild(updatedCell);

    const handleSelect = () => {
      selectAgent(profile.id);
    };

    row.addEventListener("click", handleSelect);
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        handleSelect();
      }
    });
    agentList.appendChild(row);
  }
}

function buildAgentProfilePayload() {
  const name = readText(agentProfileForm, "name");
  const systemPrompt = readText(agentProfileForm, "system_prompt");
  if (!name) {
    throw new Error("Agent name is required.");
  }
  if (!systemPrompt) {
    throw new Error("System prompt is required.");
  }

  return {
    name,
    description: readText(agentProfileForm, "description"),
    system_prompt: systemPrompt,
    business_goal:
      readText(agentProfileForm, "business_goal") || "maximize_profit_and_engagement",
    tone: readText(agentProfileForm, "tone") || "helpful",
    policy_mode: readText(agentProfileForm, "policy_mode") || "suggest",
    min_margin_percent: readNumber(agentProfileForm, "min_margin_percent", 10),
    target_position: readText(agentProfileForm, "target_position") || "competitive",
    max_price_change_percent: readNumber(agentProfileForm, "max_price_change_percent", 8),
    enabled: readChecked(agentProfileForm, "enabled"),
    active_scopes: readAgentScopeSelection(),
  };
}

function applyAgentDefaultsToForms(profile) {
  if (!profile) {
    throw new Error("Choose an agent profile first.");
  }

  for (const form of [autonomyForm, manualListingForm]) {
    form.elements.namedItem("business_goal").value = profile.business_goal;
    form.elements.namedItem("tone").value = profile.tone;
    form.elements.namedItem("policy_mode") &&
      (form.elements.namedItem("policy_mode").value = profile.policy_mode);
    form.elements.namedItem("min_margin_percent").value = String(profile.min_margin_percent);
    form.elements.namedItem("target_position").value = profile.target_position;
    form.elements.namedItem("max_price_change_percent") &&
      (form.elements.namedItem("max_price_change_percent").value = String(
        profile.max_price_change_percent,
      ));
  }

  agentProfileMeta.textContent = `Applied defaults from ${profile.name} to the autonomy forms.`;
  setResult("Agent defaults applied.", {
    agent_profile: profile,
    applied_to: ["autonomyForm", "manualListingForm"],
  });
}

function safeStringify(value) {
  if (typeof value === "string") {
    return value;
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return `Could not serialize result payload. ${message}`;
  }
}

function getRenderedResultText() {
  if (lastRenderedText === null) {
    lastRenderedText = safeStringify(lastResultPayload);
  }
  return lastRenderedText;
}

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function formatResultValue(value) {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  if (typeof value === "boolean") {
    return value ? "Yes" : "No";
  }
  return String(value);
}

function titleCaseFromKey(value) {
  return String(value)
    .replace(/_/g, " ")
    .replace(/\b\w/g, (match) => match.toUpperCase());
}

function setJsonVisibility(visible) {
  resultJsonVisible = visible;
  resultConsole.hidden = !visible;
  toggleJsonButton.textContent = visible ? "Hide JSON" : "Show JSON";
  toggleJsonButton.setAttribute("aria-expanded", String(visible));
  if (visible) {
    resultConsole.textContent = getRenderedResultText();
  }
}

function createResultSection(title, tone = "") {
  const section = document.createElement("section");
  section.className = "resultSection";
  const toneClass = {
    ok: "resultToneOk",
    warn: "resultToneWarn",
    bad: "resultToneBad",
  }[tone];
  if (toneClass) {
    section.classList.add(toneClass);
  }

  if (title) {
    const heading = document.createElement("h3");
    heading.className = "resultSectionTitle";
    heading.textContent = title;
    section.appendChild(heading);
  }

  return section;
}

function appendTextSection(container, title, text, tone = "") {
  const normalized = formatResultValue(text);
  if (!normalized) {
    return;
  }
  const section = createResultSection(title, tone);
  const body = document.createElement("div");
  body.className = "resultText";
  body.textContent = normalized;
  section.appendChild(body);
  container.appendChild(section);
}

function appendListSection(container, title, items, tone = "") {
  const normalized = Array.isArray(items)
    ? items
        .map((item) => formatResultValue(item))
        .filter(Boolean)
    : [];
  if (!normalized.length) {
    return;
  }

  const section = createResultSection(title, tone);
  const list = document.createElement("ul");
  list.className = "resultList";
  for (const item of normalized) {
    const li = document.createElement("li");
    li.textContent = item;
    list.appendChild(li);
  }
  section.appendChild(list);
  container.appendChild(section);
}

function appendLinkListSection(container, title, items, tone = "") {
  const normalized = Array.isArray(items)
    ? items
        .map((item) => {
          if (!isPlainObject(item)) {
            return null;
          }
          const href = formatResultValue(item.href);
          if (!href) {
            return null;
          }
          return {
            href,
            label: formatResultValue(item.label) || href,
            meta: formatResultValue(item.meta) || "",
          };
        })
        .filter(Boolean)
    : [];
  if (!normalized.length) {
    return;
  }

  const section = createResultSection(title, tone);
  const list = document.createElement("div");
  list.className = "resultLinkList";

  for (const item of normalized) {
    const row = document.createElement("div");
    row.className = "resultLinkItem";

    const anchor = document.createElement("a");
    anchor.className = "resultLinkAnchor";
    anchor.href = item.href;
    anchor.target = "_blank";
    anchor.rel = "noreferrer noopener";
    anchor.textContent = item.label;

    row.appendChild(anchor);

    if (item.meta) {
      const metaText = document.createElement("div");
      metaText.className = "resultLinkMeta";
      metaText.textContent = item.meta;
      row.appendChild(metaText);
    }

    list.appendChild(row);
  }

  section.appendChild(list);
  container.appendChild(section);
}

function appendKeyValueSection(container, title, entries, tone = "") {
  const normalized = Array.isArray(entries)
    ? entries
        .map(([label, value]) => [label, formatResultValue(value)])
        .filter(([, value]) => value)
    : [];
  if (!normalized.length) {
    return;
  }

  const section = createResultSection(title, tone);
  const grid = document.createElement("div");
  grid.className = "resultKeyGrid";

  for (const [label, value] of normalized) {
    const item = document.createElement("div");
    item.className = "resultKeyItem";

    const key = document.createElement("span");
    key.className = "resultKeyLabel";
    key.textContent = label;

    const text = document.createElement("span");
    text.className = "resultKeyValue";
    text.textContent = value;

    item.appendChild(key);
    item.appendChild(text);
    grid.appendChild(item);
  }

  section.appendChild(grid);
  container.appendChild(section);
}

function extractRequestEnvelope(payload) {
  const request = isPlainObject(payload?.request) ? payload.request : null;
  const body = isPlainObject(request?.body)
    ? request.body
    : isPlainObject(payload?.request)
      ? payload.request
      : null;
  return { request, body };
}

function buildListingContextEntries(source) {
  if (!isPlainObject(source)) {
    return [];
  }

  const item = isPlainObject(source.item)
    ? source.item
    : isPlainObject(source.listing)
      ? source.listing
      : source;

  const entries = [
    ["Marketplace", source.marketplace || item.marketplace],
    ["Source URL", source.source_url],
    [
      "Source URLs",
      Array.isArray(source.source_urls) && source.source_urls.length
        ? String(source.source_urls.length)
        : null,
    ],
    [
      "Captured Source Items",
      Array.isArray(source.captured_source_items) && source.captured_source_items.length
        ? String(source.captured_source_items.length)
        : null,
    ],
    ["Title", item.title],
    ["Category", item.category_id || item.category],
    ["Price", item.price],
    ["Currency", item.currency_id],
    ["Listing Type", item.listing_type_id],
    ["Listing ID", source.listing_id || item.listing_id],
  ];

  const pictures = Array.isArray(item.pictures) ? item.pictures : [];
  if (pictures.length) {
    entries.push(["Pictures", String(pictures.length)]);
  }

  return entries;
}

function buildCapturedSourcePreviewItems(source, limit = 8) {
  if (!isPlainObject(source)) {
    return [];
  }

  const capturedItems = Array.isArray(source.captured_source_items)
    ? source.captured_source_items
        .filter((item) => isPlainObject(item) && formatResultValue(item.source_url))
        .slice(0, limit)
        .map((item) => {
          const title = formatResultValue(item.title);
          const sourceUrl = formatResultValue(item.source_url);
          return title && title !== sourceUrl ? `${title} (${sourceUrl})` : sourceUrl;
        })
    : [];

  if (capturedItems.length) {
    return capturedItems;
  }

  return Array.isArray(source.source_urls)
    ? source.source_urls
        .map((value) => formatResultValue(value))
        .filter(Boolean)
        .slice(0, limit)
    : [];
}

function buildTryWithoutGtinLinkItems(items) {
  if (!Array.isArray(items)) {
    return [];
  }

  return items
    .filter((item) => isPlainObject(item) && formatResultValue(item.source_url))
    .map((item) => {
      const href = formatResultValue(item.source_url);
      const title = formatResultValue(item.title) || href;
      const categoryName = formatResultValue(item.category_name);
      const categoryId = formatResultValue(item.category_id);
      const recommendedAction = formatResultValue(item.recommended_action);
      const category =
        categoryName && categoryId
          ? `${categoryName} (${categoryId})`
          : categoryName || categoryId || "";
      const meta = [category, recommendedAction].filter(Boolean).join(" | ");
      return {
        href,
        label: title,
        meta,
      };
    });
}

function buildGenericEntries(object, limit = 8) {
  if (!isPlainObject(object)) {
    return [];
  }
  const entries = [];
  for (const [key, value] of Object.entries(object)) {
    if (isPlainObject(value) || Array.isArray(value)) {
      continue;
    }
    const normalized = formatResultValue(value);
    if (!normalized) {
      continue;
    }
    entries.push([titleCaseFromKey(key), normalized]);
    if (entries.length >= limit) {
      break;
    }
  }
  return entries;
}

function buildIssueItems(issues) {
  if (!Array.isArray(issues)) {
    return [];
  }
  return issues
    .map((issue) => {
      if (!isPlainObject(issue)) {
        return null;
      }
      const message = formatResultValue(issue.message);
      const detail = formatResultValue(issue.detail);
      const field =
        formatResultValue(issue.resolved_field) ||
        formatResultValue(issue.field);
      const rawField = formatResultValue(issue.raw_field);
      const code = formatResultValue(issue.code);
      if (!message && !detail && !field && !code) {
        return null;
      }
      const parts = [];
      if (field) {
        parts.push(field);
      }
      if (message) {
        parts.push(message);
      }
      if (detail && detail !== message) {
        parts.push(detail);
      }
      if (rawField && rawField !== field) {
        parts.push(`Mercado Livre field: ${rawField}`);
      }
      if (code) {
        parts.push(`code: ${code}`);
      }
      return parts.join(" - ");
    })
    .filter(Boolean);
}

function buildPreflightAttributeItems(preflight, key) {
  if (!isPlainObject(preflight) || !Array.isArray(preflight[key])) {
    return [];
  }
  return preflight[key]
    .map((attribute) => {
      if (!isPlainObject(attribute)) {
        return null;
      }
      const name = formatResultValue(attribute.name);
      const id = formatResultValue(attribute.id);
      const nameWithId =
        name && id && name.trim().toUpperCase() !== id.trim().toUpperCase()
          ? `${name} (${id})`
          : name || id;
      const source = formatResultValue(attribute.source);
      const groupName = formatResultValue(attribute.attribute_group_name);
      if (!name) {
        if (!id) {
          return null;
        }
      }
      const valueType = formatResultValue(attribute.value_type);
      const sampleValues = Array.isArray(attribute.sample_values)
        ? attribute.sample_values
            .map((value) => formatResultValue(value))
            .filter(Boolean)
            .slice(0, 3)
        : [];
      const parts = [];
      parts.push(valueType ? `${nameWithId} (${valueType})` : nameWithId);
      if (groupName) {
        parts.push(`grupo: ${groupName}`);
      }
      if (sampleValues.length) {
        parts.push(`exemplos: ${sampleValues.join(", ")}`);
      }
      if (source) {
        parts.push(`source: ${source}`);
      }
      return parts.join(" - ");
    })
    .filter(Boolean);
}

function buildDecisionChainItems(decisionChain) {
  if (!Array.isArray(decisionChain)) {
    return [];
  }
  return decisionChain
    .map((step) => {
      if (!isPlainObject(step)) {
        return null;
      }
      const label = formatResultValue(step.label);
      const detail = formatResultValue(step.detail);
      const status = formatResultValue(step.status);
      const prefix = [label, status].filter(Boolean).join(" - ");
      if (prefix && detail) {
        return `${prefix}: ${detail}`;
      }
      return prefix || detail;
    })
    .filter(Boolean);
}

function buildCatalogLookupItems(catalogLookup) {
  if (!isPlainObject(catalogLookup) || !catalogLookup.attempted) {
    return [];
  }
  const items = [];
  const catalogProductId = formatResultValue(catalogLookup.catalog_product_id);
  const name = formatResultValue(catalogLookup.name);
  const query = formatResultValue(catalogLookup.query);
  const strategy = formatResultValue(catalogLookup.query_strategy);
  const reason = formatResultValue(catalogLookup.reason);
  if (catalogProductId || name) {
    items.push(
      `Catalog match: ${[catalogProductId, name].filter(Boolean).join(" - ")}`,
    );
  }
  if (query || strategy) {
    items.push(`Catalog query: ${[strategy, query].filter(Boolean).join(" - ")}`);
  }
  if (reason) {
    items.push(reason);
  }
  return items;
}

function appendDraftSections(container, draft, { title = "Draft Ready", includeMeta = true } = {}) {
  const preflight = isPlainObject(draft.preflight) ? draft.preflight : null;
  const gtinAnalysis = isPlainObject(draft.gtin_analysis) ? draft.gtin_analysis : null;
  const targetMarketplaceLabel = formatMarketplaceName(draft.marketplace);
  const conditionalPreflight =
    (isPlainObject(draft.conditional_preflight) && draft.conditional_preflight) ||
    (isPlainObject(gtinAnalysis?.conditional_preflight) ? gtinAnalysis.conditional_preflight : null);
  const catalogLookup =
    (isPlainObject(draft.catalog_lookup) && draft.catalog_lookup) ||
    (isPlainObject(gtinAnalysis?.catalog_lookup) ? gtinAnalysis.catalog_lookup : null);
  const gtinDecisionSource =
    formatResultValue(draft.gtin_decision_source) || formatResultValue(gtinAnalysis?.gtin_decision_source);
  const gtinDecisionChain = Array.isArray(gtinAnalysis?.decision_chain) ? gtinAnalysis.decision_chain : [];
  const blockingIssues = Array.isArray(draft.blocking_issues) ? draft.blocking_issues : [];

  appendTextSection(
    container,
    title,
    draft.title
      ? `Suggested title: ${draft.title}. This is only a ${targetMarketplaceLabel} draft and has not been published yet.`
      : `A new ${targetMarketplaceLabel} draft is ready for review. It has not been published yet.`,
    "ok",
  );

  if (includeMeta) {
    appendKeyValueSection(
      container,
      "Draft Details",
      [
        ["Marketplace", draft.marketplace],
        ["Draft Source", draft.source],
        ["Title", draft.title],
        ["Target Category", draft.draft_item?.category_id],
        ["GTIN Status", gtinAnalysis?.status],
        ["GTIN Decision Source", gtinDecisionSource],
        [
          "Required Attributes",
          Array.isArray(preflight?.required_attributes) ? preflight.required_attributes.length : null,
        ],
        [
          "Conditional Required",
          Array.isArray(preflight?.conditional_required_attributes)
            ? preflight.conditional_required_attributes.length
            : null,
        ],
      ],
      "ok",
    );
  }

  if (gtinAnalysis) {
    appendKeyValueSection(
      container,
      "GTIN Check",
      [
        ["Status", gtinAnalysis.status],
        ["Summary", gtinAnalysis.summary],
        ["Recommended Action", gtinAnalysis.recommended_action],
        ["Has GTIN", gtinAnalysis.has_gtin],
        ["Has EMPTY_GTIN_REASON", gtinAnalysis.has_empty_gtin_reason],
        ["Decision Source", gtinDecisionSource],
        ["Conditional Accepted Reason", conditionalPreflight?.accepted_missing_gtin],
        ["Conditional Requires GTIN", conditionalPreflight?.gtin_required],
        ["Catalog Candidate Found", catalogLookup?.matched],
      ],
      gtinAnalysis.status === "real_gtin_required" ? "bad" : "warn",
    );
    appendListSection(container, "GTIN Decision Chain", buildDecisionChainItems(gtinDecisionChain), "warn");
    appendListSection(container, "GTIN Hints", gtinAnalysis.hints, "warn");
    appendListSection(container, "Catalog Retry", buildCatalogLookupItems(catalogLookup), catalogLookup?.matched ? "ok" : "warn");
  }

  appendTextSection(container, "Description Draft", draft.description_plain_text);
  appendListSection(
    container,
    "Suggested Attributes",
    Array.isArray(draft.suggested_attributes)
      ? draft.suggested_attributes.map((attribute) =>
          isPlainObject(attribute)
            ? `${attribute.name || "Attribute"}: ${attribute.value || ""}`.trim()
            : null,
        )
      : [],
  );
  appendListSection(
    container,
    "Missing Required Attributes",
    buildPreflightAttributeItems(preflight, "missing_required_attributes"),
    "bad",
  );
  appendListSection(
    container,
    "Conditional Attributes To Review",
    buildPreflightAttributeItems(preflight, "missing_conditional_required_attributes"),
    "warn",
  );
  appendListSection(container, "Blocking Issues", blockingIssues, "bad");
  appendListSection(container, "Warnings To Review", draft.warnings, "warn");
  appendListSection(container, "Why The Draft Changed", draft.rationale);
  appendListSection(
    container,
    "Next Steps",
    buildDraftNextSteps(blockingIssues),
    "warn",
  );
}

function buildDraftNextSteps(blockingIssues) {
  if (!blockingIssues.length) {
    return [
      "Review the draft item JSON and description.",
      "Fill any missing required attributes shown above before publishing.",
      "Click Validate Listing Payload to check the payload with the selected target marketplace when that validation flow is implemented.",
      "Click Save Listing To Target Marketplace when you want the Web Admin to take the draft all the way through publish.",
    ];
  }

  const normalizedIssues = blockingIssues.map((issue) => String(issue || "").toLowerCase());
  const hasShippingBlocker = normalizedIssues.some(
    (issue) =>
      issue.includes("free shipping") ||
      issue.includes("shipping mode") ||
      issue.includes("shipping policy") ||
      issue.includes("shipping settings"),
  );
  const hasGtinBlocker = normalizedIssues.some(
    (issue) => issue.includes("gtin") || issue.includes("ean") || issue.includes("barcode"),
  );
  const steps = [];

  if (hasShippingBlocker) {
    steps.push(
      "Open the seller shipping settings in Mercado Livre and confirm the account/category still supports the shipping mode required for this offer.",
      "If free shipping is mandatory for this listing context, keep that policy enabled in Mercado Livre instead of trying to remove it from the draft payload.",
      "After updating the seller shipping configuration, click Draft With Agent again and then Validate Listing Payload.",
    );
  }
  if (hasGtinBlocker) {
    steps.push(
      "Add a real GTIN/EAN for this exact product, or attach a compatible catalog_product_id if Mercado Livre already has the item in catalog.",
      "Run Draft With Agent again only after the GTIN requirement has been satisfied.",
    );
  }
  if (!steps.length) {
    steps.push(
      "Resolve the blocking issues shown above before expecting Draft With Agent to improve the same payload automatically.",
      "If the blocker is about GTIN, shipping policy, or account configuration, fix that manual requirement first.",
      "After the blocking condition changes, click Draft With Agent again and then Validate Listing Payload.",
    );
  }
  steps.push("Use Save Listing To Target Marketplace only after the blockers are no longer present.");
  return steps;
}

function renderFriendlyErrorSummary(meta, payload) {
  const friendlyError = payload.friendly_error;
  const { request, body } = extractRequestEnvelope(payload);
  const preflight = isPlainObject(friendlyError.preflight) ? friendlyError.preflight : null;
  const conditionalPreflight =
    isPlainObject(friendlyError.conditional_preflight) ? friendlyError.conditional_preflight : null;
  const gtinAnalysis = isPlainObject(friendlyError.gtin_analysis) ? friendlyError.gtin_analysis : null;
  const catalogLookup = isPlainObject(friendlyError.catalog_lookup) ? friendlyError.catalog_lookup : null;
  const decisionChain = Array.isArray(friendlyError.decision_chain)
    ? friendlyError.decision_chain
    : Array.isArray(gtinAnalysis?.decision_chain)
      ? gtinAnalysis.decision_chain
      : [];

  appendTextSection(
    resultSummary,
    friendlyError.summary || meta,
    friendlyError.message && friendlyError.message !== friendlyError.summary
      ? friendlyError.message
      : meta,
    "bad",
  );
  appendListSection(resultSummary, "What To Fix Next", friendlyError.hints, "warn");
  appendKeyValueSection(
    resultSummary,
    "Mercado Livre Attribute Check",
    [
      ["Category", preflight?.category_id],
      [
        "Missing Required Attributes",
        Array.isArray(preflight?.missing_required_attributes)
          ? preflight.missing_required_attributes.length
          : null,
      ],
      [
        "Missing Conditional Attributes",
        Array.isArray(preflight?.missing_conditional_required_attributes)
          ? preflight.missing_conditional_required_attributes.length
          : null,
      ],
      ["Conditional Check Available", conditionalPreflight?.available],
      ["Conditional GTIN Required", conditionalPreflight?.gtin_required],
      ["Conditional GTIN Accepted", conditionalPreflight?.accepted_missing_gtin],
    ],
    "warn",
  );
  appendListSection(
    resultSummary,
    "Missing Required Attributes",
    buildPreflightAttributeItems(preflight, "missing_required_attributes"),
    "bad",
  );
  appendListSection(
    resultSummary,
    "Conditional Attributes To Review",
    buildPreflightAttributeItems(preflight, "missing_conditional_required_attributes"),
    "warn",
  );
  appendListSection(resultSummary, "Specific Issues", buildIssueItems(friendlyError.issues), "bad");
  appendKeyValueSection(
    resultSummary,
    "Listing Context",
    buildListingContextEntries(body),
  );
  appendKeyValueSection(
    resultSummary,
    "Request Context",
    [
      ["Method", request?.method],
      ["Endpoint", request?.url],
      ["Provider", friendlyError.provider],
      ["Operation", friendlyError.operation],
      ["Provider Status", friendlyError.provider_status_code],
      ["Saved As Learning", friendlyError.learning_recorded],
      ["GTIN Decision Source", friendlyError.gtin_decision_source || gtinAnalysis?.gtin_decision_source],
      ["Force Publish Attempted", friendlyError.force_publish_attempted],
      ["Final Rejection Source", friendlyError.final_rejection_source],
    ],
  );
  appendListSection(resultSummary, "GTIN Decision Chain", buildDecisionChainItems(decisionChain), "warn");
  appendListSection(resultSummary, "Catalog Retry", buildCatalogLookupItems(catalogLookup), catalogLookup?.matched ? "ok" : "warn");
}

function renderImportSummary(meta, payload) {
  const response = payload.response;
  const targetMarketplaceLabel = formatMarketplaceName(response.marketplace);
  appendTextSection(
    resultSummary,
    "Source Imported To Draft Only",
    `The source marketplace page was parsed and converted into a ${targetMarketplaceLabel} draft. It was not published to ${targetMarketplaceLabel} yet.`,
    "ok",
  );
  appendKeyValueSection(
    resultSummary,
    "Imported Source",
    [
      ["Target Marketplace", response.marketplace],
      ["Source URL", response.source_url],
      ["Extracted Title", response.extracted?.title],
      ["Brand", response.extracted?.brand],
      ["Model", response.extracted?.model],
      ["Price", response.extracted?.price],
      ["Currency", response.extracted?.currency_id],
      [
        "Images Found",
        Array.isArray(response.extracted?.images) ? response.extracted.images.length : null,
      ],
    ],
  );
  appendDraftSections(resultSummary, response.draft, {
    title: meta,
    includeMeta: false,
  });
}

function renderIdeaDraftSummary(meta, payload) {
  const response = payload.response;
  const targetMarketplaceLabel = formatMarketplaceName(response.marketplace);
  const targetCategoryLabel =
    response.marketplace === "mercadolivre" ? "Mercado Livre Category" : "Target Category";
  appendTextSection(
    resultSummary,
    "Generic Draft Seeded From Product Idea",
    `The agent estimated a market price from the chosen source marketplace search results and prepared a generic ${targetMarketplaceLabel} draft. The listing was not published yet.`,
    "ok",
  );
  appendKeyValueSection(
    resultSummary,
    "Idea Research",
    [
      ["Product Idea", response.product_idea],
      ["Research Marketplace", response.market_analysis?.marketplace],
      ["Query", response.market_analysis?.query],
      ["Search URL", response.market_analysis?.search_url],
      ["Research Currency", response.market_analysis?.currency_id],
      [targetCategoryLabel, response.draft?.draft_item?.category_id],
      ["Sample Count", response.market_analysis?.sample_count],
      ["Suggested Price", response.market_analysis?.suggested_price],
      ["Average Price", response.market_analysis?.average_price],
      ["Median Price", response.market_analysis?.median_price],
      ["Min Price", response.market_analysis?.min_price],
      ["Max Price", response.market_analysis?.max_price],
    ],
    "ok",
  );
  appendListSection(
    resultSummary,
    "Comparable Listings Seen",
    Array.isArray(response.market_analysis?.example_titles) ? response.market_analysis.example_titles : [],
  );
  appendLinkListSection(
    resultSummary,
    "Sample Product URLs",
    Array.isArray(response.market_analysis?.sample_urls)
      ? response.market_analysis.sample_urls.map((url) => ({ label: url, url }))
      : [],
    "ok",
  );
  appendListSection(
    resultSummary,
    "Research Warnings",
    Array.isArray(response.market_analysis?.warnings) ? response.market_analysis.warnings : [],
    "warn",
  );
  appendDraftSections(resultSummary, response.draft, {
    title: meta,
    includeMeta: false,
  });
}

function renderListingOutcomeSummary(meta, payload) {
  const response = payload.response;
  const { body } = extractRequestEnvelope(payload);
  const listing = isPlainObject(response.listing) ? response.listing : null;
  const validation = isPlainObject(response.validation) ? response.validation : null;
  const validationError = isPlainObject(response.validation_error) ? response.validation_error : null;
  const isValidationOnly = Boolean(response.validate_only);
  const preflight = isPlainObject(response.preflight) ? response.preflight : null;
  const conditionalPreflight = isPlainObject(response.conditional_preflight)
    ? response.conditional_preflight
    : null;
  const catalogLookup = isPlainObject(response.catalog_lookup) ? response.catalog_lookup : null;
  const gtinAnalysis = isPlainObject(response.gtin_analysis) ? response.gtin_analysis : null;
  const gtinDecisionSource =
    formatResultValue(response.gtin_decision_source) || formatResultValue(gtinAnalysis?.gtin_decision_source);
  const gtinDecisionChain = Array.isArray(gtinAnalysis?.decision_chain) ? gtinAnalysis.decision_chain : [];
  const hasNormalizedItem =
    isPlainObject(response.normalized_item) &&
    safeStringify(response.normalized_item) !== safeStringify(body?.item);

  appendTextSection(
    resultSummary,
    isValidationOnly
      ? "Mercado Livre Accepted The Listing Payload"
      : response.force_publish_attempted && !response.validation_passed
        ? "Marketplace Listing Saved After Validation Block"
        : "Marketplace Listing Saved",
    isValidationOnly
      ? "Validation passed. You can publish this same payload when you are ready."
      : response.force_publish_attempted && !response.validation_passed
        ? "Validation failed first, but the publish path still tried the listing and Mercado Livre accepted it."
        : "The listing was created in Mercado Livre.",
    "ok",
  );
  appendKeyValueSection(resultSummary, "Listing Context", buildListingContextEntries(body));
  appendKeyValueSection(
    resultSummary,
    "Marketplace Response",
    [
      ["Marketplace", response.marketplace],
      ["Validate Only", response.validate_only],
      ["Validation Passed", response.validation_passed],
      ["Force Publish Attempted", response.force_publish_attempted],
      ["GTIN Decision Source", gtinDecisionSource],
      ["Required Attributes", Array.isArray(preflight?.required_attributes) ? preflight.required_attributes.length : null],
      [
        "Conditional Required",
        Array.isArray(preflight?.conditional_required_attributes)
          ? preflight.conditional_required_attributes.length
          : null,
      ],
      ["Conditional Accepted Reason", conditionalPreflight?.accepted_missing_gtin],
      ["Conditional Requires GTIN", conditionalPreflight?.gtin_required],
      ["Catalog Product", catalogLookup?.catalog_product_id || response.normalized_item?.catalog_product_id],
      ["Listing ID", listing?.id],
      ["Status", listing?.status],
      ["Permalink", listing?.permalink],
    ],
    "ok",
  );
  appendListSection(resultSummary, "GTIN Decision Chain", buildDecisionChainItems(gtinDecisionChain), "warn");
  appendListSection(resultSummary, "Catalog Retry", buildCatalogLookupItems(catalogLookup), catalogLookup?.matched ? "ok" : "warn");
  if (validation && Object.keys(validation).length) {
    appendTextSection(
      resultSummary,
      "Validation Details",
      "Mercado Livre returned a validation payload. Open Show JSON if you want the raw response body.",
    );
  }
  if (validationError && Object.keys(validationError).length) {
    appendTextSection(
      resultSummary,
      "Validation Rejection Kept",
      "The validate step still returned a Mercado Livre rejection, but the normal publish path continued because this flow is configured to always try before giving up.",
      "warn",
    );
  }
  if (isPlainObject(response.description) && Object.keys(response.description).length) {
    appendTextSection(
      resultSummary,
      "Description Step",
      "The plain-text description was sent after the listing was created.",
    );
  }
  appendListSection(
    resultSummary,
    "Conditional Attributes To Review",
    buildPreflightAttributeItems(preflight, "missing_conditional_required_attributes"),
    "warn",
  );
  if (hasNormalizedItem) {
    appendTextSection(
      resultSummary,
      "Payload Standardized",
      "The item JSON in the form was updated to Mercado Livre's canonical format, including list attributes such as value_id options.",
      "ok",
    );
  }
}

function renderGtinScanSummary(meta, payload) {
  const response = payload.response;
  const { body } = extractRequestEnvelope(payload);
  const results = Array.isArray(response.results) ? response.results : [];
  const tryWithoutGtin = results.filter(
    (item) => isPlainObject(item) && item.status === "try_without_gtin",
  );
  const catalogCandidates = results.filter(
    (item) => isPlainObject(item) && item.status === "catalog_candidate_found",
  );
  const realGtinRequired = results.filter(
    (item) => isPlainObject(item) && item.status === "real_gtin_required",
  );
  const renderedLimit = 30;
  const hiddenCount = Math.max(
    results.length - renderedLimit,
    Number(payload.preview_results_omitted || response.preview_results_omitted || 0),
  );
  const formatCategoryLabel = (item) => {
    if (!isPlainObject(item)) {
      return "";
    }
    const categoryName = formatResultValue(item.category_name);
    const categoryId = formatResultValue(item.category_id);
    if (categoryName && categoryId) {
      return `${categoryName} (${categoryId})`;
    }
    return categoryName || categoryId || "";
  };
  const formatCategorySource = (item) => {
    if (!isPlainObject(item)) {
      return "";
    }
    const source = formatResultValue(item.category_prediction_source);
    if (source === "predicted_from_title") {
      return "predicted";
    }
    if (source === "imported_from_source") {
      return "imported";
    }
    if (source === "provided") {
      return "provided";
    }
    return "";
  };

  appendTextSection(
    resultSummary,
    "GTIN Scan Completed",
    tryWithoutGtin.length
      ? `${tryWithoutGtin.length} listing${tryWithoutGtin.length === 1 ? "" : "s"} look like candidates to try without GTIN first.`
      : "No strong no-GTIN candidates were found in this scan.",
    tryWithoutGtin.length ? "ok" : "warn",
  );

  appendKeyValueSection(
    resultSummary,
    "Scan Details",
    [
      ["Marketplace", response.marketplace],
      ["Seller ID", response.seller_id],
      ["Scanned Count", response.scanned_count],
      ["Target Category", body?.category_id || "Auto predict per item"],
      [
        "Captured Source Items",
        Array.isArray(body?.captured_source_items) ? body.captured_source_items.length : null,
      ],
      ["Source URLs Submitted", Array.isArray(body?.source_urls) ? body.source_urls.length : null],
      ["Try Without GTIN", tryWithoutGtin.length],
      ["Catalog Candidates Found", catalogCandidates.length],
      ["Real GTIN Required", realGtinRequired.length],
    ],
    "ok",
  );

  appendListSection(
    resultSummary,
    "Source Products Sent To Scan",
    buildCapturedSourcePreviewItems(body),
  );

  appendLinkListSection(
    resultSummary,
    "Links Likely To Try Without GTIN",
    buildTryWithoutGtinLinkItems(tryWithoutGtin),
    "ok",
  );

  appendLinkListSection(
    resultSummary,
    "Links With Catalog Candidate",
    buildTryWithoutGtinLinkItems(catalogCandidates),
    "ok",
  );

  appendListSection(
    resultSummary,
    "Best Candidates To Try Without GTIN",
    tryWithoutGtin.map((item) => {
      const title = formatResultValue(item.title) || "Untitled listing";
      const listingId = formatResultValue(item.listing_id);
      const sourceUrl = formatResultValue(item.source_url);
      const action = formatResultValue(item.recommended_action);
      const category = formatCategoryLabel(item);
      const categorySource = formatCategorySource(item);
      const reference = listingId || sourceUrl;
      const context = [reference, category, categorySource].filter(Boolean).join(" | ");
      return `${title}${context ? ` (${context})` : ""} - ${action || "Validate before publish."}`;
    }),
    "ok",
  );

  appendListSection(
    resultSummary,
    "Listings Likely To Need Real GTIN",
    realGtinRequired.map((item) => {
      const title = formatResultValue(item.title) || "Untitled listing";
      const listingId = formatResultValue(item.listing_id);
      const sourceUrl = formatResultValue(item.source_url);
      const action = formatResultValue(item.recommended_action);
      const category = formatCategoryLabel(item);
      const categorySource = formatCategorySource(item);
      const reference = listingId || sourceUrl;
      const context = [reference, category, categorySource].filter(Boolean).join(" | ");
      return `${title}${context ? ` (${context})` : ""} - ${action || "Find the real GTIN/EAN."}`;
    }),
    "bad",
  );

  appendListSection(
    resultSummary,
    "Catalog Candidates Found",
    catalogCandidates.map((item) => {
      const title = formatResultValue(item.title) || "Untitled listing";
      const reference = formatResultValue(item.listing_id) || formatResultValue(item.source_url);
      const catalogProductId = formatResultValue(item.catalog_lookup?.catalog_product_id);
      const action = formatResultValue(item.recommended_action);
      const parts = [reference, catalogProductId].filter(Boolean).join(" | ");
      return `${title}${parts ? ` (${parts})` : ""} - ${action || "Validate with catalog_product_id."}`;
    }),
    "ok",
  );

  appendListSection(
    resultSummary,
    "All Scan Results",
    results.slice(0, renderedLimit).map((item) => {
      if (!isPlainObject(item)) {
        return null;
      }
      const title = formatResultValue(item.title) || "Untitled listing";
      const listingId = formatResultValue(item.listing_id);
      const sourceUrl = formatResultValue(item.source_url);
      const status = formatResultValue(item.status) || "unknown";
      const summary = formatResultValue(item.summary);
      const category = formatCategoryLabel(item);
      const categorySource = formatCategorySource(item);
      const candidates = Array.isArray(item.category_candidates)
        ? item.category_candidates.map((value) => formatResultValue(value)).filter(Boolean).slice(0, 3)
        : [];
      const reference = [listingId || sourceUrl, category, categorySource].filter(Boolean).join(" | ");
      const alternatives = candidates.length > 1 ? ` - alternatives: ${candidates.slice(1).join(", ")}` : "";
      return `${title}${reference ? ` (${reference})` : ""} - ${status}${summary ? ` - ${summary}` : ""}${alternatives}`;
    }),
  );
  if (hiddenCount) {
    appendTextSection(
      resultSummary,
      "More Results",
      `${hiddenCount} additional scan result${hiddenCount === 1 ? "" : "s"} were omitted from the summary view. Open Show JSON if you want the full raw response.`,
      "warn",
    );
  }
}

function renderGenericObjectSummary(meta, payload) {
  const summaryText =
    formatResultValue(payload.summary) ||
    formatResultValue(payload.message) ||
    formatResultValue(payload.error) ||
    meta;
  const tone = payload.error ? "bad" : "ok";

  appendTextSection(resultSummary, meta, summaryText, tone);
  appendKeyValueSection(resultSummary, "Highlights", buildGenericEntries(payload));

  for (const [key, value] of Object.entries(payload)) {
    if (!Array.isArray(value) || !value.length || !value.every((item) => typeof item === "string")) {
      continue;
    }
    appendListSection(resultSummary, titleCaseFromKey(key), value);
  }
}

function buildSuccessMeta(label, parsedBody) {
  if (isPlainObject(parsedBody)) {
    if (typeof parsedBody.product_idea === "string" && isPlainObject(parsedBody.draft)) {
      return "Generic idea draft completed. Listing not published yet.";
    }
    if (isPlainObject(parsedBody.extracted) && isPlainObject(parsedBody.draft)) {
      return "Source import completed. Draft prepared only, not published yet.";
    }
    if (isPlainObject(parsedBody.draft_item)) {
      return "Draft completed. Listing not published yet.";
    }
    if (Object.prototype.hasOwnProperty.call(parsedBody, "validate_only")) {
      return parsedBody.validate_only
        ? "Validation completed. Listing not published yet."
        : `Listing saved to Mercado Livre at ${new Date().toLocaleTimeString()}.`;
    }
  }
  return `${label} completed successfully at ${new Date().toLocaleTimeString()}.`;
}

function renderResultSummary(meta, payload) {
  resultSummary.replaceChildren();

  if (typeof payload === "string") {
    appendTextSection(resultSummary, meta, payload, payload.toLowerCase().includes("failed") ? "bad" : "");
    return;
  }

  if (!isPlainObject(payload)) {
    appendTextSection(resultSummary, meta, safeStringify(payload));
    return;
  }

  if (payload.phase === "running") {
    const { request, body } = extractRequestEnvelope(payload);
    appendTextSection(resultSummary, payload.request_label || meta, "The backend request is in progress.", "warn");
    appendKeyValueSection(
      resultSummary,
      "Request Context",
      [
        ["Method", request?.method],
        ["Endpoint", request?.url],
        ["Job ID", payload.job_id],
        ["Job Status", payload.job_status],
        ["Completed", payload.completed_count],
        ["Total", payload.total_count],
        ["Elapsed Seconds", payload.elapsed_seconds],
        ...buildListingContextEntries(body),
      ],
      "warn",
    );
    appendListSection(
      resultSummary,
      "Source Products Already Queued",
      buildCapturedSourcePreviewItems(body),
    );
    return;
  }

  if (payload.friendly_error) {
    renderFriendlyErrorSummary(meta, payload);
    return;
  }

  if (payload.phase === "client_error" || payload.error) {
    appendTextSection(resultSummary, meta, payload.error || "The request failed before the backend responded.", "bad");
    appendKeyValueSection(resultSummary, "Listing Context", buildListingContextEntries(extractRequestEnvelope(payload).body));
    return;
  }

  if (isPlainObject(payload.response)) {
    const response = payload.response;
    if (Array.isArray(response.results) && Object.prototype.hasOwnProperty.call(response, "scanned_count")) {
      renderGtinScanSummary(meta, payload);
      return;
    }
    if (typeof response.product_idea === "string" && isPlainObject(response.draft)) {
      renderIdeaDraftSummary(meta, payload);
      return;
    }
    if (isPlainObject(response.extracted) && isPlainObject(response.draft)) {
      renderImportSummary(meta, payload);
      return;
    }
    if (isPlainObject(response.draft_item)) {
      appendDraftSections(resultSummary, response, { title: meta });
      return;
    }
    if (
      Object.prototype.hasOwnProperty.call(response, "validate_only") ||
      isPlainObject(response.listing) ||
      isPlainObject(response.validation)
    ) {
      renderListingOutcomeSummary(meta, payload);
      return;
    }
    renderGenericObjectSummary(meta, response);
    return;
  }

  renderGenericObjectSummary(meta, payload);
}

function setResult(meta, payload) {
  lastResultPayload = payload;
  lastRenderedText = null;
  resultMeta.textContent = meta;
  renderResultSummary(meta, payload);
  if (resultJsonVisible) {
    resultConsole.textContent = getRenderedResultText();
  } else {
    resultConsole.textContent = "";
  }
  setJsonVisibility(false);
}

function normalizeFriendlyError(parsedBody, statusCode) {
  const detail =
    parsedBody && typeof parsedBody === "object" && !Array.isArray(parsedBody)
      ? parsedBody.detail
      : null;

  if (typeof detail === "string") {
    return {
      summary: detail,
      message: detail,
      hints: [],
      issues: [],
      provider: null,
    };
  }

  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    return {
      summary:
        detail.summary ||
        detail.message ||
        `The backend returned HTTP ${statusCode}.`,
      message: detail.message || null,
      hints: Array.isArray(detail.hints) ? detail.hints : [],
      issues: Array.isArray(detail.issues) ? detail.issues : [],
      provider: detail.provider || null,
      operation: detail.operation || null,
      provider_status_code: detail.provider_status_code || null,
      learning_recorded: detail.learning_recorded || false,
      preflight: isPlainObject(detail.preflight) ? detail.preflight : null,
      conditional_preflight: isPlainObject(detail.conditional_preflight)
        ? detail.conditional_preflight
        : null,
      gtin_analysis: isPlainObject(detail.gtin_analysis) ? detail.gtin_analysis : null,
      catalog_lookup: isPlainObject(detail.catalog_lookup) ? detail.catalog_lookup : null,
      decision_chain: Array.isArray(detail.decision_chain) ? detail.decision_chain : [],
      gtin_decision_source: detail.gtin_decision_source || null,
      force_publish_attempted: detail.force_publish_attempted || false,
      final_rejection_source: detail.final_rejection_source || null,
    };
  }

  if (parsedBody && typeof parsedBody === "object" && !Array.isArray(parsedBody)) {
    return {
      summary:
        parsedBody.message ||
        parsedBody.error ||
        `The backend returned HTTP ${statusCode}.`,
      message: parsedBody.message || parsedBody.error || null,
      hints: [],
      issues: [],
      provider: null,
    };
  }

  const fallbackMessage =
    typeof parsedBody === "string" && parsedBody.trim()
      ? parsedBody.trim()
      : `The backend returned HTTP ${statusCode}.`;
  return {
    summary: fallbackMessage,
    message: fallbackMessage,
    hints: [],
    issues: [],
    provider: null,
  };
}

async function requestJson({ url, method, body, label, button, showResults = true, timeoutMs = 0 }) {
  const requestPayload = { url, method, body };
  if (button) {
    button.disabled = true;
    button.dataset.originalText = button.textContent;
    button.textContent = "Running...";
  }

  if (showResults) {
    setCurrentPage("results");
    setResult(`Running ${label}...`, {
      phase: "running",
      request_label: label,
      request: requestPayload,
    });
  }

  const startedAt = Date.now();
  const progressTimer = window.setInterval(() => {
    if (!showResults) {
      return;
    }
    const elapsedSeconds = Math.max(1, Math.floor((Date.now() - startedAt) / 1000));
    if (elapsedSeconds < 8) {
      return;
    }
    setResult(`${label} is still running...`, {
      phase: "running",
      request_label: label,
      request: requestPayload,
      elapsed_seconds: elapsedSeconds,
    });
  }, 2000);

  const controller = timeoutMs > 0 ? new AbortController() : null;
  const timeoutId =
    controller && timeoutMs > 0
      ? window.setTimeout(() => controller.abort(), timeoutMs)
      : null;

  try {
    const response = await fetch(url, {
      method,
      headers: {
        "Content-Type": "application/json",
      },
      signal: controller ? controller.signal : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });

    const text = await response.text();
    let parsedBody = text;
    try {
      parsedBody = text ? JSON.parse(text) : {};
    } catch {
      // Keep plain text response when JSON parsing fails.
    }

    if (!response.ok) {
      const friendlyError = normalizeFriendlyError(parsedBody, response.status);
      if (showResults) {
        setResult(
          `${label} failed: ${friendlyError.summary}`,
          {
            phase: "failed",
            friendly_error: friendlyError,
            request: requestPayload,
            response: parsedBody,
          },
        );
      }
      return null;
    }

    if (showResults) {
      setResult(buildSuccessMeta(label, parsedBody), {
        phase: "success",
        request_label: label,
        request: requestPayload,
        response: parsedBody,
      });
    }
    return parsedBody;
  } catch (error) {
    let message = error instanceof Error ? error.message : String(error);
    if (error instanceof DOMException && error.name === "AbortError" && timeoutMs > 0) {
      message = `${label} timed out after about ${Math.ceil(timeoutMs / 1000)} seconds.`;
    }
    if (showResults) {
      setResult(`${label} failed before the backend responded.`, {
        phase: "client_error",
        request: requestPayload,
        error: message,
      });
    }
    return null;
  } finally {
    window.clearInterval(progressTimer);
    if (timeoutId !== null) {
      window.clearTimeout(timeoutId);
    }
    if (button) {
      button.disabled = false;
      button.textContent = button.dataset.originalText || button.textContent;
      delete button.dataset.originalText;
    }
  }
}

function waitMs(ms) {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

async function fetchWithTimeout(url, options = {}, timeoutMs = 4000) {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, {
      ...options,
      signal: controller.signal,
    });
  } finally {
    window.clearTimeout(timeoutId);
  }
}

async function runGtinScanFlow(button) {
  const request = buildGtinScanPayload();
  const requestPayload = { url: request.url, method: request.method, body: request.body };
  const startUrl = "/operations/scan-seller-gtin/jobs";
  let elapsedSeconds = 0;
  let currentJobId = null;
  let currentJobStatus = "queued";
  let currentCompletedCount = 0;
  let currentTotalCount = 0;
  let elapsedTimer = null;

  if (button) {
    button.disabled = true;
    button.dataset.originalText = button.textContent;
    button.textContent = "Starting...";
  }

  setCurrentPage("results");
  setResult("Starting GTIN scan...", {
    phase: "running",
    request_label: "GTIN scan",
    request: requestPayload,
    job_status: "queued",
  });

  try {
    const startResponse = await fetchWithTimeout(startUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(request.body),
    }, 5000);

    const startText = await startResponse.text();
    let startBody = startText;
    try {
      startBody = startText ? JSON.parse(startText) : {};
    } catch {
      // Keep plain text response when JSON parsing fails.
    }

    if (!startResponse.ok) {
      const friendlyError = normalizeFriendlyError(startBody, startResponse.status);
      setResult(`GTIN scan failed: ${friendlyError.summary}`, {
        phase: "failed",
        friendly_error: friendlyError,
        request: requestPayload,
        response: startBody,
      });
      return null;
    }

    const jobId = startBody.job_id;
    currentJobId = jobId;
    const pollUrl = `/operations/scan-seller-gtin/jobs/${jobId}`;
    elapsedTimer = window.setInterval(() => {
      elapsedSeconds += 1;
      setResult("GTIN scan is still running...", {
        phase: "running",
        request_label: "GTIN scan",
        request: requestPayload,
        job_id: currentJobId,
        job_status: currentJobStatus,
        elapsed_seconds: elapsedSeconds,
        completed_count: currentCompletedCount,
        total_count: currentTotalCount,
      });
    }, 1000);

    for (let attempt = 0; attempt < 180; attempt += 1) {
      let pollResponse;
      try {
        pollResponse = await fetchWithTimeout(pollUrl, {}, 3500);
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        if (message.includes("aborted")) {
          currentJobStatus = "waiting_for_job_status";
          setResult("GTIN scan is still running...", {
            phase: "running",
            request_label: "GTIN scan",
            request: requestPayload,
            job_id: currentJobId,
            job_status: currentJobStatus,
            elapsed_seconds: elapsedSeconds,
            completed_count: currentCompletedCount,
            total_count: currentTotalCount,
          });
          await waitMs(1000);
          continue;
        }
        throw error;
      }
      const pollText = await pollResponse.text();
      let pollBody = pollText;
      try {
        pollBody = pollText ? JSON.parse(pollText) : {};
      } catch {
        // Keep plain text response when JSON parsing fails.
      }

      if (!pollResponse.ok) {
        const friendlyError = normalizeFriendlyError(pollBody, pollResponse.status);
        setResult(`GTIN scan failed: ${friendlyError.summary}`, {
          phase: "failed",
          friendly_error: friendlyError,
          request: requestPayload,
          response: pollBody,
          job_id: jobId,
        });
        return null;
      }

      const completedResult = isPlainObject(pollBody.result_preview) ? pollBody.result_preview : pollBody.result;
      currentJobStatus = pollBody.status || "running";
      currentCompletedCount = pollBody.completed_count || 0;
      currentTotalCount = pollBody.total_count || 0;
      if (pollBody.status === "completed" && completedResult) {
        setResult(buildSuccessMeta("GTIN scan", completedResult), {
          phase: "success",
          request_label: "GTIN scan",
          request: requestPayload,
          response: completedResult,
          job_id: jobId,
          preview_results_omitted: pollBody.preview_results_omitted || 0,
        });
        return completedResult;
      }

      if (pollBody.status === "failed") {
        const friendlyError = normalizeFriendlyError({ detail: pollBody.error }, 500);
        setResult(`GTIN scan failed: ${friendlyError.summary}`, {
          phase: "failed",
          friendly_error: friendlyError,
          request: requestPayload,
          response: { detail: pollBody.error },
          job_id: jobId,
        });
        return null;
      }

      setResult("GTIN scan is still running...", {
        phase: "running",
        request_label: "GTIN scan",
        request: requestPayload,
        job_id: jobId,
        job_status: currentJobStatus,
        elapsed_seconds: elapsedSeconds,
        completed_count: currentCompletedCount,
        total_count: currentTotalCount,
      });
      await waitMs(1500);
    }

    setResult("GTIN scan is taking longer than expected.", {
      phase: "client_error",
      request: requestPayload,
      error: "The scan job is still running in the background. Try refreshing the page and checking again in a moment.",
    });
    return null;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setResult("GTIN scan failed before the backend responded.", {
      phase: "client_error",
      request: requestPayload,
      error: message,
    });
    return null;
  } finally {
    if (elapsedTimer) {
      window.clearInterval(elapsedTimer);
    }
    if (button) {
      button.disabled = false;
      button.textContent = button.dataset.originalText || button.textContent;
      delete button.dataset.originalText;
    }
  }
}

async function runMarketplaceCreateFlow(button) {
  ensureMarketplacePublishSupported({
    marketplace: readMarketplacePublishTarget(),
    actionLabel: "save/publish",
  });
  const hasSourceUrl = Boolean(readText(marketplacePublishForm, "source_url"));

  if (hasSourceUrl) {
    const importRequest = buildMarketplaceImportPayload();
    const importResult = await requestJson({
      ...importRequest,
      label: "Marketplace source import",
      button,
    });
    if (!importResult || !importResult.draft) {
      return null;
    }
    applyMarketplaceImportToForm(importResult);
    await rerunMarketplaceDraftFromCurrentForm({
      button,
      origin: "source-import",
      feedbackResult: importResult,
    });
  } else {
    setMarketplaceDraftRefinementTrace(
      "RUNNING",
      `Calling /catalog/draft-marketplace-listing for ${describeMarketplaceDraftOrigin("create-flow-initial-draft")} at ${new Date().toLocaleTimeString()}.`,
      "warn",
    );
    const draftRequest = buildMarketplaceDraftPayload({
      refinementOrigin: "create-flow-initial-draft",
    });
    const draftResult = await requestJson({
      ...draftRequest,
      label: "Marketplace listing draft",
      button,
    });
    if (!draftResult) {
      setMarketplaceDraftRefinementTrace(
        "FAILED",
        `/catalog/draft-marketplace-listing did not return a draft for ${describeMarketplaceDraftOrigin("create-flow-initial-draft")}.`,
        "bad",
      );
      return null;
    }
    applyMarketplaceDraftToForm(draftResult);
    setMarketplaceDraftRefinementTrace(
      "DONE",
      `/catalog/draft-marketplace-listing completed for ${describeMarketplaceDraftOrigin("create-flow-initial-draft")} at ${new Date().toLocaleTimeString()}.`,
      "ok",
    );
  }

  const shouldValidate = readChecked(marketplacePublishForm, "validate_before_publish");
  if (shouldValidate) {
    const validateRequest = buildMarketplacePublishPayload("marketplace-validate-listing");
    const validationResult = await requestJson({
      ...validateRequest,
      label: "Marketplace listing validation",
      button,
    });
    if (!validationResult) {
      if (applyMarketplaceNormalizedItemToForm(lastResultPayload, "validation")) {
        await rerunMarketplaceDraftFromCurrentForm({
          button,
          origin: "validation",
          feedbackResult: lastResultPayload,
        });
      }
      return null;
    }
    applyMarketplaceNormalizedItemToForm(validationResult, "validation");
    await rerunMarketplaceDraftFromCurrentForm({
      button,
      origin: "validation",
      feedbackResult: validationResult,
    });
  }

  const publishRequest = buildMarketplacePublishPayload("marketplace-publish-listing");
  if (shouldValidate) {
    publishRequest.body.validate_before_publish = false;
  }

  const publishResult = await requestJson({
    ...publishRequest,
    label: "Marketplace listing publish",
    button,
  });
  if (publishResult) {
    applyMarketplaceNormalizedItemToForm(publishResult, "publish");
    void refreshMercadoLivreStatus();
  } else {
    if (applyMarketplaceNormalizedItemToForm(lastResultPayload, "publish")) {
      await rerunMarketplaceDraftFromCurrentForm({
        button,
        origin: "publish",
        feedbackResult: lastResultPayload,
      });
    }
  }
  return publishResult;
}

async function refreshAgentProfiles({ quiet = false } = {}) {
  refreshAgentsButton.disabled = true;
  if (!quiet) {
    agentProfileMeta.textContent = "Refreshing agent profiles...";
  }

  try {
    const response = await fetch("/agents");
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload?.detail || `HTTP ${response.status}`);
    }
    agentProfiles = Array.isArray(payload) ? payload : [];
    const selectedStillExists = agentProfiles.some((profile) => profile.id === selectedAgentId);
    if (selectedStillExists) {
      selectAgent(selectedAgentId);
    } else {
      const nextProfile =
        getActiveAgentProfile("autonomy") ||
        agentProfiles.find((profile) => profile.is_active) ||
        agentProfiles[0];
      if (nextProfile) {
        selectAgent(nextProfile.id);
      } else {
        clearAgentSelection();
      }
    }
    if (!quiet && agentProfiles.length) {
      agentProfileMeta.textContent = `Loaded ${agentProfiles.length} agent profile${agentProfiles.length === 1 ? "" : "s"}.`;
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    agentProfileMeta.textContent = `Agent profile load failed: ${message}`;
    setResult("Agent profile load failed.", { error: message });
  } finally {
    refreshAgentsButton.disabled = false;
  }
}

function buildSnapshotRow(record) {
  const row = document.createElement("tr");
  row.appendChild(createDataCell(record.title || "-", "dataTablePrimary"));
  row.appendChild(createDataCell(record.marketplace || "-"));
  row.appendChild(createDataCell(record.external_listing_id || "-"));
  row.appendChild(createDataCell(record.category || "-"));
  row.appendChild(createDataCell(formatMoney(record.current_price)));
  row.appendChild(createDataCell(formatMoney(record.cost)));
  row.appendChild(createDataCell(String(record.available_stock ?? "-")));
  row.appendChild(createDataCell(formatTimestamp(record.created_at), "dataTableMuted"));
  return row;
}

function buildPricingRow(record) {
  const row = document.createElement("tr");
  row.appendChild(createDataCell(listingLabel(record), "dataTablePrimary"));
  row.appendChild(createDataCell(record.marketplace || "-"));
  row.appendChild(createDataCell(formatMoney(record.recommended_price)));
  row.appendChild(createDataCell(formatPercent(record.expected_margin_percent)));
  row.appendChild(createDataCell(formatPercent(Number(record.confidence) * 100)));
  row.appendChild(createDataCell(record.target_position || "-"));
  row.appendChild(createDataCell(record.source || "-"));
  row.appendChild(createDataCell(formatTimestamp(record.created_at), "dataTableMuted"));
  return row;
}

function buildEvaluationRow(record) {
  const row = document.createElement("tr");
  row.appendChild(createDataCell(listingLabel(record), "dataTablePrimary"));
  row.appendChild(createDataCell(record.marketplace || "-"));
  row.appendChild(createDataCell(record.business_goal || "-", "dataTableMuted"));
  row.appendChild(createDataCell(truncateText(record.summary, 160)));
  row.appendChild(createDataCell(record.pricing_source || "-"));
  row.appendChild(createDataCell(record.source || "-"));
  row.appendChild(createDataCell(formatTimestamp(record.created_at), "dataTableMuted"));
  return row;
}

function buildBuyerReplyRow(record) {
  const row = document.createElement("tr");
  row.appendChild(createDataCell(listingLabel(record), "dataTablePrimary"));
  row.appendChild(createDataCell(record.marketplace || "-"));
  row.appendChild(createDataCell(truncateText(record.buyer_question, 140)));
  row.appendChild(createDataCell(record.tone || "-"));
  row.appendChild(createDataCell(truncateText(record.reply, 160)));
  row.appendChild(createDataCell(record.source || "-"));
  row.appendChild(createDataCell(formatTimestamp(record.created_at), "dataTableMuted"));
  return row;
}

async function refreshRecordTable(key, { quiet = false } = {}) {
  const config = recordTableConfigs[key];
  if (!config) {
    return;
  }

  if (config.button) {
    config.button.disabled = true;
  }
  if (!quiet && config.meta) {
    config.meta.textContent = "Refreshing...";
  }

  try {
    const response = await fetch(config.url);
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload?.detail || `HTTP ${response.status}`);
    }

    const rows = Array.isArray(payload) ? payload : [];
    const builders = {
      snapshots: buildSnapshotRow,
      pricing: buildPricingRow,
      evaluations: buildEvaluationRow,
      buyerReplies: buildBuyerReplyRow,
    };
    renderRecordRows(
      config.body,
      rows,
      config.columns,
      builders[key],
      config.emptyMessage,
    );

    if (config.meta) {
      config.meta.textContent = rows.length
        ? `Showing ${rows.length} latest record${rows.length === 1 ? "" : "s"}.`
        : config.emptyMessage;
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    renderRecordRows(
      config.body,
      [],
      config.columns,
      buildSnapshotRow,
      `Load failed: ${message}`,
    );
    if (config.meta) {
      config.meta.textContent = `Load failed: ${message}`;
    }
  } finally {
    if (config.button) {
      config.button.disabled = false;
    }
  }
}

async function refreshRecordTables({ quiet = false } = {}) {
  await Promise.all([
    refreshRecordTable("snapshots", { quiet }),
    refreshRecordTable("pricing", { quiet }),
    refreshRecordTable("evaluations", { quiet }),
    refreshRecordTable("buyerReplies", { quiet }),
  ]);
}

async function saveAgentProfile() {
  const profileId = readOptionalText(agentProfileForm, "agent_id");
  const payload = buildAgentProfilePayload();
  const request = profileId
    ? {
        url: `/agents/${profileId}`,
        method: "PATCH",
        label: "Agent profile update",
      }
    : {
        url: "/agents",
        method: "POST",
        label: "Agent profile creation",
      };

  const savedProfile = await requestJson({
    ...request,
    body: payload,
    button: saveAgentButton,
    showResults: false,
  });
  if (!savedProfile || !savedProfile.id) {
    return;
  }

  await refreshAgentProfiles({ quiet: true });
  selectAgent(savedProfile.id);
  agentProfileMeta.textContent = `${savedProfile.name} saved successfully.`;
}

async function activateSelectedAgent() {
  if (!selectedAgentId) {
    throw new Error("Choose an agent profile first.");
  }
  const scopes = readAgentScopeSelection();
  const activatedProfile = await requestJson({
    url: `/agents/${selectedAgentId}/activate`,
    method: "POST",
    body: { scopes },
    label: "Agent scope activation",
    button: activateAgentButton,
    showResults: false,
  });
  if (!activatedProfile || !activatedProfile.id) {
    return;
  }

  await refreshAgentProfiles({ quiet: true });
  selectAgent(activatedProfile.id);
  agentProfileMeta.textContent =
    `${activatedProfile.name} now owns ${formatAgentScopes(activatedProfile.active_scopes)}.`;
}

async function deleteSelectedAgent() {
  if (!selectedAgentId) {
    throw new Error("Choose an agent profile first.");
  }
  const profile = agentProfiles.find((item) => item.id === selectedAgentId);
  if (!profile) {
    throw new Error("The selected agent profile no longer exists.");
  }
  const confirmed = window.confirm(`Delete agent profile "${profile.name}"?`);
  if (!confirmed) {
    return;
  }

  const deleted = await requestJson({
    url: `/agents/${selectedAgentId}`,
    method: "DELETE",
    body: null,
    label: "Agent deletion",
    button: deleteAgentButton,
    showResults: false,
  });

  if (deleted === null) {
    return;
  }

  selectedAgentId = null;
  await refreshAgentProfiles({ quiet: true });
}

function setStatusCard(idPrefix, value, note, tone) {
  const valueNode = document.getElementById(`${idPrefix}Value`);
  const noteNode = document.getElementById(`${idPrefix}Note`);
  valueNode.textContent = value;
  noteNode.textContent = note;
  valueNode.classList.remove("statusOk", "statusWarn", "statusBad");
  if (tone) valueNode.classList.add(tone);
}

async function refreshHealth() {
  refreshHealthButton.disabled = true;
  refreshHealthButton.textContent = "Checking...";

  try {
    const response = await fetch("/health");
    const payload = await response.json();
    const statusTone = payload.status === "ok" ? "statusOk" : "statusWarn";
    const dbTone = payload.database === "ok" ? "statusOk" : "statusWarn";
    const openAiTone = payload.openai_available ? "statusOk" : (payload.ai_enabled ? "statusWarn" : "statusBad");
    const learningCount = Number(payload.learning_record_count || 0);
    const learningTone = learningCount > 0 ? "statusOk" : "statusWarn";
    const learningValue = learningCount > 0 ? String(learningCount) : "EMPTY";
    const learningLatest = payload.latest_learning_recorded_at
      ? `Latest feedback: ${payload.latest_learning_recorded_at}`
      : "No Mercado Livre validation/preflight feedback has been saved yet.";

    setStatusCard("healthStatus", payload.status.toUpperCase(), "API health route responded.", statusTone);
    setStatusCard("databaseStatus", payload.database === "ok" ? "OK" : "DEGRADED", payload.database, dbTone);
    setStatusCard(
      "openAiStatus",
      payload.openai_available ? "READY" : (payload.ai_enabled ? "NOT SET" : "DISABLED"),
      payload.openai_available
        ? "OpenAI-compatible LLM configuration detected and AI is enabled."
        : (payload.ai_enabled
          ? "No OpenAI-compatible LLM is configured."
          : "AI usage is disabled by AI_ENABLED=false. Heuristic fallback mode only."),
      openAiTone,
    );
    setStatusCard(
      "learningStatus",
      learningValue,
      learningCount > 0
        ? `${learningLatest} Learning is based on Mercado Livre validation and publish feedback.`
        : `${learningLatest} Learning starts after Mercado Livre validation, preflight, or publish failures are recorded.`,
      learningTone,
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setStatusCard("healthStatus", "OFFLINE", message, "statusBad");
    setStatusCard("databaseStatus", "UNKNOWN", "Health check did not complete.", "statusWarn");
    setStatusCard("openAiStatus", "UNKNOWN", "Health check did not complete.", "statusWarn");
    setStatusCard("learningStatus", "UNKNOWN", "Health check did not complete.", "statusWarn");
  } finally {
    refreshHealthButton.disabled = false;
    refreshHealthButton.textContent = "Refresh Health";
  }
}

async function refreshMercadoLivreStatus() {
  refreshMeliAuthButton.disabled = true;
  meliAuthMeta.textContent = "Checking Mercado Livre connection...";
  meliRedirectMeta.textContent = "Redirect URI: checking...";

  try {
    const response = await fetch("/auth/mercadolivre/status");
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload?.detail || `HTTP ${response.status}`);
    }

    if (!payload.oauth_configured) {
      setStatusCard("meliConnection", "CONFIG", payload.error || "OAuth config is incomplete.", "statusWarn");
      setStatusCard("meliAccount", "MISSING", "Set the Mercado Livre app id, secret, and redirect URI.", "statusWarn");
      setStatusCard("meliToken", "EMPTY", "No usable Mercado Livre token configuration yet.", "statusWarn");
      meliAuthMeta.textContent = "Mercado Livre OAuth config still needs to be completed.";
      meliRedirectMeta.textContent = payload.redirect_uri
        ? `Redirect URI: ${payload.redirect_uri}`
        : "Redirect URI is not configured yet.";
      return;
    }

    const tokenSummary = `Access: ${payload.access_token_present ? "yes" : "no"} • Refresh: ${payload.refresh_token_present ? "yes" : "no"}`;
    const callbackBlocked = payload.redirect_uri_public_reachable === false;
    const callbackProbe = payload.redirect_uri_public_reachable === true
      ? `Public callback OK via ${payload.redirect_uri_public_probe_url || "health probe"}`
      : callbackBlocked
        ? (payload.redirect_uri_public_error || "Public callback is not reaching this backend.")
        : "Public callback has not been checked yet.";

    setStatusCard(
      "meliConnection",
      payload.connected ? "CONNECTED" : (callbackBlocked ? "CALLBACK" : "READY"),
      payload.connected
        ? "Mercado Livre API accepted the current token."
        : (callbackBlocked
          ? callbackProbe
          : (payload.error || "OAuth config is ready, but no verified connection yet.")),
      payload.connected ? "statusOk" : (callbackBlocked ? "statusBad" : "statusWarn"),
    );
    setStatusCard(
      "meliAccount",
      payload.nickname || (payload.connected ? String(payload.account_id || "CONNECTED") : "NOT LINKED"),
      payload.connected
        ? `Account id: ${payload.account_id ?? "unknown"}`
        : (callbackBlocked
          ? "Fix the public callback URL before trying to connect the account again."
          : "Connect the account to fetch your real listings."),
      payload.connected ? "statusOk" : (callbackBlocked ? "statusBad" : "statusWarn"),
    );
    setStatusCard(
      "meliToken",
      payload.connected ? "ACTIVE" : (payload.access_token_present ? "TOKEN" : "EMPTY"),
      callbackBlocked ? `${tokenSummary} • Callback unreachable.` : tokenSummary,
      payload.connected ? "statusOk" : (callbackBlocked ? "statusBad" : "statusWarn"),
    );
    meliAuthMeta.textContent = payload.connected
      ? `Mercado Livre is connected as ${payload.nickname || payload.account_id}.`
      : (callbackBlocked
        ? `Mercado Livre OAuth is configured, but the public callback URL is not reaching this backend. ${callbackProbe}`
        : (payload.error || "OAuth config is ready. Connect the account to start using real Mercado Livre data."));
    meliRedirectMeta.textContent = payload.redirect_uri
      ? `Redirect URI: ${payload.redirect_uri} • ${callbackProbe} • Register this exact URL in Mercado Livre. PKCE: ${payload.pkce_enabled ? "enabled" : "disabled"}`
      : `Redirect URI is not configured. PKCE: ${payload.pkce_enabled ? "enabled" : "disabled"}`;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setStatusCard("meliConnection", "ERROR", message, "statusBad");
    setStatusCard("meliAccount", "UNKNOWN", "Could not verify the connected account.", "statusWarn");
    setStatusCard("meliToken", "UNKNOWN", "Could not verify token status.", "statusWarn");
    meliAuthMeta.textContent = `Mercado Livre status check failed: ${message}`;
    meliRedirectMeta.textContent = "Redirect URI could not be loaded.";
  } finally {
    refreshMeliAuthButton.disabled = false;
  }
}

async function refreshShopeeStatus() {
  if (!refreshShopeeAuthButton) {
    return;
  }

  refreshShopeeAuthButton.disabled = true;
  shopeeAuthMeta.textContent = "Checking Shopee seller API configuration...";
  shopeeRedirectMeta.textContent = "Redirect URI: checking...";

  try {
    const response = await fetch("/auth/shopee/status");
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload?.detail || `HTTP ${response.status}`);
    }

    const partnerConfigTone = payload.oauth_configured ? "statusOk" : "statusWarn";
    const shopTone = payload.shop_id_present ? "statusOk" : "statusWarn";
    const tokenTone = payload.access_token_present || payload.refresh_token_present ? "statusOk" : "statusWarn";
    const tokenSummary = `Access: ${payload.access_token_present ? "yes" : "no"} • Refresh: ${payload.refresh_token_present ? "yes" : "no"}`;
    const readySummary = payload.seller_api_ready
      ? "Partner config, shop id, and at least one token are loaded."
      : (payload.error || "Shopee seller API config is still incomplete.");

    setStatusCard(
      "shopeeConnection",
      payload.oauth_configured ? "CONFIGURED" : "CONFIG",
      payload.oauth_configured
        ? `Partner id/key and redirect URI are loaded. API base: ${payload.api_base} (${payload.api_version}).`
        : (payload.error || "Set the Shopee partner id, partner key, and redirect URI."),
      partnerConfigTone,
    );
    setStatusCard(
      "shopeeAccount",
      payload.shop_id_present ? "BOUND" : "MISSING",
      payload.shop_id_present
        ? `Configured shop id: ${payload.shop_id}.`
        : "Set SHOPEE_SHOP_ID so the seller API config points at a specific shop.",
      shopTone,
    );
    setStatusCard(
      "shopeeToken",
      payload.access_token_present || payload.refresh_token_present ? "PRESENT" : "EMPTY",
      `${tokenSummary}. ${readySummary}`,
      tokenTone,
    );

    shopeeAuthMeta.textContent = payload.warning || readySummary;
    shopeeRedirectMeta.textContent = payload.redirect_uri
      ? `Redirect URI: ${payload.redirect_uri}`
      : "Redirect URI is not configured yet.";
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setStatusCard("shopeeConnection", "ERROR", message, "statusBad");
    setStatusCard("shopeeAccount", "UNKNOWN", "Could not verify the configured shop.", "statusWarn");
    setStatusCard("shopeeToken", "UNKNOWN", "Could not verify token status.", "statusWarn");
    shopeeAuthMeta.textContent = `Shopee status check failed: ${message}`;
    shopeeRedirectMeta.textContent = "Redirect URI could not be loaded.";
  } finally {
    refreshShopeeAuthButton.disabled = false;
  }
}

function loadDemoData() {
  clearCapturedSourceItems();

  const quickDefaults = {
    title: "Mouse Gamer USB",
    marketplace: "manual",
    listing_id: "",
    category: "perifericos",
    price: "129.9",
    cost: "70",
    available_stock: "12",
  };
  for (const [name, value] of Object.entries(quickDefaults)) {
    quickAutonomyForm.elements.namedItem(name).value = value;
  }

  const autonomyDefaults = {
    policy_mode: "suggest",
    marketplace: "manual",
    listing_id: "SKU-1001",
    title: "Mouse Gamer USB",
    category: "perifericos",
    price: "129.9",
    cost: "70",
    available_stock: "12",
    views_last_7d: "180",
    sales_last_30d: "6",
    conversion_rate: "0.033",
    competitor_prices: "119.9\n124.9",
    attributes: "brand=LogiTech\ncolor=black",
    buyer_question: "Esse mouse funciona em notebook?",
    tone: "helpful",
    min_margin_percent: "10",
    target_position: "competitive",
    max_price_change_percent: "8",
    business_goal: "maximize_profit_and_engagement",
  };
  for (const [name, value] of Object.entries(autonomyDefaults)) {
    autonomyForm.elements.namedItem(name).value = value;
  }

  const manualDefaults = {
    marketplace: "manual",
    listing_id: "SKU-1001",
    title: "Mouse Gamer USB",
    category: "perifericos",
    price: "129.9",
    cost: "70",
    available_stock: "12",
    views_last_7d: "180",
    sales_last_30d: "6",
    conversion_rate: "0.033",
    competitor_prices: "119.9\n124.9",
    attributes: "brand=LogiTech\ncolor=black",
    buyer_question: "Esse mouse funciona em notebook?",
    tone: "helpful",
    min_margin_percent: "10",
    target_position: "competitive",
    business_goal: "maximize_profit_and_engagement",
  };

  for (const [name, value] of Object.entries(manualDefaults)) {
    manualListingForm.elements.namedItem(name).value = value;
  }

  const marketplaceDefaults = {
    marketplace: "fake",
    listing_id: "DEMO-001",
    cost: "70",
    views_last_7d: "180",
    sales_last_30d: "6",
    conversion_rate: "0.033",
    competitor_prices: "119.9\n124.9",
    business_goal: "maximize_profit_and_engagement",
  };
  for (const [name, value] of Object.entries(marketplaceDefaults)) {
    marketplaceListingForm.elements.namedItem(name).value = value;
  }

  const publishDefaults = {
    title: "Mouse Gamer RGB 7200 DPI USB",
    category_id: "MLB1714",
    price: 129.9,
    currency_id: "BRL",
    available_quantity: 10,
    buying_mode: "buy_it_now",
    listing_type_id: "gold_special",
    condition: "new",
    pictures: [
      { source: "https://httpbin.org/image/jpeg" },
    ],
    attributes: [
      { id: "BRAND", value_name: "Logitech" },
    ],
  };
  marketplacePublishForm.elements.namedItem("marketplace").value = "mercadolivre";
  marketplacePublishForm.elements.namedItem("validate_before_publish").checked = true;
  marketplacePublishForm.elements.namedItem("product_idea").value = "mouse wireless";
  marketplacePublishForm.elements.namedItem("price_research_marketplace").value = "aliexpress";
  marketplacePublishForm.elements.namedItem("price_research_url").value = "";
  marketplacePublishForm.elements.namedItem("source_url").value =
    "https://www.example.com/products/qcy-t13-anc";
  marketplacePublishForm.elements.namedItem("item_payload").value = JSON.stringify(
    publishDefaults,
    null,
    2,
  );
  marketplacePublishForm.elements.namedItem("description_plain_text").value =
    "Mouse gamer USB com iluminacao RGB, sensor preciso e uso ideal em notebook ou desktop.";
  marketplacePublishForm.elements.namedItem("notes").value =
    "Keep only verified claims and prefer a short title that is safer for marketplace listing limits.";
  markMarketplaceImportAutoState(
    "demo",
    marketplacePublishForm.elements.namedItem("source_url").value,
  );
  persistMarketplaceDraftSessionState();

  const syncDefaults = {
    marketplace: "fake",
    seller_id: "demo-seller",
    cost: "70",
    limit: "3",
    views_last_7d: "180",
    sales_last_30d: "6",
    conversion_rate: "0.033",
    competitor_prices: "119.9\n124.9",
    business_goal: "maximize_profit_and_engagement",
  };
  for (const [name, value] of Object.entries(syncDefaults)) {
    sellerSyncForm.elements.namedItem(name).value = value;
  }

  setResult(
    "Demo values loaded into the forms.",
    {
      hint: "Use the action buttons to send these example payloads to the backend.",
    },
  );
}

document.querySelectorAll("[data-action]").forEach((button) => {
  button.addEventListener("click", async () => {
    try {
      const action = button.dataset.action;
      if (action === "quick-autonomy") {
        const request = buildQuickAutonomyPayload();
        const result = await requestJson({
          ...request,
          label: "Quick autonomy run",
          button,
        });
        if (result) {
          void refreshRecordTables({ quiet: true });
        }
        return;
      }

      if (action === "autonomy-run") {
        const request = buildAutonomyPayload();
        const result = await requestJson({
          ...request,
          label: "Autonomous ops run",
          button,
        });
        if (result) {
          void refreshRecordTables({ quiet: true });
        }
        return;
      }

      if (action === "marketplace-workflow") {
        const request = buildMarketplacePayload();
        const result = await requestJson({
          ...request,
          label: "Marketplace listing evaluation",
          button,
        });
        if (result) {
          void refreshRecordTables({ quiet: true });
        }
        return;
      }

      if (action === "marketplace-draft-listing") {
        const request = buildMarketplaceDraftPayload({
          refinementOrigin: "manual-draft",
        });
        setMarketplaceDraftRefinementTrace(
          "RUNNING",
          `Calling /catalog/draft-marketplace-listing for ${describeMarketplaceDraftOrigin("manual-draft")} at ${new Date().toLocaleTimeString()}.`,
          "warn",
        );
        const result = await requestJson({
          ...request,
          label: "Marketplace listing draft",
          button,
        });
        if (result) {
          applyMarketplaceDraftToForm(result);
          setMarketplaceDraftRefinementTrace(
            "DONE",
            `/catalog/draft-marketplace-listing completed for ${describeMarketplaceDraftOrigin("manual-draft")} at ${new Date().toLocaleTimeString()}.`,
            "ok",
          );
        } else {
          setMarketplaceDraftRefinementTrace(
            "FAILED",
            `/catalog/draft-marketplace-listing did not return a draft for ${describeMarketplaceDraftOrigin("manual-draft")}.`,
            "bad",
          );
        }
        return;
      }

      if (action === "marketplace-draft-idea") {
        const request = buildMarketplaceIdeaDraftPayload();
        setMarketplaceDraftRefinementTrace(
          "RUNNING",
          `Calling /catalog/draft-marketplace-idea for ${describeMarketplaceDraftOrigin("idea-draft")} at ${new Date().toLocaleTimeString()}.`,
          "warn",
        );
        const result = await requestJson({
          ...request,
          label: "Marketplace idea draft",
          button,
          timeoutMs: 45000,
        });
        if (result && result.draft) {
          applyMarketplaceIdeaDraftToForm(result);
          setMarketplaceDraftRefinementTrace(
            "DONE",
            `/catalog/draft-marketplace-idea completed for ${describeMarketplaceDraftOrigin("idea-draft")} at ${new Date().toLocaleTimeString()}.`,
            "ok",
          );
        } else {
          setMarketplaceDraftRefinementTrace(
            "FAILED",
            `/catalog/draft-marketplace-idea did not return a draft for ${describeMarketplaceDraftOrigin("idea-draft")}.`,
            "bad",
          );
        }
        return;
      }

      if (action === "marketplace-import-source") {
        const request = buildMarketplaceImportPayload();
        const result = await requestJson({
          ...request,
          label: "Marketplace source import",
          button,
        });
        if (result && result.draft) {
          applyMarketplaceImportToForm(result);
          await rerunMarketplaceDraftFromCurrentForm({
            button,
            origin: "source-import",
            feedbackResult: result,
          });
        }
        return;
      }

      if (action === "marketplace-load-category-attributes") {
        loadShopeeCategoryAttributesIntoItemPayload();
        return;
      }

      if (action === "marketplace-validate-listing" || action === "marketplace-publish-listing") {
        const request = buildMarketplacePublishPayload(action);
        const result = await requestJson({
          ...request,
          label:
            action === "marketplace-validate-listing"
              ? "Marketplace listing validation"
              : "Marketplace listing publish",
          button,
        });
        if (result) {
          applyMarketplaceNormalizedItemToForm(
            result,
            action === "marketplace-validate-listing" ? "validation" : "publish",
          );
          if (action === "marketplace-validate-listing") {
            await rerunMarketplaceDraftFromCurrentForm({
              button,
              origin: "validation",
              feedbackResult: result,
            });
          }
          void refreshMercadoLivreStatus();
        } else {
          const appliedNormalizedItem = applyMarketplaceNormalizedItemToForm(
            lastResultPayload,
            action === "marketplace-validate-listing" ? "validation" : "publish",
          );
          if (appliedNormalizedItem) {
            await rerunMarketplaceDraftFromCurrentForm({
              button,
              origin: action === "marketplace-validate-listing" ? "validation" : "publish",
              feedbackResult: lastResultPayload,
            });
          }
        }
        return;
      }

      if (action === "marketplace-create-listing") {
        await runMarketplaceCreateFlow(button);
        return;
      }

      if (action === "seller-sync") {
        const request = buildSellerSyncPayload();
        const result = await requestJson({
          ...request,
          label: "Seller sync",
          button,
        });
        if (result) {
          void refreshRecordTables({ quiet: true });
        }
        return;
      }

      if (action === "gtin-scan") {
        await runGtinScanFlow(button);
        return;
      }

      const request = buildManualPayload(action);
      const labelMap = {
        "pricing-recommendation": "Pricing recommendation",
        "agent-evaluation": "Agent strategy evaluation",
        "direct-workflow": "Direct listing workflow",
        "buyer-reply": "Buyer reply",
      };
      const result = await requestJson({
        ...request,
        label: labelMap[action] || action,
        button,
      });
      if (result) {
        void refreshRecordTables({ quiet: true });
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      const action = button.dataset.action;
      if (action === "marketplace-draft-listing" || action === "marketplace-draft-idea") {
        setMarketplaceDraftRefinementTrace(
          "FAILED",
          `${describeMarketplaceDraftOrigin(
            action === "marketplace-draft-idea" ? "idea-draft" : "manual-draft",
          )} could not start: ${message}`,
          "bad",
        );
      }
      setResult("Input validation failed before the request was sent.", {
        error: message,
      });
    }
  });
});

initializeMarketplaceImportFieldTracking();
initializeMarketplaceDraftSessionPersistence();
getMarketplacePublishField("marketplace")?.addEventListener("change", () => {
  updateMarketplacePublishUi();
});

pageLinks.forEach((link) => {
  link.addEventListener("click", (event) => {
    event.preventDefault();
    setCurrentPage(link.dataset.page);
  });
});

refreshHealthButton.addEventListener("click", () => {
  void refreshHealth();
});

refreshMeliAuthButton.addEventListener("click", () => {
  void refreshMercadoLivreStatus();
});

refreshShopeeAuthButton?.addEventListener("click", () => {
  void refreshShopeeStatus();
});

connectMeliButton.addEventListener("click", () => {
  window.location.assign("/auth/mercadolivre/connect");
});

loadDemoButton.addEventListener("click", () => {
  loadDemoData();
});

copyCaptureBookmarkletButton?.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(buildCaptureBookmarkletUrl());
    resultMeta.textContent =
      "Capture bookmarklet copied. Add it to your bookmarks bar or paste it into a bookmark URL field.";
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    resultMeta.textContent = `Bookmarklet copy failed: ${message}`;
  }
});

clearCapturedProductsButton?.addEventListener("click", () => {
  clearCapturedSourceItems();
  setResult("Browser capture cleared.", {
    response: {
      summary: "Browser capture metadata was cleared. Existing pasted URLs were left in the GTIN Scanner form.",
    },
  });
});

newAgentButton.addEventListener("click", () => {
  clearAgentSelection();
});

refreshAgentsButton.addEventListener("click", () => {
  void refreshAgentProfiles();
});

refreshSnapshotsButton.addEventListener("click", () => {
  void refreshRecordTable("snapshots");
});

refreshPricingButton.addEventListener("click", () => {
  void refreshRecordTable("pricing");
});

refreshEvaluationsButton.addEventListener("click", () => {
  void refreshRecordTable("evaluations");
});

refreshBuyerRepliesButton.addEventListener("click", () => {
  void refreshRecordTable("buyerReplies");
});

saveAgentButton.addEventListener("click", () => {
  void (async () => {
    try {
      await saveAgentProfile();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setResult("Agent profile validation failed.", { error: message });
    }
  })();
});

applyAgentDefaultsButton.addEventListener("click", () => {
  try {
    const profile = agentProfiles.find((item) => item.id === selectedAgentId);
    applyAgentDefaultsToForms(profile);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setResult("Applying agent defaults failed.", { error: message });
  }
});

activateAgentButton.addEventListener("click", () => {
  void (async () => {
    try {
      await activateSelectedAgent();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setResult("Agent activation failed.", { error: message });
    }
  })();
});

deleteAgentButton.addEventListener("click", () => {
  void (async () => {
    try {
      await deleteSelectedAgent();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setResult("Agent deletion failed.", { error: message });
    }
  })();
});

clearResponseButton.addEventListener("click", () => {
  setResult("Response console cleared.", "No response yet.");
});

toggleJsonButton.addEventListener("click", () => {
  setJsonVisibility(!resultJsonVisible);
});

copyResponseButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(getRenderedResultText());
    resultMeta.textContent = "Response JSON copied to the clipboard.";
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    resultMeta.textContent = `Clipboard copy failed: ${message}`;
  }
});

setJsonVisibility(false);
refreshCaptureBookmarkletUi();
setMarketplaceDraftRefinementTrace(
  "IDLE",
  "Draft endpoint trace is idle until Draft With Agent, Copy URL To Draft, Validate Listing Payload, or Save Listing To Target Marketplace runs.",
  "warn",
);
loadDemoData();
restoreMarketplaceDraftSessionState();
updateMarketplacePublishUi();
setCaptureListenerState(
  "ready",
  "This admin tab is ready to receive a browser capture from the bookmarklet.",
);
consumeCapturedSourceItemsFromSessionStorage();
consumeCapturedSourceItemsFromWindowName();
window.addEventListener("message", handleBrowserCaptureMessage);
void refreshHealth();
void refreshMercadoLivreStatus();
void refreshShopeeStatus();
clearAgentSelection();
void refreshAgentProfiles({ quiet: true });
void refreshRecordTables({ quiet: true });
syncCurrentPageFromHash();
window.addEventListener("hashchange", syncCurrentPageFromHash);
