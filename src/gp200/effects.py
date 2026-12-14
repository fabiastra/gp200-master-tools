"""Effect model definitions, parameter maps, and rhythm sync helpers."""

import math
from dataclasses import dataclass

SLOT_NAMES: dict[int, str] = {
  0: "PRE",
  1: "WAH",
  2: "DST",
  3: "AMP",
  4: "NR",
  5: "CAB",
  6: "EQ",
  7: "MOD",
  8: "DLY",
  9: "RVB",
  10: "VOL",
}

NAME_TO_SLOT: dict[str, int] = {name: sid for sid, name in SLOT_NAMES.items()}

# Internal GP-200 effect categories
CAT_COMP_NR = 0x0000
CAT_PRE_EQ = 0x0100
CAT_DST = 0x0300
CAT_MOD = 0x0400
CAT_WAH = 0x0500
CAT_VOL = 0x0600
CAT_AMP = 0x0700
CAT_CAB = 0x0A00
CAT_USER_IR = 0x0A10
CAT_DLY = 0x0B00
CAT_RVB = 0x0C00

# Specific model IDs referenced by sync rules
ID_EQ_5BAND = 0x0035
ID_AUTO_SWELL = 0x002D
ID_HAMMY = 0x0049

SYNC_SUBDIVISIONS: tuple[str, ...] = (
  "1/1",
  "1/2",
  "1/2D",
  "1/2T",
  "1/4",
  "1/4D",
  "1/4T",
  "1/8",
  "1/8D",
  "1/8T",
  "1/16",
)


@dataclass(frozen=True)
class EffectSpec:
  """Metadata and named parameter mapping for a GP-200 effect model."""

  name: str
  params: tuple[tuple[str, int], ...] = ()


AMP_PARAMS: tuple[tuple[str, int], ...] = (
  ("Gain", 0),
  ("Pres", 1),
  ("Vol", 2),
  ("Bass", 3),
  ("Mid", 4),
  ("Treble", 5),
)

AMP_JP_PARAMS: tuple[tuple[str, int], ...] = (
  ("Gain 1", 0),
  ("Pres", 1),
  ("Vol", 2),
  ("Bass", 3),
  ("Mid", 4),
  ("Treble", 5),
  ("Gain 2", 6),
)

NR_PARAMS: tuple[tuple[str, int], ...] = (("Thres", 0),)

CAB_PARAMS: tuple[tuple[str, int], ...] = (
  ("Vol", 1),
  ("LowCut", 5),
  ("HighCut", 6),
)

EQ_5BAND_PARAMS: tuple[tuple[str, int], ...] = (
  ("125Hz", 0),
  ("400Hz", 1),
  ("800Hz", 2),
  ("1.6kHz", 3),
  ("4kHz", 4),
  ("Vol", 5),
)

DST_DEFAULT_PARAMS: tuple[tuple[str, int], ...] = (
  ("Gain", 0),
  ("Tone", 1),
  ("Vol", 2),
)

MOD_DEFAULT_PARAMS: tuple[tuple[str, int], ...] = (
  ("Rate", 0),
  ("Depth", 1),
  ("Mix", 2),
)

DLY_DEFAULT_PARAMS: tuple[tuple[str, int], ...] = (
  ("Mix", 0),
  ("Time", 1),
  ("FBack", 2),
)

RVB_DEFAULT_PARAMS: tuple[tuple[str, int], ...] = (
  ("Mix", 0),
  ("Decay", 1),
  ("Tone", 2),
)

VOL_DEFAULT_PARAMS: tuple[tuple[str, int], ...] = (("Vol", 0),)

