#!/bin/sh
set -eu

# Keep the venv on local, hydrated storage by default. Override ARR_VENV_PATH
# when the temporary directory is not suitable for the workstation.
ARR_VENV_PATH=${ARR_VENV_PATH:-/private/tmp/arr-release-venv}
ARR_PIP_CACHE=${ARR_PIP_CACHE:-/private/tmp/arr-pip-cache}

python3 -m venv "$ARR_VENV_PATH"
PROJECT_ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
"$ARR_VENV_PATH/bin/python" -m pip install \
  --cache-dir "$ARR_PIP_CACHE" \
  "pip==26.3"
"$ARR_VENV_PATH/bin/python" -m pip install \
  --cache-dir "$ARR_PIP_CACHE" \
  --requirement "$PROJECT_ROOT/backend/requirements.lock"

printf 'Python environment ready at %s\n' "$ARR_VENV_PATH"
printf 'Run tests with: %s/bin/python -m pytest -q -c /private/tmp/arr-pytest.ini backend/tests\n' "$ARR_VENV_PATH"
