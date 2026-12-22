"""Tests for block sync, CTRL rules/remap, EXP rules, and Markdown chain."""

import struct
from pathlib import Path

from gp200.prst import (
  CHAIN_MAGIC,
  CTRL_MAGIC,
  EXP_MAGIC,
  MODULE_MAGIC,
  MRAP_MAGIC,
  find_all_ctrl_offsets,
  find_all_exp_offsets,
  find_exp_entries,
  find_slot_offset,
  parse_preset_bytes,
  read_cat_id,
  read_ctrl_mask,
  read_param,
  slots_to_ctrl_mask,
  update_prst_checksum,
  verify_prst_checksum,
  write_exp_slot,
)
from gp200.summary import generate_summary, render_preset_html
from gp200.sync import load_sync_config, run_sync


def build_patch(
  name: str,
  patch_vol: int = 65,
  amp_gain: float = 50.0,
  nr_cat: int = 0x0900,
  nr_id: int = 0x0001,
  cab_lowcut: float = 19.0,
  cab_highcut: float = 20001.0,
  exp_1a_slots: list[tuple[int, int, float, float]] | None = None,
  ctrl_masks: dict[int, int] | None = None,
  enabled_slots: set[int] | None = None,
) -> bytes:
  """Create a synthetic .prst buffer with chain, modules, 9 EXP, 8 CTRL."""
  buf = bytearray(32)
  buf.extend(MRAP_MAGIC)
  hdr = bytearray(56)
  struct.pack_into("<H", hdr, 10, 120)
  hdr[12] = patch_vol
  struct.pack_into("<HH", hdr, 18, 100, 95)
  raw_name = name.encode("latin-1")[:15]
  hdr[24 : 24 + len(raw_name)] = raw_name
  buf.extend(hdr)

  chain_payload = bytearray(16)
  chain_payload[2] = 0
  chain_payload[3] = 11
  chain_payload[4:15] = bytes(range(11))
  chain_payload[15] = 0
  buf.extend(CHAIN_MAGIC)
  buf.extend(chain_payload)

  active = enabled_slots if enabled_slots is not None else {3, 4, 5, 10}
  for slot_id in range(11):
    block = bytearray(MODULE_MAGIC)
    payload = bytearray(68)
    payload[0] = slot_id
    payload[1] = 1 if slot_id in active else 0
    if slot_id == 3:
      eff_cat, eff_id = 0x0700, 0x0001
      struct.pack_into("<f", payload, 8, amp_gain)
    elif slot_id == 4:
      eff_cat, eff_id = nr_cat, nr_id
      struct.pack_into("<f", payload, 8, 30.0)
    elif slot_id == 5:
      eff_cat, eff_id = 0x0A10, 0x0009
      struct.pack_into("<f", payload, 8 + 1 * 4, 50.0)
      struct.pack_into("<f", payload, 8 + 5 * 4, cab_lowcut)
      struct.pack_into("<f", payload, 8 + 6 * 4, cab_highcut)
    elif slot_id == 10:
      eff_cat, eff_id = 0x0600, 0x0003
      struct.pack_into("<f", payload, 8, 100.0)
    else:
      eff_cat, eff_id = 0x0100, 0x0001
    struct.pack_into("<HH", payload, 4, eff_id, eff_cat)
    block.extend(payload)
    buf.extend(block)

  slots_1a = exp_1a_slots if exp_1a_slots is not None else []
  for exp_id in (0x00, 0x01, 0x02, 0x10, 0x11, 0x12, 0x20, 0x21, 0x22):
    exp_block = bytearray(EXP_MAGIC)
    if exp_id < len(slots_1a):
      sid, pidx, max_v, min_v = slots_1a[exp_id]
      exp_block.extend(bytes([exp_id, sid, pidx, 0]))
      exp_block.extend(struct.pack("<ff", max_v, min_v))
    else:
      exp_block.extend(bytes([exp_id, 0xFF, 0xFF, 0]))
      exp_block.extend(struct.pack("<ff", 0.0, 0.0))
    buf.extend(exp_block)

  masks = ctrl_masks if ctrl_masks is not None else {}
  for ctrl_id in range(8):
    ctrl_block = bytearray(CTRL_MAGIC)
    ctrl_block.extend(bytes([ctrl_id, 0, 0, 0]))
    ctrl_block.extend(struct.pack("<HH", masks.get(ctrl_id + 1, 0), 0))
    buf.extend(ctrl_block)

  buf.extend(b"\x00\x00")
  update_prst_checksum(buf)
  return bytes(buf)


