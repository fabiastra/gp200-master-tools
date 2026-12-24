"""Command-line interface for GP200 Master Tools."""

import argparse
import sys
from pathlib import Path

from gp200.summary import generate_summary
from gp200.sync import dump_masters_toml, load_sync_config, run_sync


def cmd_summary(args: argparse.Namespace) -> int:
  cfg = load_sync_config(
    config_path=args.config,
    presets_dir_override=args.dir,
  )
  for warn in cfg.config_warnings:
    print(f"[WARN] {warn}", file=sys.stderr)
  presets_dir = cfg.presets_dir
  if not presets_dir.is_dir():
    print(
      f"[ERROR] Presets directory not found: {presets_dir}", file=sys.stderr
    )
    return 1

  output_path = (
    args.out.expanduser()
    if args.out is not None
    else presets_dir / "presets_summary.html"
  )
  formats = ("html", "txt") if args.format == "all" else (args.format,)
  written = generate_summary(presets_dir, output_path, formats=formats)
  if not written:
    print(f"[WARN] No .prst files found in: {presets_dir}")
    return 1

  preset_count = len(list(presets_dir.glob("*.prst")))
  for path in written:
    print(f"[OK] {preset_count} presets exported to: {path.resolve()}")
  return 0


def cmd_sync(args: argparse.Namespace) -> int:
  cfg = load_sync_config(
    config_path=args.config,
    presets_dir_override=args.dir,
    output_dir_override=args.out_dir,
  )
  if not cfg.presets_dir.is_dir():
    print(
      f"[ERROR] Presets directory not found: {cfg.presets_dir}",
      file=sys.stderr,
    )
    return 1

  if args.dump_masters:
    print(dump_masters_toml(cfg.presets_dir, source_bank=args.source_bank))
    return 0

  print("=" * 64, flush=True)
  print("VALETON GP-200 PRESET SYNCHRONIZER", flush=True)
  print("=" * 64, flush=True)
  print(f"[INFO] Source dir: {cfg.presets_dir}", flush=True)
  print("[OK] Checksum: 16-bit sum (buf[:-2] & 0xFFFF, big-endian >H)")
  if cfg.overrides_enabled:
    print("[OK] Mode: Hybrid (source patches + TOML overrides)\n", flush=True)
  else:
    print(
      "[OK] Mode: Pure source patches (TOML overrides disabled)\n",
      flush=True,
    )

  results, warnings = run_sync(cfg)
  if not results:
    print(f"[WARN] No matching .prst files processed in: {cfg.presets_dir}")
    return 1

  for warn in warnings:
    print(f"[WARN] {warn}")

  current_rule = ""
  for item in results:
    if item.rule_name != current_rule:
      current_rule = item.rule_name
      print("-" * 64)
      print(f"RULE: {current_rule}")
      print("-" * 64)

    print(f"  {item.filename}")
    if not item.has_changes:
      print("    - No changes (already matched target state)\n")
      continue
    if item.vol_change:
      print(f"    - Patch Vol : {item.vol_change}")
    if item.fx_change:
      print(f"    - FX Loop   : {item.fx_change}")
    if item.block_changes:
      print(f"    - Blocks    : {', '.join(item.block_changes)}")
    if item.protected_blocks:
      print(f"    - Protected : {', '.join(item.protected_blocks)}")
    for ctrl_line in item.ctrl_changes:
      print(f"    - CTRL      : {ctrl_line}")
    for exp_line in item.exp_changes:
      print(f"    - EXP       : {exp_line}")
    print()

  print("=" * 64)
  print(f"[OK] {len(results)} files written to: {cfg.output_dir.resolve()}")
  print("=" * 64)
  return 0


def cmd_upload(args: argparse.Namespace) -> int:
  from gp200.upload import run_upload

  return run_upload(args)


def cmd_pull(args: argparse.Namespace) -> int:
  from gp200.upload import run_pull

  return run_pull(args)


