# ResQSwarm

ResQSwarm is a Streamlit emergency-operations dashboard backed by SQLite. Its coordinator runs Gemini-assisted emergency analysis followed by deterministic inventory allocation and vehicle/route feasibility checks. It records agent inputs/outputs, order events, approvals, and system errors.

## Run locally on Windows

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
py -3 -m pip install -r requirements.txt
copy .env.example .env
```

Set `GEMINI_API_KEY` in `.env`, then launch:

```powershell
py -3 -m streamlit run app.py
```

Open `http://localhost:8501`. `RESQSWARM_DB_PATH` optionally selects a different SQLite file; by default the app uses `resqswarm.db` in the project directory.

## Navigation

The sidebar contains Overview, Emergency Reports, AI Agent Monitor, Supplier Management, Vehicle Fleet, Route Intelligence, Relief Delivery Management, and System Logs. Use **Initialize Demo Data** to add clearly marked simulated records once. The reset action requires confirmation and protects user records, non-demo allocation history, and live orders.

## External services and safety

- Gemini analysis requires `GEMINI_API_KEY`; missing keys and request failures are displayed and recorded without proceeding to allocation.
- Open-Meteo current weather and OpenStreetMap Nominatim/OSRM route alternatives are queried on demand and require network access. Weather is shown as unknown when unavailable.
- OSRM distance/time are estimates, not road-safety or closure verification. A route is feasible only when an operator explicitly verifies its road condition; active recorded closures block matching routes.
- Plans are not dispatched automatically. An operator must approve, confirm dispatch, and later confirm delivery. Inventory is reserved during feasible planning and consumed only when dispatch is recorded.

## Tests

```powershell
py -3 -m unittest discover -s tests -v
```
