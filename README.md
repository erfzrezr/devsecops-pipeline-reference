<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./plate-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./plate-light.svg" />
  <img src="./plate-dark.svg" width="100%" alt="devsecops-pipeline-reference: a small API with a complete security pipeline around it" />
</picture>

# devsecops-pipeline-reference

A reference security pipeline for GitHub Actions, built around a deliberately small Python API.

Checks: [workflow runs](https://github.com/erfzrezr/devsecops-pipeline-reference/actions/workflows/security-pipeline.yml)

## What it is

The pipeline is the subject. The service is only there to give it something real to scan: a Flask API that takes a finding's severity, discovery date and exposure, and returns the date it should be fixed by.

| Gate | Tool | Fails on |
| --- | --- | --- |
| Lint and unit tests | Ruff, pytest | Any finding or failure |
| Config lint | yamllint, actionlint, hadolint, ansible-lint, Terraform | Any finding |
| SAST | Semgrep, with one custom rule | Any finding |
| Secret scan, full history | Gitleaks | Any finding |
| Dependency audit | pip-audit | Any known advisory |
| IaC scan | Trivy | HIGH or CRITICAL |
| Image scan | Trivy | HIGH or CRITICAL, fixed or not |
| DAST | OWASP ZAP baseline | Any alert not accepted in writing |
| Code quality | SonarQube | Configured, not run in this repository (needs a token) |
| Dependency scan | Snyk | Configured, not run in this repository (needs a token) |

Three choices I would defend in a review:

- **Scanners never hold a write token.** A separate job, which runs no scanner, uploads their results.
- **ZAP tests the exact image that passed the scan**, not a rebuild.
- **A scan that did not run shows as skipped**, never as passed.

[docs/pipeline.md](docs/pipeline.md) covers each stage: what it catches, why it sits there, how it fails and how to triage it.

## Quick start

You need Git and Docker with Compose.

```sh
git clone https://github.com/erfzrezr/devsecops-pipeline-reference.git
cd devsecops-pipeline-reference
docker compose up --build --detach --wait
curl -s http://127.0.0.1:8000/v1/deadlines \
  -H 'Content-Type: application/json' \
  -d '{"severity": "critical", "found_on": "2026-01-10", "internet_facing": true}'
```

```json
{"days_allowed":3,"due_on":"2026-01-13"}
```

```sh
docker compose down
```

To run the security gates on your machine, follow [docs/run-locally.md](docs/run-locally.md).

## What is inside

```text
.github/workflows/security-pipeline.yml   the pipeline
.github/dependabot.yml                    monthly updates with a seven-day cooldown
.gitlab-ci.yml                            GitLab CI equivalent, not executed here
.semgrep/                                 custom Semgrep rule and its test cases
.zap/rules.tsv                            accepted ZAP alert, with the reason
app.py                                    the service
ci/images.env                             scanner images, pinned by digest
Dockerfile, docker-compose.yml            non-root, read-only, bound to 127.0.0.1
docs/                                     stage-by-stage guide and local commands
infra/ansible/                            SSH hardening and automatic updates for Ubuntu
infra/terraform/                          encrypted S3 bucket and a write-only IAM policy
requirements*.in, requirements*.txt       direct dependencies and hashed lock files
sonar-project.properties                  SonarQube settings
tests/                                    service tests and a check that image pins match
```

## How it is tested

With Python 3.12:

```sh
python -m pip install --require-hashes -r requirements-dev.txt
python -m pytest
```

The tests cover the date arithmetic, input validation, security headers and error handling. The custom Semgrep rule has its own test cases, which the pipeline runs before the scan. [docs/run-locally.md](docs/run-locally.md#check-that-the-gates-can-fail) also has a command per scanner that feeds it something bad, to check that the gate really fails.

## Limitations and scope

- This is a reference, not a product. The deadline policy is an example, not a standard.
- The service has no authentication, rate limiting or TLS. A real deployment needs all three, usually from a gateway in front.
- The ZAP baseline scan is passive. It does not test for injection or send valid bodies to the POST endpoint.
- The Terraform sample is validated and scanned but has never been applied. The pipeline only lints the Ansible playbook.
- The GitLab file is checked against GitLab's schema but has not been run.
- The build takes current Alpine fixes, so rebuilding the same commit can give a different image.
- Only point ZAP at systems you are authorised to test.

Part of [github.com/erfzrezr](https://github.com/erfzrezr)
