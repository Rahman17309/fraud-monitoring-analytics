#!/usr/bin/env bash
# Rebuild everything from scratch (seed 2026).
set -euo pipefail
cd "$(dirname "$0")"
python src/generate_data.py      # data/raw + answer key in data/truth
python src/clean.py              # data/clean + data/mart; stops if a validation check fails
python src/features.py           # sql/ -> point-in-time feature mart and account links (data/mart)
python src/build_notebooks.py
python src/run_notebooks.py
