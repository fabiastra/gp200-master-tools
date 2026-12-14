"""Multi-format summary generator (HTML and TXT) for GP-200 presets."""

import re
from datetime import datetime
from html import escape
from pathlib import Path

from gp200.effects import (
  SLOT_NAMES,
  format_sync_value,
  get_effect_name,
  get_explicit_param_map,
  get_param_name,
  is_valid_param_float,
)
from gp200.prst import PresetData, parse_preset_file

SEND_ICON = "⤴️"
RETURN_ICON = "⤵️"
SUPPORTED_FORMATS = ("html", "txt")
PRESET_CODE_RE = re.compile(r"^(\d{2}-[A-Da-d])\s+(.+)$")
EXP_PEDAL_CLASSES: dict[str, str] = {
  "EXP 1A": "exp-1a",
  "EXP 1B": "exp-1b",
  "EXP 2": "exp-2",
}
TOGGLE_PARAMS: frozenset[str] = frozenset({"Activate", "Sync", "Trail"})


def format_toggle_value(raw_val: float) -> str:
  """Convert a 0/1 toggle parameter into OFF/ON."""
  return "ON" if int(round(raw_val)) >= 1 else "OFF"


def format_number(val: float) -> str:
  """Format integer-like floats without decimals and trim trailing zeros."""
  if abs(val - round(val)) < 1e-3:
    return str(int(round(val)))
  return f"{val:.2f}".rstrip("0").rstrip(".")


def format_display_path(path: Path) -> str:
  """Render a resolved path using '~' when inside the user's home."""
  resolved = path.resolve()
  try:
    return f"~/{resolved.relative_to(Path.home()).as_posix()}"
  except ValueError:
    return resolved.as_posix()


def _make_anchor_id(index: int, stem: str) -> str:
  """Build a deterministic HTML anchor ID for a preset card."""
  slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
  return f"p{index:02d}-{slug}" if slug else f"p{index:02d}"


def _split_preset_label(stem: str) -> tuple[str, str]:
  """Split '01-A Limpinho' into ('01-A', 'Limpinho'), or ('', stem)."""
  match = PRESET_CODE_RE.match(stem.strip())
  if match:
    return match.group(1).upper(), match.group(2).strip()
  return "", stem


def extract_module_params(
  eff_cat: int,
  eff_id: int,
  raw_params: tuple[float, ...],
) -> tuple[list[tuple[str, str]], bool]:
  """Return (named_params, sync_on) matching the clean GP-200 display layout."""
  param_map = get_explicit_param_map(eff_cat, eff_id)
  items: list[tuple[str, int | float]] = []

  if param_map is not None:
    for label, idx in param_map:
      if 0 <= idx < len(raw_params) and is_valid_param_float(raw_params[idx]):
        val = raw_params[idx]
        items.append((
          label,
          int(round(val)) if abs(val - round(val)) < 1e-3 else val,
        ))
  else:
    for idx, val in enumerate(raw_params):
      if is_valid_param_float(val):
        items.append((
          f"P{idx + 1}",
          int(round(val)) if abs(val - round(val)) < 1e-3 else val,
        ))
    while len(items) > 1 and items[-1][1] == 0:
      items.pop()

  sync_on = any(lbl == "Sync" and v == 1 for lbl, v in items)
  formatted: list[tuple[str, str]] = []
  for lbl, val in items:
    if lbl in TOGGLE_PARAMS:
      formatted.append((lbl, format_toggle_value(val)))
    elif sync_on and lbl in ("Time", "Rate") and isinstance(val, int):
      formatted.append((lbl, format_sync_value(val)))
    elif isinstance(val, int):
      formatted.append((lbl, str(val)))
    else:
      formatted.append((lbl, format_number(val)))

  return formatted, sync_on


