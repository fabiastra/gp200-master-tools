"""Binary parser, writer, and checksum utilities for Valeton GP-200 .prst."""

import struct
from dataclasses import dataclass
from pathlib import Path

from gp200.effects import NAME_TO_SLOT, SLOT_NAMES

MRAP_MAGIC = b"MRAP"
CHAIN_MAGIC = b"\x08\x00\x10\x00"
MODULE_MAGIC = b"\x14\x00\x44\x00"
EXP_MAGIC = b"\x0c\x00\x0c\x00"
CTRL_MAGIC = b"\x0f\x00\x08\x00"

EXP_LABELS: dict[int, str] = {
  0x00: "EXP 1A",
  0x01: "EXP 1A",
  0x02: "EXP 1A",
  0x10: "EXP 1B",
  0x11: "EXP 1B",
  0x12: "EXP 1B",
  0x20: "EXP 2",
  0x21: "EXP 2",
  0x22: "EXP 2",
}

EXP_PEDAL_IDS: dict[str, tuple[int, int, int]] = {
  "EXP 1A": (0x00, 0x01, 0x02),
  "EXP 1B": (0x10, 0x11, 0x12),
  "EXP 2": (0x20, 0x21, 0x22),
}


@dataclass(frozen=True)
class ModuleBlock:
  """Parsed representation of one 72-byte effect module block."""

  offset: int
  slot_id: int
  slot_name: str
  enabled: bool
  eff_cat: int
  eff_id: int
  raw_params: tuple[float, ...]


@dataclass(frozen=True)
class ExpMapping:
  """Parsed expression pedal target assignment."""

  offset: int
  exp_id: int
  exp_label: str
  slot_id: int
  slot_name: str
  param_idx: int
  max_val: float
  min_val: float


@dataclass(frozen=True)
class CtrlAssignment:
  """Parsed footswitch CTRL 1..8 assignment."""

  offset: int
  ctrl_num: int
  mask: int
  slot_ids: tuple[int, ...]


@dataclass(frozen=True)
class ChainInfo:
  """Signal chain order and FX Loop routing."""

  send_pos: int
  ret_pos: int
  slot_order: tuple[int, ...]
  fx_series: bool


@dataclass(frozen=True)
class PresetData:
  """Complete decoded representation of a .prst preset."""

  path: Path | None
  name: str
  author: str
  bpm: int
  patch_vol: int
  fx_return: int
  fx_send: int
  chain: ChainInfo | None
  modules: dict[int, ModuleBlock]
  exp_mappings: tuple[ExpMapping, ...]
  ctrl_assignments: tuple[CtrlAssignment, ...]


def clean_cstr(raw: bytes) -> str:
  """Decode a NUL-terminated fixed-width string field."""
  return raw.split(b"\x00", 1)[0].decode("latin-1", errors="ignore").strip()


def calc_prst_checksum(buf: bytes | bytearray) -> bytes:
  """Compute the 2-byte big-endian sum checksum over buf[:-2]."""
  total = sum(buf[:-2]) & 0xFFFF
  return struct.pack(">H", total)


def verify_prst_checksum(buf: bytes | bytearray) -> bool:
  """Return True when the trailing 2-byte checksum matches buf[:-2]."""
  if len(buf) < 2:
    return False
  return bytes(buf[-2:]) == calc_prst_checksum(buf)


def update_prst_checksum(buf: bytearray) -> None:
  """Recalculate and write the trailing 2-byte checksum in place."""
  if len(buf) >= 2:
    buf[-2:] = calc_prst_checksum(buf)


def find_patch_vol_offset(buf: bytes | bytearray) -> int:
  """Return the byte offset of Patch Volume (0..100) after MRAP, or -1."""
  mrap_idx = buf.find(MRAP_MAGIC)
  if mrap_idx == -1 or mrap_idx + 20 > len(buf):
    return -1
  off = mrap_idx + 16
  if 0 <= buf[off] <= 100:
    return off
  return -1


