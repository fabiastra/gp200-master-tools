"""Rule-based preset synchronization for blocks, CTRLs, and EXP pedals."""

import re
import struct
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from gp200.effects import (
  CAT_MOD,
  CAT_USER_IR,
  ID_AUTO_SWELL,
  NAME_TO_SLOT,
  SLOT_NAMES,
  find_effect_by_name,
  get_slot_param_map,
)
from gp200.prst import (
  EXP_PEDAL_IDS,
  ExpMapping,
  clear_exp_slot,
  find_all_ctrl_offsets,
  find_all_exp_offsets,
  find_chain_offset,
  find_exp_entries,
  find_fx_levels_offset,
  find_fx_mode_offset,
  find_patch_vol_offset,
  find_slot_offset,
  format_ctrl_mask,
  read_cat_id,
  read_ctrl_mask,
  read_exp_slot_target,
  read_param,
  slots_to_ctrl_mask,
  update_prst_checksum,
  write_cat_id,
  write_ctrl_mask,
  write_exp_range,
  write_exp_slot,
  write_param,
)

PATCH_PREFIX_RE = re.compile(r"^(\d{2})-([A-Da-d])\b")
BANK_SOURCE_RE = re.compile(r"^bank:(\d{1,2})$", re.IGNORECASE)
PATCH_SOURCE_RE = re.compile(r"^(\d{2})-([A-Da-d])$")
CTRL_MOVE_RE = re.compile(r"^\s*(\d)\s*->\s*(\d)\s*$")


@dataclass(frozen=True)
class SyncRule:
  """Declarative synchronization rule mapping source preset(s) to banks."""

  name: str
  source: str
  target_banks: tuple[int, ...] = ()
  target_patches: tuple[str, ...] = ()
  exclude_patches: frozenset[str] = frozenset()
  blocks: tuple[str, ...] = ()
  block_sources: dict[str, str] = field(default_factory=dict)
  patch_vol: bool = True
  fx_loop: bool = True
  fx_loop_pos: bool = False
  include_source: bool = True


@dataclass(frozen=True)
class FixedBlockSpec:
  """Declarative fixed model and parameter values defined in config.toml."""

  slot_name: str
  model: str | None = None
  params: dict[str, float] = field(default_factory=dict)
  user_ir: int | None = None
  enabled: bool = True


@dataclass(frozen=True)
class CtrlRemapConfig:
  """Layout migration rule to swap or rotate existing CTRL 1..8 slots."""

  enabled: bool = False
  moves: tuple[tuple[int, int], ...] = ()
  target_banks: tuple[int, ...] = ()
  target_patches: tuple[str, ...] = ()
  exclude_patches: frozenset[str] = frozenset()


@dataclass(frozen=True)
class CtrlRule:
  """Declarative rule to set or sync CTRL 1..8 footswitch assignments."""

  name: str
  source: str | None = None
  ctrls: tuple[int, ...] = (1, 2, 3, 4, 5, 6)
  assignments: dict[int, tuple[str, ...]] = field(default_factory=dict)
  target_banks: tuple[int, ...] = ()
  target_channels: tuple[str, ...] = ()
  target_patches: tuple[str, ...] = ()
  exclude_patches: frozenset[str] = frozenset()
  include_source: bool = False


@dataclass(frozen=True)
class ExpTargetSpec:
  """Standardized target parameter and min/max bounds for an EXP pedal."""

  block: str
  param: str | int
  min_val: float | str
  max_val: float | str


@dataclass(frozen=True)
class ExpRule:
  """Declarative rule to standardize EXP 1A/1B/2 targets and ranges."""

  name: str
  pedal: str = "EXP 1A"
  mode: str = "update"
  source: str | None = None
  targets: tuple[ExpTargetSpec, ...] = ()
  target_banks: tuple[int, ...] = ()
  target_channels: tuple[str, ...] = ()
  target_patches: tuple[str, ...] = ()
  exclude_patches: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ExpPolicy:
  """Expression pedal resting-bound synchronization policy."""

  toe_side: tuple[str, ...] = ("EXP 1A",)
  heel_side: tuple[str, ...] = ("EXP 2",)
  ignore: tuple[str, ...] = ("EXP 1B",)


@dataclass(frozen=True)
class LockConfig:
  """Per-preset block/CTRL/EXP locks and automatic smart protections."""

  patch_locks: dict[str, frozenset[str]] = field(default_factory=dict)
  ctrl_locks: dict[str, frozenset[int]] = field(default_factory=dict)
  exp_locks: dict[str, frozenset[str]] = field(default_factory=dict)
  preserve_auto_swell: bool = True
  preserve_native_cab_banks: frozenset[int] = frozenset({5, 6})
  preserve_different_eq_model: bool = True


@dataclass(frozen=True)
class SyncConfig:
  """Complete configuration for preset synchronization."""

  presets_dir: Path
  output_dir: Path
  rules: tuple[SyncRule, ...]
  fixed_blocks: dict[str, FixedBlockSpec] = field(default_factory=dict)
  ctrl_remap: CtrlRemapConfig = field(default_factory=CtrlRemapConfig)
  ctrl_rules: tuple[CtrlRule, ...] = ()
  exp_rules: tuple[ExpRule, ...] = ()
  locks: LockConfig = field(default_factory=LockConfig)
  exp: ExpPolicy = field(default_factory=ExpPolicy)
  overrides_enabled: bool = False
  overrides: dict = field(default_factory=dict)


@dataclass
class PresetSyncResult:
  """Structured change report for a single synchronized preset."""

  filename: str
  rule_name: str
  source_name: str
  is_source: bool = False
  vol_change: str | None = None
  fx_change: str | None = None
  block_changes: list[str] = field(default_factory=list)
  protected_blocks: list[str] = field(default_factory=list)
  ctrl_changes: list[str] = field(default_factory=list)
  exp_changes: list[str] = field(default_factory=list)

  @property
  def has_changes(self) -> bool:
    return any([
      self.vol_change,
      self.fx_change,
      self.block_changes,
      self.protected_blocks,
      self.ctrl_changes,
      self.exp_changes,
    ])


def default_rules() -> tuple[SyncRule, ...]:
  """Return fallback rules matching standard 4-channel + experimental layout."""
  return (
    SyncRule(
      name="Main Banks (02-04)",
      source="bank:01",
      target_banks=(2, 3, 4),
      blocks=("DST", "AMP", "NR", "CAB", "EQ"),
      block_sources={"EQ": "01-A"},
      patch_vol=True,
      fx_loop=True,
      include_source=True,
    ),
    SyncRule(
      name="Experimental Banks (05-06)",
      source="01-A",
      target_banks=(5, 6),
      blocks=("AMP", "CAB", "EQ"),
      block_sources={"EQ": "01-A"},
      patch_vol=True,
      fx_loop=True,
      include_source=False,
    ),
  )