def test_sync_propagates_amp_exp_and_respects_locks(tmp_path: Path) -> None:
  src_dir = tmp_path / "presets"
  out_dir = tmp_path / "updated"
  src_dir.mkdir()

  (src_dir / "01-A Master.prst").write_bytes(
    build_patch("Master", patch_vol=70, amp_gain=42.0)
  )
  (src_dir / "01-B MasterB.prst").write_bytes(
    build_patch("MasterB", patch_vol=68, amp_gain=55.0)
  )
  (src_dir / "02-A Target.prst").write_bytes(
    build_patch(
      "Target",
      patch_vol=50,
      amp_gain=80.0,
      exp_1a_slots=[(3, 0, 80.0, 10.0)],
    )
  )
  (src_dir / "03-B Swell.prst").write_bytes(
    build_patch(
      "Swell",
      patch_vol=50,
      amp_gain=80.0,
      nr_cat=0x0400,
      nr_id=0x002D,
      exp_1a_slots=[(3, 0, 80.0, 10.0)],
    )
  )

  cfg_file = tmp_path / "config.toml"
  cfg_file.write_text(
    f"""
[paths]
presets_dir = "{src_dir}"
output_dir = "{out_dir}"

[[rules]]
name = "Test Main"
source = "bank:01"
target_banks = [2, 3]
blocks = ["AMP", "NR"]
patch_vol = true
fx_loop = true
include_source = true
""",
    encoding="utf-8",
  )

  cfg = load_sync_config(config_path=cfg_file)
  results, warnings = run_sync(cfg)
  assert not warnings
  assert len(results) == 4

  target_bytes = (out_dir / "02-A Target.prst").read_bytes()
  assert verify_prst_checksum(target_bytes)
  amp_off = find_slot_offset(target_bytes, 3)
  assert read_param(target_bytes, amp_off, 0) == 42.0
  exps = find_exp_entries(target_bytes)
  assert exps[0].max_val == 42.0
  assert exps[0].min_val == 10.0

  swell_bytes = (out_dir / "03-B Swell.prst").read_bytes()
  assert verify_prst_checksum(swell_bytes)
  swell_amp_off = find_slot_offset(swell_bytes, 3)
  assert read_param(swell_bytes, swell_amp_off, 0) == 55.0
  nr_off = find_slot_offset(swell_bytes, 4)
  assert read_cat_id(swell_bytes, nr_off) == (0x0400, 0x002D)


def test_ctrl_remap_rotates_slots_preserving_scenes(tmp_path: Path) -> None:
  src_dir = tmp_path / "presets"
  out_dir = tmp_path / "updated"
  src_dir.mkdir()

  scene_mask = slots_to_ctrl_mask(["PRE", "MOD", "DLY", "RVB"])
  eq_vol_mask = slots_to_ctrl_mask(["EQ", "VOL"])
  rvb_mask = slots_to_ctrl_mask(["RVB"])
  dst_mask = slots_to_ctrl_mask(["DST"])

  (src_dir / "05-A Scene.prst").write_bytes(
    build_patch(
      "Scene",
      ctrl_masks={
        1: eq_vol_mask,
        2: dst_mask,
        5: scene_mask,
        6: rvb_mask,
      },
    )
  )

  cfg_file = tmp_path / "config.toml"
  cfg_file.write_text(
    f"""
[paths]
presets_dir = "{src_dir}"
output_dir = "{out_dir}"

[ctrl_remap]
enabled = true
moves = ["5 -> 1", "1 -> 6", "6 -> 5"]
""",
    encoding="utf-8",
  )

  cfg = load_sync_config(config_path=cfg_file)
  results, warnings = run_sync(cfg)
  assert not warnings
  assert len(results) == 1

  out_bytes = (out_dir / "05-A Scene.prst").read_bytes()
  assert verify_prst_checksum(out_bytes)
  offs = find_all_ctrl_offsets(out_bytes)
  assert read_ctrl_mask(out_bytes, offs[1]) == scene_mask
  assert read_ctrl_mask(out_bytes, offs[2]) == dst_mask
  assert read_ctrl_mask(out_bytes, offs[5]) == rvb_mask
  assert read_ctrl_mask(out_bytes, offs[6]) == eq_vol_mask