def find_fx_levels_offset(buf: bytes | bytearray) -> int:
  """Return the offset of FX Loop levels (Return +0, Send +2), or -1."""
  mrap_idx = buf.find(MRAP_MAGIC)
  if mrap_idx == -1 or mrap_idx + 26 > len(buf):
    return -1
  return mrap_idx + 22


def find_slot_offset(buf: bytes | bytearray, target_slot: int) -> int:
  """Return the 68-byte payload offset for target_slot, or -1."""
  pos = 0
  while True:
    idx = buf.find(MODULE_MAGIC, pos)
    if idx == -1 or idx + 72 > len(buf):
      return -1
    if buf[idx + 4] == target_slot:
      return idx + 4
    pos = idx + 72


def find_last_module_end(buf: bytes | bytearray) -> int:
  """Return the byte offset immediately after the last module block."""
  pos = 0
  last_end = 0
  while True:
    idx = buf.find(MODULE_MAGIC, pos)
    if idx == -1 or idx + 72 > len(buf):
      break
    last_end = idx + 72
    pos = last_end
  return last_end


def read_cat_id(buf: bytes | bytearray, slot_off: int) -> tuple[int, int]:
  """Read (eff_cat, eff_id) from a module payload offset."""
  eff_id, eff_cat = struct.unpack("<HH", buf[slot_off + 4 : slot_off + 8])
  return eff_cat, eff_id


def write_cat_id(
  buf: bytearray, slot_off: int, eff_cat: int, eff_id: int
) -> None:
  """Write (eff_cat, eff_id) into a module payload offset."""
  buf[slot_off + 4 : slot_off + 8] = struct.pack("<HH", eff_id, eff_cat)


def read_param(
  buf: bytes | bytearray, slot_off: int, param_idx: int
) -> float:
  """Read float parameter param_idx (0..14) from a module payload."""
  off = slot_off + 8 + param_idx * 4
  return struct.unpack("<f", buf[off : off + 4])[0]


def write_param(
  buf: bytearray, slot_off: int, param_idx: int, val: float
) -> None:
  """Write float parameter param_idx (0..14) into a module payload."""
  off = slot_off + 8 + param_idx * 4
  buf[off : off + 4] = struct.pack("<f", float(val))


def write_exp_range(
  buf: bytearray, exp_off: int, max_val: float, min_val: float
) -> None:
  """Update MAX and MIN float bounds on an expression mapping block."""
  buf[exp_off + 8 : exp_off + 16] = struct.pack(
    "<ff", float(max_val), float(min_val)
  )


def write_exp_slot(
  buf: bytearray,
  exp_off: int,
  slot_id: int,
  param_idx: int,
  max_val: float,
  min_val: float,
) -> None:
  """Write target module, parameter, and MAX/MIN floats to an EXP block."""
  buf[exp_off + 5] = slot_id & 0xFF
  buf[exp_off + 6] = param_idx & 0xFF
  buf[exp_off + 7] = 0
  write_exp_range(buf, exp_off, max_val, min_val)


def clear_exp_slot(buf: bytearray, exp_off: int) -> None:
  """Clear an EXP slot entry back to unassigned."""
  buf[exp_off + 5] = 0xFF
  buf[exp_off + 6] = 0xFF
  buf[exp_off + 7] = 0
  write_exp_range(buf, exp_off, 0.0, 0.0)


def read_exp_slot_target(
  buf: bytes | bytearray, exp_off: int
) -> tuple[int, int, float, float] | None:
  """Return (slot_id, param_idx, max_val, min_val) if assigned, else None."""
  slot_id = buf[exp_off + 5]
  param_idx = buf[exp_off + 6]
  if slot_id > 10 or param_idx >= 15:
    return None
  max_val, min_val = struct.unpack("<ff", buf[exp_off + 8 : exp_off + 16])
  return slot_id, param_idx, max_val, min_val


