#! /usr/bin/env bash

set -e
set -x

# Let the DB start
python app/backend_pre_start.py

# A pre-deploy command must never migrate or initialize a hosted database.
# The migration and first-user steps are separate reviewed operations.
python -m app.schema_readiness
