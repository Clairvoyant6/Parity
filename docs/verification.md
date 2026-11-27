# Local release verification

Verified on 27 November 2026 with Windows, a 12th-generation Intel Core i5-1235U (12 logical CPUs), 7.7 GiB RAM, Python 3.11.18, Node 25.7.0 and pnpm 10.33.2. The project pins Python 3.11 and Node 22 for the image and CI. Optional provider calls and SHAP were disabled for runtime measurements.

## Correctness and saved outputs

The [golden fixture](examples/golden-decisions.csv) is checked against hand calculations and Fairlearn 0.11.0. Group A has 8 of 20 positive decisions, compared with 4 of 20 in B. The gap is 20.0 percentage points, the ratio is 0.500, the equalized-odds gap is 30.0 percentage points, the precision gap is 0.0 percentage points, and accuracy is 65.0%.

Python tests exercise mapping, cohort alignment, missingness, screening thresholds, PDF text and Unicode, saved-snapshot recovery, role exclusions, the ten demo presets, What-If, job leases and cancellation, and mocked provider responses. Playwright covers keyboard navigation, a scoped axe scan, racing previews, explicit baseline roles, saved-report reload and downloads, typed scenario edits, compressed transfer and real background-job completion.

On the packaged-layout probe, Parity restored a copy of the existing local database and migrated the copy. The working database was empty at the time of backup. The migration test also checks a legacy database containing a historical audit. The probe created a new synthetic audit, restarted the service, reopened the same ID and exported the PDF and JSON. The artifacts are in the local Parity verification directory alongside `benchmark.json`, under `%LOCALAPPDATA%/Parity/verification`.

Both the Vite development proxy and the isolated dist-only backend served ten CSVs with matching preview headers and hashes. Missing CSV, JS and API paths returned 404. The report deep link returned the application shell.

## Browser and transfer

Playwright checked the landing, onboarding, upload, overview, group details, What-If, report and history screens at 320, 390, 768, 1024 and 1440 CSS pixels. The populated dashboard and group details each measured 320 CSS pixels wide in the 320-pixel viewport, compared with 418 and 368 pixels in the plan baseline. All tested routes fit their viewports.

A cold 1440 × 810 Chrome navigation received 68,873 encoded JavaScript bytes. The previous Vite build reported 233.31 kB gzip for its main JavaScript bundle. The new landing and application routes load separate chunks, and the illustrative calculator loads as it approaches the viewport.

## Local workload

Run `python scripts/benchmark.py --trials 30 --output <directory>` with the project Python environment. The generated baseline input is 10,000 rows × 20 columns and 645,534 bytes. Preview uses an approximately 1 MiB CSV. Thirty jobs were measured at each submission concurrency with one background fit at a time. Health and status latency include HTTP round trips. Completion includes queue wait and polling.

| Measure | One submission p50 / p95 | Three simultaneous submissions p50 / p95 |
|---|---:|---:|
| Health | 8.72 / 22.57 ms | 8.44 / 20.23 ms |
| Status | 18.53 / 41.09 ms | 21.53 / 42.47 ms |
| Enqueue | 42.14 / 138.38 ms | 103.91 / 323.19 ms |
| Queue wait | 337 / 390 ms | 3,120 / 7,899 ms |
| End-to-end completion | 3,142 / 6,424 ms | 5,701 / 11,072 ms |

Preview p50/p95 was 105/414 ms. Peak worker working set was 172 MiB. A single cold sample took 24.8 seconds for server readiness and 50.1 seconds from first submission to completion during concurrent verification activity on the host. Warm measurements hit the preview, health, status and enqueue budgets. The three-submission wall-time tail included a queue wait and exceeded ten seconds.

## Remaining release checks

The source-based and dist-only smoke tests ran locally. Docker was unavailable on this host, so the image build and image smoke are configured in CI. Live Groq, an installed SHAP extra, a manual screen-reader pass and field performance remain unverified. Shared workspace authentication is outside the personal-use release.

The existing environment file and databases were removed from the Git index and kept locally. A value matching the shape of a Groq API key is present in the prior Git history. Its validity was not tested. If active, rotate it through the provider. Dataset redistribution and the project license remain undecided.