def test_ctrl_rules_and_locks(tmp_path: Path) -> None:
  src_dir = tmp_path / "presets"
  out_dir = tmp_path / "updated"
  src_dir.mkdir()

  pre_wah = slots_to_ctrl_mask(["PRE", "WAH"])
  (src_dir / "01-A Clean.prst").write_bytes(build_patch("Clean"))
  (src_dir / "04-C Lead.prst").write_bytes(
    build_patch("Lead", ctrl_masks={1: pre_wah})
  )

  cfg_file = tmp_path / "config.toml"
  cfg_file.write_text(
    f"""
[paths]
presets_dir = "{src_dir}"
output_dir = "{out_dir}"

[[ctrl_rules]]
name = "Channels A/B"
target_banks = [1, 4]
target_channels = ["A", "B"]
assignments = {{ "1" = ["PRE"], "3" = ["DLY"], "5" = ["RVB"] }}

[[ctrl_rules]]
name = "Channels C/D"
target_banks = [1, 4]
target_channels = ["C", "D"]
assignments = {{ "1" = ["PRE"], "3" = ["DLY", "RVB"], "5" = ["NR"] }}

[ctrl_locks]
"04-C" = [1]
""",
    encoding="utf-8",
  )

  cfg = load_sync_config(config_path=cfg_file)
  results, warnings = run_sync(cfg)
  assert not warnings
  assert len(results) == 2

  clean_bytes = (out_dir / "01-A Clean.prst").read_bytes()
  c_offs = find_all_ctrl_offsets(clean_bytes)
  assert read_ctrl_mask(clean_bytes, c_offs[3]) == slots_to_ctrl_mask(["DLY"])
  assert read_ctrl_mask(clean_bytes, c_offs[5]) == slots_to_ctrl_mask(["RVB"])

  lead_bytes = (out_dir / "04-C Lead.prst").read_bytes()
  l_offs = find_all_ctrl_offsets(lead_bytes)
  assert read_ctrl_mask(lead_bytes, l_offs[1]) == pre_wah
  assert read_ctrl_mask(lead_bytes, l_offs[3]) == slots_to_ctrl_mask([
    "DLY",
    "RVB",
  ])
  assert read_ctrl_mask(lead_bytes, l_offs[5]) == slots_to_ctrl_mask(["NR"])


def test_exp_rules_standardize_and_fill_empty_slots(tmp_path: Path) -> None:
  src_dir = tmp_path / "presets"
  out_dir = tmp_path / "updated"
  src_dir.mkdir()

  # Preset only has VOL.Vol mapped (min=30, max=100); CAB filters missing
  (src_dir / "01-D Solo.prst").write_bytes(
    build_patch(
      "Solo",
      cab_lowcut=25.0,
      cab_highcut=18000.0,
      exp_1a_slots=[(10, 0, 100.0, 30.0)],
    )
  )

  cfg_file = tmp_path / "config.toml"
  cfg_file.write_text(
    f"""
[paths]
presets_dir = "{src_dir}"
output_dir = "{out_dir}"

[[exp_rules]]
name = "EXP 1A Standard"
pedal = "EXP 1A"
mode = "merge"
target_banks = [1]

[[exp_rules.targets]]
block = "VOL"
param = "Vol"
min = 55.0
max = 100.0

[[exp_rules.targets]]
block = "CAB"
param = "LowCut"
min = 170.0
max = "master"

[[exp_rules.targets]]
block = "CAB"
param = "HighCut"
min = 4500.0
max = "master"
""",
    encoding="utf-8",
  )

  cfg = load_sync_config(config_path=cfg_file)
  results, warnings = run_sync(cfg)
  assert not warnings
  assert len(results) == 1

  out_bytes = (out_dir / "01-D Solo.prst").read_bytes()
  assert verify_prst_checksum(out_bytes)
  exps = {
    (e.slot_id, e.param_idx): (e.min_val, e.max_val)
    for e in find_exp_entries(out_bytes)
  }
  assert exps[(10, 0)] == (55.0, 100.0)
  assert exps[(5, 5)] == (170.0, 25.0)
  assert exps[(5, 6)] == (4500.0, 18000.0)