EFFECT_SPECS: dict[tuple[int, int], EffectSpec] = {
  # PRE / COMP / NR (0x0000)
  (CAT_COMP_NR, 0x0000): EffectSpec("COMP", (("Sust", 0), ("Vol", 1))),
  (CAT_COMP_NR, 0x0001): EffectSpec(
    "COMP4", (("Sust", 0), ("Attack", 1), ("Vol", 2), ("Clip", 3))
  ),
  (CAT_COMP_NR, 0x000A): EffectSpec(
    "AC Boost", (("Gain", 0), ("Vol", 1), ("Bass", 2), ("Treble", 3))
  ),
  (CAT_COMP_NR, 0x001B): EffectSpec("Gate 1", NR_PARAMS),
  (CAT_COMP_NR, 0x001C): EffectSpec("Gate 2", NR_PARAMS),
  # PRE / Pitch / Filter / EQ (0x0100)
  (CAT_PRE_EQ, 0x0001): EffectSpec(
    "AC Sim", (("Body", 0), ("Top", 1), ("Vol", 2), ("Mode", 3))
  ),
  (CAT_PRE_EQ, 0x0015): EffectSpec(
    "A-WAH", (("Sens", 0), ("Range", 1), ("Q", 2), ("Mix", 3))
  ),
  (CAT_PRE_EQ, 0x0023): EffectSpec(
    "Pitch",
    (("High", 0), ("Low", 1), ("Dry", 2), ("H-Vol", 3), ("L-Vol", 4)),
  ),
  (CAT_PRE_EQ, 0x0029): EffectSpec(
    "Detune", (("Detune", 0), ("Wet", 1), ("Dry", 2))
  ),
  (CAT_PRE_EQ, ID_EQ_5BAND): EffectSpec("Guitar EQ 1", EQ_5BAND_PARAMS),
  (CAT_PRE_EQ, 0x0036): EffectSpec(
    "Guitar EQ 2",
    (
      ("100Hz", 0),
      ("500Hz", 1),
      ("1kHz", 2),
      ("3kHz", 3),
      ("6kHz", 4),
      ("Vol", 5),
    ),
  ),
  (CAT_PRE_EQ, 0x0043): EffectSpec(
    "Hyper EQ",
    (
      ("31Hz", 0),
      ("62Hz", 1),
      ("125Hz", 2),
      ("250Hz", 3),
      ("500Hz", 4),
      ("1kHz", 5),
      ("2kHz", 6),
      ("4kHz", 7),
      ("8kHz", 8),
      ("16kHz", 9),
      ("Vol", 10),
    ),
  ),
  (CAT_PRE_EQ, ID_HAMMY): EffectSpec(
    "Hammy", (("Mode", 0), ("Range", 1), ("Pos", 2), ("Mix", 3))
  ),
  # DST / Boost (0x0300)
  (CAT_DST, 0x0001): EffectSpec("OD 9", DST_DEFAULT_PARAMS),
  (CAT_DST, 0x0009): EffectSpec("Blues OD", DST_DEFAULT_PARAMS),
  # (CAT_DST, 0x000A): EffectSpec(
  #   "AC Boost", (("Gain", 0), ("Vol", 1), ("Bass", 2), ("Treble", 3))
  # ),
  (CAT_DST, 0x0019): EffectSpec(
    "FAT BB", (("Bass", 0), ("Treble", 1), ("Vol", 2), ("LowCut", 3))
  ),
  (CAT_DST, 0x0022): EffectSpec("Fuzz 0022", DST_DEFAULT_PARAMS),
  (CAT_DST, 0x0024): EffectSpec("Drive 0024", DST_DEFAULT_PARAMS),
  # MOD / Special (0x0400)
  (CAT_MOD, 0x0000): EffectSpec(
    "A-Chorus", (("Depth", 0), ("Rate", 1), ("Tone", 2))
  ),
  (CAT_MOD, 0x0001): EffectSpec(
    "G-Chorus", (("Depth", 0), ("Rate", 1), ("Tone", 2))
  ),
  (CAT_MOD, 0x0002): EffectSpec(
    "C-Chorus", (("Depth", 0), ("Rate", 1), ("Tone", 2))
  ),
  (CAT_MOD, 0x0013): EffectSpec(
    "N-Jet",
    (("Depth", 0), ("Rate", 1), ("PreDly", 2), ("FBack", 3), ("Sync", 4)),
  ),
  (CAT_MOD, 0x0019): EffectSpec(
    "O-Phase", (("Rate", 0), ("Sync", 1), ("Depth", 2))
  ),
  (CAT_MOD, 0x0027): EffectSpec(
    "O-Trem", (("Depth", 0), ("Rate", 1), ("Bias", 2))
  ),
  (CAT_MOD, 0x0028): EffectSpec(
    "Sine Trem", (("Depth", 0), ("Rate", 1), ("Vol", 2))
  ),
  (CAT_MOD, ID_AUTO_SWELL): EffectSpec(
    "Auto Swell", (("Attack", 0), ("Curve", 1))
  ),
  (CAT_MOD, 0x002F): EffectSpec(
    "Hold",
    (("Volume", 0), ("Activate", 1)),
  ),
  # WAH (0x0500)
  (CAT_WAH, 0x0007): EffectSpec(
    "B-Wah", (("Pos", 0), ("Range", 1), ("Q", 2), ("Vol", 3))
  ),
  (CAT_WAH, 0x000A): EffectSpec(
    "P-Wah", (("Pos", 0), ("Range", 1), ("Q", 2), ("Vol", 3))
  ),
  # VOL (0x0600)
  (CAT_VOL, 0x0003): EffectSpec("Volume", VOL_DEFAULT_PARAMS),
  # AMP (0x0700)
  (CAT_AMP, 0x0004): EffectSpec("Dark Twin", AMP_PARAMS),
  (CAT_AMP, 0x0015): EffectSpec("Match CL", AMP_PARAMS),
  (CAT_AMP, 0x0023): EffectSpec("Solo100 CL", AMP_PARAMS),
  (CAT_AMP, 0x002C): EffectSpec("UK 45JP", AMP_JP_PARAMS),
  (CAT_AMP, 0x0047): EffectSpec("Solo100 OD", AMP_PARAMS),
  (CAT_AMP, 0x0059): EffectSpec("Solo100 LD", AMP_PARAMS),
  # Native CAB (0x0A00)
  (CAT_CAB, 0x0043): EffectSpec("Mandolin", CAB_PARAMS),
  # DLY (0x0B00)
  (CAT_DLY, 0x0000): EffectSpec(
    "Pure Delay",
    (("Mix", 0), ("Time", 1), ("FBack", 2), ("Sync", 3), ("Trail", 4)),
  ),
  (CAT_DLY, 0x000B): EffectSpec(
    "Tube Delay",
    (("Mix", 0), ("Time", 1), ("FBack", 2), ("Sync", 3), ("Trail", 4)),
  ),
  (CAT_DLY, 0x001F): EffectSpec(
    "Digital Delay S",
    (
      ("Mix", 0),
      ("Time", 1),
      ("FBack", 2),
      ("Time R%", 3),
      ("Spread", 4),
      ("Level", 5),
      ("Sync", 6),
      ("Trail", 7),
    ),
  ),
  (CAT_DLY, 0x0028): EffectSpec(
    "Rev Echo",
    (
      ("Mix", 0),
      ("Time", 1),
      ("FBack", 2),
      ("Tone", 3),
      ("Sync", 4),
      ("Trail", 5),
    ),
  ),
  # RVB (0x0C00)
  (CAT_RVB, 0x0001): EffectSpec(
    "Hall", (("Mix", 0), ("Decay", 1), ("Tone", 2), ("Trail", 3))
  ),
  (CAT_RVB, 0x0009): EffectSpec(
    "Shimmer",
    (
      ("Mix", 0),
      ("PreDly", 1),
      ("Decay", 2),
      ("LoEnd", 3),
      ("HiEnd", 4),
      ("Trail", 5),
    ),
  ),
  (CAT_RVB, 0x000D): EffectSpec(
    "Concert",
    (
      ("Mix", 0),
      ("PreDly", 1),
      ("Decay", 2),
      ("LoDamp", 3),
      ("HiDamp", 4),
      ("Mod", 5),
      ("Trail", 6),
    ),
  ),
  (CAT_RVB, 0x000E): EffectSpec(
    "Arena",
    (
      ("Mix", 0),
      ("PreDly", 1),
      ("Decay", 2),
      ("LoDamp", 3),
      ("HiDamp", 4),
      ("Mod", 5),
      ("Trail", 6),
    ),
  ),
  (CAT_RVB, 0x0012): EffectSpec(
    "Tube Spring",
    (
      ("Mix", 0),
      ("PreDly", 1),
      ("Decay", 2),
      ("LoDamp", 3),
      ("HiDamp", 4),
      ("Mod", 5),
      ("Trail", 6),
    ),
  ),
}


