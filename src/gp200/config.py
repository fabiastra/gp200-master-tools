"""Shared TOML configuration loader and .prst template helpers."""

import tomllib
from pathlib import Path

KNOWN_PATH_KEYS: frozenset[str] = frozenset(
  {"presets_dir", "output_dir", "pull_dir", "backup_dir"}
)
KNOWN_MIDI_KEYS: frozenset[str] = frozenset({
  "port_hint",
  "test_slot",
  "chunk_delay",
  "patch_delay",
  "pull_banks",
  "skip_upload",
  "clear_template",
})


def load_toml_dict(config_path: Path | None = None) -> dict:
  """Load TOML data from config_path or ./config.toml if present."""
  resolved = config_path
  if resolved is None and Path("config.toml").exists():
    resolved = Path("config.toml")
  if resolved is not None and resolved.exists():
    with resolved.open("rb") as fh:
      return tomllib.load(fh)
  return {}


def collect_config_warnings(raw: dict) -> list[str]:
  """Return warnings for unrecognized keys in core TOML sections."""
  warnings: list[str] = []
  for key in sorted(set(raw.get("paths", {})) - KNOWN_PATH_KEYS):
    warnings.append(f"Unknown key in [paths]: '{key}'")
  for key in sorted(set(raw.get("midi", {})) - KNOWN_MIDI_KEYS):
    warnings.append(f"Unknown key in [midi]: '{key}'")
  return warnings


def find_prst_files(search_dirs: tuple[Path, ...]) -> list[Path]:
  """Return sorted .prst candidate paths across search_dirs."""
  found: list[Path] = []
  for directory in search_dirs:
    if not directory.is_dir():
      continue
    found.extend(sorted(directory.glob("*.prst")))
  return found
