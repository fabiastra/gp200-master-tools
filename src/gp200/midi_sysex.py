"""Low-level USB-MIDI SysEx framing and slot helpers for Valeton GP-200."""

import re

SLOT_CODE_RE = re.compile(r"^(\d{1,2})-?([A-Da-d])$")
CHANNEL_INDEX: dict[str, int] = {"A": 0, "B": 1, "C": 2, "D": 3}

SYSEX_PREFIX: tuple[int, ...] = (0x21, 0x25, 0x7E, 0x47, 0x50, 0x2D, 0x32)
CHUNK_RAW_SIZE = 183
EXPECTED_READ_OFFSETS: frozenset[int] = frozenset(
  {0, 185, 370, 555, 740, 925, 1110}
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