def parse_ctrl_num(val: int | str) -> int:
  """Parse CTRL number (1..8) from int or label like 'CTRL 5' or '5'."""
  text = str(val).strip().upper().removeprefix("CTRL").strip()
  num = int(text)
  if not (1 <= num <= 8):
    raise ValueError(f"CTRL number out of range (1..8): {val}")
  return num


def parse_ctrl_moves(raw_moves: list[str]) -> tuple[tuple[int, int], ...]:
  """Parse move strings like ['5 -> 1', '1 -> 6', '6 -> 5']."""
  moves: list[tuple[int, int]] = []
  seen_dests: set[int] = set()
  for item in raw_moves:
    match = CTRL_MOVE_RE.match(str(item))
    if not match:
      raise ValueError(
        f"Invalid CTRL move '{item}'. Expected format like '5 -> 1'."
      )
    src_c, dst_c = int(match.group(1)), int(match.group(2))
    if not (1 <= src_c <= 8 and 1 <= dst_c <= 8):
      raise ValueError(f"CTRL move out of range (1..8): '{item}'")
    if dst_c in seen_dests:
      raise ValueError(f"Duplicate destination CTRL {dst_c} in ctrl_remap.")
    seen_dests.add(dst_c)
    moves.append((src_c, dst_c))
  return tuple(moves)


def parse_exp_bound(val: float | int | str) -> float | str:
  """Parse an EXP bound as float or keywords 'master' / 'source'."""
  if isinstance(val, str):
    token = val.strip().lower()
    if token in ("master", "source"):
      return token
    return float(val)
  return float(val)


def load_sync_config(
  config_path: Path | None = None,
  presets_dir_override: Path | None = None,
  output_dir_override: Path | None = None,
) -> SyncConfig:
  """Load SyncConfig from TOML and apply optional CLI path overrides."""
  raw: dict = {}
  resolved_cfg = config_path
  if resolved_cfg is None and Path("config.toml").exists():
    resolved_cfg = Path("config.toml")

  if resolved_cfg is not None and resolved_cfg.exists():
    with resolved_cfg.open("rb") as fh:
      raw = tomllib.load(fh)

  paths_cfg = raw.get("paths", {})
  raw_presets = (
    presets_dir_override
    if presets_dir_override is not None
    else Path(paths_cfg.get("presets_dir", "."))
  )
  presets_dir = raw_presets.expanduser()

  if output_dir_override is not None:
    output_dir = output_dir_override.expanduser()
  elif "output_dir" in paths_cfg:
    output_dir = Path(paths_cfg["output_dir"]).expanduser()
  else:
    output_dir = presets_dir / "updated"

  rules_list: list[SyncRule] = []
  for idx, item in enumerate(raw.get("rules", []), start=1):
    source = str(item.get("source", "bank:01")).strip()
    is_bank_src = BANK_SOURCE_RE.match(source) is not None
    rules_list.append(
      SyncRule(
        name=str(item.get("name", f"Rule {idx} ({source})")),
        source=source,
        target_banks=tuple(int(b) for b in item.get("target_banks", [])),
        target_patches=tuple(
          str(p).upper() for p in item.get("target_patches", [])
        ),
        exclude_patches=frozenset(
          str(p).upper() for p in item.get("exclude_patches", [])
        ),
        blocks=tuple(str(b).upper() for b in item.get("blocks", [])),
        block_sources={
          str(k).upper(): str(v).strip()
          for k, v in item.get("block_sources", {}).items()
        },
        patch_vol=bool(item.get("patch_vol", True)),
        fx_loop=bool(item.get("fx_loop", True)),
        fx_loop_pos=bool(item.get("fx_loop_pos", False)),
        include_source=bool(item.get("include_source", is_bank_src)),
      )
    )

  has_any_rules = any(
    k in raw for k in ("rules", "ctrl_remap", "ctrl_rules", "exp_rules")
  )
  rules = tuple(rules_list) if has_any_rules else default_rules()

  fixed_blocks: dict[str, FixedBlockSpec] = {}
  for raw_slot, item in raw.get("fixed_blocks", {}).items():
    if not isinstance(item, dict):
      continue
    slot_name = str(raw_slot).strip().upper()
    if slot_name not in NAME_TO_SLOT:
      raise ValueError(f"Unknown slot '{raw_slot}' in [fixed_blocks].")
    enabled = bool(item.get("enabled", True))
    model = str(item["model"]).strip() if "model" in item else None
    user_ir = int(item["user_ir"]) if "user_ir" in item else None
    params = {
      str(k): float(v)
      for k, v in item.items()
      if k not in ("enabled", "model", "user_ir")
    }
    fixed_blocks[slot_name] = FixedBlockSpec(
      slot_name=slot_name,
      model=model,
      params=params,
      user_ir=user_ir,
      enabled=enabled,
    )

  raw_remap = raw.get("ctrl_remap", {})
  ctrl_remap = CtrlRemapConfig(
    enabled=bool(raw_remap.get("enabled", False)),
    moves=parse_ctrl_moves(raw_remap.get("moves", [])),
    target_banks=tuple(int(b) for b in raw_remap.get("target_banks", [])),
    target_patches=tuple(
      str(p).upper() for p in raw_remap.get("target_patches", [])
    ),
    exclude_patches=frozenset(
      str(p).upper() for p in raw_remap.get("exclude_patches", [])
    ),
  )

  ctrl_rules: list[CtrlRule] = []
  for idx, item in enumerate(raw.get("ctrl_rules", []), start=1):
    raw_src = item.get("source")
    source = str(raw_src).strip() if raw_src else None
    assignments: dict[int, tuple[str, ...]] = {}
    for k, mods in item.get("assignments", {}).items():
      c_num = parse_ctrl_num(k)
      assignments[c_num] = tuple(str(m).upper() for m in mods)
    ctrl_rules.append(
      CtrlRule(
        name=str(item.get("name", f"CTRL Rule {idx}")),
        source=source,
        ctrls=tuple(
          parse_ctrl_num(c) for c in item.get("ctrls", [1, 2, 3, 4, 5, 6])
        ),
        assignments=assignments,
        target_banks=tuple(int(b) for b in item.get("target_banks", [])),
        target_channels=tuple(
          str(ch).upper() for ch in item.get("target_channels", [])
        ),
        target_patches=tuple(
          str(p).upper() for p in item.get("target_patches", [])
        ),
        exclude_patches=frozenset(
          str(p).upper() for p in item.get("exclude_patches", [])
        ),
        include_source=bool(item.get("include_source", False)),
      )
    )

  exp_rules: list[ExpRule] = []
  for idx, item in enumerate(raw.get("exp_rules", []), start=1):
    pedal = str(item.get("pedal", "EXP 1A")).strip().upper()
    if pedal not in EXP_PEDAL_IDS:
      raise ValueError(
        f"Invalid EXP pedal '{pedal}'. Expected EXP 1A, EXP 1B, or EXP 2."
      )
    mode = str(item.get("mode", "update")).strip().lower()
    if mode not in ("update", "merge", "replace"):
      raise ValueError(
        f"Invalid EXP rule mode '{mode}'. "
        "Expected 'update', 'merge', or 'replace'."
      )
    raw_src = item.get("source")
    source = str(raw_src).strip() if raw_src else None
    targets = tuple(
      ExpTargetSpec(
        block=str(t["block"]).strip().upper(),
        param=t["param"],
        min_val=parse_exp_bound(t["min"]),
        max_val=parse_exp_bound(t["max"]),
      )
      for t in item.get("targets", [])
    )
    exp_rules.append(
      ExpRule(
        name=str(item.get("name", f"EXP Rule {idx}")),
        pedal=pedal,
        mode=mode,
        source=source,
        targets=targets,
        target_banks=tuple(int(b) for b in item.get("target_banks", [])),
        target_channels=tuple(
          str(ch).upper() for ch in item.get("target_channels", [])
        ),
        target_patches=tuple(
          str(p).upper() for p in item.get("target_patches", [])
        ),
        exclude_patches=frozenset(
          str(p).upper() for p in item.get("exclude_patches", [])
        ),
      )
    )

  raw_locks = raw.get("locks", {})
  auto_locks = raw_locks.get("auto", {})
  patch_locks: dict[str, frozenset[str]] = {}
  for key, val in raw_locks.items():
    if key == "auto" or not isinstance(val, list):
      continue
    patch_locks[key.upper()] = frozenset(str(s).upper() for s in val)

  ctrl_locks: dict[str, frozenset[int]] = {}
  for key, val in raw.get("ctrl_locks", {}).items():
    if isinstance(val, list):
      ctrl_locks[key.upper()] = frozenset(parse_ctrl_num(c) for c in val)

  exp_locks: dict[str, frozenset[str]] = {}
  for key, val in raw.get("exp_locks", {}).items():
    if isinstance(val, list):
      exp_locks[key.upper()] = frozenset(str(p).strip().upper() for p in val)

  locks = LockConfig(
    patch_locks=patch_locks,
    ctrl_locks=ctrl_locks,
    exp_locks=exp_locks,
    preserve_auto_swell=bool(auto_locks.get("preserve_auto_swell", True)),
    preserve_native_cab_banks=frozenset(
      int(b) for b in auto_locks.get("preserve_native_cab_banks", [5, 6])
    ),
    preserve_different_eq_model=bool(
      auto_locks.get("preserve_different_eq_model", True)
    ),
  )

  raw_exp = raw.get("exp", {})
  exp = ExpPolicy(
    toe_side=tuple(raw_exp.get("toe_side", ["EXP 1A"])),
    heel_side=tuple(raw_exp.get("heel_side", ["EXP 2"])),
    ignore=tuple(raw_exp.get("ignore", ["EXP 1B"])),
  )

  raw_overrides = raw.get("overrides", {})
  overrides_enabled = bool(raw_overrides.get("enabled", False))

  return SyncConfig(
    presets_dir=presets_dir,
    output_dir=output_dir,
    rules=rules,
    fixed_blocks=fixed_blocks,
    ctrl_remap=ctrl_remap,
    ctrl_rules=tuple(ctrl_rules),
    exp_rules=tuple(exp_rules),
    locks=locks,
    exp=exp,
    overrides_enabled=overrides_enabled,
    overrides=raw_overrides,
  )


