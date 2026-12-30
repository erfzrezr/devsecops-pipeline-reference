# The pipeline, stage by stage

The workflow is [`.github/workflows/security-pipeline.yml`](../.github/workflows/security-pipeline.yml). It runs on pushes to `main`, on pull requests, weekly, and by hand.

```mermaid
flowchart LR
    change([Push, pull request<br/>or weekly run])

    change --> test[Lint and unit tests]
    change --> lint[Config lint]
    change --> sast[SAST<br/>Semgrep]
    change --> secrets[Secret scan<br/>Gitleaks]
    change --> deps[Dependency audit<br/>pip-audit]
    change --> iac[IaC scan<br/>Trivy config]
    change --> image[Image build and scan<br/>Trivy image]
    change --> optional{Token set?}

    image -->|same image file| dast[DAST<br/>ZAP baseline]
    optional -.->|SONAR_TOKEN| sonar[SonarQube]
    optional -.->|SNYK_TOKEN| snyk[Snyk]

    sast --> sarif[Upload SARIF to<br/>code scanning]
    secrets --> sarif
    iac --> sarif
    image --> sarif
```

Everything that only needs the source runs in parallel, so one push reports every problem at once. The only ordering that matters is image before DAST: ZAP tests the exact image file that passed the scan, not a rebuild.

## Summary

| Stage | Catches | Fails when |
| --- | --- | --- |
| Lint and unit tests | Broken behaviour, missing validation or headers, risky Python patterns | Any Ruff finding, formatting difference or test failure |
| Config lint | Invalid YAML, workflow, Dockerfile, Ansible or Terraform | Any finding from any linter, warnings included |
| SAST | Insecure code and configuration patterns | Any Semgrep finding, at any severity |
| Secret scan | Credentials anywhere in the git history | Any Gitleaks finding |
| Dependency audit | Python packages with a published advisory | Any advisory, at any severity |
| IaC scan | Insecure Terraform and Dockerfile settings | A HIGH or CRITICAL misconfiguration |
| Image scan | Vulnerable OS and Python packages, secrets in layers | A HIGH or CRITICAL finding, whether or not a fix exists |
| DAST | Missing headers, leaks and other issues visible from outside | Any ZAP alert not accepted in `.zap/rules.tsv` |
| SonarQube | Code quality and security hotspots | The server's quality gate fails. **Configured, not run in this repository** |
| Snyk | Dependencies, against Snyk's own database | A high or critical issue. **Configured, not run in this repository** |

## Lint and unit tests

**Why here.** This is the cheapest feedback, and some security properties are best tested as behaviour. The tests check that each response carries the security headers, that malformed input gives a 4xx and never a 500, and that an unhandled exception does not leak its message.

**Triage.** Reproduce with `python -m pytest`. Ruff's `S` rules are its port of Bandit; treat those as security findings, not style.

One test is about the pipeline itself: `tests/test_pipeline_pins.py` checks that scanner images are pinned by digest and that the GitLab file uses the same versions as GitHub.

## Config lint

**Why here.** A scanner that cannot parse a file often skips it quietly. While building this, a YAML error in the workflow hid it from Semgrep, which reported nothing for that file. Once the error was fixed, the same rules flagged every action that was not pinned to a commit. Linting first makes the later "no findings" mean something.

**Triage.** The five tools are yamllint, actionlint, hadolint, ansible-lint and `terraform fmt`/`validate`. Each prints a file and line. `terraform validate` downloads the AWS provider and needs no credentials.

## SAST: Semgrep

**What runs.** The registry rulesets `p/python`, `p/flask` and `p/owasp-top-ten`, plus one custom rule in `.semgrep/`. They cover the Python, Terraform, Dockerfile and YAML files.

**The custom rule** flags JSON bodies parsed without checking the `Content-Type`, for example `request.get_json(force=True)`. An HTML form on another site can send `text/plain` without a CORS preflight, so that check is part of the CSRF defence. The rule has its own test cases, and the job runs them before the scan. One case is marked `todoruleid`: the rule does not follow the body through an intermediate variable.

**Triage.**

1. Read the rule's reference link and decide whether untrusted data can reach the line.
2. If yes, fix it and add a unit test.
3. If no, suppress that line only, with `# nosemgrep: <rule-id>` and the reason next to it. Do not disable the rule for the repository.

There are no suppressions today. `--exclude .semgrep` leaves out the rule's own test cases, which are bad code on purpose. Semgrep also skips `tests/` by default.

## Secret scan: Gitleaks

**Why here.** The scan covers the full history, because deleting a secret in a later commit does not remove it. Output is redacted so the log does not become a second leak.

