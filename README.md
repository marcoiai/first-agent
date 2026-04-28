# Marketplace AI Selling Agent

Baseline workspace for a profit-and-engagement optimization agent:

- FastAPI backend for listing decisions and buyer replies
- Rust pricing worker for deterministic pricing recommendations
- Postgres-ready config hooks
- OpenAI-compatible LLM integration with safe fallbacks when credentials are missing

## LLM options

You can use either the OpenAI API or a compatible local service such as Ollama.

OpenAI:

```env
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4.1-mini
```

Ollama local:

```env
OPENAI_BASE_URL=http://127.0.0.1:11434/v1
OPENAI_MODEL=llama3.2
```

For Ollama, this app will automatically use a dummy API key when `OPENAI_BASE_URL` is set.

Gemini via OpenAI-compatible endpoint:

```env
OPENAI_API_KEY=your_gemini_api_key
OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
OPENAI_MODEL=gemini-2.5-flash
OPENAI_API_STYLE=chat_completions
```

## Run the backend

```bash
cd backend
python3 -m uvicorn app:app --reload
```

Or from the repo root:

```bash
./run_admin.sh
```

Run in background and manage process state:

```bash
./start_admin_bg.sh
./status_admin.sh
./stop_admin.sh
```

That launcher uses `backend/venv` automatically and defaults to `http://127.0.0.1:8010/admin`.

## Web admin

After starting the backend, open:

```text
http://127.0.0.1:8010/admin
```

The built-in web admin lets you:

- create, edit, activate, and delete persistent agent profiles
- run the unified autonomous ops workflow
- check backend health
- run pricing recommendations
- evaluate manual listings
- evaluate marketplace listings
- run seller sync
- draft buyer replies

## Run database migrations

```bash
cd backend
./venv/bin/alembic -c alembic.ini upgrade head
```

## Build the pricing worker

```bash
cd workers/pricing_worker
cargo build
```

## Main API routes

- `GET /agents`
- `POST /agents`
- `PATCH /agents/{profile_id}`
- `POST /agents/{profile_id}/activate`
- `DELETE /agents/{profile_id}`
- `GET /auth/mercadolivre/url`
- `GET /auth/mercadolivre/connect`
- `GET /auth/mercadolivre/status`
- `GET /auth/mercadolivre/callback`
- `GET /health`
- `GET /webhooks/mercadolivre`
- `POST /catalog/validate-marketplace-listing`
- `POST /catalog/publish-marketplace-listing`
- `POST /agent/evaluate-listing`
- `POST /autonomy/run`
- `POST /operations/evaluate-direct-listing`
- `POST /operations/evaluate-marketplace-listing`
- `POST /operations/sync-seller-listings`
- `POST /pricing/recommendation`
- `POST /questions/reply`
- `GET /records/snapshots`
- `GET /records/pricing-decisions`
- `GET /records/evaluations`
- `GET /records/buyer-question-logs`
- `POST /webhooks/mercadolivre`

## Persistence

The backend now stores:

- listing snapshots
- pricing decisions
- listing evaluations
- buyer question/reply logs

## Operator workflow

## Mercado Livre OAuth

Set these in `backend/.env`:

```env
MERCADOLIVRE_APP_ID=your_app_id
MERCADOLIVRE_CLIENT_SECRET=your_client_secret
MERCADOLIVRE_REDIRECT_URI=https://YOUR_PUBLIC_DOMAIN/auth/mercadolivre/callback
```

The redirect URI must match the Mercado Livre app settings exactly. If you use `ngrok`, point the tunnel to the same local port used by the backend, which defaults to `8010`.

Start the backend and open:

```text
http://127.0.0.1:8010/auth/mercadolivre/url
```

That route returns the Mercado Livre authorization URL. After you authorize the app, the callback route exchanges the `code` for tokens and returns them as JSON.

## Publish a Mercado Livre listing

Once OAuth is connected, you can validate a raw item payload before publishing:

