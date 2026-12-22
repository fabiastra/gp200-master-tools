"""USB-MIDI SysEx flash uploader, puller, and monitor for Valeton GP-200."""

import argparse
import re
import struct
import sys
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from gp200.prst import (
  CHAIN_MAGIC,
  MODULE_MAGIC,
  MRAP_MAGIC,
  clear_exp_slot,
  find_all_ctrl_offsets,
  find_all_exp_offsets,
  parse_preset_bytes,
  update_prst_checksum,
  verify_prst_checksum,
  write_cat_id,
  write_ctrl_mask,
)
from gp200.summary import generate_summary
from gp200.sync import PATCH_PREFIX_RE, index_presets_by_code

SLOT_CODE_RE = re.compile(r"^(\d{1,2})-?([A-Da-d])$")
CHANNEL_INDEX: dict[str, int] = {"A": 0, "B": 1, "C": 2, "D": 3}

SYSEX_PREFIX: tuple[int, ...] = (0x21, 0x25, 0x7E, 0x47, 0x50, 0x2D, 0x32)
CHUNK_RAW_SIZE = 183
EXPECTED_READ_OFFSETS: frozenset[int] = frozenset(
  {0, 185, 370, 555, 740, 925, 1110}
)

DEFAULT_PRST_HEADER = (
  b"TSRP\x00\x00\x00\x00\x00\x00\x00\x06\x00\x00\x00\x00"
  b"2-PG\x00\x01\x01\x00Q\x00\x00\x00\x00\x00\x00\x00"
  b"\x28\x00\x00\x00\x90\x04\x00\x00"
  b"MRAP\x90\x04\x00\x00"
)
DEFAULT_PRST_FOOTER_PREFIX = b"\x90\x04\x00\x00\x00\x00"

DEFAULT_SLOT_EFFECTS: dict[int, tuple[int, int]] = {
  0: (0x0000, 0x0000),  # COMP
  1: (0x0500, 0x000A),  # P-Wah
  2: (0x0300, 0x0009),  # Blues OD
  3: (0x0700, 0x0023),  # Solo100 CL
  4: (0x0000, 0x001B),  # Gate 1
  5: (0x0A00, 0x0000),  # Cab 0
  6: (0x0100, 0x0035),  # Guitar EQ 1
  7: (0x0400, 0x0000),  # A-Chorus
  8: (0x0B00, 0x0000),  # Pure Delay
  9: (0x0C00, 0x0001),  # Hall
  10: (0x0600, 0x0003),  # Volume
}


@dataclass(frozen=True)
class MidiConfig:
  """MIDI connection, upload, and pull settings."""

  presets_dir: Path
  source_presets_dir: Path
  pull_dir: Path
  backup_dir: Path
  port_hint: str = "GP-200"
  test_slot: str = "08-A"
  chunk_delay: float = 0.06
  patch_delay: float = 0.60
  pull_banks: tuple[int, ...] = ()
  skip_upload: frozenset[str] = frozenset()
  clear_template: Path | None = None


def load_midi_config(
  config_path: Path | None = None,
  dir_override: Path | None = None,
  pull_dir_override: Path | None = None,
  backup_dir_override: Path | None = None,
) -> MidiConfig:
  """Load MIDI uploader and pull settings from config.toml."""
  raw: dict = {}
  resolved = config_path
  if resolved is None and Path("config.toml").exists():
    resolved = Path("config.toml")

  if resolved is not None and resolved.exists():
    with resolved.open("rb") as fh:
      raw = tomllib.load(fh)

  paths_cfg = raw.get("paths", {})
  midi_cfg = raw.get("midi", {})

  source_presets_dir = Path(paths_cfg.get("presets_dir", ".")).expanduser()

  if dir_override is not None:
    presets_dir = dir_override.expanduser()
  elif "output_dir" in paths_cfg:
    presets_dir = Path(paths_cfg["output_dir"]).expanduser()
  else:
    presets_dir = source_presets_dir

  if pull_dir_override is not None:
    pull_dir = pull_dir_override.expanduser()
  elif "pull_dir" in paths_cfg:
    pull_dir = Path(paths_cfg["pull_dir"]).expanduser()
  else:
    pull_dir = source_presets_dir / "from_gp200"

  if backup_dir_override is not None:
    backup_dir = backup_dir_override.expanduser()
  elif "backup_dir" in paths_cfg:
    backup_dir = Path(paths_cfg["backup_dir"]).expanduser()
  else:
    backup_dir = pull_dir.parent

  pull_banks = tuple(int(b) for b in midi_cfg.get("pull_banks", []))
  skip_upload = frozenset(
    str(code).strip().upper()
    for code in midi_cfg.get("skip_upload", [])
    if str(code).strip()
  )
  raw_tpl = midi_cfg.get("clear_template")
  clear_template = Path(raw_tpl).expanduser() if raw_tpl else None

  return MidiConfig(
    presets_dir=presets_dir,
    source_presets_dir=source_presets_dir,
    pull_dir=pull_dir,
    backup_dir=backup_dir,
    port_hint=str(midi_cfg.get("port_hint", "GP-200")),
    test_slot=str(midi_cfg.get("test_slot", "08-A")),
    chunk_delay=float(midi_cfg.get("chunk_delay", 0.06)),
    patch_delay=float(midi_cfg.get("patch_delay", 0.60)),
    pull_banks=pull_banks,
    skip_upload=skip_upload,
    clear_template=clear_template,
  )


