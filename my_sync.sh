#!/usr/bin/env bash
set -euo pipefail

gp200 sync
./my_summary.sh

python3 diff_summary.py ../patches/em_uso/01_base ../patches/em_uso/02_atualizados