def test_fixed_eq_block_applies_and_protects_special_eq(tmp_path: Path) -> None:
  src_dir = tmp_path / "presets"
  out_dir = tmp_path / "updated"
  src_dir.mkdir()

  # 01-A has Guitar EQ 1 (0x0100, 0x0035); 05-A has Hyper EQ (0x0100, 0x0043)
  base_a = bytearray(build_patch("Clean", enabled_slots={3, 5}))
  eq_off_a = find_slot_offset(base_a, 6)
  struct.pack_into("<HH", base_a, eq_off_a + 4, 0x0035, 0x0100)
  update_prst_checksum(base_a)
  (src_dir / "01-A Clean.prst").write_bytes(base_a)

  base_5a = bytearray(build_patch("Viola", enabled_slots={3, 5, 6}))
  eq_off_5a = find_slot_offset(base_5a, 6)
  struct.pack_into("<HH", base_5a, eq_off_5a + 4, 0x0043, 0x0100)
  update_prst_checksum(base_5a)
  (src_dir / "05-A Viola.prst").write_bytes(base_5a)

  cfg_file = tmp_path / "config.toml"
  cfg_file.write_text(
    f"""
[paths]
presets_dir = "{src_dir}"
output_dir = "{out_dir}"

[[rules]]
name = "Fixed EQ Test"
source = "01-A"
target_banks = [5]
blocks = ["EQ"]
block_sources = {{ EQ = "config" }}
patch_vol = false
fx_loop = false
include_source = true

[fixed_blocks.EQ]
enabled = true
model = "Guitar EQ 1"
"125Hz" = -6
"400Hz" = -1
"800Hz" = 2
"1.6kHz" = -1
"4kHz" = -5
Vol = 75
""",
    encoding="utf-8",
  )

  cfg = load_sync_config(config_path=cfg_file)
  results, warnings = run_sync(cfg)
  assert not warnings
  assert len(results) == 2

  out_a = (out_dir / "01-A Clean.prst").read_bytes()
  assert verify_prst_checksum(out_a)
  eq_a = find_slot_offset(out_a, 6)
  assert out_a[eq_a + 1] == 0  # OFF state preserved
  assert read_param(out_a, eq_a, 0) == -6.0
  assert read_param(out_a, eq_a, 2) == 2.0
  assert read_param(out_a, eq_a, 5) == 75.0

  out_5a = (out_dir / "05-A Viola.prst").read_bytes()
  eq_5a = find_slot_offset(out_5a, 6)
  assert read_cat_id(out_5a, eq_5a) == (0x0100, 0x0043)


def test_flash_dump_roundtrip_to_prst() -> None:
  from gp200.upload import build_prst_from_flash, build_upload_image

  # Build a valid 1224-byte .prst using standard envelope + synthetic payload
  payload = bytearray(1168)
  payload[4] = 28  # slot 08-A
  struct.pack_into("<H", payload, 6, 115)  # BPM
  payload[8] = 62  # Patch Vol
  payload[20:28] = b"Limpinho"
  flash_dump = bytes([0, 0, 4, 0, 1, 0, 28, 0]) + bytes(payload)

  prst_bytes = build_prst_from_flash(flash_dump)
  assert len(prst_bytes) == 1224
  assert verify_prst_checksum(prst_bytes)

  parsed = parse_preset_bytes(prst_bytes)
  assert parsed.name == "Limpinho"
  assert parsed.bpm == 115
  assert parsed.patch_vol == 62

  image = build_upload_image(prst_bytes, slot=28)
  assert len(image) == 1184
  assert image[6] == 28
  assert image[20] == 28

