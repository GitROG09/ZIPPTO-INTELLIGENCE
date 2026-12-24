# ZIPPTO INTELLIGENCE

Code for a grocery-delivery analytics project: cleaning, SQL/Pandas analysis,
experiment evaluation, forecasting and a NiceGUI dashboard. The proposed
package includes three derived dashboard assets and selected submission
documents alongside the original code.

## What is excluded

Raw and processed inputs, other derived data files, output files, notebooks,
screenshots and the original files under `reports/` are local-only and ignored.
The three files under `data/public/` are the only challenge-derived runtime
data assets included in the Docker image. The selected submission documents
below also contain challenge-derived findings. No synthetic demonstration
dataset is included.

Redistribution and attribution terms for challenge-derived assets and findings
have not been established. Confirm the applicable permission and privacy
requirements before publishing, pushing to a public repository or deploying
them. Ignore rules are not an access control and can be overridden.

## Submission Deliverables

- [Live dashboard](https://zippto-intelligence.onrender.com/)
- [CFO decision memo](submission/05_cfo_decision_memo.pdf)
- [AI judgment report](submission/09_ai_judgment.pdf)
- [Business answers](submission/business_answers.md)
- [Methodology](submission/methodology.md)

The selected documents do not include raw datasets or customer records.
Aggregates are not a guarantee of anonymity; the combined release requires
independent disclosure review and confirmation of applicable rights.

## Setup

Python 3.13 was used for local development. Dependency ranges are not a
lockfile and a clean installation has not been verified.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Independent code-only checks:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_code_only_release.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_data_audit.py -v
```

The complete regression suite also requires separately authorized raw inputs,
processed data and local analytical outputs; it cannot run from a code-only
checkout alone:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The initial audit compares calculated counts with private reference counts in
`data/private/audit_reference_counts.json`. That file is not distributed;
without it, building the audit summary fails explicitly. The calculations
and comparison logic are unchanged when the private references are supplied.
Do not upload the reference file or other local inputs and outputs.

## Dashboard and Docker

The dashboard expects the three schema-compatible aggregate assets in
`data/public/` at runtime. Without them, the root page can load but displays a
data-unavailable message and `/health` returns HTTP 503 with a generic
response; details are logged on the server. No order-level data is used as a
fallback.

```powershell
$env:HOST = "127.0.0.1"
$env:PORT = "8080"
.\.venv\Scripts\python.exe dashboard\app.py
```

The app defaults to `0.0.0.0:8080`; use loopback for local-only access.
The image build requires the three runtime assets and copies only those data
files:

```bash
docker build -t zippto-intelligence .
docker run --rm -p 127.0.0.1:8080:8080 -e PORT=8080 zippto-intelligence
curl -i http://127.0.0.1:8080/health
```

With valid assets, `/health` returns HTTP 200; an application started without
them returns HTTP 503. The
[Docker validation workflow](.github/workflows/docker-validation.yml) checks
image contents, asset loading, startup and each missing-asset response.
Linux Docker has not been verified locally. The linked hosted `/health`
endpoint returned HTTP 200 on 24 December 2026; this does not verify the
deployed image, all dashboard features or disclosure controls. On Render, use
the Docker runtime and `/health` as the health-check path after confirming
publication rights and making the assets available to the build.

## Licence and attribution

The [MIT licence](LICENSE) applies only to original project source code, tests
and configuration, to the extent their copyright holders are entitled to
license them. It does **not** license challenge-provided text, data or derived
assets, third-party packages, names or trademarks. Third-party components
retain their own licences.

The supplied dataset documentation identifies the challenge as India AI Open,
Round 2, Data Analyst (Build), but does not state required attribution.
Confirm the organiser's exact attribution, code-use, derived-data and hosting
terms before releasing challenge-derived material, including the dashboard
assets and submission documents, or using challenge branding.

See the [publication manifest](CODE_ONLY_MANIFEST.md) for the
file-by-file release candidates and exclusions.