def find_all_exp_offsets(buf: bytes | bytearray) -> dict[int, int]:
  """Return mapping of exp_id (0x00..0x22) to its EXP_MAGIC byte offset."""
  offsets: dict[int, int] = {}
  pos = find_last_module_end(buf)
  while True:
    idx = buf.find(EXP_MAGIC, pos)
    if idx == -1 or idx + 16 > len(buf):
      break
    exp_id = buf[idx + 4]
    reserved = buf[idx + 7]
    if exp_id in EXP_LABELS and reserved in (0x00, 0xFF):
      offsets[exp_id] = idx
      pos = idx + 16
    else:
      pos = idx + 1
  return offsets


def find_exp_entries(buf: bytes | bytearray) -> list[ExpMapping]:
  """Read all active EXP 1A, EXP 1B, and EXP 2 mappings from a buffer."""
  entries: list[ExpMapping] = []
  for exp_id, idx in find_all_exp_offsets(buf).items():
    target = read_exp_slot_target(buf, idx)
    if target is None or buf[idx + 7] != 0:
      continue
    slot_id, param_idx, max_val, min_val = target
    entries.append(
      ExpMapping(
        offset=idx,
        exp_id=exp_id,
        exp_label=EXP_LABELS[exp_id],
        slot_id=slot_id,
        slot_name=SLOT_NAMES.get(slot_id, f"S{slot_id:02d}"),
        param_idx=param_idx,
        max_val=max_val,
        min_val=min_val,
      )
    )
  return entries


def find_all_ctrl_offsets(buf: bytes | bytearray) -> dict[int, int]:
  """Return mapping of ctrl_num (1..8) to its CTRL_MAGIC byte offset."""
  offsets: dict[int, int] = {}
  pos = find_last_module_end(buf)
  while True:
    idx = buf.find(CTRL_MAGIC, pos)
    if idx == -1 or idx + 12 > len(buf):
      break
    ctrl_id = buf[idx + 4]
    if 0 <= ctrl_id <= 7:
      offsets[ctrl_id + 1] = idx
      pos = idx + 12
    else:
      pos = idx + 1
  return offsets


def read_ctrl_mask(buf: bytes | bytearray, ctrl_off: int) -> int:
  """Read valid 11-bit module mask (PRE..VOL) from a CTRL block offset."""
  raw = struct.unpack("<H", buf[ctrl_off + 8 : ctrl_off + 10])[0]
  return raw & 0x07FF


def write_ctrl_mask(buf: bytearray, ctrl_off: int, mask: int) -> None:
  """Write an 11-bit module mask into a CTRL block offset."""
  buf[ctrl_off + 8 : ctrl_off + 10] = struct.pack("<H", mask & 0x07FF)


def slots_to_ctrl_mask(slot_names: tuple[str, ...] | list[str]) -> int:
  """Convert module names (e.g. ['EQ', 'VOL']) into an 11-bit CTRL mask."""
  mask = 0
  for raw_name in slot_names:
    sid = NAME_TO_SLOT.get(raw_name.strip().upper())
    if sid is None:
      raise ValueError(f"Unknown module name in CTRL rule: '{raw_name}'")
    mask |= 1 << sid
  return mask


def format_ctrl_mask(mask: int) -> str:
  """Format an 11-bit CTRL mask as 'EQ + VOL' or '(empty)'."""
  clean = mask & 0x07FF
  names = [SLOT_NAMES[bit] for bit in range(11) if clean & (1 << bit)]
  return " + ".join(names) if names else "(empty)"


def find_ctrl_entries(buf: bytes | bytearray) -> list[CtrlAssignment]:
  """Read active CTRL 1..8 bitmasks using only valid 11-bit module flags."""
  entries: list[CtrlAssignment] = []
  for ctrl_num, idx in sorted(find_all_ctrl_offsets(buf).items()):
    mask = read_ctrl_mask(buf, idx)
    slot_ids = tuple(bit for bit in range(11) if mask & (1 << bit))
    if slot_ids:
      entries.append(
        CtrlAssignment(
          offset=idx,
          ctrl_num=ctrl_num,
          mask=mask,
          slot_ids=slot_ids,
        )
      )
  return entries


