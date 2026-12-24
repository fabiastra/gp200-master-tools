#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
read_path() {
  python3 - "$SCRIPT_DIR/config.toml" "$1" <<'PY'
from pathlib import Path
import sys, tomllib
p = tomllib.loads(Path(sys.argv[1]).read_text(encoding="utf-8")).get("paths", {})
print(Path(p.get(sys.argv[2], ".")).expanduser())
PY
}

BASE_DIR="$(read_path presets_dir)"
OUT_DIR="$(read_path output_dir)"

gp200 sync
"$SCRIPT_DIR/my_summary.sh"
python3 "$SCRIPT_DIR/diff_summary.py" "$BASE_DIR" "$OUT_DIR"
