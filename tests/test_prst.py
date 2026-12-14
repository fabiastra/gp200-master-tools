"""Tests for binary .prst parsing, CTRL bitmasks, and checksums."""

import struct

from gp200.effects import format_sync_value, is_valid_param_float
from gp200.prst import (
  CTRL_MAGIC,
  EXP_MAGIC,
  MODULE_MAGIC,
  MRAP_MAGIC,
  calc_prst_checksum,
  find_ctrl_entries,
  parse_preset_bytes,
  update_prst_checksum,
  verify_prst_checksum,
)


def make_synthetic_prst(
  name: str = "Test Patch",
  patch_vol: int = 65,
  ctrl_mask: int = 0x0003,
) -> bytearray:
  """Build a minimal valid .prst buffer with header, modules, EXP, and CTRL."""
  buf = bytearray(32)
  buf.extend(MRAP_MAGIC)
  hdr = bytearray(56)
  struct.pack_into("<H", hdr, 10, 120)
  hdr[12] = patch_vol
  struct.pack_into("<HH", hdr, 18, 100, 95)
  raw_name = name.encode("latin-1")[:15]
  hdr[24 : 24 + len(raw_name)] = raw_name
  buf.extend(hdr)

  for slot_id in range(11):
    block = bytearray(MODULE_MAGIC)
    payload = bytearray(68)
    payload[0] = slot_id
    payload[1] = 1 if slot_id in (3, 5) else 0
    eff_id = 0x0013 if slot_id == 3 else 0x0001
    eff_cat = 0x0700 if slot_id == 3 else 0x0100
    struct.pack_into("<HH", payload, 4, eff_id, eff_cat)
    struct.pack_into("<f", payload, 8, 50.0)
    block.extend(payload)
    buf.extend(block)

  exp_block = bytearray(EXP_MAGIC)
  exp_block.extend(bytes([0x00, 10, 0, 0]))
  exp_block.extend(struct.pack("<ff", 100.0, 20.0))
  buf.extend(exp_block)

  ctrl_block = bytearray(CTRL_MAGIC)
  ctrl_block.extend(bytes([4, 0, 0, 0]))
  ctrl_block.extend(struct.pack("<HH", ctrl_mask, 0))
  buf.extend(ctrl_block)

  buf.extend(b"\x00\x00")
  update_prst_checksum(buf)
  return buf


def test_checksum_roundtrip_and_tamper_detection() -> None:
  buf = make_synthetic_prst()
  assert verify_prst_checksum(buf)
  assert len(calc_prst_checksum(buf)) == 2

  buf[48] ^= 0xFF
  assert not verify_prst_checksum(buf)

  update_prst_checksum(buf)
  assert verify_prst_checksum(buf)


def test_ctrl_mask_ignores_garbage_bits_above_10() -> None:
  # Bits 0 and 1 (PRE + WAH) plus garbage bits 11 and 15
  dirty_mask = (1 << 0) | (1 << 1) | (1 << 11) | (1 << 15)
  buf = make_synthetic_prst(ctrl_mask=dirty_mask)
  ctrls = find_ctrl_entries(buf)
  assert len(ctrls) == 1
  assert ctrls[0].ctrl_num == 5
  assert ctrls[0].slot_ids == (0, 1)


def test_parse_preset_bytes_extracts_metadata_and_exp() -> None:
  buf = make_synthetic_prst(name="Clean Studio", patch_vol=72)
  preset = parse_preset_bytes(bytes(buf))
  assert preset.name == "Clean Studio"
  assert preset.patch_vol == 72
  assert preset.fx_send == 95
  assert preset.fx_return == 100
  assert len(preset.modules) == 11
  assert len(preset.exp_mappings) == 1
  assert preset.exp_mappings[0].exp_label == "EXP 1A"


def test_effect_helpers_filter_garbage_and_format_sync() -> None:
  assert is_valid_param_float(50.0)
  assert not is_valid_param_float(1e-20)
  assert not is_valid_param_float(1e9)
  assert format_sync_value(5.0) == "1/4D"