def index_presets_by_code(files: list[Path]) -> dict[str, Path]:
  """Map '01-A' patch codes to their first matching file path."""
  index: dict[str, Path] = {}
  for fpath in files:
    match = PATCH_PREFIX_RE.match(fpath.name)
    if match:
      code = f"{int(match.group(1)):02d}-{match.group(2).upper()}"
      index.setdefault(code, fpath)
  return index


def matches_target_filter(
  patch_code: str,
  bank_num: int,
  channel: str,
  target_banks: tuple[int, ...],
  target_channels: tuple[str, ...],
  target_patches: tuple[str, ...],
  exclude_patches: frozenset[str],
  default_all_when_empty: bool = False,
) -> bool:
  """Return True if a preset matches bank, channel, and patch filters."""
  if patch_code in exclude_patches:
    return False
  if patch_code in target_patches:
    return True
  if not target_banks and not target_patches:
    if not default_all_when_empty:
      return False
    return not target_channels or channel in target_channels
  if bank_num in target_banks:
    return not target_channels or channel in target_channels
  return False


def resolve_source_code(source: str, channel: str) -> str | None:
  """Resolve 'bank:01' or '01-A' into a concrete source patch code."""
  bank_match = BANK_SOURCE_RE.match(source)
  if bank_match is not None:
    return f"{int(bank_match.group(1)):02d}-{channel}"
  patch_match = PATCH_SOURCE_RE.match(source)
  if patch_match is not None:
    src_bank = int(patch_match.group(1))
    src_ch = patch_match.group(2).upper()
    return f"{src_bank:02d}-{src_ch}"
  return None


def apply_slot_overrides(
  buf: bytearray, slot_id: int, overrides: dict, warnings: list[str], label: str
) -> None:
  """Apply named parameter overrides from config.toml onto a buffer."""
  s_off = find_slot_offset(buf, slot_id)
  if s_off == -1:
    return
  s_cat, s_id = read_cat_id(buf, s_off)

  if slot_id == 5 and "user_ir" in overrides:
    ir_num = int(overrides["user_ir"])
    if ir_num >= 1:
      write_cat_id(buf, s_off, CAT_USER_IR, ir_num - 1)
      s_cat, s_id = CAT_USER_IR, ir_num - 1

  p_map = dict(get_slot_param_map(slot_id, s_cat, s_id))
  for key, val in overrides.items():
    if slot_id == 5 and key == "user_ir":
      continue
    if key in p_map:
      write_param(buf, s_off, p_map[key], float(val))
    else:
      warnings.append(f"Unmapped parameter '{key}' ignored in {label}")


