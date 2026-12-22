"""Shared TOML configuration loader and .prst template helpers."""

import tomllib
from pathlib import Path


def load_toml_dict(config_path: Path | None = None) -> dict:
  """Load TOML data from config_path or ./config.toml if present."""
  resolved = config_path
  if resolved is None and Path("config.toml").exists():
    resolved = Path("config.toml")
  if resolved is not None and resolved.exists():
    with resolved.open("rb") as fh:
      return tomllib.load(fh)
  return {}


def find_prst_files(search_dirs: tuple[Path, ...]) -> list[Path]:
  """Return sorted .prst candidate paths across search_dirs."""
  found: list[Path] = []
  for directory in search_dirs:
    if not directory.is_dir():
      continue
    found.extend(sorted(directory.glob("*.prst")))
  return found