def parse_slot_code(slot_code: str) -> tuple[int, int, int]:
  """Convert '01-A'..'64-D' to (bank_idx 0..63, ch_idx 0..3, slot 0..255)."""
  match = SLOT_CODE_RE.match(slot_code.strip())
  if not match:
    raise ValueError(
      f"Invalid slot '{slot_code}'. Expected format 01-A through 64-D."
    )
  bank = int(match.group(1))
  if not (1 <= bank <= 64):
    raise ValueError(f"Bank out of range (1..64): {bank}")
  ch_idx = CHANNEL_INDEX[match.group(2).upper()]
  bank_idx = bank - 1
  return bank_idx, ch_idx, bank_idx * 4 + ch_idx


def slot_to_label(slot: int) -> str:
  """Convert linear slot index 0..255 back to '01-A'..'64-D'."""
  return f"{(slot // 4) + 1:02d}-{'ABCD'[slot % 4]}"


def parse_banks_spec(spec: str) -> list[int]:
  """Parse comma/range bank list such as '1-5,64' into sorted bank numbers."""
  banks: set[int] = set()
  for token in spec.split(","):
    part = token.strip()
    if not part:
      continue
    if "-" in part:
      lo_s, hi_s = part.split("-", 1)
      lo, hi = int(lo_s.strip()), int(hi_s.strip())
      if not (1 <= lo <= hi <= 64):
        raise ValueError(f"Invalid bank range '{part}' (expected 1..64).")
      banks.update(range(lo, hi + 1))
    else:
      bank = int(part)
      if not (1 <= bank <= 64):
        raise ValueError(f"Bank out of range (1..64): {bank}")
      banks.add(bank)
  return sorted(banks)


def parse_slots_spec(spec: str) -> list[int]:
  """Parse comma-separated slots such as '01-A,08-A,64-D' into slot indices."""
  slots: set[int] = set()
  for token in spec.split(","):
    part = token.strip()
    if not part:
      continue
    _, _, slot = parse_slot_code(part)
    slots.add(slot)
  return sorted(slots)


def nibble_encode(data: bytes) -> list[int]:
  """Split each 8-bit byte into high and low 4-bit MIDI nibbles."""
  out: list[int] = []
  for byte in data:
    out.append((byte >> 4) & 0x0F)
    out.append(byte & 0x0F)
  return out


def nibble_decode(nibbles: list[int] | tuple[int, ...]) -> bytes:
  """Reconstruct 8-bit bytes from pairs of 4-bit MIDI nibbles."""
  out = bytearray()
  for idx in range(0, len(nibbles) - 1, 2):
    out.append(((nibbles[idx] & 0x0F) << 4) | (nibbles[idx + 1] & 0x0F))
  return bytes(out)


def build_upload_image(prst_bytes: bytes, slot: int) -> bytes:
  """Build 1184-byte flash image targeting slot (0..255) from a .prst file."""
  if len(prst_bytes) != 1224:
    raise ValueError(
      f"Unexpected .prst size ({len(prst_bytes)} bytes; expected 1224)."
    )
  if not verify_prst_checksum(prst_bytes):
    raise ValueError("Invalid .prst checksum (trailing 2-byte sum mismatch).")
  s = slot & 0xFF
  preamble = bytes([
    0x00, 0x00, 0x04, 0x00, 0x01, 0x00, s, 0x00,
    0x01, 0x00, 0x04, 0x00, s, 0x00, s, 0x00,
  ])
  image = bytearray(preamble + prst_bytes[0x30:-8])
  image[20] = s
  image[21] = 0x00
  return bytes(image)