**Triage.** Treat a hit as real until proven otherwise.

1. Revoke or rotate the credential first. Rewriting history does not help if someone already cloned it.
2. Check the provider's logs for use of the credential.
3. Then clean the history if needed.
4. For a false positive, add its fingerprint to `.gitleaksignore` with a comment.

A CI scan is a detective control: by the time it runs, the secret has been pushed. Push protection or a pre-commit hook is what prevents it.

## Dependency audit: pip-audit

**What runs.** All three lock files (service, development tools, Ansible tools) are audited. Tools run in CI with access to the code, so they count too. Installs use `--require-hashes`, so a replaced package file fails the install.

**Triage.** Upgrade the direct dependency in the `.in` file and regenerate the lock file with the command in its header. If there is no fixed release, work out whether the vulnerable function is reachable. Only then use `--ignore-vuln <id>`, with a comment giving the reason and a review date.

The weekly run exists for this stage and the image scan: new advisories appear when no code has changed. A red run with no commit usually means exactly that.

## IaC and config scan: Trivy config

**What runs.** Trivy's misconfiguration checks on `infra/terraform/` and the `Dockerfile`.

**Triage.** Fix the resource. If the setting is intentional, use an inline `#trivy:ignore:<id>` with the reason on the line above, so that it is reviewed together with the resource.

There is no `.trivyignore`. One LOW finding is below the gate and left visible: the sample bucket has no access logging, which needs a second bucket and would only lengthen the sample.

## Image build and scan: Trivy image

**Why here.** pip-audit sees Python packages. This stage sees what is really in the image, including the Alpine packages. The image is exported to a file and scanned from there, so the scanner never gets the Docker socket, which would be root on the runner.

**A real finding.** The first scan of this image failed on HIGH findings in BusyBox and SQLite: the official Python base image was older than Alpine's fixes. The `Dockerfile` now runs `apk upgrade` in the final stage. The cost is that two builds of one commit can contain different OS packages. The other option is to wait for a new base image with the findings open.

**Triage.** Rebuild without cache first, since a fix may already be in Alpine. Then update the base image digest. If no fix exists, remove the package or document an ignore with an expiry date.

## DAST: OWASP ZAP baseline

**What runs.** The job starts the container with the compose file, so it is tested with the same read-only filesystem and dropped capabilities as a local run. ZAP then spiders it for one minute and applies its passive rules.

**What it does not do.** The baseline scan sends no attacks. It does not find injection flaws, and it does not exercise `POST /v1/deadlines` with valid bodies. An active scan driven by an OpenAPI file would be the next step for a larger API.

**Accepted alert.** One rule is ignored, in [`.zap/rules.tsv`](../.zap/rules.tsv). Rule 10049 raises an alert both when a response can be cached and when it cannot, so every response triggers it. The service sends `Cache-Control: no-store` on purpose, and a unit test checks that instead.

**Triage.** Open `zap.html` from the `zap-report` artifact. Reproduce the request with `curl -i`, then fix the header or handler and add a unit test, which gives faster feedback next time.

## SonarQube and Snyk

These jobs are **configured, not run in this repository**, because it does not have the tokens. A first job checks whether each secret exists. Without it, the scanner job shows as skipped, not as a green check for a scan that never happened.

To enable them, add the `SONAR_TOKEN` secret and the `SONAR_HOST_URL` variable, or the `SNYK_TOKEN` secret.

## SARIF upload and permissions

Semgrep, Gitleaks and both Trivy scans write SARIF. A separate job uploads it to GitHub code scanning. It is the only job with `security-events: write`, and it runs no scanner. A compromised scanner image could therefore read the code but not change alerts. The other jobs get `contents: read` or less, and checkouts do not leave the token on disk.

The upload also runs after a failed scan, because those are the results worth seeing. It is skipped for pull requests from forks, which only get a read-only token.

pip-audit does not write SARIF. ZAP's results are kept as an artifact, because its alerts point at URLs, not at files.

## Keeping the pins current

Actions are pinned to commit SHAs and scanner images to digests, because tags can be moved. Dependabot proposes updates for the actions, Python packages and base image after a seven-day cooldown. It does not read `ci/images.env`, so the scanner images are updated by hand there and in `.gitlab-ci.yml`.

## GitLab CI

[`.gitlab-ci.yml`](../.gitlab-ci.yml) expresses the same stages. It is an equivalent for reference: validated against the GitLab CI schema, not executed. Differences:

- actionlint and SARIF upload are missing, since both are specific to GitHub.
- The Docker jobs need a runner that allows privileged services.
- DAST waits for the image scan.
- The Python, Docker, SonarQube and Snyk images are pinned by tag only, not by digest.
