# Release publication manifest

This is a proposed code, derived-aggregate and submission package, not
authorization to publish or deploy. The redistribution and attribution terms
for challenge-derived assets and findings have not been established; confirm
rights and privacy requirements before publication or deployment.
The [MIT licence](LICENSE) is intended for original code, tests and
configuration only, to the extent their copyright holders may license them;
it does not license challenge materials, results, third-party components or
trademarks. Confirm authority to license all contributions and the permitted
use of challenge wording and branding before publication.

The original 51 candidates from the previous audit are reviewed below.
**KEEP** means proposed for this package; **EXCLUDE** means retain locally but
do not publish. The three listed dashboard assets and selected submission
documents contain challenge-derived aggregates or findings and are proposed
for inclusion.

## Original 51 candidates

| Path | Decision | Reason |
|---|---|---|
| `.dockerignore` | KEEP | Restricts the Docker build context to code and dependencies. |
| `.github/workflows/docker-validation.yml` | KEEP | Validates bundled assets, image contents and missing-data behavior. |
| `.gitignore` | KEEP | Excludes private data, outputs, notebooks and source reports; permits the three runtime assets and two selected submission PDFs. |
| `Dockerfile` | KEEP | Builds the dashboard with its code licence and three runtime assets. |
| `README.md` | KEEP | Describes the proposed package and outstanding publication rights. |
| `dashboard/app.py` | KEEP | Application source; static cost descriptions no longer disclose supplied values. |
| `dashboard/style.css` | KEEP | Original application styling. |
| `data/public/aggregates.csv` | KEEP | Challenge-derived runtime data; publication rights remain unconfirmed. |
| `data/public/hourly.csv` | KEEP | Challenge-derived runtime data; publication rights remain unconfirmed. |
| `data/public/metadata.json` | KEEP | Challenge-derived runtime summaries; publication rights remain unconfirmed. |
| `notebooks/03_business_analysis.ipynb` | EXCLUDE | Saved analytical outputs. |
| `notebooks/07_daytime_behaviour.ipynb` | EXCLUDE | Saved analytical outputs. |
| `notebooks/08_night_demand_forecast.ipynb` | EXCLUDE | Saved analytical outputs. |
| `outputs/analytical_validation.json` | EXCLUDE | Challenge-derived checks and fingerprints. |
| `outputs/business_answers.csv` | EXCLUDE | Challenge-derived results. |
| `outputs/business_answers.json` | EXCLUDE | Challenge-derived results. |
| `outputs/daytime_behaviour.csv` | EXCLUDE | Challenge-derived results. |
| `outputs/daytime_behaviour.json` | EXCLUDE | Challenge-derived results. |
| `outputs/experiment_results.json` | EXCLUDE | Challenge-derived results. |
| `outputs/night_demand_forecast.csv` | EXCLUDE | Challenge-derived results. |
| `outputs/night_demand_forecast.json` | EXCLUDE | Challenge-derived results. |
| `outputs/unit_economics.csv` | EXCLUDE | Challenge-derived results. |
| `render.yaml` | EXCLUDE | Local hosting configuration; preserve locally only. |
| `reports/05_cfo_decision_memo.md` | EXCLUDE | Contains challenge-derived findings. |
| `reports/05_cfo_decision_memo.pdf` | EXCLUDE | Contains challenge-derived findings. |
| `reports/07_daytime_behaviour.md` | EXCLUDE | Contains challenge-derived findings. |
| `reports/08_night_demand_forecast.md` | EXCLUDE | Contains challenge-derived findings. |
| `reports/09_ai_judgment.md` | EXCLUDE | Contains challenge-specific evidence and findings. |
| `requirements-dashboard.txt` | KEEP | Dashboard dependency declarations; dependencies retain their own licences. |
| `requirements.txt` | KEEP | Analysis dependency declarations; dependencies retain their own licences. |
| `sql/01_create_views.sql` | KEEP | Original SQL source; expects privately supplied inputs. |
| `sql/02_data_quality_checks.sql` | KEEP | Original SQL source. |
| `sql/03_business_questions.sql` | KEEP | Original query source; challenge wording and branding remain subject to review. |
| `sql/04_unit_economics.sql` | KEEP | Original calculation source. |
| `sql/05_experiment_analysis.sql` | KEEP | Original calculation source. |
| `sql/07_daytime_behaviour.sql` | KEEP | Original calculation source. |
| `sql/08_night_demand_forecast.sql` | KEEP | Original calculation source. |
| `src/business_analysis.py` | KEEP | Original source; static supplied-cost descriptions generalized. |
| `src/dashboard_data.py` | KEEP | Original internal analysis helpers; not a public data export. |
| `src/data_audit.py` | KEEP | Preliminary dataset counts moved to an ignored local reference file. |
| `src/data_cleaning.py` | KEEP | Original cleaning source; calculations unchanged. |
| `src/daytime_behaviour_analysis.py` | KEEP | Original analysis source. |
| `src/night_demand_forecast.py` | KEEP | Original forecast source. |
| `src/prepare_public_dashboard.py` | KEEP | Original local aggregate generator; only the selected runtime assets are proposed. |
| `src/public_dashboard_data.py` | KEEP | Dashboard filtering, validation and aggregate export source. |
| `tests/test_business_analysis.py` | KEEP | Original regression test. |
| `tests/test_dashboard_data.py` | KEEP | Original regression test; requires private inputs. |
| `tests/test_data_cleaning.py` | KEEP | Original synthetic-fixture regression tests. |
| `tests/test_daytime_behaviour.py` | KEEP | Original synthetic-fixture regression tests. |
| `tests/test_night_demand_forecast.py` | KEEP | Original tests; saved-output test requires private results. |
| `tests/test_public_dashboard.py` | KEEP | Original regression tests; require private inputs. |