def find_chain_offset(buf: bytes | bytearray) -> int:
  """Return the 16-byte payload offset of the CHAIN_MAGIC block, or -1."""
  pos = 0
  while True:
    idx = buf.find(CHAIN_MAGIC, pos)
    if idx == -1 or idx + 20 > len(buf):
      return -1
    slot_order = buf[idx + 8 : idx + 19]
    if len(set(slot_order)) == 11 and all(0 <= s <= 10 for s in slot_order):
      return idx + 4
    pos = idx + 1


def find_fx_mode_offset(buf: bytes | bytearray) -> int:
  """Return the offset of FX Loop mode (<H: 0=Parallel, 1=Series), or -1."""
  mrap_idx = buf.find(MRAP_MAGIC)
  if mrap_idx == -1 or mrap_idx + 28 > len(buf):
    return -1
  return mrap_idx + 26


def parse_chain(buf: bytes | bytearray) -> ChainInfo | None:
  """Extract the 11-slot signal chain order and FX Loop routing."""
  chain_off = find_chain_offset(buf)
  if chain_off == -1:
    return None
  payload = buf[chain_off : chain_off + 16]
  send_pos = payload[2]
  ret_pos = payload[3]
  slot_order = tuple(payload[4:15])
  mode_off = find_fx_mode_offset(buf)
  if mode_off != -1:
    fx_mode = struct.unpack("<H", buf[mode_off : mode_off + 2])[0]
    fx_series = fx_mode == 1
  else:
    fx_series = payload[15] == 1
  return ChainInfo(
    send_pos=send_pos,
    ret_pos=ret_pos,
    slot_order=slot_order,
    fx_series=fx_series,
  )


def parse_preset_bytes(
  data: bytes, path: Path | None = None
) -> PresetData:
  """Decode a complete .prst byte buffer into structured PresetData."""
  fallback_name = path.stem if path is not None else "Unknown"
  name = fallback_name
  author = ""
  bpm = 120
  patch_vol = 50
  fx_return = 100
  fx_send = 100

  mrap_idx = data.find(MRAP_MAGIC)
  if mrap_idx != -1 and mrap_idx + 60 <= len(data):
    bpm = struct.unpack("<H", data[mrap_idx + 14 : mrap_idx + 16])[0]
    patch_vol = data[mrap_idx + 16]
    fx_return, fx_send = struct.unpack(
      "<HH", data[mrap_idx + 22 : mrap_idx + 26]
    )
    name = clean_cstr(data[mrap_idx + 28 : mrap_idx + 44]) or fallback_name
    author = clean_cstr(data[mrap_idx + 44 : mrap_idx + 60])

  modules: dict[int, ModuleBlock] = {}
  pos = 0
  while True:
    idx = data.find(MODULE_MAGIC, pos)
    if idx == -1 or idx + 72 > len(data):
      break
    payload = data[idx + 4 : idx + 72]
    slot_id = payload[0]
    enabled = bool(payload[1])
    eff_id, eff_cat = struct.unpack("<HH", payload[4:8])
    raw_params = struct.unpack("<15f", payload[8:68])
    modules[slot_id] = ModuleBlock(
      offset=idx + 4,
      slot_id=slot_id,
      slot_name=SLOT_NAMES.get(slot_id, f"S{slot_id:02d}"),
      enabled=enabled,
      eff_cat=eff_cat,
      eff_id=eff_id,
      raw_params=raw_params,
    )
    pos = idx + 72

  return PresetData(
    path=path,
    name=name,
    author=author,
    bpm=bpm,
    patch_vol=patch_vol,
    fx_return=fx_return,
    fx_send=fx_send,
    chain=parse_chain(data),
    modules=modules,
    exp_mappings=tuple(find_exp_entries(data)),
    ctrl_assignments=tuple(find_ctrl_entries(data)),
  )


def parse_preset_file(path: Path) -> PresetData:
  """Read and decode a .prst file from disk."""
  return parse_preset_bytes(path.read_bytes(), path=path)