def load_source_buffer(
  patch_code: str,
  code_index: dict[str, Path],
  cfg: SyncConfig,
  cache: dict[str, bytearray],
  warnings: list[str],
) -> bytearray | None:
  """Load a source preset buffer and apply optional TOML overrides."""
  norm_code = patch_code.upper()
  if norm_code in cache:
    return cache[norm_code]

  src_path = code_index.get(norm_code)
  if src_path is None:
    return None

  buf = bytearray(src_path.read_bytes())
  if cfg.overrides_enabled:
    fx_cfg = cfg.overrides.get("fx_loop", {})
    fx_off = find_fx_levels_offset(buf)
    if isinstance(fx_cfg, dict) and fx_cfg and fx_off != -1:
      cur_ret, cur_send = struct.unpack("<HH", buf[fx_off : fx_off + 4])
      new_send = int(fx_cfg.get("send", cur_send))
      new_ret = int(fx_cfg.get("return", cur_ret))
      buf[fx_off : fx_off + 4] = struct.pack("<HH", new_ret, new_send)

    patch_cfg = cfg.overrides.get(norm_code, {})
    if isinstance(patch_cfg, dict):
      if "patch_vol" in patch_cfg:
        vol_off = find_patch_vol_offset(buf)
        if vol_off != -1:
          buf[vol_off] = max(0, min(100, int(patch_cfg["patch_vol"])))

      for slot_name, slot_id in NAME_TO_SLOT.items():
        slot_ovr = patch_cfg.get(slot_name) or patch_cfg.get(slot_name.lower())
        if isinstance(slot_ovr, dict):
          apply_slot_overrides(
            buf, slot_id, slot_ovr, warnings, f"{norm_code}.{slot_name}"
          )

  cache[norm_code] = buf
  return buf


EXP_RESTING_PRIORITY: tuple[tuple[str, str], ...] = (
  ("EXP 1A", "max"),
  ("EXP 2", "min"),
  ("EXP 1B", "max"),
)


def resolve_exp_resting_value(
  buf: bytearray,
  slot_id: int,
  param_idx: int,
) -> float | None:
  """Return resting EXP value (1A max -> 2 min -> 1B max), or None."""
  entries = [
    entry
    for entry in find_exp_entries(buf)
    if entry.slot_id == slot_id and entry.param_idx == param_idx
  ]

  for label, side in EXP_RESTING_PRIORITY:
    for entry in entries:
      if entry.exp_label != label:
        continue
      return float(entry.max_val if side == "max" else entry.min_val)

  return None


def resolve_effective_param_value(
  buf: bytearray,
  slot_off: int,
  slot_id: int,
  param_idx: int,
) -> float:
  """Return resting EXP value when mapped, else raw module parameter."""
  exp_val = resolve_exp_resting_value(buf, slot_id, param_idx)
  if exp_val is not None:
    return exp_val
  return float(read_param(buf, slot_off, param_idx))


def get_master_cab_cut_value(
  src_buf: bytearray, slot_id: int, param_idx: int
) -> float | None:
  """Return EXP 1A MAX for CAB cut if mapped on master, else CAB param."""
  src_off = find_slot_offset(src_buf, slot_id)
  if src_off == -1:
    return None

  for entry in find_exp_entries(src_buf):
    if (
      entry.exp_label == "EXP 1A"
      and entry.slot_id == slot_id
      and entry.param_idx == param_idx
    ):
      return float(entry.max_val)

  return float(read_param(src_buf, src_off, param_idx))


def sync_slot_from_source(
  src_buf: bytearray,
  dst_buf: bytearray,
  slot_id: int,
  slot_name: str,
  exp_entries: list[ExpMapping],
  exp_policy: ExpPolicy,
  block_changes: list[str],
  exp_changes: list[str],
) -> None:
  """Copy model and resting params for one slot and align EXP bounds."""
  m_off = find_slot_offset(src_buf, slot_id)
  t_off = find_slot_offset(dst_buf, slot_id)
  if m_off == -1 or t_off == -1:
    return

  m_cat, m_id = read_cat_id(src_buf, m_off)
  t_cat, t_id = read_cat_id(dst_buf, t_off)
  same_category = m_cat == t_cat
  model_changed = (m_cat != t_cat) or (m_id != t_id)

  if same_category:
    if slot_id == 5:
      for entry in exp_entries:
        if entry.slot_id != 5 or entry.exp_label != "EXP 1A":
          continue
        if entry.param_idx not in (5, 6):
          continue
        target_val = get_master_cab_cut_value(src_buf, 5, entry.param_idx)
        if target_val is None:
          continue
        if abs(entry.max_val - target_val) > 1e-3:
          write_exp_range(dst_buf, entry.offset, target_val, entry.min_val)
          exp_changes.append(
            f"EXP 1A -> CAB[{entry.param_idx}] (MAX): "
            f"{entry.max_val:.0f} -> {target_val:.0f}"
          )
    else:
      for entry in exp_entries:
        if entry.slot_id != slot_id or entry.exp_label in exp_policy.ignore:
          continue
        p_idx = entry.param_idx
        master_val = resolve_effective_param_value(
          src_buf, m_off, slot_id, p_idx
        )

        if entry.exp_label in exp_policy.toe_side:
          new_max, new_min = master_val, entry.min_val
          old_synced, side = entry.max_val, "MAX"
        elif entry.exp_label in exp_policy.heel_side:
          new_max, new_min = entry.max_val, master_val
          old_synced, side = entry.min_val, "MIN"
        else:
          continue

        if abs(old_synced - master_val) > 1e-3:
          write_exp_range(dst_buf, entry.offset, new_max, new_min)
          exp_changes.append(
            f"{entry.exp_label} -> {slot_name}[{p_idx}] ({side}): "
            f"{old_synced:.0f} -> {master_val:.0f}"
          )

  target_data = bytearray(src_buf[m_off + 4 : m_off + 68])
  for p_idx in range(15):
    resting_val = resolve_exp_resting_value(src_buf, slot_id, p_idx)
    if resting_val is not None:
      struct.pack_into("<f", target_data, 4 + p_idx * 4, resting_val)

  old_data = dst_buf[t_off + 4 : t_off + 68]
  if old_data != target_data:
    dst_buf[t_off + 4 : t_off + 68] = target_data
    tag = f"{slot_name} (model + params)" if model_changed else slot_name
    block_changes.append(tag)


def is_slot_protected(
  dst_buf: bytearray,
  src_cat_id: tuple[int, int] | None,
  slot_id: int,
  slot_name: str,
  patch_code: str,
  bank_num: int,
  locks: LockConfig,
) -> str | None:
  """Return protection reason if slot must not be overwritten, else None."""
  locked_slots = locks.patch_locks.get(patch_code, frozenset())
  if slot_name in locked_slots:
    return f"{slot_name} (locked in config)"

  t_off = find_slot_offset(dst_buf, slot_id)
  if t_off == -1:
    return None
  t_cat, t_id = read_cat_id(dst_buf, t_off)

  if (
    locks.preserve_auto_swell
    and slot_id == 4
    and (t_cat, t_id) == (CAT_MOD, ID_AUTO_SWELL)
  ):
    return "NR (Auto Swell preserved)"

  if (
    slot_id == 5
    and bank_num in locks.preserve_native_cab_banks
    and t_cat != CAT_USER_IR
  ):
    return "CAB (native cabinet preserved)"

  if (
    locks.preserve_different_eq_model
    and slot_id == 6
    and src_cat_id is not None
    and (t_cat, t_id) != src_cat_id
  ):
    return "EQ (special EQ model preserved)"

  return None