def build_upload_chunks(image: bytes) -> list[list[int]]:
  """Split a flash image into 0x12 nibble-encoded SysEx messages."""
  total_len = len(image)
  len_lo = total_len & 0x7F
  len_hi = (total_len >> 7) & 0x7F
  chunks: list[list[int]] = []
  for off in range(0, total_len, CHUNK_RAW_SIZE):
    raw = image[off : off + CHUNK_RAW_SIZE]
    nibbles = nibble_encode(raw)
    chunks.append([
      *SYSEX_PREFIX,
      0x12,
      len_lo,
      len_hi,
      off & 0x7F,
      (off >> 7) & 0x7F,
      *nibbles,
    ])
  return chunks


def build_clear_prst(
  search_dirs: tuple[Path, ...],
  template_path: Path | None = None,
) -> bytes:
  """Build a valid 1224-byte empty GP-200 .prst to wipe residual slot state."""
  if template_path is not None and template_path.is_file():
    raw_tpl = template_path.read_bytes()
    if len(raw_tpl) == 1224 and verify_prst_checksum(raw_tpl):
      return raw_tpl

  base_bytes: bytes | None = None
  for directory in search_dirs:
    if not directory.is_dir():
      continue
    for fpath in sorted(directory.glob("*.prst")):
      raw = fpath.read_bytes()
      if len(raw) == 1224 and verify_prst_checksum(raw):
        base_bytes = raw
        break
    if base_bytes is not None:
      break

  if base_bytes is None:
    raise ValueError(
      "No valid 1224-byte .prst template found to build clear patch."
    )

  buf = bytearray(base_bytes)
  mrap_idx = buf.find(MRAP_MAGIC)
  if mrap_idx != -1 and mrap_idx + 60 <= len(buf):
    struct.pack_into("<H", buf, mrap_idx + 14, 120)
    buf[mrap_idx + 16] = 50
    struct.pack_into("<HHH", buf, mrap_idx + 22, 100, 100, 0)
    buf[mrap_idx + 28 : mrap_idx + 60] = b"\x00" * 32
    buf[mrap_idx + 28 : mrap_idx + 39] = b"It's GP-200"

  chain_idx = buf.find(CHAIN_MAGIC)
  if chain_idx != -1 and chain_idx + 20 <= len(buf):
    buf[chain_idx + 6] = 0
    buf[chain_idx + 7] = 11
    buf[chain_idx + 8 : chain_idx + 19] = bytes(range(11))
    buf[chain_idx + 19] = 0

  pos = 0
  while True:
    idx = buf.find(MODULE_MAGIC, pos)
    if idx == -1 or idx + 72 > len(buf):
      break
    slot_id = buf[idx + 4]
    buf[idx + 5] = 0
    eff_cat, eff_id = DEFAULT_SLOT_EFFECTS.get(slot_id, (0x0100, 0x0001))
    write_cat_id(buf, idx + 4, eff_cat, eff_id)
    buf[idx + 12 : idx + 72] = b"\x00" * 60
    pos = idx + 72

  for exp_off in find_all_exp_offsets(buf).values():
    clear_exp_slot(buf, exp_off)

  for ctrl_off in find_all_ctrl_offsets(buf).values():
    write_ctrl_mask(buf, ctrl_off, 0)

  update_prst_checksum(buf)
  return bytes(buf)


def load_prst_envelope(search_dirs: tuple[Path, ...]) -> tuple[bytes, bytes]:
  """Borrow 48-byte header & 6-byte footer from an existing .prst if found."""
  for directory in search_dirs:
    if not directory.is_dir():
      continue
    for fpath in sorted(directory.glob("*.prst")):
      raw = fpath.read_bytes()
      if len(raw) == 1224 and raw[:4] == b"TSRP" and raw[0x28:0x2C] == b"MRAP":
        return raw[:0x30], raw[-8:-2]
  return DEFAULT_PRST_HEADER, DEFAULT_PRST_FOOTER_PREFIX


def build_prst_from_flash(
  decoded: bytes,
  header: bytes = DEFAULT_PRST_HEADER,
  footer_prefix: bytes = DEFAULT_PRST_FOOTER_PREFIX,
) -> bytes:
  """Wrap a 1176-byte GP-200 flash dump into a valid 1224-byte .prst file."""
  if len(decoded) < 1176:
    raise ValueError(
      f"Incomplete flash dump ({len(decoded)} bytes; expected 1176)."
    )
  payload = decoded[8:1176]
  buf = bytearray(header + payload + footer_prefix + b"\x00\x00")
  update_prst_checksum(buf)
  return bytes(buf)


