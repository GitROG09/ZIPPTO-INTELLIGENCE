# ZIPPTO Intelligence

**Night-time grocery delivery analytics, unit economics and decision support.**

ZIPPTO Intelligence is an analytics project built around a 16-week grocery-delivery dataset and a midnight-to-4 AM service question. It combines data-quality controls, SQL and Pandas analysis, experiment evaluation, a short-horizon demand forecast, and an interactive NiceGUI dashboard.

The project asks a harder question than whether night orders can grow: **does the service create sustainable contribution after delivery, store and refund-related costs are considered?**

> **Release boundary:** this repository is a code-and-selected-aggregates package, not a copy of the original challenge dataset. Challenge-data redistribution and attribution terms have not been established. The included aggregate dashboard assets and selected submission documents contain challenge-derived findings; confirm rights and privacy requirements before further publication or deployment. Aggregated data is not automatically anonymous.

## Product walkthrough

**[Open the live dashboard](https://zippto-intelligence.onrender.com/)**

The dashboard contains eight analytical views:

| View | What it answers |
|---|---|
| Executive Overview | Overall demand, service quality and business performance |
| Night vs Day | Differences in order mix, AOV and on-time delivery |
| Unit Economics | Revenue and contribution components, including refund sensitivity |
| City Performance | City-level demand and economics |
| Customer Behaviour | Repeat behaviour and daypart purchasing patterns |
| Night Demand Forecast | Historical as-of-cutoff demand outlook and model backtests |
| Experiment Analysis | Full-cohort comparison of free-delivery treatment and control |
| Data Quality Centre | Cleaning, validation and data-quality evidence |

The dashboard reads three allowlisted, coarsened assets from `data/public/`. It does not load raw order-level records as a fallback. Filters and CSV exports operate on the same city × week × daypart aggregate cube.

## Analytical findings

The following are established results from the supplied challenge analysis, not freshly recomputed values from this public checkout. Definitions and caveats are in the [methodology](submission/methodology.md) and [business answers](submission/business_answers.md).

| Measure | Result |
|---|---:|
| Cleaned delivered orders across 16 weeks | 316,981 |
| Post-launch night-order share | 16.89% |
| Night AOV / day AOV | ₹475.08 / ₹575.30 |
| Night on-time delivery / day on-time delivery | 80.31% / 66.58% |
| Base contribution per night order | −₹21.52 |
| Base contribution per day order | ₹97.17 |

The fee-waiver experiment showed a statistically significant increase in night-order frequency, but lower total contribution per assigned user. The analysis therefore does **not** support blanket free delivery or unrestricted night-service expansion under the supplied cost assumptions. It recommends controlled, city-specific pilots with Finance-approved contribution gates.

These are challenge-specific results, not universal claims about night-time delivery economics. Net GMV is not revenue, and contribution margin is not complete company profit.

## Engineering workflow

```text
Authorized source files
        |
        v
Data audit and relationship checks
        |
        v
Timestamp / city normalization and duplicate resolution
        |
        v
Cleaned analytical tables
        |
        +------> SQL views and business questions
        |              |
        |              +--> Unit economics
        |              +--> Experiment analysis
        |              +--> Night-demand forecast
        |
        v
Disclosure-checked aggregate generation
        |
        v
data/public/  --->  NiceGUI dashboard and aggregate CSV export
```

### Data quality and cleaning

- Audits required source files, schema, key relationships, unmatched references and refund linkage.
- Normalizes supported timestamps to IST before applying launch-cutoff and daypart rules. Ambiguous or unsupported timestamps are flagged rather than assigned an invented timezone.
- Standardizes known city variants while retaining source values.
- Removes exact duplicate copies and collapses semantically equivalent records only after transaction fields, normalized city and timestamp have been checked. Unresolved conflicts are quarantined from delivered-order analysis.
- Keeps refunds separate and uses valid, linked refund records for the defined net-GMV and refund-rate calculations.

### SQL, economics and experiment analysis

- DuckDB executes the SQL views and business-question queries; Pandas implementations provide comparison checks.
- Unit economics separates gross GMV, net GMV, base net revenue, rider cost, packaging, allocated night-store cost and contribution.
- The free-delivery experiment uses assigned-user cohorts, retaining non-purchasers as zero outcomes for the primary group comparisons.
- Primary outcomes use customer-level Welch tests, percentile bootstrap intervals and Holm adjustment across six primary p-values. The conditional night-AOV comparison is treated with caution because it is calculated only among night purchasers.
- Statistical significance is not treated as proof of business importance or durable behaviour.

### Demand forecasting

The forecast compares three simple baselines: last-week carry-forward, a three-week rolling mean, and a damped trend. Each city is forecast independently. Model selection uses rolling-origin backtests over available training origins and 1–4 week horizons, with WAPE, MAE and financial error measures.

The saved forecast is **as-of the historical data cutoff**, not a current forward-looking projection. Its empirical residual ranges are not calibrated prediction intervals; the small history and overlapping backtests limit reliability. Financial scenarios hold recent city-level AOV and variable contribution rates fixed and omit uncertainty in costs and policy changes.

### Public-data disclosure controls

The public dashboard generator reduces order records to city × week × daypart cells and separately publishes city × hour order counts. It checks minimum counts across roll-up projections and customer/refund groupings, and keeps experiment-group and hour dimensions out of the interactive order cube. The public loader validates expected schemas and count floors and fails closed when required assets are missing or malformed.

These are risk-reduction controls, not a guarantee of anonymity. The configured checks cannot rule out every inference or linkage risk, and the complete release still needs independent disclosure review and permission checks.

## Repository map

| Path | Responsibility |
|---|---|
| `src/data_audit.py` | Input inventory, schema and relationship audit |
| `src/data_cleaning.py` | Timestamp/city normalization, duplicate handling and cleaning |
| `src/dashboard_data.py` | Internal analytical data loading, filtering and summaries |
| `src/business_analysis.py` | Business questions, economics and experiment analysis |
| `src/daytime_behaviour_analysis.py` | Customer/daypart behaviour analysis |
| `src/night_demand_forecast.py` | Baselines, rolling-origin backtests and forecast outputs |
| `src/prepare_public_dashboard.py` | Generates coarsened dashboard assets from authorized local inputs |
| `src/public_dashboard_data.py` | Public asset validation, filtering, summaries and CSV export |
| `sql/` | DuckDB views, quality checks, business questions, economics, experiment and forecast queries |
| `dashboard/` | NiceGUI application and styling |
| `tests/` | Analytical, dashboard, release and synthetic-fixture tests |
| `submission/` | Selected decision memo, AI judgment report, methodology and business answers |
| `CODE_ONLY_MANIFEST.md` | Proposed release inventory and exclusions |

## Run locally

Python 3.13 was used during development. Dependency ranges are not a lockfile, and a clean installation has not been verified.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dashboard.txt
$env:HOST = "127.0.0.1"
$env:PORT = "8080"
.\.venv\Scripts\python.exe dashboard\app.py
```

Open `http://127.0.0.1:8080`.

The dashboard requires these three schema-compatible files:

- `data/public/aggregates.csv`
- `data/public/hourly.csv`
- `data/public/metadata.json`

If any asset is missing or invalid, the dashboard does not fall back to internal data; `/health` returns HTTP 503 with a generic client response. Do not add raw or processed inputs to the public package.

### Analytical environment

The full analysis uses the dependencies in `requirements.txt` and requires separately authorized local challenge inputs and generated intermediate outputs. They are intentionally not distributed in this repository. The complete regression suite cannot run from a code-only checkout alone.

## Tests and deployment verification

Code-only checks that do not require private analytical inputs:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_code_only_release.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_data_audit.py -v
```

The repository's historical full Windows run recorded **38 passing tests** with the existing private inputs. This is a recorded run, not a claim that the full suite was rerun from this public checkout.

The [Docker validation workflow](.github/workflows/docker-validation.yml) passed on GitHub Actions for the current main-branch commit. It checks the release file boundary, builds the Docker image, inspects packaged files and image layers, loads the bundled assets, verifies the health endpoint, and tests missing-asset failure behaviour. This CI result verifies that workflow run; it is not a substitute for independent privacy review or an audit of every dashboard interaction.

Docker image build:

```bash
docker build -t zippto-intelligence .
docker run --rm -p 127.0.0.1:8080:8080 -e PORT=8080 zippto-intelligence
curl -i http://127.0.0.1:8080/health
```

## Submission material

- [CFO decision memo](submission/05_cfo_decision_memo.pdf)
- [AI judgment report](submission/09_ai_judgment.pdf)
- [Business answers](submission/business_answers.md)
- [Methodology and limitations](submission/methodology.md)

## Limitations and responsible use

- The original challenge inputs, processed tables, notebooks, analytical outputs and internal reports are excluded. The private audit reference file is also not distributed.
- The included aggregates and submission documents contain challenge-derived results. Publication, attribution and hosting permissions remain unconfirmed.
- Minimum-count and coarsening checks reduce some disclosure risks but do not guarantee anonymity.
- The experiment's statistical results do not prove long-term impact, and the forecast is a fragile historical baseline rather than a current prediction.
- Contribution calculations depend on supplied assumptions and do not represent complete company profit.
- The dashboard is a decision-support prototype, not a production operations or financial-control system.

## Licence

The [MIT licence](LICENSE) applies only to original project source code, tests and configuration, to the extent their copyright holders are entitled to license them. It does **not** license challenge-provided text, data or derived assets, third-party packages, names or trademarks. Confirm the organiser's exact code-use, attribution, derived-data and hosting terms before releasing challenge-derived material or using challenge branding.

See [CODE_ONLY_MANIFEST.md](CODE_ONLY_MANIFEST.md) for the proposed file-by-file release inventory and exclusions.