def is_valid_param_float(val: float) -> bool:
  """Filter out uninitialized memory garbage in unused float slots."""
  if math.isnan(val) or math.isinf(val) or abs(val) > 25000.0:
    return False
  return not (0.0 < abs(val) < 1e-4)


def format_sync_value(raw_val: float) -> str:
  """Convert a rhythm index float into a musical subdivision label."""
  idx = int(round(raw_val))
  if 0 <= idx < len(SYNC_SUBDIVISIONS):
    return SYNC_SUBDIVISIONS[idx]
  return str(idx)


def get_effect_name(eff_cat: int, eff_id: int) -> str:
  """Return human-readable model name or 4-digit hex ID if unmapped."""
  if eff_cat == CAT_USER_IR:
    return f"User IR {eff_id + 1}"
  spec = EFFECT_SPECS.get((eff_cat, eff_id))
  if spec is not None:
    return spec.name
  return f"{eff_id:04X}"


def get_explicit_param_map(
  eff_cat: int, eff_id: int
) -> list[tuple[str, int]] | None:
  """Return explicit parameter map for known models/User IRs, else None."""
  if eff_cat == CAT_USER_IR:
    return list(CAB_PARAMS)
  spec = EFFECT_SPECS.get((eff_cat, eff_id))
  if spec is not None and spec.params:
    return list(spec.params)
  return None