def apply_fixed_block(
  dst_buf: bytearray,
  slot_id: int,
  spec: FixedBlockSpec,
  patch_code: str,
  bank_num: int,
  exp_entries: list[ExpMapping],
  cfg: SyncConfig,
  warnings: list[str],
  result: PresetSyncResult,
) -> None:
  """Apply a declarative [fixed_blocks.<SLOT>] definition onto dst_buf."""
  t_off = find_slot_offset(dst_buf, slot_id)
  if t_off == -1:
    return
  t_cat, t_id = read_cat_id(dst_buf, t_off)

  target_cat_id: tuple[int, int] | None = None
  if slot_id == 5 and spec.user_ir is not None and spec.user_ir >= 1:
    target_cat_id = (CAT_USER_IR, spec.user_ir - 1)
  elif spec.model is not None:
    target_cat_id = find_effect_by_name(spec.model)
    if target_cat_id is None:
      warnings.append(
        f"Unknown model '{spec.model}' in [fixed_blocks.{spec.slot_name}]"
      )
      return

  reason = is_slot_protected(
    dst_buf,
    target_cat_id,
    slot_id,
    spec.slot_name,
    patch_code,
    bank_num,
    cfg.locks,
  )
  if reason is not None:
    result.protected_blocks.append(reason)
    return

  f_cat, f_id = target_cat_id if target_cat_id is not None else (t_cat, t_id)
  model_changed = (f_cat, f_id) != (t_cat, t_id)
  same_category = f_cat == t_cat
  changed = False

  if model_changed:
    write_cat_id(dst_buf, t_off, f_cat, f_id)
    changed = True

  for pname, raw_val in spec.params.items():
    p_idx = resolve_param_idx(slot_id, f_cat, f_id, pname)
    if p_idx is None:
      warnings.append(
        f"Unmapped param '{spec.slot_name}.{pname}' in [fixed_blocks]"
      )
      continue
    val = float(raw_val)

    if same_category:
      for entry in exp_entries:
        if entry.slot_id != slot_id or entry.param_idx != p_idx:
          continue
        if entry.exp_label in cfg.exp.ignore:
          continue
        if entry.exp_label in cfg.exp.toe_side:
          new_max, new_min = val, entry.min_val
          old_synced, side = entry.max_val, "MAX"
        elif entry.exp_label in cfg.exp.heel_side:
          new_max, new_min = entry.max_val, val
          old_synced, side = entry.min_val, "MIN"
        else:
          continue

        if abs(old_synced - val) > 1e-3:
          write_exp_range(dst_buf, entry.offset, new_max, new_min)
          result.exp_changes.append(
            f"{entry.exp_label} -> {spec.slot_name}[{p_idx}] ({side}): "
            f"{old_synced:.0f} -> {val:.0f}"
          )

    cur_val = read_param(dst_buf, t_off, p_idx)
    if abs(cur_val - val) > 1e-3:
      write_param(dst_buf, t_off, p_idx, val)
      changed = True

  if changed:
    tag = (
      f"{spec.slot_name} (model + params, fixed)"
      if model_changed
      else f"{spec.slot_name} (fixed)"
    )
    result.block_changes.append(tag)


def apply_block_rule(
  dst_buf: bytearray,
  patch_code: str,
  bank_num: int,
  rule: SyncRule,
  default_src_code: str,
  code_index: dict[str, Path],
  cfg: SyncConfig,
  buf_cache: dict[str, bytearray],
  warnings: list[str],
  result: PresetSyncResult,
) -> None:
  """Apply one block/level SyncRule onto dst_buf in place."""
  default_src_buf = load_source_buffer(
    default_src_code, code_index, cfg, buf_cache, warnings
  )
  if default_src_buf is None:
    return

  exp_entries = find_exp_entries(dst_buf)

  if rule.patch_vol:
    m_vol_off = find_patch_vol_offset(default_src_buf)
    t_vol_off = find_patch_vol_offset(dst_buf)
    if m_vol_off != -1 and t_vol_off != -1:
      m_vol = default_src_buf[m_vol_off]
      t_vol = dst_buf[t_vol_off]
      if t_vol != m_vol:
        dst_buf[t_vol_off] = m_vol
        result.vol_change = f"{t_vol} -> {m_vol}"

  fx_parts: list[str] = [result.fx_change] if result.fx_change else []

  if rule.fx_loop:
    m_fx_off = find_fx_levels_offset(default_src_buf)
    t_fx_off = find_fx_levels_offset(dst_buf)
    if m_fx_off != -1 and t_fx_off != -1:
      m_fx_bytes = default_src_buf[m_fx_off : m_fx_off + 4]
      m_ret, m_send = struct.unpack("<HH", m_fx_bytes)
      t_ret, t_send = struct.unpack("<HH", dst_buf[t_fx_off : t_fx_off + 4])
      if (t_ret, t_send) != (m_ret, m_send):
        dst_buf[t_fx_off : t_fx_off + 4] = m_fx_bytes
        if t_send != m_send:
          fx_parts.append(f"Send {t_send} -> {m_send}")
        if t_ret != m_ret:
          fx_parts.append(f"Return {t_ret} -> {m_ret}")

  if rule.fx_loop_pos:
    m_ch_off = find_chain_offset(default_src_buf)
    t_ch_off = find_chain_offset(dst_buf)
    if m_ch_off != -1 and t_ch_off != -1:
      m_spos = default_src_buf[m_ch_off + 2]
      m_rpos = default_src_buf[m_ch_off + 3]
      t_spos = dst_buf[t_ch_off + 2]
      t_rpos = dst_buf[t_ch_off + 3]
      if (t_spos, t_rpos) != (m_spos, m_rpos):
        dst_buf[t_ch_off + 2] = m_spos
        dst_buf[t_ch_off + 3] = m_rpos
        fx_parts.append(f"Pos ({t_spos},{t_rpos}) -> ({m_spos},{m_rpos})")

      m_mode_off = find_fx_mode_offset(default_src_buf)
      t_mode_off = find_fx_mode_offset(dst_buf)
      if m_mode_off != -1 and t_mode_off != -1:
        m_mode = struct.unpack(
          "<H", default_src_buf[m_mode_off : m_mode_off + 2]
        )[0]
        t_mode = struct.unpack("<H", dst_buf[t_mode_off : t_mode_off + 2])[0]
        m_bit = 1 if m_mode == 1 else 0
        if t_mode != m_mode:
          dst_buf[t_mode_off : t_mode_off + 2] = struct.pack("<H", m_mode)
          dst_buf[t_ch_off + 15] = m_bit
          old_m = "Series" if t_mode == 1 else "Parallel"
          new_m = "Series" if m_mode == 1 else "Parallel"
          fx_parts.append(f"Mode {old_m} -> {new_m}")
        elif dst_buf[t_ch_off + 15] != m_bit:
          dst_buf[t_ch_off + 15] = m_bit
      elif dst_buf[t_ch_off + 15] != default_src_buf[m_ch_off + 15]:
        old_m = "Series" if dst_buf[t_ch_off + 15] == 1 else "Parallel"
        new_m = "Series" if default_src_buf[m_ch_off + 15] == 1 else "Parallel"
        dst_buf[t_ch_off + 15] = default_src_buf[m_ch_off + 15]
        fx_parts.append(f"Mode {old_m} -> {new_m}")

  if fx_parts:
    result.fx_change = ", ".join(fx_parts)

  for block_name in rule.blocks:
    slot_id = NAME_TO_SLOT.get(block_name)
    if slot_id is None:
      continue

    explicit_src = rule.block_sources.get(block_name)
    fixed_spec = cfg.fixed_blocks.get(block_name)
    use_fixed = (
      explicit_src is not None and explicit_src.strip().lower() == "config"
    ) or (
      explicit_src is None and fixed_spec is not None and fixed_spec.enabled
    )

    if use_fixed:
      if fixed_spec is None:
        warnings.append(
          f"block_sources.{block_name} = 'config' but "
          f"[fixed_blocks.{block_name}] is missing"
        )
        continue
      if fixed_spec.enabled:
        apply_fixed_block(
          dst_buf,
          slot_id,
          fixed_spec,
          patch_code,
          bank_num,
          exp_entries,
          cfg,
          warnings,
          result,
        )
      continue

    block_src_code = (explicit_src or default_src_code).upper()
    block_src_buf = load_source_buffer(
      block_src_code, code_index, cfg, buf_cache, warnings
    )
    if block_src_buf is None:
      continue

    m_off = find_slot_offset(block_src_buf, slot_id)
    src_cat_id = read_cat_id(block_src_buf, m_off) if m_off != -1 else None

    reason = is_slot_protected(
      dst_buf,
      src_cat_id,
      slot_id,
      block_name,
      patch_code,
      bank_num,
      cfg.locks,
    )
    if reason is not None:
      result.protected_blocks.append(reason)
      continue

    sync_slot_from_source(
      block_src_buf,
      dst_buf,
      slot_id,
      block_name,
      exp_entries,
      cfg.exp,
      result.block_changes,
      result.exp_changes,
    )