def test_exp_resting_priority_and_cab_sync(tmp_path: Path) -> None:
  src_dir = tmp_path / "presets"
  out_dir = tmp_path / "updated"
  src_dir.mkdir()

  # Master 01-B: raw CAB=(200, 4000) but EXP 1A MAX=(50, 7000);
  # AMP Gain raw=30, EXP 2 MIN=45, EXP 1B MAX=80 -> priority 2 beats 1B.
  master = bytearray(
    build_patch(
      "MasterB",
      amp_gain=30.0,
      cab_lowcut=200.0,
      cab_highcut=4000.0,
      exp_1a_slots=[(5, 5, 50.0, 200.0), (5, 6, 7000.0, 4000.0)],
    )
  )
  m_exp = find_all_exp_offsets(master)
  write_exp_slot(master, m_exp[0x20], 3, 0, 75.0, 45.0)
  write_exp_slot(master, m_exp[0x10], 3, 0, 80.0, 10.0)
  update_prst_checksum(master)
  (src_dir / "01-B MasterB.prst").write_bytes(master)

  # Target 02-B: no CAB EXP, already at (50, 7000); should NOT revert to 200.
  (src_dir / "02-B TargetB.prst").write_bytes(
    build_patch(
      "TargetB", amp_gain=20.0, cab_lowcut=50.0, cab_highcut=7000.0
    )
  )

  # Target 03-B: has CAB EXP with custom MIN (180, 4500); only MAX updates.
  (src_dir / "03-B Target3B.prst").write_bytes(
    build_patch(
      "Target3B",
      amp_gain=20.0,
      cab_lowcut=200.0,
      cab_highcut=4000.0,
      exp_1a_slots=[(5, 5, 90.0, 180.0), (5, 6, 9000.0, 4500.0)],
    )
  )

  cfg_file = tmp_path / "config.toml"
  cfg_file.write_text(
    f"""
[paths]
presets_dir = "{src_dir}"
output_dir = "{out_dir}"

[[rules]]
name = "Resting Priority Test"
source = "bank:01"
target_banks = [2, 3]
blocks = ["AMP", "CAB"]
patch_vol = false
fx_loop = false
include_source = true

[exp]
toe_side = ["EXP 1A"]
heel_side = ["EXP 2"]
ignore = ["EXP 1B", "EXP 2"]
""",
    encoding="utf-8",
  )

  cfg = load_sync_config(config_path=cfg_file)
  results, warnings = run_sync(cfg)
  assert not warnings
  assert len(results) == 3

  out_2b = (out_dir / "02-B TargetB.prst").read_bytes()
  assert read_param(out_2b, find_slot_offset(out_2b, 3), 0) == 45.0
  assert read_param(out_2b, find_slot_offset(out_2b, 5), 5) == 50.0
  assert read_param(out_2b, find_slot_offset(out_2b, 5), 6) == 7000.0

  out_3b = (out_dir / "03-B Target3B.prst").read_bytes()
  exps_3b = {
    (e.slot_id, e.param_idx): (e.min_val, e.max_val)
    for e in find_exp_entries(out_3b)
  }
  assert exps_3b[(5, 5)] == (180.0, 50.0)
  assert exps_3b[(5, 6)] == (4500.0, 7000.0)


def test_summary_html_renders_active_headers_ctrls_and_exp() -> None:
  raw = build_patch(
    "Visual",
    enabled_slots={3, 5},
    ctrl_masks={1: slots_to_ctrl_mask(["DLY", "RVB"])},
    exp_1a_slots=[(10, 0, 100.0, 60.0)],
  )
  preset = parse_preset_bytes(raw)
  html = render_preset_html(preset, anchor_id="p01-visual")
  assert 'id="p01-visual"' in html
  assert '<th class="th-on">AMP</th>' in html
  assert '<th class="th-off">WAH</th>' in html
  assert "<th>1</th>" in html
  assert '<div class="ctrl-slot">DLY</div>' in html
  assert '<div class="ctrl-slot">RVB</div>' in html
  assert "exp-card exp-1a" in html
  assert 'href="#top"' in html


def test_generate_summary_all_formats(tmp_path: Path) -> None:
  src_dir = tmp_path / "presets"
  src_dir.mkdir()
  (src_dir / "01-A Clean.prst").write_bytes(build_patch("Clean"))

  written = generate_summary(
    src_dir, src_dir / "presets_summary.html", formats=("html", "txt")
  )
  assert len(written) == 2
  html_text = (src_dir / "presets_summary.html").read_text(encoding="utf-8")
  assert "<!doctype html>" in html_text
  assert 'class="toc"' in html_text
  assert "01-A Clean" in (src_dir / "presets_summary.txt").read_text(
    encoding="utf-8"
  )


def test_upload_skip_list_and_clear_patch(tmp_path: Path) -> None:
  from gp200.upload import build_clear_prst, collect_upload_jobs

  src_dir = tmp_path / "presets"
  src_dir.mkdir()
  (src_dir / "01-A Clean.prst").write_bytes(build_patch("Clean"))
  (src_dir / "04-D Tricky.prst").write_bytes(build_patch("Tricky"))

  jobs = collect_upload_jobs(
    src_dir,
    upload_all=True,
    target_slot="08-A",
    skip_upload=frozenset({"04-D"}),
  )
  assert len(jobs) == 1
  assert jobs[0][1].name == "01-A Clean.prst"

  raw_1224 = bytearray(build_patch("Template"))
  if len(raw_1224) < 1224:
    raw_1224.extend(b"\x00" * (1224 - len(raw_1224)))
  update_prst_checksum(raw_1224)
  (src_dir / "01-A Clean.prst").write_bytes(raw_1224)

  cleared = build_clear_prst((src_dir,))
  assert len(cleared) == 1224
  assert verify_prst_checksum(cleared)
  assert parse_preset_bytes(cleared).name == "It's GP-200"
  assert not find_exp_entries(cleared)