def _collect_preset_view(preset: PresetData) -> dict:
  """Build a format-agnostic view dictionary for one parsed preset."""
  stem = preset.path.stem if preset.path is not None else preset.name
  order = (
    list(preset.chain.slot_order)
    if preset.chain is not None
    else sorted(preset.modules.keys())
  )
  s_pos = preset.chain.send_pos if preset.chain is not None else -1
  r_pos = preset.chain.ret_pos if preset.chain is not None else -1
  fx_mode = (
    ("Series" if preset.chain.fx_series else "Parallel")
    if preset.chain is not None
    else None
  )

  chain_tokens: list[dict] = []
  for idx in range(len(order) + 1):
    if s_pos == idx:
      chain_tokens.append({"kind": "send", "label": SEND_ICON})
    if r_pos == idx:
      chain_tokens.append({"kind": "return", "label": RETURN_ICON})
    if idx < len(order):
      mod = preset.modules.get(order[idx])
      if mod is not None:
        chain_tokens.append({
          "kind": "module",
          "label": (
            mod.slot_name.upper() if mod.enabled else mod.slot_name.lower()
          ),
          "enabled": mod.enabled,
        })

  ordered_mods: list[dict] = []
  sync_by_slot: dict[int, bool] = {}
  for slot_id in order:
    mod = preset.modules.get(slot_id)
    if mod is None:
      continue
    params, sync_on = extract_module_params(
      mod.eff_cat, mod.eff_id, mod.raw_params
    )
    sync_by_slot[slot_id] = sync_on
    ordered_mods.append({
      "block": mod.slot_name,
      "model": get_effect_name(mod.eff_cat, mod.eff_id),
      "enabled": mod.enabled,
      "params": params,
    })

  ctrls: list[tuple[str, str]] = []
  ctrl_items: list[tuple[int, list[str]]] = []
  for ctrl in preset.ctrl_assignments:
    slot_labels = [SLOT_NAMES.get(sid, f"S{sid:02d}") for sid in ctrl.slot_ids]
    ctrls.append((f"CTRL {ctrl.ctrl_num}", " + ".join(slot_labels)))
    ctrl_items.append((ctrl.ctrl_num, slot_labels))

  exp_grouped: dict[str, list[tuple[str, str, str]]] = {
    "EXP 1A": [],
    "EXP 1B": [],
    "EXP 2": [],
  }
  exp_items: dict[str, list[tuple[str, str, str, str]]] = {
    "EXP 1A": [],
    "EXP 1B": [],
    "EXP 2": [],
  }
  for exp in preset.exp_mappings:
    mod = preset.modules.get(exp.slot_id)
    if mod is not None:
      p_label = get_param_name(
        mod.eff_cat, mod.eff_id, exp.param_idx, exp.slot_id
      )
    else:
      p_label = f"P{exp.param_idx + 1}"

    if p_label in TOGGLE_PARAMS:
      min_out = format_toggle_value(exp.min_val)
      max_out = format_toggle_value(exp.max_val)
    elif sync_by_slot.get(exp.slot_id) and p_label in ("Time", "Rate"):
      min_out = format_sync_value(exp.min_val)
      max_out = format_sync_value(exp.max_val)
    else:
      min_out = format_number(exp.min_val)
      max_out = format_number(exp.max_val)

    exp_grouped.setdefault(exp.exp_label, []).append(
      (exp.slot_name, p_label, f"{min_out} → {max_out}")
    )
    exp_items.setdefault(exp.exp_label, []).append(
      (exp.slot_name, p_label, min_out, max_out)
    )

  return {
    "stem": stem,
    "patch_vol": preset.patch_vol,
    "bpm": preset.bpm,
    "fx_mode": fx_mode,
    "fx_send": preset.fx_send,
    "fx_return": preset.fx_return,
    "chain_tokens": chain_tokens,
    "modules": ordered_mods,
    "ctrls": ctrls,
    "ctrl_items": ctrl_items,
    "exp": exp_grouped,
    "exp_items": exp_items,
    "author": preset.author,
  }


