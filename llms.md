# GP200 Master Tools (`gp200-master-tools`)

> Python 3.11+ master-driven CLI toolkit to inspect, synchronize, pull, and experimentally upload Valeton GP-200 `.prst` preset files on macOS and Linux.

## Architecture

- `src/gp200/prst.py`: Binary parser and writer for Valeton GP-200 `.prst` files (1224 bytes). Locates `MRAP` header (`Patch Vol`, `BPM`, `FX Send/Return`, `FX Mode`, name, author), signal chain block (`08 00 10 00`), 11 effect module blocks (`14 00 44 00`, 72 bytes each), expression pedal mappings (`0c 00 0c 00`), and `CTRL 1..8` assignments (`0f 00 08 00`).
- `src/gp200/effects.py`: Effect category/model lookup tables, reverse name lookup, named parameter maps, uninitialized float memory filter, and musical rhythm subdivision labels (`Sync`).
- `src/gp200/summary.py`: Multi-format exporter (`gp200 summary --format html|txt|all`) generating print-ready standalone HTML cards (with clickable TOC, color-coded modules, stacked CTRLs, and EXP pedal cards) and vertical plain-text summaries.
- `src/gp200/sync.py`: Non-destructive, TOML-driven preset synchronizer (`gp200 sync`) supporting `[[rules]]` (bank or patch targets/exclusions), `[fixed_blocks]`, `[ctrl_remap]`, `[[ctrl_rules]]`, `[[exp_rules]]`, resting EXP value priority (`EXP 1A max -> EXP 2 min -> EXP 1B max`), CAB cut alignment, per-patch `[locks]`, `[locks.auto]` protections, and optional `[overrides]`.
- `src/gp200/upload.py`: Direct USB-MIDI SysEx flash puller (`gp200 pull`, read-only without Editor Mode) and experimental uploader (`gp200 upload`) using `mido` + `python-rtmidi` (optional `[midi]` extra), 4-bit nibble framing (`0x12` write / `0x11 0x10` read), `skip_upload` filters, opt-in timestamped backups (`--backup` / `paths.backup_dir`), slot wipe (`--clear`), and `.prst` reconstruction.
- `src/gp200/cli.py`: `argparse` entry point exposing `gp200 summary`, `gp200 sync`, `gp200 pull`, and `gp200 upload`.

## Key Binary Invariants

- Trailing 2-byte checksum: `struct.pack(">H", sum(buf[:-2]) & 0xFFFF)`.
- `CTRL` bitmask: only bits `0..10` (`mask & 0x07FF`) map to slots `0..10` (`PRE`..`VOL`); bits `11..15` may contain stale RAM bits.
- Module float parameters are stored as 15 little-endian IEEE-754 `float32` values starting at `slot_offset + 8`.
- `sync` never overwrites source presets in place; outputs are written to `output_dir` with updated checksums.
