# Parity

Parity is a local CSV auditor for comparing outcomes, decisions and scores by group. It records the positive event, evaluation population, group counts and methods behind each comparison. Saved audits reopen by ID and export from the original snapshot.

## Run locally

Use Python 3.11, Node 22 and pnpm 10.33.2. Run these commands from the repository root in PowerShell.

```powershell
py -3.11 -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
npm install -g pnpm@10.33.2
pnpm install --frozen-lockfile
pnpm dev
```

If Python 3.11 is managed by uv, use `uv venv --python 3.11 backend/.venv` and `uv pip install --python backend/.venv/Scripts/python.exe -r backend/requirements-dev.txt` for the first two commands. On Linux or macOS, use `python3.11 -m venv backend/.venv` and `backend/.venv/bin/python -m pip install -r backend/requirements-dev.txt`.

Open `http://127.0.0.1:5173`. In VS Code, select the Python interpreter under `backend/.venv`. For separate terminals, run `pnpm dev:frontend` and `pnpm dev:backend`. Both use loopback. Set `PARITY_PYTHON` to an absolute interpreter path to override the project virtual environment, or `PARITY_BACKEND_PORT` to change the backend port in both terminals. For a single production-style server, run `pnpm build` then `pnpm start:backend` and open port 8000.

Copy [backend/.env.example](backend/.env.example) to `backend/.env` to override defaults. Existing environment variables take precedence.

## Run an audit

- **Dataset outcomes** compares the positive event from an observed binary outcome.
- **Existing decisions or scores** accepts a binary decision or finite score with an inclusive cutoff. Add observed truth for accuracy, error rates and precision.
- **Train a baseline** fits a seeded random forest with only the approved features. A 70/30 stratified holdout is the default. Choose a group split for repeated people or a chronological split for time-ordered data. The data preparation pipeline fits on training rows, and fairness and accuracy use held-out decisions. For a small cohort with an unsupported split, use dataset outcomes.

Use the exact positive value from each relevant column, such as `2` in a `1/2` target. Define what that event means in your dataset. A positive flag can be an adverse action. CSV inputs support an optional UTF-8 BOM and quoted headers. Empty cells are missing. Preview profiles up to 1,000 records and labels an incomplete row count. See `GET /api/limits` for configured upload limits.

The observed event rate is selected rows divided by valid decisions in each group. The between-groups ratio is the lowest supported rate divided by the highest. A ratio to a named reference is shown separately. Missing denominators are unavailable. The saved screening settings are user-defined thresholds. The heuristic and its inputs appear below the measurements.

Bootstrap intervals default to 200 paired draws, seeded at 42 and stratified within each displayed group. An optional cluster column resamples whole clusters. The intervals describe evaluation sampling with the fitted model held fixed. An interval is marked unstable when fewer than 80% of draws are defined. Set a minimum group size to suppress unsupported comparisons, choose one two-attribute intersection, or define visible numeric bands. Treat numeric category codes as nominal unless you explicitly mark a sensitive column as a numeric quantity for proxy screening.

### Worked example

Upload [golden-decisions.csv](docs/examples/golden-decisions.csv) with existing decisions, select `label` and `decision`, enter `1` as the positive value for both, and select `region`. The expected result is 8 of 20 in A and 4 of 20 in B, a 20.0 percentage-point gap, a 0.500 selection ratio, a 30.0 percentage-point equalized-odds gap, a 0.0 percentage-point precision gap, and 65.0% accuracy.

