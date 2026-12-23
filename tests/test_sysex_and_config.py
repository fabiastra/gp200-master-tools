"""Tests for SysEx nibble framing, slot parsing, and config warnings."""

from pathlib import Path

import pytest

from gp200.config import collect_config_warnings, find_prst_files
from gp200.midi_sysex import (
  build_upload_chunks,
  nibble_decode,
  nibble_encode,
  parse_banks_spec,
  parse_slot_code,
  parse_slots_spec,
  slot_to_label,
)


def test_nibble_roundtrip_and_chunks() -> None:
  raw = b"\x00\x0f\x80\xff"
  nibbles = nibble_encode(raw)
  assert all(0 <= n <= 0x0F for n in nibbles)
  assert nibble_decode(nibbles) == raw
  chunks = build_upload_chunks(b"\x00" * 200)
  assert len(chunks) == 2
  assert chunks[0][7] == 0x12


def test_slot_and_bank_parsers() -> None:
  assert parse_slot_code("01-A") == (0, 0, 0)
  assert parse_slot_code("64-D") == (63, 3, 255)
  assert slot_to_label(255) == "64-D"
  assert parse_banks_spec("1-3,64") == [1, 2, 3, 64]
  assert parse_slots_spec("64-D,01-A") == [0, 255]
  with pytest.raises(ValueError):
    parse_banks_spec("0")


def test_config_warnings_and_prst_discovery(tmp_path: Path) -> None:
  warnings = collect_config_warnings({"paths": {"typo_dir": "x"}, "midi": {}})
  assert warnings == ["Unknown key in [paths]: 'typo_dir'"]
  (tmp_path / "01-A Test.prst").write_bytes(b"1234")
  found = find_prst_files((tmp_path,))
  assert len(found) == 1
