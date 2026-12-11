# Forecast API

Run locally from this directory:

```powershell
python -m venv .venv
.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Run model unit tests:

```powershell
$env:PYTHONPATH = "."
python -m unittest discover -s tests -v
```

The current API intentionally returns an empty daily board. A forecast must not be published until a verified fixture/results data pipeline, fitted team parameters, backtesting and calibration are implemented. The Poisson, Dixon–Coles and Elo modules are mathematical primitives, not a trained or validated production predictor.