def build_parser() -> argparse.ArgumentParser:
  parser = argparse.ArgumentParser(
    prog="gp200",
    description=(
      "Inspect, synchronize, upload, and pull Valeton GP-200 .prst presets."
    ),
  )
  sub = parser.add_subparsers(dest="command", required=True)

  p_sum = sub.add_parser(
    "summary",
    help="Export presets summary (HTML, TXT).",
  )
  p_sum.add_argument(
    "--dir", type=Path, help="Directory containing .prst files."
  )
  p_sum.add_argument(
    "--out",
    type=Path,
    help="Output file path (extension adapts to --format).",
  )
  p_sum.add_argument(
    "--format",
    choices=("html", "txt", "all"),
    default="html",
    help="Output format: html, txt, or all (default: html).",
  )
  p_sum.add_argument("--config", type=Path, help="Path to config.toml.")
  p_sum.set_defaults(func=cmd_summary)

  p_sync = sub.add_parser(
    "sync", help="Synchronize base blocks, fixed EQ, CTRLs, and EXP bounds."
  )
  p_sync.add_argument(
    "--dir", type=Path, help="Directory containing source .prst files."
  )
  p_sync.add_argument(
    "--out-dir", type=Path, help="Non-destructive output directory."
  )
  p_sync.add_argument("--config", type=Path, help="Path to config.toml.")
  p_sync.add_argument(
    "--dump-masters",
    action="store_true",
    help="Print an [overrides] TOML snippet from the source bank.",
  )
  p_sync.add_argument(
    "--source-bank",
    type=int,
    default=1,
    help="Source bank number used with --dump-masters (default: 1).",
  )
  p_sync.set_defaults(func=cmd_sync)

  p_up = sub.add_parser(
    "upload",
    help="[Experimental] Upload .prst presets over USB-MIDI SysEx.",
  )
  p_up.add_argument(
    "--dir", type=Path, help="Directory of .prst files to upload."
  )
  p_up.add_argument("--config", type=Path, help="Path to config.toml.")
  p_up.add_argument(
    "--slot",
    type=str,
    default=None,
    help="Single slot target for testing (default: config test_slot).",
  )
  p_up.add_argument(
    "--preset",
    type=str,
    help="Source patch code to send to --slot (e.g. 01-A).",
  )
  p_up.add_argument(
    "--all",
    action="store_true",
    help="Upload all matching XX-Y presets to their corresponding slots.",
  )
  p_up.add_argument(
    "--backup",
    action="store_true",
    help=(
      "Back up GP-200 slots into a timestamped 99_backup folder "
      "inside paths.backup_dir before uploading (off by default)."
    ),
  )
  p_up.add_argument(
    "--backup-dir",
    type=Path,
    help="Parent directory where --backup creates 99_backup folders.",
  )
  p_up.add_argument(
    "--clear",
    action="store_true",
    help=(
      "Wipe target slots (It's GP-200) before uploading. "
      "Does NOT create a backup unless --backup is also passed."
    ),
  )
  p_up.add_argument(
    "--pull",
    action="store_true",
    help="After power-cycle, pull uploaded slots back and run summary.",
  )
  p_up.add_argument(
    "--pull-dir",
    type=Path,
    help="Output directory used with --pull.",
  )
  p_up.add_argument(
    "--no-summary",
    action="store_true",
    help="Skip HTML summary when using --pull.",
  )
  p_up.add_argument(
    "--port", type=str, help="Substring of MIDI port name (macOS/Linux)."
  )
  p_up.add_argument(
    "--delay",
    type=float,
    default=None,
    help="Delay in seconds between patches (default: config patch_delay).",
  )
  p_up.add_argument(
    "--chunk-delay",
    type=float,
    default=None,
    help="Delay between SysEx chunks in seconds (default: config).",
  )
  p_up.add_argument(
    "--sniff",
    type=float,
    metavar="SECONDS",
    help="Listen to incoming MIDI SysEx frames for N seconds.",
  )
  p_up.add_argument(
    "--list-ports",
    action="store_true",
    help="List available MIDI input/output ports and exit.",
  )
  p_up.add_argument(
    "--dry-run",
    action="store_true",
    help="Build SysEx payloads without opening MIDI ports.",
  )
  p_up.set_defaults(func=cmd_upload)

  p_pull = sub.add_parser(
    "pull",
    help="Download presets from GP-200 flash to .prst files + HTML.",
  )
  p_pull.add_argument(
    "--banks",
    type=str,
    help="Bank numbers or ranges to pull (e.g. '1-5,64').",
  )
  p_pull.add_argument(
    "--slots",
    type=str,
    help="Specific slot codes to pull (e.g. '01-A,08-A,64-D').",
  )
  p_pull.add_argument(
    "--out-dir",
    type=Path,
    help="Directory to save pulled .prst files and summary.",
  )
  p_pull.add_argument("--config", type=Path, help="Path to config.toml.")
  p_pull.add_argument(
    "--port", type=str, help="Substring of MIDI port name (macOS/Linux)."
  )
  p_pull.add_argument(
    "--no-summary",
    action="store_true",
    help="Save .prst files without generating presets_summary.html.",
  )
  p_pull.set_defaults(func=cmd_pull)

  return parser


def main(argv: list[str] | None = None) -> int:
  parser = build_parser()
  args = parser.parse_args(argv)
  return args.func(args)


if __name__ == "__main__":
  raise SystemExit(main())

