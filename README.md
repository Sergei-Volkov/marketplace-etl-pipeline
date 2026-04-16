# DE Marketplace Pipeline

An Airflow-first, reusable data engineering project for marketplace product data using Python, with optional AI semantic ranking.

## Overview

This project:

- ingests marketplace JSON data or saved HTML product pages
- normalizes nested fields into analysis-ready tables
- can use AI semantic scoring for multilingual product text when enabled
- stores results in a warehouse
- exports ranked output to CSV
- can notify via Telegram
- runs through an Airflow DAG, with a local CLI fallback

## Pipeline flow

![Marketplace Pipeline Diagram](docs/pipeline-diagram.svg)

## Quick start

1. Copy `.env.example` to `.env`
2. Optionally set `OPENAI_API_KEY` and `THEME_TERMS` if you want semantic theme ranking
3. Start the Airflow stack with Docker
4. Open `http://localhost:8080`
5. Trigger the `marketplace_monthly` DAG
6. Check `output/ranked_items.csv`

## Project structure

- `dags/marketplace_pipeline.py`: Airflow DAG definition
- `scripts/config.py`: runtime configuration and env resolution
- `scripts/extract.py`: JSON loading and normalization
- `scripts/transform.py`: scoring and filtering logic
- `scripts/load.py`: warehouse writes, CSV export, and Telegram notifications
- `docker-compose.yml` and `Dockerfile`: local Airflow and Postgres setup

## Local env setup

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Then open `.env` and fill in the values you want to use locally. OpenAI is optional unless you want semantic AI ranking; Telegram remains optional.

## Configuration

### Precedence

Runtime settings are resolved in this order:

1. command-line flags
2. environment variables from your shell or `.env`
3. Airflow Variables and Connections when running in Airflow
4. built-in defaults in the code

### Main settings

- `THEME_TERMS`: optional comma-separated search terms
- `WAREHOUSE_URL`: SQLAlchemy warehouse URL
- `OPENAI_API_KEY`: OpenAI key for optional AI semantic scoring
- `USE_AI`: enable AI semantic scoring when you want it
- `AI_MODEL`: OpenAI embedding model
- `LANGUAGE`: use `auto` for mixed Russian/English marketplace text
- `TELEGRAM_BOT_TOKEN`: Telegram bot token
- `TELEGRAM_CHAT_ID`: Telegram chat ID
- `TELEGRAM_TOP_N`: number of items sent to Telegram
- `LOG_LEVEL`: logging verbosity for a given run

## Running the project

### Airflow workflow

Recommended path.

```bash
docker compose up --build airflow-init
docker compose up -d webserver scheduler dag-processor
# open http://localhost:8080 and trigger marketplace_monthly
docker compose down
```

### Local fallback

For plain processed output:

```bash
python -m scripts etl --input data/sample_marketplace.json --warehouse-url sqlite:///warehouse.db --output output/results.csv
```

For semantic AI ranking:

```bash
python -m scripts etl --input data/sample_marketplace.json --theme Madoka Homura --language auto --warehouse-url sqlite:///warehouse.db --output output/results.csv --use-ai --openai-api-key "your_key"
python -m scripts query --warehouse-url sqlite:///warehouse.db --limit 20 --output output/top_items.csv
```

## Extras

### Theme filtering

```bash
python -m scripts etl --input data/sample_marketplace.json --theme accessories --language en --output results.csv
python -m scripts etl --input data/sample_marketplace.json --theme аксессуары --language ru --output results.csv
```

### Telegram notifications

```bash
python -m scripts etl --input data/sample_marketplace.json --warehouse-url sqlite:///warehouse.db --telegram-bot-token "your_bot_token" --telegram-chat-id "your_chat_id" --telegram-top-n 5
```

## Scoring

The ranking score combines:

- **theme_match**: lexical match signal from the provided query terms
- **rating_score**: product rating value
- **review_score**: logarithmic review count using `log1p`
- **price_balance**: distance from the baseline price target
- **ai_score**: semantic similarity from the OpenAI embedding model

AI semantic ranking is optional. Use it when you want better multilingual relevance over noisy marketplace text; otherwise the pipeline can still export processed data and baseline scores.

## Connection strings

The backend is determined by the SQLAlchemy URL:

- SQLite: `sqlite:///warehouse.db`
- PostgreSQL: `postgresql+psycopg2://user:password@localhost:5432/dbname`

## Troubleshooting

### Missing OpenAI key
If `USE_AI=true` but `OPENAI_API_KEY` is not set, the pipeline will continue without AI scoring.

### Airflow compatibility issues
If Airflow is problematic on your machine, use the Docker setup.

### Docker permission issues on Linux
```bash
sudo usermod -aG docker $USER
# Then log out and back in, or run: newgrp docker
```

### Port 8080 already in use
Change the exposed port in the compose file, for example from `8080:8080` to `8081:8080`.