def render_preset_txt(preset: PresetData) -> str:
  """Render one preset in a vertical plain-text layout for mobile/terminal."""
  v = _collect_preset_view(preset)
  chain_parts: list[str] = []
  for tok in v["chain_tokens"]:
    if tok["kind"] == "send":
      chain_parts.append("[SEND]")
    elif tok["kind"] == "return":
      chain_parts.append("[RET]")
    else:
      chain_parts.append(tok["label"])
  chain_str = " -> ".join(chain_parts)

  lines: list[str] = [
    "=" * 72,
    f" {v['stem']}",
    "=" * 72,
    f"Patch Vol: {v['patch_vol']}  |  BPM: {v['bpm']}",
  ]
  if v["fx_mode"] is not None:
    lines.append(
      f"FX Loop  : {v['fx_mode']} "
      f"(Send: {v['fx_send']} / Return: {v['fx_return']})"
    )
  lines.append(f"Chain    : {chain_str}")
  lines.append("-" * 72)

  for m in v["modules"]:
    state = "ON " if m["enabled"] else "off"
    params_str = ", ".join(f"{lbl}={val}" for lbl, val in m["params"])
    base = f"  [{state}] {m['block']:<3} | {m['model']}"
    if params_str:
      lines.append(f"{base:<30} -> {params_str}")
    else:
      lines.append(base)

  if v["ctrl_items"]:
    lines.append("-" * 72)
    col_w = 7
    header = "".join(f"{num:<{col_w}}" for num, _ in v["ctrl_items"]).rstrip()
    lines.append(f"CTRLs    :  {header}")
    max_slots = max(len(slots) for _, slots in v["ctrl_items"])
    for row_idx in range(max_slots):
      row_cells = "".join(
        f"{(slots[row_idx] if row_idx < len(slots) else ''):<{col_w}}"
        for _, slots in v["ctrl_items"]
      ).rstrip()
      lines.append(f"{' ' * 12}{row_cells}")

  exp_grouped = v["exp"]
  if any(exp_grouped.values()):
    lines.append("-" * 72)
    lines.append("EXPs     :")
    for pedal in ("EXP 1A", "EXP 1B", "EXP 2"):
      items = exp_grouped.get(pedal, [])
      if not items:
        continue
      formatted_items = ", ".join(
        f"{slot_n}.{p_lbl} ({rng.replace('→', '->')})"
        for slot_n, p_lbl, rng in items
      )
      lines.append(f"  {pedal:<6} : {formatted_items}")

  if v["author"]:
    lines.append(f"Author   : {v['author']}")

  lines.append("")
  return "\n".join(lines)


def _render_toc_html(entries: list[tuple[str, str]]) -> str:
  """Render clickable Table of Contents links at the top of the HTML page."""
  links: list[str] = []
  for anchor_id, stem in entries:
    code, title = _split_preset_label(stem)
    if code:
      label = (
        f'<span class="toc-code">{escape(code)}</span>'
        f'<span class="toc-name">{escape(title)}</span>'
      )
    else:
      label = f'<span class="toc-name">{escape(title)}</span>'
    links.append(
      f'<a class="toc-item" href="#{escape(anchor_id)}">{label}</a>'
    )
  return (
    '<nav class="toc" aria-label="Table of Contents">'
    '<div class="toc-title">Presets</div>'
    f'<div class="toc-grid">{"".join(links)}</div>'
    "</nav>"
  )


