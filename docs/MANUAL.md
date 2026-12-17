# Complete Manual — GP200 Master Tools

*Leia em [Português (Brasil)](MANUAL.pt-BR.md).*

Full reference guide for all CLI commands, flags, `config.toml` rules, and practical recipes for **GP200 Master Tools** (`gp200`).

## Table of Contents

1. [Overview & Workflow](#1-overview--workflow)
2. [CLI Command Reference](#2-cli-command-reference)
   - [`gp200 summary`](#gp200-summary)
   - [`gp200 sync`](#gp200-sync)
   - [`gp200 pull`](#gp200-pull)
   - [`gp200 upload` *(Experimental)*](#gp200-upload-experimental)
3. [Complete `config.toml` Reference](#3-complete-configtoml-reference)
   - [`[paths]`](#paths)
   - [`[[rules]]` — Blocks & Levels](#rules--blocks--levels)
   - [`[fixed_blocks.<SLOT>]` — Fixed Blocks](#fixed_blocksslot--fixed-blocks)
   - [`[ctrl_remap]` — CTRL Rotation / Migration](#ctrl_remap--ctrl-rotation--migration)
   - [`[[ctrl_rules]]` — CTRL Rules](#ctrl_rules--ctrl-rules)
   - [`[[exp_rules]]` — Expression Pedal Rules](#exp_rules--expression-pedal-rules)
   - [`[locks]`, `[locks.auto]`, `[ctrl_locks]`, and `[exp_locks]`](#locks-locksauto-ctrl_locks-and-exp_locks)
   - [`[exp]` — Expression Pedal Resting Policy](#exp--expression-pedal-resting-policy)
   - [`[midi]` — USB-MIDI Settings](#midi--usb-midi-settings)
   - [`[overrides]` — Point Overrides](#overrides--point-overrides)
4. [Practical Recipes](#4-practical-recipes)
5. [Recommended Safe Workflow](#5-recommended-safe-workflow)

---

## 1. Overview & Workflow

**GP200 Master Tools** follows one strict safety rule: **your original `.prst` files are never overwritten in place**.

- Keep your base presets in `presets_dir` (e.g., exported from your unit).
- `gp200 sync` reads those files, applies every rule in `config.toml`, recalculates the trailing 16-bit checksum, and writes updated copies to `output_dir`.
- `gp200 summary` builds readable catalogs (print-ready standalone `.html` and compact `.txt`) from any `.prst` folder.
- `gp200 pull` downloads presets directly from GP-200 flash memory over USB-MIDI into `pull_dir`.
- `gp200 upload` *(experimental)* writes `.prst` files directly to flash over USB-MIDI SysEx.

**The 11 effect module (slot) names used in rules:**

| Slot | Name | Description |
| :---: | :---: | :--- |
| 0 | `PRE` | Pre-effects (Comp, Pitch, Hammy, Detune, Hold, etc.) |
| 1 | `WAH` | Wah / Filter / Pitch in the Wah slot |
| 2 | `DST` | Overdrive, Distortion, Fuzz, Boost |
| 3 | `AMP` | Amplifier |
| 4 | `NR` | Noise Gate (or Auto Swell) |
| 5 | `CAB` | Native cabinet or User IR |
| 6 | `EQ` | Equalizer |
| 7 | `MOD` | Modulation (Chorus, Tremolo, Phaser, Flanger, etc.) |
| 8 | `DLY` | Delay |
| 9 | `RVB` | Reverb |
| 10 | `VOL` | Volume |

> **Tip:** You can check available flags directly in your terminal anytime with `gp200 --help` or `gp200 <command> --help`.

---

## 2. CLI Command Reference

### `gp200 summary`

Decodes all `.prst` files in a directory and exports detailed summaries with signal chain order, `FX Loop` routing, named parameters, `CTRLs`, and `EXP` mappings.

| Flag | Type / Values | Default | Description |
| :--- | :--- | :--- | :--- |
| `--dir PATH` | Directory | `paths.presets_dir` | Folder containing `.prst` files. |
| `--out PATH` | File | `<dir>/presets_summary.html` | Base output path (extension adapts to `--format`). |
| `--format` | `html`, `txt`, `all` | `html` | Output format (`all` exports both `.html` and `.txt`). |
| `--config PATH` | File | `./config.toml` | Alternative configuration file. |

**Examples:**

```bash
# Export presets_summary.html into presets_dir from config.toml
gp200 summary

# Export both HTML and TXT for a specific folder
gp200 summary --dir ~/Music/Valeton/updated --format all

# Export plain text only with a custom filename
gp200 summary --dir ./my_patches --out ./mobile_cheatsheet.txt --format txt

```

> **Printing to PDF:** Open the `.html` file in your browser and press `Cmd + P` (macOS) or `Ctrl + P` (Linux) → *Save as PDF*. Print styling is pre-configured for **A4 landscape**, hides the Table of Contents and back-to-top buttons, and avoids splitting preset cards across page breaks.

---

### `gp200 sync`

Applies all rules declared in `config.toml` (base blocks, fixed EQ, `Patch Vol`, `FX Loop`, `CTRLs`, and `EXP` bounds) non-destructively and writes updated `.prst` files into `output_dir`.

| Flag | Type / Values | Default | Description |
| --- | --- | --- | --- |
| `--dir PATH` | Directory | `paths.presets_dir` | Source `.prst` directory. |
| `--out-dir PATH` | Directory | `paths.output_dir` | Non-destructive output directory. |
| `--config PATH` | File | `./config.toml` | Alternative TOML rule file. |
| `--dump-masters` | Flag | `false` | Prints an `[overrides]` TOML snippet read from the master bank (writes no files). |
| `--source-bank N` | Integer (`1..64`) | `1` | Bank number inspected by `--dump-masters`. |

**Examples:**

```bash
# Standard sync using ./config.toml
gp200 sync

# Dry-test rules into a temporary folder without touching output_dir
gp200 sync --out-dir /tmp/sync_test

# Run with an alternative ruleset
gp200 sync --config ./live_gig.toml

# Dump current Bank 01 parameters as an [overrides] TOML snippet
gp200 sync --dump-masters --source-bank 1

```

> **Naming convention:** `gp200 sync` identifies bank and channel from the filename prefix `XX-Y` (e.g., `01-A Clean.prst`, `64-D Oct Synth.prst`). Files without that prefix are ignored during sync.

---

### `gp200 pull`

Downloads presets directly from GP-200 flash memory over USB-MIDI SysEx, reconstructs valid 1224-byte `.prst` files with updated checksums, and generates `presets_summary.html` in the destination directory.

> **Prerequisite:** Install the optional MIDI extra (`pip install -e ".[midi]"`) and **close the official GP-200 Editor** before running.

| Flag | Type / Values | Default | Description |
| --- | --- | --- | --- |
| `--banks SPEC` | e.g. `1-5,64` | `midi.pull_banks` | Bank numbers or ranges to pull (each bank pulls channels `A–D`). |
| `--slots SPEC` | e.g. `01-A,08-A,64-D` | — | Specific slots to pull (can be combined with `--banks`). |
| `--out-dir PATH` | Directory | `paths.pull_dir` | Directory where pulled `.prst` files are saved. |
| `--config PATH` | File | `./config.toml` | Alternative configuration file. |
| `--port TEXT` | String | `midi.port_hint` (`GP-200`) | Substring matching the MIDI port name. |
| `--no-summary` | Flag | `false` | Save `.prst` files without generating `presets_summary.html`. |

*(If neither `--banks`, `--slots`, nor `midi.pull_banks` is set, `pull` automatically downloads the slots matching the files present in `paths.presets_dir`.)*

**Examples:**

```bash
# Pull banks 1 through 5 plus bank 64
gp200 pull --banks 1-5,64

# Pull just two specific slots to inspect
gp200 pull --slots 01-A,64-D --out-dir /tmp/gp200_check

# Pull configured pull_banks without generating HTML
gp200 pull --no-summary

```

---

### `gp200 upload` *(Experimental)*

Writes `.prst` files directly to GP-200 flash memory over USB-MIDI SysEx (`0x12`), and provides MIDI inspection utilities (`--list-ports`, `--dry-run`, `--sniff`).

> **Warning:** Some GP-200 firmware versions can exhibit erratic `EXP`/`MOD`/`PRE` parameter remapping during batch flash writes (both over SysEx and in the official Editor's bulk import). Always back up your unit first, list sensitive patches in `midi.skip_upload`, or import generated `.prst` files manually one by one in the official GP-200 Editor.

> **Important note on `--clear` and `--backup`:** Backups are **disabled by default** (`--backup` is `false`). Passing `--clear` wipes target slots without backing up the unit first. Always include `--backup` (e.g. `gp200 upload --all --backup --clear`) whenever you want a timestamped `99_backup` copy saved inside `paths.backup_dir`.

| Flag | Type / Values | Default | Description |
| --- | --- | --- | --- |
| `--dir PATH` | Directory | `paths.output_dir` | Folder containing `.prst` files to upload. |
| `--config PATH` | File | `./config.toml` | Alternative configuration file. |
| `--slot CODE` | `01-A`..`64-D` | `midi.test_slot` (`08-A`) | Single destination slot when `--all` is not set. |
| `--preset CODE` | `01-A`..`64-D` | same as `--slot` | Local source patch to write into `--slot` (e.g., send `01-A` to test slot `08-A`). |
| `--all` | Flag | `false` | Upload all `XX-Y` presets to their matching slots (skipping `midi.skip_upload`). |
| `--backup` | Flag | `false` | Back up current GP-200 patches into a timestamped `99_backup_YYYY-MM-DD_HH-MM-SS` folder inside `paths.backup_dir` before uploading. |
| `--backup-dir PATH` | Directory | `paths.backup_dir` | Parent folder used by `--backup`. |
| `--clear` | Flag | `false` | Wipe target slots (`It's GP-200`) before uploading. Does **not** create a backup unless `--backup` is also passed. |
| `--pull` | Flag | `false` | After upload finishes, pauses so you can power-cycle the GP-200, then pulls uploaded slots back and generates an HTML summary. |
| `--pull-dir PATH` | Directory | `paths.pull_dir` | Destination folder used with `--pull`. |
| `--no-summary` | Flag | `false` | Skip HTML generation when using `--pull`. |
| `--port TEXT` | String | `midi.port_hint` (`GP-200`) | Substring matching the MIDI port name. |
| `--delay SEC` | Float | `midi.patch_delay` (`0.60`) | Delay in seconds between presets. |
| `--chunk-delay SEC` | Float | `midi.chunk_delay` (`0.06`) | Delay in seconds between SysEx chunks. |
| `--dry-run` | Flag | `false` | Validate checksums and build SysEx payloads without opening MIDI ports. |
| `--list-ports` | Flag | `false` | Print detected macOS/Linux MIDI input/output ports and exit. |
| `--sniff SEC` | Float | — | Listen for incoming SysEx frames for `N` seconds and print headers. |

**Examples:**

```bash
# 1. Verify the GP-200 MIDI port is detected
gp200 upload --list-ports

# 2. Validate checksums, framing, and skip_upload without sending MIDI
gp200 upload --all --dry-run

# 3. Safe single-slot test (writes 01-A into slot 08-A)
gp200 upload --slot 08-A --preset 01-A

# 4. Full batch upload with backup, pre-clear wipe, and post-reboot pull
gp200 upload --all --backup --clear --pull

# 5. Monitor incoming SysEx packets for 10 seconds
gp200 upload --sniff 10

```

---

## 3. Complete `config.toml` Reference

`gp200` automatically loads `./config.toml` from the current working directory (unless `--config` is passed). For each matched preset, rules execute in a single pass in this exact order:

1. `[[rules]]` (effect blocks, `[fixed_blocks]`, `Patch Vol`, `FX Loop` + resting `EXP` bound alignment on synced blocks)
2. `[ctrl_remap]` (simultaneous swap/rotation of existing `CTRL` slots)
3. `[[ctrl_rules]]` (explicit or source-copied `CTRL` assignments)
4. `[[exp_rules]]` (explicit standardization of `EXP 1A`, `EXP 1B`, or `EXP 2`)
5. Automatic checksum recalculation and write to `output_dir`.

---

### `[paths]`

Defines default folders (`~` expands to your home directory).

```toml
[paths]
presets_dir = "~/Music/Valeton/01_base"        # Read-only source presets
output_dir  = "~/Music/Valeton/02_atualizados" # `gp200 sync` output & default `upload` input
pull_dir    = "~/Music/Valeton/03_da_gp200"    # `gp200 pull` output
backup_dir  = "~/Music/Valeton"                # Parent folder for `99_backup_YYYY-MM-DD_HH-MM-SS`

```

---

### `[[rules]]` — Blocks & Levels

You can declare as many `[[rules]]` tables as needed. Each rule picks a source and propagates blocks/levels to specific banks or patches.

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `name` | String | `"Rule N"` | Display label printed in the `gp200 sync` report. |
| `source` | String | `"bank:01"` | Source selector: `"bank:01"` matches channel-to-channel (`01-A → XX-A`, `01-B → XX-B`, etc.); `"01-A"` uses that single patch as the template. |
| `target_banks` | List of ints | `[]` | Bank numbers targeted by this rule (e.g. `[2, 3, 4]`). |
| `target_patches` | List of codes | `[]` | Individual patches targeted (e.g. `["05-A", "64-C"]`). |
| `exclude_patches` | List of codes | `[]` | Patches skipped even if their bank is in `target_banks`. |
| `blocks` | List of slots | `[]` | Modules to copy (e.g. `["DST", "AMP", "NR", "CAB", "EQ"]`). Copies model and parameters while **preserving each target's ON/OFF state**. |
| `block_sources` | Table `{ SLOT = SRC }` | `{}` | Per-block source override. Accepts a patch code (`"01-A"`) or `"config"` (reads from `[fixed_blocks.<SLOT>]`). |
| `patch_vol` | Bool | `true` | Sync `Patch Vol` from the source. |
| `fx_loop` | Bool | `true` | Sync `FX Loop` `Send` and `Return` levels from the source. |
| `fx_loop_pos` | Bool | `false` | Sync `FX Loop` `Send`/`Return` chain positions and `Series`/`Parallel` mode from the source (preserving each target's 11-module order). |
| `include_source` | Bool | `true` for `bank:XX`, else `false` | If `true`, also writes source patches into `output_dir` (applying `block_sources = "config"` or `[overrides]`). |

**Example:**

```toml
[[rules]]
name = "Main Banks (02-04)"
source = "bank:01"
target_banks = [2, 3, 4]
blocks = ["DST", "AMP", "NR", "CAB", "EQ"]
block_sources = { EQ = "config" }
patch_vol = true
fx_loop = true
include_source = true

[[rules]]
name = "Bank 64 (except 64-C)"
source = "01-A"
target_banks = [64]
exclude_patches = ["64-C"]
blocks = ["AMP", "CAB", "EQ"]
block_sources = { EQ = "config" }
patch_vol = false
fx_loop = true
include_source = false

```

---

### `[fixed_blocks.<SLOT>]` — Fixed Blocks

Define a module's model and parameters directly in `config.toml` without relying on a master `.prst`. Triggered by `block_sources = { EQ = "config" }` (or automatically when `enabled = true` and no other `block_sources` entry overrides that slot).

| Key | Type | Description |
| --- | --- | --- |
| `enabled` | Bool | Enable or disable applying this fixed block (default `true`). |
| `model` | String (optional) | Exact model name as defined in `src/gp200/effects.py` (e.g. `"Guitar EQ 1"`). |
| `user_ir` | Int (optional, `CAB` only) | User IR slot number (`1..20`) when used in `[fixed_blocks.CAB]`. |
| `<Param>` | Number | Parameter name (quote keys with dots or leading digits, e.g. `"125Hz"`, `"1.6kHz"`) or index `0..14`. |

**Example:**

```toml
[fixed_blocks.EQ]
enabled = true
model = "Guitar EQ 1"
"125Hz" = -7
"400Hz" = -4
"800Hz" = 0
"1.6kHz" = -2
"4kHz" = -6
Vol = 74

```

---

### `[ctrl_remap]` — CTRL Rotation / Migration

Swaps or rotates existing `CTRL 1–8` assignments **simultaneously**, preserving complex multi-block scenes already saved in each preset.

| Key | Type | Description |
| --- | --- | --- |
| `enabled` | Bool | **Keep `false` during routine syncs!** Only enable for a one-time migration so slots are not rotated twice. |
| `moves` | List of strings | Move specs formatted as `"SRC -> DST"` (e.g. `["5 -> 1", "1 -> 6", "6 -> 5"]`). Any source slot not also listed as a destination is cleared. |
| `target_banks` | List of ints | Target banks (if both `target_banks` and `target_patches` are empty, applies to all presets). |
| `target_patches` | List of codes | Specific target patches. |
| `exclude_patches` | List of codes | Patches skipped during remap. |

---

### `[[ctrl_rules]]` — CTRL Rules

Assigns explicit footswitch layouts for `CTRL 1–8` or copies them from a master patch/bank.

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `name` | String | `"CTRL Rule N"` | Rule name in the sync report. |
| `source` | String (optional) | — | Copy `ctrls` from `"bank:01"` or `"01-A"`. |
| `ctrls` | List of ints (`1..8`) | `[1, 2, 3, 4, 5, 6]` | Which `CTRL` numbers to copy when `source` is set. |
| `assignments` | Table `{ "N" = ["SLOT", ...] }` | `{}` | Explicit modules toggled by each `CTRL` (overrides `source` if both are set). An empty list `[]` clears the CTRL. |
| `target_banks` | List of ints | `[]` | Target bank numbers. |
| `target_channels` | List (`"A"`..`"D"`) | `[]` | Filter channels inside `target_banks` (e.g. `["A", "B"]`). |
| `target_patches` | List of codes | `[]` | Specific target patches. |
| `exclude_patches` | List of codes | `[]` | Patches skipped by this rule. |
| `include_source` | Bool | `false` | Also apply to the source patch itself. |

**Example:**

```toml
[[ctrl_rules]]
name = "CTRL Layout — Channels A & B"
target_banks = [1, 2, 3, 4]
target_channels = ["A", "B"]
assignments = { "1" = ["PRE"], "2" = ["DST"], "3" = ["DLY"], "4" = ["MOD"], "5" = ["RVB"], "6" = ["EQ", "VOL"] }

```

---

### `[[exp_rules]]` — Expression Pedal Rules

Standardizes target parameters and `min`/`max` sweep bounds across the 3 internal slots of `EXP 1A`, `EXP 1B`, or `EXP 2`.

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `name` | String | `"EXP Rule N"` | Rule name in the sync report. |
| `pedal` | String | `"EXP 1A"` | `"EXP 1A"`, `"EXP 1B"`, or `"EXP 2"`. |
| `mode` | String | `"update"` | `"update"` modifies only existing mappings; `"merge"` updates existing mappings and fills empty slots; `"replace"` overwrites all 3 slots (clearing extras). |
| `source` | String (optional) | — | Source patch or bank (`"01-A"`, `"bank:01"`) used when `min` or `max` is `"source"`. |
| `target_banks` / `target_channels` / `target_patches` / `exclude_patches` | Lists | `[]` | Same targeting filters as `[[ctrl_rules]]`. |

Each target parameter is declared under **`[[exp_rules.targets]]`**:

| Key | Accepted Values | Description |
| --- | --- | --- |
| `block` | `"VOL"`, `"CAB"`, `"AMP"`, ... | Module controlled by the pedal. |
| `param` | Name (`"Vol"`, `"LowCut"`) or index `0..14` | Target parameter inside that module. |
| `min` / `max` | Number, `"master"`, or `"source"` | Fixed float (e.g. `60.0`), `"master"` (reads the synced parameter value from the target module itself), or `"source"` (copies the pedal's `min`/`max` from `source`). |

**Example:**

```toml
[[exp_rules]]
name = "EXP 1A Volume from 01-A"
pedal = "EXP 1A"
mode = "update"
source = "01-A"
target_banks = [1, 2, 3, 4]

[[exp_rules.targets]]
block = "VOL"
param = "Vol"
min = "source"
max = "source"

```

---

### `[locks]`, `[locks.auto]`, `[ctrl_locks]`, and `[exp_locks]`

Protect special patches, blocks, footswitches, or expression pedals from being overwritten:

```toml
# Per-patch module locks
[locks]
"64-C" = ["AMP", "CAB", "EQ"]

# Smart automatic protections
[locks.auto]
preserve_auto_swell = true         # Never overwrite NR when it holds Auto Swell
preserve_native_cab_banks = [5]    # Preserve native (non-User IR) cabinets in listed banks
preserve_different_eq_model = true # Preserve EQ when its model differs (e.g. Hyper EQ vs Guitar EQ 1)

# Per-patch CTRL locks
[ctrl_locks]
"04-C" = [1, 5]

# Per-patch EXP pedal locks
[exp_locks]
"04-A" = ["EXP 1A"]

```

---

### `[exp]` — Expression Pedal Resting Policy

When a block (such as `AMP` or `CAB`) is synced from a master patch, the synchronizer resolves the master's **resting value** by priority (**`EXP 1A` MAX → `EXP 2` MIN → `EXP 1B` MAX**) and updates only the resting side on target presets without overwriting active sweep extremes:

```toml
[exp]
toe_side  = ["EXP 1A"]  # Sync MAX bound only (toe-down resting position)
heel_side = ["EXP 2"]   # Sync MIN bound only (heel-down resting position)
ignore    = ["EXP 1B"]  # Leave this pedal untouched during block sync

```

---

### `[midi]` — USB-MIDI Settings

```toml
[midi]
port_hint = "GP-200"           # MIDI port name substring
test_slot = "08-A"             # Default single target slot for `gp200 upload`
chunk_delay = 0.06             # Delay between SysEx chunks (seconds)
patch_delay = 0.60             # Delay between presets (seconds)
pull_banks = [1, 2, 3, 4, 5, 64]
skip_upload = ["01-D", "04-D"] # Patches skipped by `gp200 upload --all` (still synced into output_dir!)
# clear_template = "~/Music/Valeton/empty_slot.prst"  # Optional custom 1224-byte template for `--clear`

```

---

### `[overrides]` — Point Overrides

Optional hybrid mode: override `Patch Vol`, `FX Loop`, or module parameters on source presets directly in `config.toml` without editing the original `.prst` files. Run `gp200 sync --dump-masters` to generate a ready-to-edit template.

```toml
[overrides]
enabled = false  # Set to true to activate

[overrides.fx_loop]
send = 95
return = 100

[overrides."01-A"]
patch_vol = 68
AMP = { Gain = 35, Vol = 50, Bass = 80, Mid = 30, Treble = 40 }
CAB = { user_ir = 20, LowCut = 40, HighCut = 9000 }

```

---

## 4. Practical Recipes

### Tweak your EQ curve across every preset at once

1. Edit the bands under `[fixed_blocks.EQ]` in `config.toml`.
2. Run `gp200 sync`.
3. Run `gp200 summary --dir <output_dir> --format all` and inspect the `.html` output.

### Update the core tone of an entire channel (e.g. Channel C)

1. Edit only the master preset `01-C` on the GP-200 or Editor and save the `.prst` into `presets_dir`.
2. Run `gp200 sync` — all `C` channels in target banks (`02-C`, `03-C`, `04-C`) inherit `DST`, `AMP`, `NR`, `CAB`, `Patch Vol`, and `FX Loop` automatically while keeping their unique `PRE`, `WAH`, `MOD`, `DLY`, and `RVB` effects intact.

### Reorganize physical footswitches without losing custom scenes

1. Set `[ctrl_remap]` `enabled = true` with `moves = ["5 -> 1", "1 -> 6", "6 -> 5"]`.
2. Run `gp200 sync` and verify the rotated `CTRLs` in the HTML summary.
3. **Set `enabled = false` again** once you promote the synced files as your new base, so subsequent syncs do not rotate them a second time.

### Add a human-readable name for an effect shown in hex (e.g. `002F`)

1. Open `src/gp200/effects.py`.
2. Add an entry to `EFFECT_SPECS`: `(category, id): EffectSpec("Name", (("Param1", 0), ("Param2", 1)))`.
3. If any parameter is a `0`/`1` toggle, add its parameter name to `TOGGLE_PARAMS` in `src/gp200/summary.py`.

---

## 5. Recommended Safe Workflow

1. **Sync offline:** run `gp200 sync` and `gp200 summary --dir <output_dir> --format all`.
2. **Review visually:** open `presets_summary.html` in your browser to double-check signal chains, levels, `CTRLs`, and `EXP` mappings.
3. **Load onto the GP-200 safely:** import the generated `.prst` files from `output_dir` via the **official GP-200 Editor** (one by one for patches with complex `EXP`/`MOD`/`PRE` automations), or if testing `gp200 upload --all`, keep sensitive patches listed in `midi.skip_upload` and always back up first.