def get_slot_param_map(
  slot_id: int, eff_cat: int, eff_id: int
) -> list[tuple[str, int]]:
  """Return ordered (param_name, param_idx) pairs with slot fallbacks."""
  explicit = get_explicit_param_map(eff_cat, eff_id)
  if explicit is not None:
    return explicit

  if slot_id == 2 or eff_cat == CAT_DST:
    return list(DST_DEFAULT_PARAMS)
  if slot_id == 3 or eff_cat == CAT_AMP:
    return list(AMP_PARAMS)
  if slot_id == 4 or eff_cat == CAT_COMP_NR:
    return list(NR_PARAMS)
  if slot_id == 5 or eff_cat in (CAT_CAB, CAT_USER_IR):
    return list(CAB_PARAMS)
  if slot_id == 6 and (eff_cat, eff_id) == (CAT_PRE_EQ, ID_EQ_5BAND):
    return list(EQ_5BAND_PARAMS)
  if slot_id == 7 or eff_cat == CAT_MOD:
    return list(MOD_DEFAULT_PARAMS)
  if slot_id == 8 or eff_cat == CAT_DLY:
    return list(DLY_DEFAULT_PARAMS)
  if slot_id == 9 or eff_cat == CAT_RVB:
    return list(RVB_DEFAULT_PARAMS)
  if slot_id == 10 or eff_cat == CAT_VOL:
    return list(VOL_DEFAULT_PARAMS)
  return []


def get_param_name(
  eff_cat: int,
  eff_id: int,
  param_idx: int,
  slot_id: int | None = None,
) -> str:
  """Resolve a parameter index to its readable name, or P<idx+1>."""
  resolved_slot = slot_id if slot_id is not None else -1
  for name, idx in get_slot_param_map(resolved_slot, eff_cat, eff_id):
    if idx == param_idx:
      return name
  return f"P{param_idx + 1}"


def find_effect_by_name(name: str) -> tuple[int, int] | None:
  """Look up (eff_cat, eff_id) by human-readable model name."""
  needle = name.strip().lower()
  for key, spec in EFFECT_SPECS.items():
    if spec.name.lower() == needle:
      return key
  return None