def render_preset_html(
  preset: PresetData, anchor_id: str | None = None
) -> str:
  """Render one preset as a self-contained HTML card."""
  v = _collect_preset_view(preset)

  chain_parts: list[str] = []
  for tok in v["chain_tokens"]:
    if tok["kind"] in ("send", "return"):
      chain_parts.append(f'<span class="fx-io">{escape(tok["label"])}</span>')
    elif tok["enabled"]:
      chain_parts.append(
        f'<span class="chip chip-on">{escape(tok["label"])}</span>'
      )
    else:
      chain_parts.append(
        f'<span class="chip chip-off">{escape(tok["label"])}</span>'
      )
  chain_html = '<span class="arrow">→</span>'.join(chain_parts)

  fx_html = ""
  if v["fx_mode"] is not None:
    fx_html = (
      f"<span><strong>FX Loop:</strong> {escape(v['fx_mode'])}</span>"
      f"<span><strong>Send {SEND_ICON}:</strong> {v['fx_send']}</span>"
      f"<span><strong>Return {RETURN_ICON}:</strong> {v['fx_return']}</span>"
    )

  mods = v["modules"]
  th_html = "".join(
    f'<th class="{"th-on" if m["enabled"] else "th-off"}">'
    f"{escape(m['block'])}</th>"
    for m in mods
  )
  model_cells = "".join(
    f'<td class="{"on" if m["enabled"] else "off"}">'
    f"{escape(m['model'])}</td>"
    for m in mods
  )
  status_cells = "".join(
    f'<td class="{"badge-on" if m["enabled"] else "badge-off"}">'
    f"{'ON' if m['enabled'] else 'OFF'}</td>"
    for m in mods
  )

  max_params = max((len(m["params"]) for m in mods), default=0)
  param_rows: list[str] = []
  for row_idx in range(max_params):
    cells: list[str] = []
    for m in mods:
      cls = "on" if m["enabled"] else "off"
      if row_idx < len(m["params"]):
        lbl, val = m["params"][row_idx]
        cells.append(
          f'<td class="{cls}"><div class="p-lbl">{escape(lbl)}</div>'
          f'<div class="p-val">{escape(val)}</div></td>'
        )
      else:
        cells.append(f'<td class="{cls}"></td>')
    param_rows.append(f"<tr>{''.join(cells)}</tr>")

  ctrl_html = ""
  if v["ctrl_items"]:
    c_th = "".join(f"<th>{num}</th>" for num, _ in v["ctrl_items"])
    c_td = "".join(
      "<td>"
      + "".join(
        f'<div class="ctrl-slot">{escape(slot)}</div>' for slot in slots
      )
      + "</td>"
      for _, slots in v["ctrl_items"]
    )
    ctrl_html = (
      '<div class="sub-block ctrl-block"><h3>CTRLs</h3>'
      '<table class="compact ctrl-table">'
      f"<thead><tr>{c_th}</tr></thead>"
      f"<tbody><tr>{c_td}</tr></tbody></table></div>"
    )

  exp_html = ""
  exp_items = v["exp_items"]
  if any(exp_items.values()):
    pedal_cards: list[str] = []
    for pedal in ("EXP 1A", "EXP 1B", "EXP 2"):
      items = exp_items.get(pedal, [])
      if not items:
        continue
      p_cls = EXP_PEDAL_CLASSES.get(pedal, "exp-1a")
      rows_html: list[str] = []
      for slot_n, p_lbl, min_v, max_v in items:
        rows_html.append(
          '<div class="exp-row">'
          '<span class="exp-target">'
          f'<span class="exp-blk">{escape(slot_n)}</span>'
          f'<span class="exp-param">{escape(p_lbl)}</span>'
          "</span>"
          '<span class="exp-range mono">'
          f"{escape(min_v)}"
          '<span class="exp-arrow">→</span>'
          f"{escape(max_v)}"
          "</span></div>"
        )
      pedal_cards.append(
        f'<div class="exp-card {p_cls}">'
        f'<div class="exp-head">{escape(pedal)}</div>'
        f'<div class="exp-body">{"".join(rows_html)}</div>'
        "</div>"
      )
    exp_html = (
      '<div class="sub-block exp-block"><h3>Expression Pedals</h3>'
      f'<div class="exp-grid">{"".join(pedal_cards)}</div></div>'
    )

  author_html = (
    f'<span class="author">Author: {escape(v["author"])}</span>'
    if v["author"]
    else "<span></span>"
  )
  id_attr = f' id="{escape(anchor_id)}"' if anchor_id else ""
  footer_html = (
    '<div class="card-foot">'
    f"{author_html}"
    '<a class="back-top" href="#top">↑ Top</a>'
    "</div>"
  )

  return (
    f'<section class="preset-card"{id_attr}>'
    f"<h2>{escape(v['stem'])}</h2>"
    '<div class="meta">'
    f"<span><strong>Patch Vol:</strong> {v['patch_vol']}</span>"
    f"<span><strong>BPM:</strong> {v['bpm']}</span>"
    f"{fx_html}"
    "</div>"
    f'<div class="chain"><strong>Chain:</strong> {chain_html}</div>'
    '<div class="table-wrap"><table class="chain-table">'
    f"<thead><tr>{th_html}</tr></thead>"
    "<tbody>"
    f'<tr class="model-row">{model_cells}</tr>'
    f'<tr class="status-row">{status_cells}</tr>'
    f"{''.join(param_rows)}"
    "</tbody></table></div>"
    f'<div class="bottom-grid">{ctrl_html}{exp_html}</div>'
    f"{footer_html}"
    "</section>"
  )