def sanitize_patch_filename(slot: int, patch_name: str) -> str:
  """Build a safe 'XX-Y PatchName.prst' filename for macOS and Linux."""
  clean = re.sub(r'[\\/:*?"<>|]+', "_", patch_name).strip()
  clean = clean or "Preset"
  return f"{slot_to_label(slot)} {clean}.prst"


def build_identity_query() -> list[int]:
  """Build GP-200 proprietary identity query (0x11 0x04)."""
  return [*SYSEX_PREFIX, 0x11, 0x04, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 0]


def build_enter_editor_mode() -> list[int]:
  """Build SysEx command to enter GP-200 editor mode (0x11 0x12)."""
  return [*SYSEX_PREFIX, 0x11, 0x12, 0, 0, 0]


def build_state_dump_request() -> list[int]:
  """Build SysEx request for current GP-200 state and active slot."""
  return [*SYSEX_PREFIX, 0x11, 0x04, 0, 0, 0, 0, 6, 1, 0, 0, 0, 0, 0]


def build_version_check() -> list[int]:
  """Build GP-200 firmware/editor version check packet (0x11 0x0A)."""
  return [
    *SYSEX_PREFIX,
    0x11,
    0x0A,
    0, 0, 0, 0, 0, 1, 0, 0, 6, 0, 0,
    0x0D, 0x04, 0x0F, 0x07, 0x08, 0x0B, 0, 0, 0x0C, 0x0B, 0x04, 0x05,
  ]


def build_preset_change(slot: int) -> list[int]:
  """Build SysEx packet to switch the active slot on the unit."""
  sh, sl = (slot >> 4) & 0x0F, slot & 0x0F
  return [
    *SYSEX_PREFIX,
    0x12, 0x08,
    0, 0, 0, 0,
    0x08, 0x01,
    0, 0,
    0x04, 0, 0, 0,
    0, 0, 0,
    sh, sl,
    0, 0,
  ]


def build_read_request(slot: int) -> list[int]:
  """Build SysEx query (0x11 0x10) to read back a full slot from flash."""
  sh, sl = (slot >> 4) & 0x0F, slot & 0x0F
  return [
    *SYSEX_PREFIX,
    0x11, 0x10,
    0, 0, 0, 0, 0, 0, 0, 0,
    4, 0, 0, 0,
    1, 0, 0,
    sh, sl,
    0, 0, 0,
    1, 0, 0, 0,
    4, 0, 0,
    sh, sl,
    0, 0,
    sh, sl,
    0, 0,
  ]


def import_mido():
  """Import mido lazily so summary/sync remain dependency-free."""
  try:
    import mido  # type: ignore[import-untyped]
  except ImportError as exc:
    raise RuntimeError(
      'MIDI dependencies missing. Install with: pip install -e ".[midi]"'
    ) from exc
  return mido


def match_port_name(ports: list[str], hint: str) -> str | None:
  """Find the first MIDI port matching hint (case-insensitive)."""
  needle = hint.lower()
  for name in ports:
    if needle in name.lower():
      return name
  return None


def drain_input(inport) -> None:
  """Discard any queued MIDI messages waiting in the input buffer."""
  for _ in inport.iter_pending():
    pass


def wait_sysex(
  inport, cmd: int, sub: int, timeout: float = 1.0
) -> tuple[int, ...] | None:
  """Wait for a single SysEx frame matching (cmd, sub)."""
  deadline = time.monotonic() + timeout
  while time.monotonic() < deadline:
    for msg in inport.iter_pending():
      if (
        msg.type == "sysex"
        and len(msg.data) > 9
        and msg.data[7] == cmd
        and msg.data[8] == sub
      ):
        return msg.data
    time.sleep(0.01)
  return None


def collect_sysex(
  inport, cmd: int, sub: int, expected: int, timeout: float = 1.2
) -> list[tuple[int, ...]]:
  """Collect up to expected SysEx frames matching (cmd, sub)."""
  chunks: list[tuple[int, ...]] = []
  deadline = time.monotonic() + timeout
  while time.monotonic() < deadline and len(chunks) < expected:
    for msg in inport.iter_pending():
      if (
        msg.type == "sysex"
        and len(msg.data) > 9
        and msg.data[7] == cmd
        and msg.data[8] == sub
      ):
        chunks.append(msg.data)
    time.sleep(0.01)
  return chunks


