# GP200 Master Tools

*Leia em [Português (Brasil)](README.pt-BR.md).*

*Read the [Complete Manual (CLI & `config.toml`)](docs/MANUAL.md).*

Master-driven command-line tools to inspect, synchronize, pull, and experimentally upload **Valeton GP-200** `.prst` presets on macOS and Linux.

Define your core amps, cabs, EQ curves, footswitch layouts, and expression pedal resting bounds once in master presets or `config.toml`, and propagate them cleanly across your entire bank library. The core binary parser, multi-format summary exporter, and preset synchronizer run on the Python 3.11+ standard library with zero external runtime dependencies. Optional bi-directional USB-MIDI SysEx support is provided via `[midi]`.

## Features

- **`gp200 summary`**: Decodes `.prst` files into standalone **HTML (`.html`)** (dark theme, clickable Table of Contents, color-coded active modules, stacked `CTRL` layout, `EXP` pedal cards, and print-to-PDF A4 landscape styling) or compact **plain text (`.txt`)** for mobile and terminal. Displays folder origin, signal chain order, `FX LOOP` routing (`Send`/`Return` levels and `Series`/`Parallel` mode), named effect parameters, `CTRL 1–8` footswitch assignments, and expression pedal ranges (`EXP 1A`, `EXP 1B`, `EXP 2`).
- **`gp200 sync`**: Non-destructive, rule-based preset synchronizer driven by `config.toml`. Propagates core amp/cab/drive/gate/EQ blocks from master patches, fixed `[fixed_blocks]` curves, `Patch Vol`, `FX Loop` levels, `CTRL` layout rotations/rules, and `EXP` resting bounds (`EXP 1A max → EXP 2 min → EXP 1B max`, plus `CAB` cut alignment) while respecting per-patch locks (`[locks]`) and automatic smart protections.
- **`gp200 pull`**: Downloads presets directly from GP-200 flash memory (`01-A` through `64-D`), reconstructs valid 1224-byte `.prst` files with updated checksums, and automatically generates an HTML summary.
- **`gp200 upload` *(Experimental)***: Direct USB-MIDI SysEx flash uploader with 4-bit nibble framing (`0x12`), `skip_upload` exclusions, opt-in timestamped backup (`--backup`), pre-upload slot wipe (`--clear`), and post-reboot verification pull (`--pull`).

> **Note on `gp200 upload`:** Direct flash writing over SysEx is experimental. Some GP-200 firmware versions can exhibit erratic `EXP`/`MOD`/`PRE` parameter remapping during batch flash imports (both over SysEx and in the official Editor's bulk import). Always back up your unit first, or use `gp200 sync` offline and import the generated `.prst` files manually one by one in the official GP-200 Editor.

## Installation

```bash
git clone https://github.com/fabiastra/gp200-master-tools.git
cd gp200-master-tools

python3 -m venv .venv
source .venv/bin/activate

# Core CLI (summary + sync, zero third-party dependencies)
pip install -e .

# Optional: include USB-MIDI SysEx pull/upload support (mido + python-rtmidi)
pip install -e ".[midi]"


```

## Configuration

Copy the example configuration and adjust your local paths and rules:

```bash
cp examples/config.example.toml config.toml


```

`config.toml` is ignored by `.gitignore` so personal paths, locks, and `.prst` backups stay local.

## Usage

### 1. Export preset summaries (HTML and TXT)

```bash
# Default standalone HTML summary
gp200 summary

# Export both formats (.html and .txt) at once
gp200 summary --format all

# Explicit directory and plain-text output
gp200 summary --dir ~/Music/Valeton/presets --out presets_summary.txt --format txt


```

### 2. Synchronize master blocks, fixed EQ, CTRLs, and EXP bounds (non-destructive)

```bash
gp200 sync

# Inspect current master bank values as a TOML [overrides] snippet
gp200 sync --dump-masters --source-bank 1


```

Updated files are always written to `output_dir` with recalculated checksums; original `.prst` files are never modified in place.

### 3. Pull and upload presets over USB-MIDI SysEx

Close the official **GP-200 Editor** before opening the USB-MIDI port.

```bash
# List detected MIDI ports (macOS CoreMIDI / Linux ALSA)
gp200 upload --list-ports

# Pull specific banks or slots from GP-200 flash into pull_dir + HTML summary
gp200 pull --banks 1-5,64
gp200 pull --slots 01-A,08-A,64-D

# [Experimental] Validate checksums and SysEx framing without sending MIDI data
gp200 upload --dry-run

# [Experimental] Safe single-slot test (writes to slot 08-A)
gp200 upload --slot 08-A --preset 01-A

# [Experimental] Batch upload with timestamped backup, slot clear, and post-reboot pull
gp200 upload --all --backup --clear --pull


```

> **Important note on `--clear` and `--backup`:** By default, `gp200 upload` does **not** create an automatic backup (`--backup` is off by default). The `--clear` flag only wipes target slots before writing — if you want a timestamped backup (`99_backup YYYY-MM-DD_HH-MM-SS` inside `paths.backup_dir`) before clearing or overwriting, pass `--backup` explicitly (e.g. `gp200 upload --all --backup --clear`).

## `.prst` Binary Format Notes

* **Checksum**: Trailing 2 bytes store the big-endian 16-bit sum of all preceding bytes (`struct.pack(">H", sum(buf[:-2]) & 0xFFFF)`).
* **`CTRL 1–8` Bitmask**: Only bits `0..10` (`mask & 0x07FF`) correspond to the 11 effect slots (`PRE` through `VOL`). Bits `11..15` may contain uninitialized memory flags and are masked out.
* **Expression Pedals**: Master resting values are resolved by priority (`EXP 1A` toe-down `MAX` → `EXP 2` heel-down `MIN` → `EXP 1B` toe-down `MAX`), keeping synced targets aligned without overwriting active sweep extremes.

## Development

```bash
pip install -e ".[dev,midi]"
ruff check src/ tests/
pytest -v


```

## License

MIT — see [LICENSE](LICENSE).