The upload page lists ten bundled datasets with their columns, hashes, row counts, label meaning and provenance status. The COMPAS example measures the supplied decile score at an inclusive cutoff of 5 against the source’s two-year outcome. It keeps only race, sex, the decile and the outcome in a cohort within ±30 days of screening/arrest with a valid score and outcome. Recreate the sample by running `python scripts/prepare_compas.py SOURCE.csv public/datasets/compas-scores-two-years.csv` using the original [ProPublica dataset](https://github.com/propublica/compas-analysis/blob/bafff5da3f2e45eca6c2d5055faad269defd135a/compas-scores-two-years.csv). The published matching and observation choices are described in [ProPublica’s methodology](https://www.propublica.org/article/how-we-analyzed-the-compas-recidivism-algorithm). Bundled dataset redistribution terms remain unverified. The project license is undecided.

## Saved reports, jobs and scenarios

The default SQLite location is `backend/.parity/parity.db`. Set `PARITY_DATA_DIR` to change it. On first startup when the destination file is absent, Parity copies the old `backend/fairlens.db` if present and adds the new schema to the copy. Historical audits keep their original IDs and metric values. For an explicitly selected SQLite database, make and verify a private backup before starting Parity. To roll back, stop the server and restore the verified database copy to the previously configured location. Use SQLite’s backup command or backup API for a live database.

Audits retain aggregate data by default. Use the retention checkbox to store the CSV and any fitted model on this machine for up to 24 hours by default. The report page can remove these temporary files. The saved aggregate report and scenario history remain available. Scenarios retain their specified parameters, group counts and metric changes. To remove those, delete the parent audit in Recent audits. SQLite backups can also contain retained data.

What-If edits preserve the original evaluation rows and reference groups. Protected-label edits regroup rows. Fitted-feature edits apply the existing pipeline to the same evaluation rows. Score scenarios reuse the original score with a new cutoff. The UI reports source rows matched, source rows changed, evaluation rows affected and resulting metric changes. A fingerprint-matched CSV can be reattached for outcome and supplied-decision audits. A baseline with an expired model requires a new fit.

Large uploads use one local background worker. There are four active queue slots. A job’s idempotency key identifies one input and configuration. Queued jobs can be cancelled immediately. Running jobs check cancellation at safe stages. An expired lease can be retried once. Short audits can use the synchronous API. If an audit finishes but saving fails, keep a local JSON copy or retry saving from the completed result within ten minutes. Recovered background audits preserve the metrics and audit ID. Their temporary What-If data may need reattachment or a new fit.

Core analysis and export work offline. Deterministic explanations state the measured counts and link to method definitions. To opt in to Groq follow-up wording, set `PARITY_ENABLE_GROQ=true` with `GROQ_MODEL` and `GROQ_API_KEY`. From a saved report, choose Generate follow-up, then select the resulting explanation version before exporting. The account’s model list is checked before use. Only bounded aggregate evidence is sent, the response is constrained to verified follow-up options, and the measured text is generated locally. To enable optional TreeSHAP for baselines, install `backend/requirements-shap.txt` and set `PARITY_ENABLE_SHAP=true`. Random-forest impurity importance remains available if SHAP is skipped or fails.

This release is for personal use on loopback. Saved audit URLs point to the local SQLite-backed service. Shared deployment requires an authenticated workspace policy before any history or report routes are exposed.

## Verify

```powershell
pnpm install --frozen-lockfile
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q
pnpm lint
pnpm build
pnpm exec playwright install chromium
pnpm test:e2e
.\backend\.venv\Scripts\python.exe scripts/benchmark.py --trials 30 --output "$env:LOCALAPPDATA/Parity/verification"
```

See the [verification results](docs/verification.md) for the measured browser widths, benchmark and release checks. The benchmark uses a disposable database and synthetic data. It also writes a representative PDF and JSON from one saved audit ID. Build output is under `dist/`. In CI the browser suite opens the built frontend and uses a temporary SQLite database.

To run the production image locally:

```powershell
docker build -t parity-local .
docker run --rm -p 127.0.0.1:8080:8080 -v parity-data:/data parity-local
```

Selected API routes are below. See `/docs` and `/openapi.json` for the interactive API documentation and snapshot schemas.

| Method and path | Purpose |
|---|---|
| `POST /api/preview` | CSV headers, sampled rows and column profiles |
| `POST /api/analyze` | Synchronous audit from a multipart file and `configuration` JSON |
| `POST /api/analysis-jobs` | Enqueue a job with an `Idempotency-Key` header |
| `GET /api/analysis-jobs/{id}` | Job state, stage and completion information |
| `POST /api/analysis-jobs/{id}/cancel` | Request cancellation |
| `GET /api/datasets` | Available demo CSVs and metadata |
| `GET /api/analyses` | Local audit history, newest first |
| `GET /api/analyses/{id}` | Saved audit |
| `GET /api/analyses/{id}/report?format=pdf` | Download the saved audit as PDF or JSON |
| `GET /api/analyses/{id}/scenario-options` | Eligible columns and available scenario inputs |
| `GET/POST /api/analyses/{id}/scenarios` | Reopen or run a What-If scenario |
| `DELETE /api/analyses/{id}` | Delete the saved audit, its source and its scenarios |
