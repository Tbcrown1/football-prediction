# Football Prediction Engine

A data-driven football forecasting platform. The engine generates its own match probabilities and scoreline estimates from fixture, team, rating and historical match data. It does **not** ingest predictions or predicted scorelines from other prediction websites.

## Product scope

- Daily shortlist of up to 10 fixtures, ranked by model suitability and forecast confidence.
- Exact-score probability distributions, 1X2 probabilities, expected goals, totals and both-teams-to-score probabilities.
- Public prediction history with immutable published snapshots and transparent results.
- Admin workflow for data review, model runs and controlled publishing.
- Model evaluation using chronological backtests, calibration and versioned model artifacts.

## Architecture

- `apps/web`: React + TypeScript + Vite public site and admin UI.
- `services/api`: Python + FastAPI API and forecasting domain.
- Firebase: Firestore persistence and Hosting; scheduled execution can be added with Cloud Scheduler / Cloud Run Jobs.
- Data ingestion is isolated from forecasting. External match data providers supply facts (fixtures, results, team data), never third-party predictions.

## Repository status

This repository starts with a development scaffold. Forecast quality is **not yet validated**. Do not present sample/demo predictions as betting advice or as proven model output. Production readiness requires a licensed, reliable data source, historical backtesting, calibration, security review, monitoring and a configured Firebase project.

## Development

### Web
```bash
cd apps/web
npm install
npm run dev
```

### API
```bash
cd services/api
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

API docs are available at `/docs` when the API is running.

## Configuration

Copy `.env.example` to `.env` where needed. Never commit service-account keys, API tokens, private keys or production secrets.

## Roadmap

1. Connect and validate a football data provider.
2. Build historical data ingestion and team-strength features.
3. Implement and backtest Dixon–Coles / Poisson and Elo baselines.
4. Add probability calibration and model comparison.
5. Build admin review and daily publishing workflow.
6. Deploy to Firebase / Cloud Run after project credentials and billing configuration are supplied.
