# Code-only publication manifest

This is a proposed source-only package, not a publication or deployment.
The [MIT licence](LICENSE) is intended for original code, tests and
configuration only, to the extent their copyright holders may license them;
it does not license challenge materials, results, third-party components or
trademarks. Confirm authority to license all contributions and the permitted
use of challenge wording and branding before publication.

The original 51 KEEP candidates from the previous audit are reviewed below.
**KEEP** means proposed for this code-only package; **EXCLUDE** means retain
locally but do not publish. No challenge-derived data or results are included.

## Original 51 candidates

| Path | Decision | Reason |
|---|---|---|
| `.dockerignore` | KEEP | Restricts the Docker build context to code and dependencies. |
| `.github/workflows/docker-validation.yml` | KEEP | Validates the data-free image and missing-data behavior. |
| `.gitignore` | KEEP | Excludes challenge data, outputs, notebooks and reports. |
| `Dockerfile` | KEEP | Builds the dashboard and includes its code licence without copying data. |
| `README.md` | KEEP | Rewritten for the code-only release; historical version is private. |
| `dashboard/app.py` | KEEP | Application source; static cost descriptions no longer disclose supplied values. |
| `dashboard/style.css` | KEEP | Original application styling. |
| `data/public/aggregates.csv` | EXCLUDE | Challenge-derived runtime data. |
| `data/public/hourly.csv` | EXCLUDE | Challenge-derived runtime data. |
| `data/public/metadata.json` | EXCLUDE | Challenge-derived runtime data and summaries. |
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
| `render.yaml` | EXCLUDE | The data-free service fails its hosting health check; preserve locally only. |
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
| `src/prepare_public_dashboard.py` | KEEP | Original local aggregate generator; generated assets are excluded. |
| `src/public_dashboard_data.py` | KEEP | Dashboard filtering, validation and aggregate export source. |
| `tests/test_business_analysis.py` | KEEP | Original regression test. |
| `tests/test_dashboard_data.py` | KEEP | Original regression test; requires private inputs. |
| `tests/test_data_cleaning.py` | KEEP | Original synthetic-fixture regression tests. |
| `tests/test_daytime_behaviour.py` | KEEP | Original synthetic-fixture regression tests. |
| `tests/test_night_demand_forecast.py` | KEEP | Original tests; saved-output test requires private results. |
| `tests/test_public_dashboard.py` | KEEP | Original regression tests; require private inputs. |

Original 51: **30 KEEP, 21 EXCLUDE**.

## New code-only candidates

| Path | Decision | Reason |
|---|---|---|
| `LICENSE` | KEEP | Standard MIT terms; the original-code-only scope is documented in README. |
| `CODE_ONLY_MANIFEST.md` | KEEP | This release inventory. |
| `tests/test_code_only_release.py` | KEEP | Data-free health and missing-asset tests. |
| `tests/test_data_audit.py` | KEEP | Synthetic tests for private audit references. |

Together with the 30 retained original candidates, these make **34 proposed
code-only files**. The tests use invented fixture values; no synthetic dashboard
dataset is included.

## Other local-only files

The six candidates added after the original audit are excluded as well:

| Path | Decision | Reason |
|---|---|---|
| `notebooks/01_data_audit_public.ipynb` | EXCLUDE | All notebooks are outside this code-only package. |
| `notebooks/02_data_cleaning_public.ipynb` | EXCLUDE | All notebooks are outside this code-only package. |
| `reports/10_submission_readiness_public.md` | EXCLUDE | Historical report; all reports are local-only. |
| `reports/11_dashboard_deployment_audit_public.md` | EXCLUDE | Historical report; all reports are local-only. |
| `reports/12_public_dashboard_safety_public.md` | EXCLUDE | Historical report; all reports are local-only. |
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
both are excluded. All other files under `data/`, `outputs/`, `notebooks/` and
`reports/` are excluded too, including raw inputs and processed datasets.
Ignored files may still be force-added, and ignore rules do not untrack files.

## Verification and limitations

- Full Windows suite: **38 tests passed** with the existing private inputs.
  The code-only tests pass separately without those inputs.
- Forty-nine pre-existing private inputs, outputs, notebooks and reports
  matched their pre-change SHA-256 hashes.
- A data-free Windows server returned a safe HTTP 503 for each individually
  missing asset, while the root returned HTTP 200 with application markers.
  The missing filename appeared in server logs, not the client response.
- In an isolated local browser, the data-free dashboard displayed its generic
  unavailable-data message after loading.
- Workflow YAML and Bash syntax were checked locally. Docker is unavailable;
  no Linux image build, GitHub Actions run or hosted deployment is claimed.
  Successful health was tested with a mocked loader, not a real dataset.
- The image-layer scanner passed nine synthetic-tar cases, including a raw
  dataset in an earlier layer that was later whiteouted. This checks the
  scanner only, not a built image.
- The code-only release does not establish rights for the challenge data,
  derived assets or branding, and it does not provide a working
  data-populated public dashboard.