def _wrap_html_document(
  folder_name: str,
  display_path: str,
  preset_count: int,
  timestamp: str,
  toc_html: str,
  cards_html: str,
) -> str:
  """Wrap preset cards in a responsive, print-friendly standalone HTML page."""
  css = """
    :root {
      --bg: #111317; --card: #191d24; --border: #2a313d;
      --text: #f1f5f9; --muted: #8b95a5; --accent: #4ea1ff;
      --on-bg: #1e293b; --off-dim: #5d6778; --off-text: #94a3b8;
      --off-lbl: #7a8fa8; --param-lbl: #93c5fd;
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0; padding: 24px; background: var(--bg); color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
                   sans-serif;
      font-size: 14px; line-height: 1.45;
    }
    header.top {
      max-width: 1280px; margin: 0 auto 16px; padding-bottom: 12px;
      border-bottom: 1px solid var(--border);
    }
    header.top h1 { margin: 0 0 6px; font-size: 22px; }
    header.top .sub { color: var(--muted); font-size: 13px; }
    nav.toc {
      max-width: 1280px; margin: 0 auto 22px; background: var(--card);
      border: 1px solid var(--border); border-radius: 10px;
      padding: 12px 14px;
    }
    .toc-title {
      font-size: 12px; font-weight: 700; text-transform: uppercase;
      letter-spacing: 0.06em; color: var(--muted); margin-bottom: 8px;
    }
    .toc-grid {
      display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 6px;
    }
    @media (max-width: 900px) {
      .toc-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @media (max-width: 520px) {
      .toc-grid { grid-template-columns: 1fr; }
    }
    .toc-item {
      display: flex; align-items: center; gap: 8px;
      padding: 6px 9px; border-radius: 6px; text-decoration: none;
      background: #14181f; border: 1px solid var(--border);
      color: var(--text); font-size: 12px;
      transition: border-color 0.15s, background 0.15s;
    }
    .toc-item:hover { border-color: var(--accent); background: #1c2431; }
    .toc-code {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      color: var(--accent); font-weight: 700; flex-shrink: 0;
    }
    .toc-name {
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    main { max-width: 1280px; margin: 0 auto; }
    .preset-card {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 10px; padding: 16px 18px; margin-bottom: 18px;
      break-inside: avoid; scroll-margin-top: 16px;
    }
    .preset-card h2 {
      margin: 0 0 8px; font-size: 18px; color: var(--accent);
    }
    .meta {
      display: flex; flex-wrap: wrap; gap: 16px;
      margin-bottom: 10px; font-size: 13px;
    }
    .chain {
      display: flex; flex-wrap: wrap; align-items: center; gap: 4px;
      margin-bottom: 12px;
    }
    .chip {
      padding: 2px 6px; border-radius: 4px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
    }
    .chip-on {
      background: var(--on-bg); color: #fff; font-weight: 700;
      border: 1px solid #3b82f6;
    }
    .chip-off { background: #14171d; color: var(--off-dim); }
    .arrow { color: var(--muted); font-size: 12px; }
    .table-wrap { overflow-x: auto; }
    table {
      width: 100%; border-collapse: collapse; font-size: 12px;
      margin-bottom: 10px;
    }
    th, td {
      border: 1px solid var(--border); padding: 5px 7px;
      text-align: left; vertical-align: top;
    }
    th { font-weight: 700; }
    th.th-on { background: #222b3a; color: #f8fafc; }
    th.th-off { background: #161a21; color: var(--off-dim); }
    td.on {
      color: var(--text); font-weight: 400; font-style: normal;
    }
    td.off {
      color: var(--off-text); font-weight: 400; font-style: normal;
    }
    td.badge-on { color: #4ade80; font-weight: 700; }
    td.badge-off {
      color: var(--off-dim); font-weight: 400; font-style: normal;
    }
    .p-lbl { font-size: 11px; }
    td.on .p-lbl { color: var(--param-lbl); }
    td.off .p-lbl { color: var(--off-lbl); }
    .p-val { padding-left: 8px; }
    .bottom-grid {
      display: grid;
      grid-template-columns: minmax(220px, 1fr) minmax(360px, 2fr);
      gap: 14px; align-items: start;
    }
    @media (max-width: 780px) {
      .bottom-grid { grid-template-columns: 1fr; }
    }
    .sub-block h3 { margin: 4px 0 6px; font-size: 13px; color: #cbd5e1; }
    .ctrl-table th, .ctrl-table td { text-align: center; }
    .ctrl-table th { background: #202630; color: #cbd5e1; }
    .ctrl-slot { line-height: 1.45; }
    .exp-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 8px;
    }
    .exp-card {
      background: #14181f; border: 1px solid var(--border);
      border-top-width: 2px; border-radius: 7px; overflow: hidden;
    }
    .exp-1a { border-top-color: #4ea1ff; }
    .exp-1b { border-top-color: #a78bfa; }
    .exp-2 { border-top-color: #2dd4bf; }
    .exp-head {
      padding: 4px 8px; font-size: 11px; font-weight: 700;
      letter-spacing: 0.04em; background: #1d232e; color: #e2e8f0;
      border-bottom: 1px solid var(--border);
    }
    .exp-body { padding: 4px 8px; }
    .exp-row {
      display: flex; justify-content: space-between; align-items: center;
      gap: 8px; padding: 3px 0; font-size: 12px;
      border-bottom: 1px solid #222834;
    }
    .exp-row:last-child { border-bottom: none; }
    .exp-target { display: flex; align-items: center; gap: 5px; }
    .exp-blk {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 10px; font-weight: 700; padding: 1px 4px;
      border-radius: 3px; background: #222b3a; color: #cbd5e1;
    }
    .exp-param { color: var(--text); }
    .exp-range { color: #e2e8f0; white-space: nowrap; }
    .exp-arrow { color: var(--muted); margin: 0 3px; }
    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
    .card-foot {
      display: flex; justify-content: space-between; align-items: center;
      margin-top: 8px; padding-top: 6px;
      border-top: 1px solid #222834; font-size: 12px;
    }
    .author { color: var(--muted); font-style: italic; }
    .back-top {
      color: var(--muted); text-decoration: none; font-size: 11px;
      padding: 2px 7px; border-radius: 4px; border: 1px solid var(--border);
    }
    .back-top:hover { color: var(--accent); border-color: var(--accent); }
    @media print {
      @page { size: A4 landscape; margin: 10mm; }
      body { background: #fff; color: #111; padding: 0; font-size: 11px; }
      nav.toc, .back-top { display: none; }
      header.top { border-color: #ccc; }
      header.top .sub, .arrow, .chip-off, td.badge-off,
      th.th-off { color: #888; }
      td.off, td.off .p-lbl { color: #555; }
      .preset-card {
        background: #fff; border: 1px solid #bbb; page-break-inside: avoid;
      }
      .preset-card h2 { color: #0f4c81; }
      th.th-on, .ctrl-table th { background: #e8eef5; color: #111; }
      th.th-off { background: #f6f7f9; }
      th, td { border-color: #ccc; padding: 3px 5px; }
      td.on { color: #111; }
      td.on .p-lbl { color: #1d4ed8; }
      .chip-on { background: #e2e8f0; color: #000; border-color: #64748b; }
      td.badge-on { color: #15803d; }
      .exp-card { background: #fff; border-color: #ccc; }
      .exp-head { background: #eef2f6; color: #111; border-color: #ccc; }
      .exp-row { border-color: #e5e7eb; }
      .exp-blk { background: #e2e8f0; color: #111; }
      .exp-param, .exp-range { color: #111; }
      .card-foot { border-color: #ddd; }
    }
  """
  return (
    "<!doctype html>\n"
    '<html lang="en">\n<head>\n'
    '<meta charset="utf-8">\n'
    '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
    f"<title>Valeton GP-200 Presets Summary — {escape(folder_name)}</title>\n"
    f"<style>{css}</style>\n"
    "</head>\n<body>\n"
    '<header id="top" class="top">'
    f"<h1>Valeton GP-200 Presets Summary — <code>{escape(folder_name)}</code>"
    "</h1>"
    '<div class="sub">'
    f"<strong>Folder:</strong> <code>{escape(display_path)}</code> | "
    f"<strong>Presets:</strong> {preset_count} | "
    f"<strong>Generated:</strong> {escape(timestamp)}"
    "</div></header>\n"
    f"{toc_html}\n"
    f"<main>{cards_html}</main>\n"
    "</body>\n</html>\n"
  )


