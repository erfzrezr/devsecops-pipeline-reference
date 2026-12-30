# Run every gate locally

You need Docker with Compose, Git, and Python 3.12. The commands are for a POSIX shell, run from the root of a clone. They use the same images and arguments as the workflow.

On Git Bash for Windows, run `export MSYS_NO_PATHCONV=1` first and use `$(pwd -W)` where you see `$PWD`.

Only point ZAP at systems you are authorised to test. Here the target is the container you started yourself.

## Setup

```sh
. ./ci/images.env
mkdir -p tmp/zap
python -m venv .venv && . .venv/bin/activate
python -m pip install --require-hashes -r requirements-dev.txt
```

`tmp/` and `.venv/` are ignored by Git.

## Lint and unit tests

```sh
ruff check .
ruff format --check .
python -m pytest
```

## Config lint

```sh
yamllint --strict $(git ls-files '*.yml')
docker run --rm -v "$PWD:/repo:ro" -w /repo "$ACTIONLINT_IMAGE" -color
docker run --rm -i "$HADOLINT_IMAGE" < Dockerfile
docker run --rm -v "$PWD/infra/terraform:/src:ro" "$TERRAFORM_IMAGE" fmt -check -diff /src
docker run --rm -v "$PWD/infra/terraform:/src:ro" --entrypoint sh "$TERRAFORM_IMAGE" -c \
  'cp -r /src /tmp/tf && cd /tmp/tf && terraform init -backend=false -input=false && terraform validate'
```

Ansible does not run on Windows, so this uses a container:

```sh
docker run --rm -v "$PWD:/src:ro" -w /src python:3.12-slim sh -ec '
  pip install -q --root-user-action=ignore --require-hashes -r requirements-ansible.txt
  ansible-playbook --syntax-check -i infra/ansible/inventory.example.yml infra/ansible/hardening.yml
  ansible-lint --offline --strict infra/ansible/hardening.yml'
```

## SAST

```sh
docker run --rm -v "$PWD:/src:ro" -w /src/.semgrep "$SEMGREP_IMAGE" \
  semgrep --test --metrics=off --config json-content-type.yml json-content-type.py
docker run --rm -v "$PWD:/src:ro" -w /src "$SEMGREP_IMAGE" \
  semgrep scan --metrics=off --error \
  --config p/python --config p/flask --config p/owasp-top-ten --config .semgrep \
  --exclude .semgrep .
```

## Secret scan

```sh
docker run --rm -v "$PWD:/repo:ro" "$GITLEAKS_IMAGE" git --redact --verbose --exit-code 1 /repo
```

## Dependency audit

```sh
pip-audit --require-hashes --disable-pip \
  -r requirements.txt -r requirements-dev.txt -r requirements-ansible.txt
```

## IaC and config scan

```sh
docker run --rm -v trivy-cache:/root/.cache -v "$PWD:/src:ro" "$TRIVY_IMAGE" config --severity HIGH,CRITICAL --exit-code 1 /src
```

The `trivy-cache` volume keeps Trivy's databases between runs. On a slow connection the first download can hit Trivy's five-minute limit; add `--timeout 30m`.

## Image build and scan

```sh
docker compose build --no-cache
docker save deadline-api:local -o tmp/image.tar
docker run --rm -v trivy-cache:/root/.cache -v "$PWD/tmp/image.tar:/image.tar:ro" "$TRIVY_IMAGE" \
  image --input /image.tar --scanners vuln,secret --severity HIGH,CRITICAL --exit-code 1
```

`--no-cache` matters: a cached `apk upgrade` layer keeps old packages.

## DAST

```sh
docker compose up --detach --wait --no-build
cp .zap/rules.tsv tmp/zap/ && chmod -R a+rwX tmp/zap
docker run --rm --network deadline-api_default -v "$PWD/tmp/zap:/zap/wrk" "$ZAP_IMAGE" \
  zap-baseline.py -t http://api:8000/ -c rules.tsv -m 1 -r zap.html -J zap.json
docker compose down
```

## Check that the gates can fail

A gate that never fails proves nothing. Each command below gives a gate something bad and should print a non-zero exit code.

```sh
bad=$(mktemp -d)

# Semgrep: the bad examples used to test the custom rule
cp .semgrep/json-content-type.py "$bad/handler.py"
docker run --rm -v "$PWD/.semgrep:/rules:ro" -v "$bad:/src:ro" -w /src "$SEMGREP_IMAGE" \
  semgrep scan --metrics=off --error --config /rules/json-content-type.yml . ; echo "semgrep: $?"

# Gitleaks: a random string shaped like an AWS access key ID, generated here
printf 'aws_access_key_id = "AKIA%s"\n' "$(LC_ALL=C tr -dc 'A-Z2-7' < /dev/urandom | head -c 16)" > "$bad/settings.py"
docker run --rm -v "$bad:/src:ro" "$GITLEAKS_IMAGE" dir --redact --exit-code 1 /src ; echo "gitleaks: $?"

# pip-audit: a release with known advisories
echo 'jinja2==2.10' > "$bad/requirements.txt"
pip-audit --no-deps --disable-pip -r "$bad/requirements.txt" ; echo "pip-audit: $?"

# Trivy config: the Terraform sample with public access allowed
sed 's/\(block_public_acls *= \)true/\1false/' infra/terraform/main.tf > "$bad/main.tf"
docker run --rm -v trivy-cache:/root/.cache -v "$bad:/src:ro" "$TRIVY_IMAGE" \
  config --severity HIGH,CRITICAL --exit-code 1 /src ; echo "trivy config: $?"

# Trivy image: an old Python base image
docker run --rm -v trivy-cache:/root/.cache "$TRIVY_IMAGE" \
  image --scanners vuln --severity HIGH,CRITICAL --exit-code 1 python:3.12.0-alpine ; echo "trivy image: $?"

# ZAP: the same service without the accepted-alert file
docker compose up --detach --wait --no-build
docker run --rm --network deadline-api_default "$ZAP_IMAGE" \
  zap-baseline.py -t http://api:8000/ -m 1 ; echo "zap: $?"
docker compose down
```