def apply_ctrl_remap(
  dst_buf: bytearray,
  patch_code: str,
  remap: CtrlRemapConfig,
  locks: LockConfig,
  result: PresetSyncResult,
) -> None:
  """Swap or rotate existing CTRL assignments simultaneously in dst_buf."""
  if not remap.moves:
    return
  ctrl_offsets = find_all_ctrl_offsets(dst_buf)
  if not ctrl_offsets:
    return

  locked = locks.ctrl_locks.get(patch_code, frozenset())
  orig_masks = {
    c: read_ctrl_mask(dst_buf, off) for c, off in ctrl_offsets.items()
  }
  new_masks = dict(orig_masks)

  sources = {src for src, _ in remap.moves}
  dests = {dst for _, dst in remap.moves}
  for src_c in sources - dests:
    if src_c in new_masks:
      new_masks[src_c] = 0

  move_origin: dict[int, int] = {}
  for src_c, dst_c in remap.moves:
    if src_c in orig_masks and dst_c in ctrl_offsets:
      new_masks[dst_c] = orig_masks[src_c]
      move_origin[dst_c] = src_c

  for c_num in sorted(ctrl_offsets):
    if c_num in locked:
      if new_masks[c_num] != orig_masks[c_num]:
        result.protected_blocks.append(f"CTRL {c_num} (locked in config)")
      continue
    if new_masks[c_num] != orig_masks[c_num]:
      write_ctrl_mask(dst_buf, ctrl_offsets[c_num], new_masks[c_num])
      old_lbl = format_ctrl_mask(orig_masks[c_num])
      new_lbl = format_ctrl_mask(new_masks[c_num])
      src_note = (
        f" (from CTRL {move_origin[c_num]})" if c_num in move_origin else ""
      )
      result.ctrl_changes.append(
        f"CTRL {c_num}: {old_lbl} -> {new_lbl}{src_note}"
      )


def apply_ctrl_rule(
  dst_buf: bytearray,
  patch_code: str,
  channel: str,
  rule: CtrlRule,
  code_index: dict[str, Path],
  cfg: SyncConfig,
  buf_cache: dict[str, bytearray],
  warnings: list[str],
  result: PresetSyncResult,
) -> None:
  """Apply explicit or source-based CTRL assignments onto dst_buf."""
  ctrl_offsets = find_all_ctrl_offsets(dst_buf)
  if not ctrl_offsets:
    return

  desired: dict[int, int] = {}
  if rule.source is not None:
    src_code = resolve_source_code(rule.source, channel)
    if src_code is not None:
      src_buf = load_source_buffer(
        src_code, code_index, cfg, buf_cache, warnings
      )
      if src_buf is not None:
        src_offsets = find_all_ctrl_offsets(src_buf)
        for c_num in rule.ctrls:
          if c_num in src_offsets:
            desired[c_num] = read_ctrl_mask(src_buf, src_offsets[c_num])

  for c_num, mod_names in rule.assignments.items():
    desired[c_num] = slots_to_ctrl_mask(mod_names)

  locked = cfg.locks.ctrl_locks.get(patch_code, frozenset())
  for c_num in sorted(desired):
    if c_num not in ctrl_offsets:
      continue
    old_mask = read_ctrl_mask(dst_buf, ctrl_offsets[c_num])
    new_mask = desired[c_num]
    if c_num in locked:
      if old_mask != new_mask:
        result.protected_blocks.append(f"CTRL {c_num} (locked in config)")
      continue
    if old_mask != new_mask:
      write_ctrl_mask(dst_buf, ctrl_offsets[c_num], new_mask)
      result.ctrl_changes.append(
        f"CTRL {c_num}: {format_ctrl_mask(old_mask)} -> "
        f"{format_ctrl_mask(new_mask)}"
      )


def resolve_param_idx(
  slot_id: int, eff_cat: int, eff_id: int, param: str | int
) -> int | None:
  """Resolve a parameter name or index to its module float index (0..14)."""
  if isinstance(param, int):
    return param if 0 <= param < 15 else None
  needle = param.strip().lower()
  if needle.isdigit():
    idx = int(needle)
    return idx if 0 <= idx < 15 else None
  for pname, pidx in get_slot_param_map(slot_id, eff_cat, eff_id):
    if pname.lower() == needle:
      return pidx
  return None