def generate_summary(
  presets_dir: Path,
  output_path: Path,
  formats: tuple[str, ...] = ("html",),
) -> list[Path]:
  """Export all .prst presets in presets_dir into requested formats."""
  files = sorted(presets_dir.glob("*.prst"))
  if not files:
    return []

  presets = [parse_preset_file(fpath) for fpath in files]
  saved_dir = output_path.resolve().parent
  folder_name = saved_dir.name or saved_dir.as_posix()
  display_path = format_display_path(saved_dir)
  timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")

  saved_dir.mkdir(parents=True, exist_ok=True)
  written: list[Path] = []

  for fmt in formats:
    if fmt not in SUPPORTED_FORMATS:
      raise ValueError(f"Unsupported summary format: '{fmt}'")
    target = output_path.with_suffix(f".{fmt}")
    if fmt == "txt":
      header = [
        f"VALETON GP-200 PRESETS SUMMARY — {folder_name}",
        f"Folder   : {display_path}",
        f"Presets  : {len(presets)}  |  Generated: {timestamp}",
        "",
      ]
      body = [render_preset_txt(p) for p in presets]
      target.write_text("\n".join(header + body), encoding="utf-8")
      written.append(target)
    elif fmt == "html":
      toc_entries: list[tuple[str, str]] = []
      card_list: list[str] = []
      for idx, preset in enumerate(presets, start=1):
        stem = preset.path.stem if preset.path is not None else preset.name
        anchor_id = _make_anchor_id(idx, stem)
        toc_entries.append((anchor_id, stem))
        card_list.append(render_preset_html(preset, anchor_id=anchor_id))
      toc_html = _render_toc_html(toc_entries)
      html_doc = _wrap_html_document(
        folder_name,
        display_path,
        len(presets),
        timestamp,
        toc_html,
        "\n".join(card_list),
      )
      target.write_text(html_doc, encoding="utf-8")
      written.append(target)

  return written