Original 51: **33 KEEP, 18 EXCLUDE**.

## Additional release files

| Path | Decision | Reason |
|---|---|---|
| `LICENSE` | KEEP | Standard MIT terms; the original-code-only scope is documented in README. |
| `CODE_ONLY_MANIFEST.md` | KEEP | This release inventory. |
| `tests/test_code_only_release.py` | KEEP | Data-free health and missing-asset tests. |
| `tests/test_data_audit.py` | KEEP | Synthetic tests for private audit references. |

## Submission deliverables

| Path | Decision | Reason |
|---|---|---|
| `submission/05_cfo_decision_memo.pdf` | KEEP | Selected copy with challenge-derived findings; rights and privacy review remain necessary. |
| `submission/09_ai_judgment.pdf` | KEEP | Selected sanitized copy; rights and privacy review remain necessary. |
| `submission/business_answers.md` | KEEP | Aggregate challenge answers; rights and privacy review remain necessary. |
| `submission/methodology.md` | KEEP | Methods and aggregate experiment results; rights and privacy review remain necessary. |

Together with the 33 retained original candidates and four additional release
files, these make **41 proposed files**. No synthetic dashboard dataset is
included.

## Other local-only files

The six candidates added after the original audit are excluded as well:

| Path | Decision | Reason |
|---|---|---|
| `notebooks/01_data_audit_public.ipynb` | EXCLUDE | All notebooks are outside this code-only package. |
| `notebooks/02_data_cleaning_public.ipynb` | EXCLUDE | All notebooks are outside this code-only package. |
| `reports/10_submission_readiness_public.md` | EXCLUDE | Historical report; files under `reports/` are local-only. |
| `reports/11_dashboard_deployment_audit_public.md` | EXCLUDE | Historical report; files under `reports/` are local-only. |
| `reports/12_public_dashboard_safety_public.md` | EXCLUDE | Historical report; files under `reports/` are local-only. |
| `reports/13_publication_manifest.md` | EXCLUDE | Previous data-bearing release inventory. |

The eight previously excluded originals remain excluded:

| Path | Decision | Reason |
|---|---|---|
| `notebooks/01_data_audit.ipynb` | EXCLUDE | Saved source-record previews. |
| `notebooks/02_data_cleaning.ipynb` | EXCLUDE | Saved identifier-bearing previews. |
| `reports/06_ai_judgment.md` | EXCLUDE | Historical report. |
| `reports/06_ai_judgment.pdf` | EXCLUDE | Historical report. |
| `reports/10_submission_readiness.md` | EXCLUDE | Historical report. |
| `reports/11_dashboard_deployment_audit.md` | EXCLUDE | Historical report. |
| `reports/12_public_dashboard_safety.md` | EXCLUDE | Contains protected subgroup evidence. |
| `reports/public_dashboard_review_bundle.zip` | EXCLUDE | Review-only archive with protected evidence. |

`reports/README_internal.md` is the preserved historical README and
`data/private/audit_reference_counts.json` holds local preliminary references;
both are excluded. Other than the three runtime assets listed above, files
under `data/`, `outputs/`, `notebooks/` and `reports/` are excluded, including
raw inputs and processed datasets. Ignored files may still be force-added, and
ignore rules do not untrack files.

## Verification and limitations

- Full Windows suite: **38 tests passed** with the existing private inputs.
  The code-only tests pass separately without those inputs.
- Forty-nine pre-existing private inputs, outputs, notebooks and reports
  matched their pre-change SHA-256 hashes.
- Before runtime assets were added to the image configuration, a data-free
  Windows server returned a safe HTTP 503 for each individually missing asset,
  while the root returned HTTP 200 with application markers.
  The missing filename appeared in server logs, not the client response.
- In an isolated local browser, the data-free dashboard displayed its generic
  unavailable-data message after loading.
- Workflow YAML and Bash syntax were checked locally. Docker is unavailable;
  no Linux image build, GitHub Actions run or hosted deployment is claimed.
  The earlier data-free workflow tested successful health with a mocked loader.
- The image-layer scanner passed nine synthetic-tar cases, including a raw
  dataset in an earlier layer that was later whiteouted. This checks the
  scanner only, not a built image.
- The proposed release does not establish rights for challenge data, derived
  assets, findings or branding. The hosted health endpoint returned HTTP 200
  on 24 December 2026; the deployed image and complete dashboard were not verified.