def find_source_exp_bounds(
  src_buf: bytearray, pedal: str, slot_id: int, param_idx: int
) -> tuple[float, float] | None:
  """Return (min_val, max_val) for (slot_id, param_idx) on src_buf."""
  src_offsets = find_all_exp_offsets(src_buf)
  for exp_id in EXP_PEDAL_IDS[pedal]:
    exp_off = src_offsets.get(exp_id)
    if exp_off is None:
      continue
    cur = read_exp_slot_target(src_buf, exp_off)
    if cur is not None and cur[0] == slot_id and cur[1] == param_idx:
      return cur[3], cur[2]
  return None


def resolve_exp_bound(
  bound: float | str,
  dst_buf: bytearray,
  slot_off: int,
  param_idx: int,
  source_bounds: tuple[float, float] | None = None,
  is_max: bool = False,
) -> float | None:
  """Evaluate an EXP bound float or 'master' / 'source' keyword."""
  if isinstance(bound, str):
    token = bound.lower()
    if token == "master":
      return read_param(dst_buf, slot_off, param_idx)
    if token == "source":
      if source_bounds is None:
        return None
      return source_bounds[1] if is_max else source_bounds[0]
  return float(bound)


def apply_exp_rule(
  dst_buf: bytearray,
  patch_code: str,
  channel: str,
  rule: ExpRule,
  code_index: dict[str, Path],
  cfg: SyncConfig,
  buf_cache: dict[str, bytearray],
  warnings: list[str],
  result: PresetSyncResult,
) -> None:
  """Standardize EXP pedal targets and min/max bounds on dst_buf."""
  locked_pedals = cfg.locks.exp_locks.get(patch_code, frozenset())
  if rule.pedal in locked_pedals:
    result.protected_blocks.append(f"{rule.pedal} (locked in config)")
    return

  exp_offsets = find_all_exp_offsets(dst_buf)
  pedal_ids = [eid for eid in EXP_PEDAL_IDS[rule.pedal] if eid in exp_offsets]
  if not pedal_ids:
    return

  src_buf: bytearray | None = None
  if rule.source is not None:
    src_code = resolve_source_code(rule.source, channel)
    if src_code is not None:
      src_buf = load_source_buffer(
        src_code, code_index, cfg, buf_cache, warnings
      )

  resolved_targets: list[tuple[str, int, int, float, float]] = []
  for spec in rule.targets:
    slot_id = NAME_TO_SLOT.get(spec.block)
    if slot_id is None:
      warnings.append(f"Unknown block '{spec.block}' in {rule.name}")
      continue
    slot_off = find_slot_offset(dst_buf, slot_id)
    if slot_off == -1:
      continue
    eff_cat, eff_id = read_cat_id(dst_buf, slot_off)
    p_idx = resolve_param_idx(slot_id, eff_cat, eff_id, spec.param)
    if p_idx is None:
      warnings.append(
        f"Unmapped param '{spec.block}.{spec.param}' in {result.filename}"
      )
      continue
    src_bounds = (
      find_source_exp_bounds(src_buf, rule.pedal, slot_id, p_idx)
      if src_buf is not None
      else None
    )
    new_min = resolve_exp_bound(
      spec.min_val, dst_buf, slot_off, p_idx, src_bounds, is_max=False
    )
    new_max = resolve_exp_bound(
      spec.max_val, dst_buf, slot_off, p_idx, src_bounds, is_max=True
    )
    if new_min is None or new_max is None:
      continue
    label = f"{spec.block}.{spec.param}"
    resolved_targets.append((label, slot_id, p_idx, new_min, new_max))

  if rule.mode == "replace":
    for idx, exp_id in enumerate(pedal_ids):
      exp_off = exp_offsets[exp_id]
      cur = read_exp_slot_target(dst_buf, exp_off)
      if idx < len(resolved_targets):
        label, slot_id, p_idx, new_min, new_max = resolved_targets[idx]
        unchanged = (
          cur is not None
          and cur[0] == slot_id
          and cur[1] == p_idx
          and abs(cur[2] - new_max) <= 1e-3
          and abs(cur[3] - new_min) <= 1e-3
        )
        if not unchanged:
          write_exp_slot(dst_buf, exp_off, slot_id, p_idx, new_max, new_min)
          result.exp_changes.append(
            f"{rule.pedal} = {label}: {new_min:.0f} -> {new_max:.0f}"
          )
      elif cur is not None:
        clear_exp_slot(dst_buf, exp_off)
        result.exp_changes.append(f"{rule.pedal} cleared slot {idx + 1}")
    return

  for label, slot_id, p_idx, new_min, new_max in resolved_targets:
    matched_off: int | None = None
    matched_cur: tuple[int, int, float, float] | None = None
    first_empty_off: int | None = None

    for exp_id in pedal_ids:
      exp_off = exp_offsets[exp_id]
      cur = read_exp_slot_target(dst_buf, exp_off)
      if cur is None and first_empty_off is None:
        first_empty_off = exp_off
      elif cur is not None and cur[0] == slot_id and cur[1] == p_idx:
        matched_off = exp_off
        matched_cur = cur
        break

    if matched_off is not None and matched_cur is not None:
      old_max, old_min = matched_cur[2], matched_cur[3]
      if abs(old_max - new_max) > 1e-3 or abs(old_min - new_min) > 1e-3:
        write_exp_range(dst_buf, matched_off, new_max, new_min)
        result.exp_changes.append(
          f"{rule.pedal} -> {label}: "
          f"{old_min:.0f}..{old_max:.0f} => {new_min:.0f}..{new_max:.0f}"
        )
    elif rule.mode == "merge":
      if first_empty_off is not None:
        write_exp_slot(
          dst_buf, first_empty_off, slot_id, p_idx, new_max, new_min
        )
        result.exp_changes.append(
          f"{rule.pedal} + {label}: {new_min:.0f} -> {new_max:.0f}"
        )
      else:
        warnings.append(
          f"{rule.pedal} full in {result.filename}; skipped {label}"
        )


def match_block_rules(
  patch_code: str, bank_num: int, channel: str, rules: tuple[SyncRule, ...]
) -> list[tuple[SyncRule, str, bool]]:
  """Return all (rule, source_code, is_source) matches for a preset."""
  matched: list[tuple[SyncRule, str, bool]] = []
  for rule in rules:
    src_code = resolve_source_code(rule.source, channel)
    if src_code is None:
      continue
    if patch_code in rule.exclude_patches:
      continue
    bank_match = BANK_SOURCE_RE.match(rule.source)
    is_target = (
      bank_num in rule.target_banks or patch_code in rule.target_patches
    )
    if bank_match is not None:
      src_bank = int(bank_match.group(1))
      is_src = rule.include_source and bank_num == src_bank
    else:
      is_src = rule.include_source and patch_code == src_code
    if is_target or is_src:
      matched.append((rule, src_code, patch_code == src_code))
  return matched