def do_handshake(inport, outport, mido_mod) -> int:
  """Run the 4-step GP-200 handshake and return the active slot index."""
  time.sleep(0.15)
  drain_input(inport)

  replied = False
  for _ in range(3):
    outport.send(mido_mod.Message("sysex", data=build_identity_query()))
    if wait_sysex(inport, 0x12, 0x08, timeout=0.8) is not None:
      replied = True
      break
    time.sleep(0.15)
  if not replied:
    raise RuntimeError(
      "GP-200 did not reply to Identity. Close GP-200 Editor."
    )

  outport.send(mido_mod.Message("sysex", data=build_enter_editor_mode()))
  time.sleep(0.15)

  drain_input(inport)
  outport.send(mido_mod.Message("sysex", data=build_state_dump_request()))
  dump_chunks = collect_sysex(inport, 0x12, 0x4E, expected=5, timeout=1.0)
  active_slot = 0
  if dump_chunks:
    dump_chunks.sort(key=lambda d: d[10] | (d[11] << 7))
    nibbles = [b for d in dump_chunks for b in d[12:]]
    decoded = nibble_decode(nibbles)
    if len(decoded) >= 10:
      raw_slot = decoded[8] | (decoded[9] << 8)
      if 0 <= raw_slot < 256:
        active_slot = raw_slot

  drain_input(inport)
  outport.send(mido_mod.Message("sysex", data=build_version_check()))
  if wait_sysex(inport, 0x12, 0x0A, timeout=1.0) is None:
    raise RuntimeError("GP-200 did not reply to Version Check.")

  time.sleep(0.25)
  drain_input(inport)
  return active_slot


def read_slot_flash(
  inport, outport, mido_mod, slot: int, timeout: float = 1.2
) -> bytes | None:
  """Request and reassemble all 7 flash chunks (1176 bytes) for a slot."""
  target_byte = slot & 0xFF
  for attempt in range(3):
    if attempt > 0:
      time.sleep(0.20)
    drain_input(inport)
    outport.send(mido_mod.Message("sysex", data=build_read_request(slot)))

    by_offset: dict[int, tuple[int, ...]] = {}
    matched_head = False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
      for msg in inport.iter_pending():
        if (
          msg.type != "sysex"
          or len(msg.data) <= 12
          or msg.data[7] != 0x12
          or msg.data[8] != 0x18
        ):
          continue
        off = msg.data[10] | (msg.data[11] << 7)
        if off not in EXPECTED_READ_OFFSETS:
          continue
        if off == 0:
          head = nibble_decode(msg.data[12:28])
          if len(head) >= 7 and head[6] == target_byte:
            by_offset = {0: msg.data[12:]}
            matched_head = True
          else:
            matched_head = False
        elif matched_head:
          by_offset[off] = msg.data[12:]
      if matched_head and len(by_offset) == len(EXPECTED_READ_OFFSETS):
        break
      time.sleep(0.01)

    if len(by_offset) == len(EXPECTED_READ_OFFSETS):
      decoded = b"".join(
        nibble_decode(by_offset[off]) for off in sorted(by_offset)
      )
      if len(decoded) >= 1176 and decoded[6] == target_byte:
        time.sleep(0.04)
        drain_input(inport)
        return decoded

  return None


def list_midi_ports() -> int:
  """Print available MIDI input and output ports on macOS or Linux."""
  mido = import_mido()
  inputs = mido.get_input_names()
  outputs = mido.get_output_names()

  print("MIDI Input Ports:")
  for name in inputs or ["(none)"]:
    print(f"  - {name}")

  print("\nMIDI Output Ports:")
  for name in outputs or ["(none)"]:
    print(f"  - {name}")
  return 0


def sniff_midi(port_hint: str, seconds: float) -> int:
  """Capture incoming SysEx frames for protocol inspection."""
  mido = import_mido()
  port_name = match_port_name(mido.get_input_names(), port_hint)
  if port_name is None:
    print(
      f"[ERROR] No MIDI input port matching '{port_hint}'.",
      file=sys.stderr,
    )
    return 1

  print(f"[OK] Listening on '{port_name}' for {seconds:.1f}s...")
  deadline = time.monotonic() + seconds
  count = 0
  with mido.open_input(port_name) as inport:
    while time.monotonic() < deadline:
      for msg in inport.iter_pending():
        if msg.type != "sysex":
          continue
        count += 1
        head_hex = " ".join(f"{b:02X}" for b in [0xF0, *msg.data[:15]])
        print(f"  #{count} ({len(msg.data) + 2} bytes) | head: {head_hex}")
      time.sleep(0.02)

  print(f"[OK] Captured {count} SysEx message(s).")
  return 0