def test_midi_config_backup_dir_and_upload_flags(
  tmp_path: Path, capsys
) -> None:
  from gp200.cli import build_parser
  from gp200.upload import load_midi_config

  out_dir = tmp_path / "updated"
  out_dir.mkdir()
  raw_1224 = bytearray(build_patch("Clean"))
  if len(raw_1224) < 1224:
    raw_1224.extend(b"\x00" * (1224 - len(raw_1224)))
  update_prst_checksum(raw_1224)
  (out_dir / "01-A Clean.prst").write_bytes(raw_1224)
  bkp_dir = tmp_path / "backups"

  cfg_file = tmp_path / "config.toml"
  cfg_file.write_text(
    f'[paths]\npresets_dir = "{out_dir}"\n'
    f'output_dir = "{out_dir}"\nbackup_dir = "{bkp_dir}"\n',
    encoding="utf-8",
  )

  cfg = load_midi_config(config_path=cfg_file)
  assert cfg.backup_dir == bkp_dir

  parser = build_parser()
  args = parser.parse_args(
    [
      "upload",
      "--config",
      str(cfg_file),
      "--all",
      "--backup",
      "--clear",
      "--dry-run",
    ]
  )
  assert args.func(args) == 0
  stdout = capsys.readouterr().out
  assert "(with backup + clear)" in stdout


def test_sync_fx_loop_pos_preserves_custom_chain_order(tmp_path: Path) -> None:
  src_dir = tmp_path / "presets"
  out_dir = tmp_path / "updated"
  src_dir.mkdir()

  # Master 01-A: Send=11, Return=11, Series mode
  master = bytearray(build_patch("Master"))
  m_ch = master.find(CHAIN_MAGIC)
  master[m_ch + 6] = 11
  master[m_ch + 7] = 11
  master[m_ch + 19] = 1
  m_mrap = master.find(MRAP_MAGIC)
  struct.pack_into("<H", master, m_mrap + 26, 1)
  update_prst_checksum(master)
  (src_dir / "01-A Master.prst").write_bytes(master)

  # Target 06-A: Send=0, Return=8, Parallel mode, custom reversed slot order
  custom_order = tuple(reversed(range(11)))
  target = bytearray(build_patch("Target"))
  t_ch = target.find(CHAIN_MAGIC)
  target[t_ch + 6] = 0
  target[t_ch + 7] = 8
  target[t_ch + 8 : t_ch + 19] = bytes(custom_order)
  target[t_ch + 19] = 0
  update_prst_checksum(target)
  (src_dir / "06-A Target.prst").write_bytes(target)

  cfg_file = tmp_path / "config.toml"
  cfg_file.write_text(
    f"""
[paths]
presets_dir = "{src_dir}"
output_dir = "{out_dir}"

[[rules]]
name = "FX Loop Position"
source = "bank:01"
target_banks = [6]
blocks = []
patch_vol = false
fx_loop = false
fx_loop_pos = true
include_source = false
""",
    encoding="utf-8",
  )

  cfg = load_sync_config(config_path=cfg_file)
  results, warnings = run_sync(cfg)
  assert not warnings
  assert len(results) == 1
  assert "Pos (0,8) -> (11,11)" in (results[0].fx_change or "")
  assert "Mode Parallel -> Series" in (results[0].fx_change or "")

  out_bytes = (out_dir / "06-A Target.prst").read_bytes()
  assert verify_prst_checksum(out_bytes)
  parsed = parse_preset_bytes(out_bytes)
  assert parsed.chain is not None
  assert parsed.chain.send_pos == 11
  assert parsed.chain.ret_pos == 11
  assert parsed.chain.fx_series is True
  assert parsed.chain.slot_order == custom_order


def test_upload_rejects_missing_preset_and_wrong_size(tmp_path: Path) -> None:
  import pytest

  from gp200.upload import build_upload_image, collect_upload_jobs

  src_dir = tmp_path / "presets"
  src_dir.mkdir()
  (src_dir / "01-A Clean.prst").write_bytes(build_patch("Clean"))

  with pytest.raises(ValueError, match="not found"):
    collect_upload_jobs(
      src_dir,
      upload_all=False,
      target_slot="08-A",
      source_code="09-D",
    )

  with pytest.raises(ValueError, match="expected 1224"):
    build_upload_image(build_patch("Clean"), slot=0)