def run_sync(cfg: SyncConfig) -> tuple[list[PresetSyncResult], list[str]]:
  """Execute all block, CTRL, and EXP rules per preset in a single pass."""
  files = sorted(cfg.presets_dir.glob("*.prst"))
  code_index = index_presets_by_code(files)
  buf_cache: dict[str, bytearray] = {}
  results: list[PresetSyncResult] = []
  warnings: list[str] = []

  for fpath in files:
    p_match = PATCH_PREFIX_RE.match(fpath.name)
    if not p_match:
      continue
    bank_num = int(p_match.group(1))
    channel = p_match.group(2).upper()
    patch_code = f"{bank_num:02d}-{channel}"

    blk_matches = match_block_rules(patch_code, bank_num, channel, cfg.rules)

    remap_applies = (
      cfg.ctrl_remap.enabled
      and bool(cfg.ctrl_remap.moves)
      and matches_target_filter(
        patch_code,
        bank_num,
        channel,
        cfg.ctrl_remap.target_banks,
        (),
        cfg.ctrl_remap.target_patches,
        cfg.ctrl_remap.exclude_patches,
        default_all_when_empty=True,
      )
    )

    ctrl_matches: list[CtrlRule] = []
    for c_rule in cfg.ctrl_rules:
      is_src = False
      if c_rule.include_source and c_rule.source is not None:
        src_code = resolve_source_code(c_rule.source, channel)
        is_src = src_code == patch_code
      in_scope = matches_target_filter(
        patch_code,
        bank_num,
        channel,
        c_rule.target_banks,
        c_rule.target_channels,
        c_rule.target_patches,
        c_rule.exclude_patches,
      )
      if in_scope or is_src:
        ctrl_matches.append(c_rule)

    exp_matches = [
      e_rule
      for e_rule in cfg.exp_rules
      if matches_target_filter(
        patch_code,
        bank_num,
        channel,
        e_rule.target_banks,
        e_rule.target_channels,
        e_rule.target_patches,
        e_rule.exclude_patches,
      )
    ]

    if not (blk_matches or remap_applies or ctrl_matches or exp_matches):
      continue

    valid_blk = [
      item for item in blk_matches if item[1].upper() in code_index
    ]
    if not (valid_blk or remap_applies or ctrl_matches or exp_matches):
      continue

    if valid_blk:
      primary_rule = valid_blk[0][0].name
      primary_src = valid_blk[0][1]
      is_src_patch = valid_blk[0][2]
    elif remap_applies:
      primary_rule = "CTRL Layout Remap"
      primary_src = patch_code
      is_src_patch = False
    elif ctrl_matches:
      primary_rule = ctrl_matches[0].name
      primary_src = ctrl_matches[0].source or patch_code
      is_src_patch = False
    else:
      primary_rule = exp_matches[0].name
      primary_src = patch_code
      is_src_patch = False

    dst_buf = bytearray(fpath.read_bytes())
    result = PresetSyncResult(
      filename=fpath.name,
      rule_name=primary_rule,
      source_name=primary_src,
      is_source=is_src_patch,
    )

    for rule, src_code, _ in valid_blk:
      apply_block_rule(
        dst_buf,
        patch_code,
        bank_num,
        rule,
        src_code,
        code_index,
        cfg,
        buf_cache,
        warnings,
        result,
      )

    if remap_applies:
      apply_ctrl_remap(dst_buf, patch_code, cfg.ctrl_remap, cfg.locks, result)

    for c_rule in ctrl_matches:
      apply_ctrl_rule(
        dst_buf,
        patch_code,
        channel,
        c_rule,
        code_index,
        cfg,
        buf_cache,
        warnings,
        result,
      )

    for e_rule in exp_matches:
      apply_exp_rule(
        dst_buf,
        patch_code,
        channel,
        e_rule,
        code_index,
        cfg,
        buf_cache,
        warnings,
        result,
      )

    update_prst_checksum(dst_buf)
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    (cfg.output_dir / fpath.name).write_bytes(dst_buf)
    results.append(result)

  written_names = {item.filename for item in results}
  if written_names and cfg.output_dir.resolve() != cfg.presets_dir.resolve():
    for stale in cfg.output_dir.glob("*.prst"):
      if stale.name not in written_names:
        stale.unlink()
        warnings.append(f"Removed orphan preset from output_dir: {stale.name}")

  return results, warnings


def format_toml_key(key: str) -> str:
  if re.fullmatch(r"[A-Za-z0-9_-]+", key):
    return key
  return f'"{key}"'


def dump_masters_toml(presets_dir: Path, source_bank: int = 1) -> str:
  """Inspect source_bank patches and render an [overrides] TOML snippet."""
  files = sorted(presets_dir.glob("*.prst"))
  code_index = index_presets_by_code(files)
  lines = [
    "[overrides]",
    "enabled = false",
    "",
  ]

  first_code = f"{source_bank:02d}-A"
  if first_code in code_index:
    buf_a = bytearray(code_index[first_code].read_bytes())
    fx_off = find_fx_levels_offset(buf_a)
    ret_lvl, send_lvl = (
      struct.unpack("<HH", buf_a[fx_off : fx_off + 4])
      if fx_off != -1
      else (100, 95)
    )
    lines.extend([
      "[overrides.fx_loop]",
      f"send = {send_lvl}",
      f"return = {ret_lvl}",
      "",
    ])

  for ch in ("A", "B", "C", "D"):
    code = f"{source_bank:02d}-{ch}"
    fpath = code_index.get(code)
    if fpath is None:
      continue
    buf = bytearray(fpath.read_bytes())
    vol_off = find_patch_vol_offset(buf)
    p_vol = buf[vol_off] if vol_off != -1 else 50
    lines.append(f'[overrides."{code}"] # {fpath.stem}')
    lines.append(f"patch_vol = {p_vol}")

    for slot_id in (2, 3, 4, 5, 6):
      slot_name = SLOT_NAMES[slot_id]
      s_off = find_slot_offset(buf, slot_id)
      if s_off == -1:
        continue
      s_cat, s_id = read_cat_id(buf, s_off)
      p_map = get_slot_param_map(slot_id, s_cat, s_id)
      pairs: list[tuple[str, int]] = []
      if slot_id == 5 and s_cat == CAT_USER_IR:
        pairs.append(("user_ir", s_id + 1))
      for pname, pidx in p_map:
        pairs.append((pname, int(round(read_param(buf, s_off, pidx)))))
      if pairs:
        items = ", ".join(f"{format_toml_key(k)} = {v}" for k, v in pairs)
        lines.append(f"{slot_name} = {{ {items} }}")
    lines.append("")

  return "\n".join(lines)

