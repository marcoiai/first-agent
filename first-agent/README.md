# Market Agent

`market-agent` is now focused on operating an online store, not generating games.

The pre-marketplace game-generation stack has been archived under
`first-agent/legacy_games/` so the active `market_agent` package stays focused on
marketplace workflows.

It helps with:

- pricing decisions
- listing and catalog quality
- buyer support workflows
- seller operations and sync priorities
- growth experiments with margin discipline

## Setup

```bash
cd /Users/auser/Projects/ml-agent/first-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

Shortcut script:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
chmod +x run.sh
./run.sh --auto
```

The script uses `.venv/bin/python` automatically and forwards any arguments to `market_agent.main`.

There is also a Windows launcher set in the same folder:

- `run.bat`
- `menu.bat`
- `price-research.bat`
- `record-product-example.bat`
- `record-marketplace-product-fake.bat`
- `execute-direct-example.bat`
- `reply-buyer-example.bat`

## Common Examples

Generate an operational brief from a concrete store problem:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh "recover margin on a listing with good traffic but weak conversion"
./run.sh "reduce repeated buyer questions on a marketplace product"
./run.sh "prioritize which seller listings need attention first this week"
```

Auto mode:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --auto
./run.sh --auto --category pricing
./run.sh --auto --category support
```

Autonomous mode:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --auto-execute --no-db \
  --marketplace manual \
  --title "Mouse Gamer USB" \
  --listing-category "perifericos" \
  --price 129.9 \
  --cost 70 \
  --available-stock 12 \
  "recover margin on a listing with good traffic but weak conversion"
```

When enough inputs are present, the agent will choose the recommended workflow and run it.
If something is missing, it will stop with the missing fields and example commands.

Suggestions by family:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --menu
./run.sh --suggest
./run.sh --suggest --family pricing
./run.sh --suggest --family price-research
./run.sh --suggest --family catalog
./run.sh --suggest --family support
./run.sh --suggest --family operations
./run.sh --suggest --family growth
```

Review the last brief and teach the agent what worked:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --show-last
./run.sh --approve-last
./run.sh --reject-last
```

The numbered menu currently is:

- `1` = `pesquisar preco`
- `2` = `definir estrategia de preco`
- `3` = `melhorar catalogo do anuncio`
- `4` = `responder comprador`
- `5` = `operar a loja`
- `6` = `crescer receita`

## Execute Real Backend Flows

The CLI can now execute the backend workflows directly.

Direct listing evaluation without persistence:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --execute-direct --no-db \
  --marketplace manual \
  --title "Mouse Gamer USB" \
  --listing-category "perifericos" \
  --price 129.9 \
  --cost 70 \
  --available-stock 12 \
  --competitor-price 119.9 \
  --competitor-price 124.9 \
  --views-last-7d 180 \
  --sales-last-30d 6 \
  --conversion-rate 0.033 \
  --attribute brand=LogiTech \
  --attribute color=black
```

Record a product in the backend catalog:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --record-product \
  --marketplace manual \
  --listing-id SKU-1001 \
  --title "Mouse Gamer USB" \
  --listing-category "perifericos" \
  --price 129.9 \
  --cost 70 \
  --available-stock 12 \
  --competitor-price 119.9 \
  --competitor-price 124.9 \
  --attribute brand=LogiTech \
  --attribute color=black
```

Record a product through an adapter:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --record-marketplace-product \
  --marketplace fake \
  --listing-id DEMO-001 \
  --cost 70 \
  --competitor-price 119.9 \
  --competitor-price 124.9
```

Marketplace listing evaluation:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --execute-marketplace \
  --marketplace mercadolivre \
  --listing-id MLB123456 \
  --cost 70
```

Seller sync:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --execute-sync \
  --marketplace mercadolivre \
  --seller-id YOUR_SELLER_ID \
  --cost 70 \
  --limit 10
```

Buyer question reply:

```bash
cd /Users/auser/Projects/ml-agent/first-agent
./run.sh --reply-buyer --no-db \
  --marketplace manual \
  --title "Mouse Gamer USB" \
  --listing-category "perifericos" \
  --price 129.9 \
  --cost 70 \
  --available-stock 12 \
  --buyer-question "Esse mouse funciona em notebook?" \
  --tone helpful
```

## Important

- use `./run.sh`, not `/run.sh`
- run it from `/Users/auser/Projects/ml-agent/first-agent`
- pass the operational goal as the final positional argument when not using `--auto`
- `--write` and `--write-last` were intentionally removed in this branch
- use `--no-db` when you want execution without persisting logs in the backend database

This branch is no longer responsible for writing generated components into `entert2`.

## Environment

Create a `.env` file if needed:

```env
OPENAI_API_KEY=your_key_here
OPENAI_MODEL=gpt-4.1-mini
AGENT_NAME=Market Agent
WORKSPACE_ROOT=/Users/auser/Projects/ml-agent
```

The agent stores lightweight local memory files:

- `.market_agent_feedback.json`
- `.market_agent_last_run.json`

## Behavior

Without `OPENAI_API_KEY`, the agent still works in fallback mode:

- infers the operational family from the goal
- creates a concise action brief
- recommends a primary execution mode, required inputs, and an example `./run.sh` command
- recommends backend API flows to use next
- stores the latest run locally

With `OPENAI_API_KEY`, it uses the model to produce a stronger marketplace-operations brief while keeping the same flow categories.

## Operational Families

- `pricing`
- `price-research`
- `catalog`
- `support`
- `operations`
- `growth`

## Backend Flows

The backend already exposes the main workflows this agent points to:

- `POST /agent/evaluate-listing`
- `POST /operations/evaluate-direct-listing`
- `POST /operations/evaluate-marketplace-listing`
- `POST /operations/sync-seller-listings`
- `POST /questions/reply`

The CLI agent is now a lightweight decision layer on top of those store-operation workflows.