```bash
curl -X POST http://127.0.0.1:8010/catalog/validate-marketplace-listing \
  -H "Content-Type: application/json" \
  -d '{
    "marketplace": "mercadolivre",
    "item": {
      "title": "Mouse Gamer RGB 7200 DPI USB",
      "category_id": "MLB1714",
      "price": 129.9,
      "currency_id": "BRL",
      "available_quantity": 10,
      "buying_mode": "buy_it_now",
      "listing_type_id": "gold_special",
      "condition": "new",
      "pictures": [
        { "source": "https://example.com/mouse-front.jpg" }
      ],
      "attributes": [
        { "id": "BRAND", "value_name": "Logitech" }
      ]
    }
  }'
```

To publish the listing, send the same payload to `POST /catalog/publish-marketplace-listing`. If you want to add description text after publish, include `description_plain_text` in the request body.

You can also publish from the CLI with a raw item JSON file:

```bash
cd backend
./venv/bin/python run_publish_marketplace_listing.py \
  --item-file ./item.json \
  --description-file ./description.txt
```

Use `--validate-only` to stop after Mercado Livre preflight validation.

## Mercado Livre notifications

For webhook/notification configuration, use:

```text
https://YOUR_DOMAIN/webhooks/mercadolivre
```

The current endpoint acknowledges the request and logs the payload so you can complete the provider setup before implementing specific event processing.

Evaluate a real marketplace listing by ID:

```bash
cd backend
./venv/bin/python run_operator.py \
  --marketplace mercadolivre \
  --listing-id MLB123456789 \
  --cost 120 \
  --competitor-price 189.9 \
  --competitor-price 194.9 \
  --views-last-7d 120 \
  --sales-last-30d 10 \
  --conversion-rate 0.05
```

Or use the API route:

```bash
curl -X POST http://127.0.0.1:8000/operations/evaluate-marketplace-listing \
  -H "Content-Type: application/json" \
  -d '{
    "marketplace": "mercadolivre",
    "listing_id": "MLB123456789",
    "cost": 120,
    "competitor_prices": [189.9, 194.9],
    "views_last_7d": 120,
    "sales_last_30d": 10,
    "conversion_rate": 0.05
  }'
```

## Marketplace adapters

- `mercadolivre`: implemented and ready to fetch listings
- `fake`: implemented for demos and architecture testing without auth
- `shopee`: scaffolded, but returns `501 Not Implemented` until its API integration is added

Use the fake adapter through the marketplace path:

```bash
cd backend
./venv/bin/python run_operator.py \
  --marketplace fake \
  --listing-id DEMO-001 \
  --cost 120 \
  --competitor-price 189.9 \
  --competitor-price 194.9
```

Sync multiple listings for a seller:

```bash
cd backend
./venv/bin/python run_seller_sync.py \
  --marketplace fake \
  --seller-id demo-seller \
  --cost 120 \
  --limit 3 \
  --competitor-price 189.9 \
  --competitor-price 194.9
```

## No-auth workflow

Evaluate a listing directly without any marketplace API:

```bash
cd backend
./venv/bin/python run_direct_operator.py \
  --marketplace manual \
  --listing-id TEST-001 \
  --title "Fone Bluetooth Sony" \
  --category audio \
  --price 199.9 \
  --cost 120 \
  --available-stock 8 \
  --competitor-price 189.9 \
  --competitor-price 194.9 \
  --views-last-7d 120 \
  --sales-last-30d 10 \
  --conversion-rate 0.05 \
  --attribute brand=Sony \
  --attribute condition=new
```

Or use the API route:

```bash
curl -X POST http://127.0.0.1:8000/operations/evaluate-direct-listing \
  -H "Content-Type: application/json" \
  -d '{
    "listing": {
      "marketplace": "manual",
      "listing_id": "TEST-001",
      "title": "Fone Bluetooth Sony",
      "category": "audio",
      "price": 199.9,
      "cost": 120,
      "available_stock": 8,
      "competitor_prices": [189.9, 194.9],
      "views_last_7d": 120,
      "sales_last_30d": 10,
      "conversion_rate": 0.05,
      "attributes": {"brand": "Sony", "condition": "new"}
    },
    "business_goal": "maximize_profit_and_engagement"
  }'
```