def collect_upload_jobs(
  presets_dir: Path,
  upload_all: bool,
  target_slot: str,
  source_code: str | None = None,
  skip_upload: frozenset[str] = frozenset(),
) -> list[tuple[int, Path]]:
  """Build ordered (slot_index, prst_path) pairs for upload."""
  files = sorted(presets_dir.glob("*.prst"))
  if not files:
    return []

  if upload_all:
    jobs: list[tuple[int, Path]] = []
    for fpath in files:
      match = PATCH_PREFIX_RE.match(fpath.name)
      if not match:
        continue
      bank = int(match.group(1))
      ch = match.group(2).upper()
      code = f"{bank:02d}-{ch}"
      if code in skip_upload:
        continue
      _, _, slot = parse_slot_code(code)
      jobs.append((slot, fpath))
    return jobs

  code_index = index_presets_by_code(files)
  _, _, dst_slot = parse_slot_code(target_slot)
  pick_key = (source_code or slot_to_label(dst_slot)).upper()
  chosen = code_index.get(pick_key)
  if chosen is None:
    raise ValueError(f"Preset '{pick_key}' not found in {presets_dir}.")
  return [(dst_slot, chosen)]


def collect_pull_slots(
  cfg: MidiConfig,
  banks_arg: str | None = None,
  slots_arg: str | None = None,
) -> list[int]:
  """Resolve which linear slot indices (0..255) should be pulled."""
  slots: set[int] = set()
  if banks_arg:
    for bank in parse_banks_spec(banks_arg):
      base = (bank - 1) * 4
      slots.update(range(base, base + 4))
  if slots_arg:
    slots.update(parse_slots_spec(slots_arg))
  if slots:
    return sorted(slots)

  if cfg.pull_banks:
    for bank in cfg.pull_banks:
      base = (bank - 1) * 4
      slots.update(range(base, base + 4))
    return sorted(slots)

  if cfg.source_presets_dir.is_dir():
    for fpath in sorted(cfg.source_presets_dir.glob("*.prst")):
      match = PATCH_PREFIX_RE.match(fpath.name)
      if not match:
        continue
      code = f"{int(match.group(1)):02d}-{match.group(2).upper()}"
      _, _, slot = parse_slot_code(code)
      slots.add(slot)
  return sorted(slots)


def pull_slots(
  slots: list[int],
  cfg: MidiConfig,
  port_hint: str,
  out_dir: Path | None = None,
  generate_md: bool = True,
) -> int:
  """Download slots from GP-200 flash into .prst files and optional summary."""
  if not slots:
    print("[WARN] No slots selected to pull.")
    return 1

  mido = import_mido()
  out_name = match_port_name(mido.get_output_names(), port_hint)
  in_name = match_port_name(mido.get_input_names(), port_hint)
  if out_name is None or in_name is None:
    print(
      f"[ERROR] MIDI port '{port_hint}' not found. Close GP-200 Editor.",
      file=sys.stderr,
    )
    return 1

  dest_dir = out_dir if out_dir is not None else cfg.pull_dir
  dest_dir.mkdir(parents=True, exist_ok=True)
  header, footer_prefix = load_prst_envelope(
    (cfg.source_presets_dir, cfg.presets_dir)
  )

  print("=" * 64, flush=True)
  print(
    f"USB-MIDI PULL — {in_name} ({len(slots)} slot(s))",
    flush=True,
  )
  print("=" * 64, flush=True)

  saved = 0
  with (
    mido.open_input(in_name) as inport,
    mido.open_output(out_name) as outport,
  ):
    time.sleep(0.10)
    drain_input(inport)
    print("[OK] Read-only pull (no Editor Mode handshake)\n", flush=True)

    for idx, slot in enumerate(slots, start=1):
      label = slot_to_label(slot)
      decoded = read_slot_flash(inport, outport, mido, slot)
      if decoded is None:
        print(
          f"  [{idx:02d}/{len(slots):02d}] {label} [FAILED: no response]",
          flush=True,
        )
        continue

      prst_bytes = build_prst_from_flash(decoded, header, footer_prefix)
      preset = parse_preset_bytes(prst_bytes)
      fname = sanitize_patch_filename(slot, preset.name)

      for old in dest_dir.glob(f"{label} *.prst"):
        if old.name != fname:
          old.unlink()

      (dest_dir / fname).write_bytes(prst_bytes)
      saved += 1
      print(
        f"  [{idx:02d}/{len(slots):02d}] {label} -> {fname} [OK]",
        flush=True,
      )
      time.sleep(0.15)

  print("=" * 64)
  print(f"[OK] {saved}/{len(slots)} preset(s) saved to: {dest_dir.resolve()}")
  if generate_md and saved > 0:
    html_path = dest_dir / "presets_summary.html"
    written = generate_summary(dest_dir, html_path, formats=("html",))
    for path in written:
      print(f"[OK] {saved} preset(s) summarized in: {path.resolve()}")
  print("=" * 64)
  return 0 if saved > 0 else 1


def backup_before_upload(
  target_slots: list[int], cfg: MidiConfig, port_hint: str
) -> int:
  """Pull current GP-200 patches into a timestamped 99_backup folder."""
  stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
  backup_dir = cfg.backup_dir / f"99_backup_{stamp}"
  backup_slots = sorted(set(collect_pull_slots(cfg)) | set(target_slots))
  print(f"[INFO] Creating backup in: {backup_dir}")
  return pull_slots(
    backup_slots,
    cfg,
    port_hint=port_hint,
    out_dir=backup_dir,
    generate_md=True,
  )


def run_pull(args: argparse.Namespace) -> int:
  """Execute `gp200 pull` command."""
  try:
    cfg = load_midi_config(
      config_path=args.config,
      pull_dir_override=args.out_dir,
    )
    port_hint = args.port or cfg.port_hint
    slots = collect_pull_slots(cfg, args.banks, args.slots)
    return pull_slots(
      slots,
      cfg,
      port_hint=port_hint,
      out_dir=cfg.pull_dir,
      generate_md=not args.no_summary,
    )
  except (RuntimeError, ValueError, OSError) as exc:
    print(f"[ERROR] {exc}", file=sys.stderr)
    return 1


def run_upload(args: argparse.Namespace) -> int:
  """Execute USB-MIDI SysEx upload or diagnostic sub-modes."""
  try:
    if args.list_ports:
      return list_midi_ports()

    cfg = load_midi_config(
      config_path=args.config,
      dir_override=args.dir,
      pull_dir_override=getattr(args, "pull_dir", None),
      backup_dir_override=getattr(args, "backup_dir", None),
    )
    port_hint = args.port or cfg.port_hint
    sniff_secs = getattr(args, "sniff", None)
    if sniff_secs is not None:
      return sniff_midi(port_hint, float(sniff_secs))

    if not cfg.presets_dir.is_dir():
      print(
        f"[ERROR] Presets directory not found: {cfg.presets_dir}",
        file=sys.stderr,
      )
      return 1

    target_slot = args.slot or cfg.test_slot
    src_code = getattr(args, "preset", None)
    jobs = collect_upload_jobs(
      cfg.presets_dir,
      args.all,
      target_slot,
      src_code,
      skip_upload=cfg.skip_upload,
    )
    if not jobs:
      print(f"[WARN] No uploadable .prst files found in: {cfg.presets_dir}")
      return 1

    do_backup = bool(getattr(args, "backup", False))
    clear_first = bool(getattr(args, "clear", False))
    clear_prst: bytes | None = None
    if clear_first:
      clear_prst = build_clear_prst(
        (cfg.source_presets_dir, cfg.presets_dir),
        cfg.clear_template,
      )

    prepared: list[tuple[int, Path, bytes, list[list[int]]]] = []
    for slot, fpath in jobs:
      image = build_upload_image(fpath.read_bytes(), slot)
      chunks = build_upload_chunks(image)
      prepared.append((slot, fpath, image, chunks))

    if args.dry_run:
      notes: list[str] = []
      if do_backup:
        notes.append("backup")
      if clear_first:
        notes.append("clear")
      mode_note = f" (with {' + '.join(notes)})" if notes else ""
      print(
        f"[DRY-RUN] Validated {len(prepared)} preset(s) for USB-MIDI"
        f"{mode_note}:"
      )
      for slot, fpath, _, chunks in prepared:
        print(
          f"  {fpath.name} -> {slot_to_label(slot)} "
          f"(slot {slot}, {len(chunks)} chunks)"
        )
      return 0

    mido = import_mido()
    out_name = match_port_name(mido.get_output_names(), port_hint)
    in_name = match_port_name(mido.get_input_names(), port_hint)
    if out_name is None or in_name is None:
      print(
        f"[ERROR] MIDI port '{port_hint}' not found. Close GP-200 Editor.",
        file=sys.stderr,
      )
      return 1

    target_slots = [slot for slot, _, _, _ in prepared]
    if do_backup:
      rc = backup_before_upload(target_slots, cfg, port_hint)
      if rc != 0:
        print(
          "[ERROR] Pre-upload backup failed; aborting upload.",
          file=sys.stderr,
        )
        return rc

    raw_chunk = getattr(args, "chunk_delay", None)
    chunk_delay = max(
      0.0, float(raw_chunk if raw_chunk is not None else cfg.chunk_delay)
    )
    raw_delay = getattr(args, "delay", None)
    patch_delay = max(
      0.0, float(raw_delay if raw_delay is not None else cfg.patch_delay)
    )

    print("=" * 64, flush=True)
    print(
      f"USB-MIDI UPLOAD — {out_name} ({len(prepared)} preset(s))",
      flush=True,
    )
    print(
      "[NOTE] Experimental direct flash write — back up your unit first.",
      flush=True,
    )
    print("=" * 64, flush=True)

    with (
      mido.open_input(in_name) as inport,
      mido.open_output(out_name) as outport,
    ):
      active_slot = do_handshake(inport, outport, mido)
      active_lbl = slot_to_label(active_slot)
      print(
        f"[OK] Handshake complete (active slot: {active_lbl})\n",
        flush=True,
      )

      if clear_first and clear_prst is not None:
        print("[INFO] Clearing target slots before upload...", flush=True)
        for idx, (slot, _, _, _) in enumerate(prepared, start=1):
          if active_slot == slot:
            park_slot = slot ^ 1
            outport.send(
              mido.Message("sysex", data=build_preset_change(park_slot))
            )
            active_slot = park_slot
            time.sleep(0.60)

          clr_img = build_upload_image(clear_prst, slot)
          clr_chunks = build_upload_chunks(clr_img)
          drain_input(inport)
          for chunk in clr_chunks:
            outport.send(mido.Message("sysex", data=chunk))
            if chunk_delay > 0:
              time.sleep(chunk_delay)

          ack = wait_sysex(inport, 0x12, slot & 0xFF, timeout=1.0)
          status = "OK (ACK)" if ack is not None else "cleared"
          print(
            f"  [CLEAR {idx:02d}/{len(prepared):02d}] "
            f"{slot_to_label(slot)} -> It's GP-200 [{status}]",
            flush=True,
          )
          if patch_delay > 0:
            time.sleep(patch_delay)
        print()

      for idx, (slot, fpath, _, chunks) in enumerate(prepared, start=1):
        if active_slot == slot:
          park_slot = slot ^ 1
          outport.send(
            mido.Message("sysex", data=build_preset_change(park_slot))
          )
          active_slot = park_slot
          time.sleep(0.60)

        drain_input(inport)
        for chunk in chunks:
          outport.send(mido.Message("sysex", data=chunk))
          if chunk_delay > 0:
            time.sleep(chunk_delay)

        ack = wait_sysex(inport, 0x12, slot & 0xFF, timeout=1.0)
        status = "OK (ACK)" if ack is not None else "sent"
        print(
          f"  [{idx:02d}/{len(prepared):02d}] {fpath.name} -> "
          f"{slot_to_label(slot)} [{status}]",
          flush=True,
        )
        if idx < len(prepared) and patch_delay > 0:
          time.sleep(patch_delay)

      drain_input(inport)

    print("=" * 64)
    print("[OK] Upload finished.")
    print("[INFO] Power-cycle the GP-200 to refresh the screen and cache.")
    print("=" * 64)

    if getattr(args, "pull", False):
      print(
        "\n[ACTION] Power-cycle the GP-200 now so flash changes reload."
      )
      try:
        input(
          "         Wait for boot to finish, then press ENTER to pull "
          "and generate summary (or Ctrl+C to skip)... "
        )
      except (KeyboardInterrupt, EOFError):
        print("\n[INFO] Pull skipped.")
        return 0
      uploaded_slots = [slot for slot, _, _, _ in prepared]
      return pull_slots(
        uploaded_slots,
        cfg,
        port_hint=port_hint,
        out_dir=cfg.pull_dir,
        generate_md=not getattr(args, "no_summary", False),
      )

    return 0
  except (RuntimeError, ValueError, OSError) as exc:
    print(f"[ERROR] {exc}", file=sys.stderr)
    return 1
