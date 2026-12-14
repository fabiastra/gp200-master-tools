"""Multi-format summary generator (Markdown, HTML, TXT) for GP-200 presets."""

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
SUPPORTED_FORMATS = ("md", "html", "txt")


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
    if sync_on and lbl in ("Time", "Rate") and isinstance(val, int):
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
  for ctrl in preset.ctrl_assignments:
    targets = " + ".join(
      SLOT_NAMES.get(sid, f"S{sid:02d}") for sid in ctrl.slot_ids
    )
    ctrls.append((f"CTRL {ctrl.ctrl_num}", targets))

  exp_grouped: dict[str, list[tuple[str, str, str]]] = {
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

    if sync_by_slot.get(exp.slot_id) and p_label in ("Time", "Rate"):
      min_out = format_sync_value(exp.min_val)
      max_out = format_sync_value(exp.max_val)
    else:
      min_out = format_number(exp.min_val)
      max_out = format_number(exp.max_val)

    exp_grouped.setdefault(exp.exp_label, []).append(
      (exp.slot_name, p_label, f"{min_out} → {max_out}")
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
    "exp": exp_grouped,
    "author": preset.author,
  }


def format_chain_line(preset: PresetData) -> str:
  """Format Markdown signal chain: ON in bold UPPERCASE, OFF in lowercase."""
  view = _collect_preset_view(preset)
  tokens: list[str] = []
  for tok in view["chain_tokens"]:
    if tok["kind"] in ("send", "return"):
      tokens.append(tok["label"])
    elif tok["enabled"]:
      tokens.append(f"**`{tok['label']}`**")
    else:
      tokens.append(f"`{tok['label']}`")
  return " → ".join(tokens)


def render_preset_markdown(preset: PresetData) -> str:
  """Render one preset into the clean, compact Markdown card layout."""
  v = _collect_preset_view(preset)
  lines: list[str] = [
    f"## {v['stem']}\n",
    f"**Patch Vol:** {v['patch_vol']} | **BPM:** {v['bpm']}  \n",
  ]

  if v["fx_mode"] is not None:
    lines.append(
      rf"**FX Loop:** {v['fx_mode']}$\;\;$|$\;\;$"
      rf"**Send** {SEND_ICON}: {v['fx_send']}$\;\;$|$\;\;$"
      rf"**Return** {RETURN_ICON}: {v['fx_return']}  " + "\n"
    )

  lines.append(f"**Chain:** {format_chain_line(preset)}\n")

  mods = v["modules"]
  if mods:
    headers = " | ".join(m["block"] for m in mods)
    seps = " | ".join(":---" for _ in mods)
    lines.append(f"| {headers} |")
    lines.append(f"| {seps} |")

    model_cells = [
      f"**{m['model']}**" if m["enabled"] else f"*{m['model']}*" for m in mods
    ]
    lines.append("| " + " | ".join(model_cells) + " |")

    status_cells = ["**ON**" if m["enabled"] else "*OFF*" for m in mods]
    lines.append("| " + " | ".join(status_cells) + " |")

    max_params = max((len(m["params"]) for m in mods), default=0)
    for row_idx in range(max_params):
      row_cells: list[str] = []
      for m in mods:
        if row_idx < len(m["params"]):
          lbl, val = m["params"][row_idx]
          if m["enabled"]:
            row_cells.append(rf"**{lbl}**<br>$\;\;\;$**{val}**")
          else:
            row_cells.append(rf"*{lbl}*<br>$\;\;\;$*{val}*")
        else:
          row_cells.append("")
      lines.append("| " + " | ".join(row_cells) + " |")
    lines.append("")

  if v["ctrls"]:
    lines.append("**CTRLs**\n")
    headers = " | ".join(c[0] for c in v["ctrls"])
    seps = " | ".join(":---" for _ in v["ctrls"])
    vals = " | ".join(c[1] for c in v["ctrls"])
    lines.append(f"| {headers} |")
    lines.append(f"| {seps} |")
    lines.append(f"| {vals} |\n")

  exp_grouped = v["exp"]
  if any(exp_grouped.values()):
    lines.append("**Expression Pedals**\n")
    lines.append("| EXP 1A | min→max | EXP 1B | min→max | EXP 2 | min→max |")
    lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")
    max_exp = max(len(items) for items in exp_grouped.values())
    for row_idx in range(max_exp):
      row_cells = []
      for pedal in ("EXP 1A", "EXP 1B", "EXP 2"):
        items = exp_grouped[pedal]
        if row_idx < len(items):
          slot_n, p_lbl, rng = items[row_idx]
          row_cells.extend([f"**{slot_n}** · {p_lbl}", rng])
        else:
          row_cells.extend(["", ""])
      lines.append("| " + " | ".join(row_cells) + " |")
    lines.append("")

  if v["author"]:
    lines.append(f"*Author: {v['author']}*\n")

  lines.append("---\n")
  return "\n".join(lines)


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

  if v["ctrls"]:
    lines.append("-" * 72)
    ctrl_line = "  ".join(f"{lbl}: {tgt}" for lbl, tgt in v["ctrls"])
    lines.append(f"CTRLs    : {ctrl_line}")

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


def render_preset_html(preset: PresetData) -> str:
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
  th_html = "".join(f"<th>{escape(m['block'])}</th>" for m in mods)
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
  if v["ctrls"]:
    c_th = "".join(f"<th>{escape(c[0])}</th>" for c in v["ctrls"])
    c_td = "".join(f"<td>{escape(c[1])}</td>" for c in v["ctrls"])
    ctrl_html = (
      '<div class="sub-block"><h3>CTRLs</h3>'
      f'<table class="compact"><thead><tr>{c_th}</tr></thead>'
      f"<tbody><tr>{c_td}</tr></tbody></table></div>"
    )

  exp_html = ""
  exp_grouped = v["exp"]
  if any(exp_grouped.values()):
    max_exp = max(len(items) for items in exp_grouped.values())
    e_rows: list[str] = []
    for row_idx in range(max_exp):
      e_cells: list[str] = []
      for pedal in ("EXP 1A", "EXP 1B", "EXP 2"):
        items = exp_grouped[pedal]
        if row_idx < len(items):
          slot_n, p_lbl, rng = items[row_idx]
          e_cells.append(
            f"<td><strong>{escape(slot_n)}</strong> · {escape(p_lbl)}</td>"
            f'<td class="mono">{escape(rng)}</td>'
          )
        else:
          e_cells.append("<td></td><td></td>")
      e_rows.append(f"<tr>{''.join(e_cells)}</tr>")
    exp_html = (
      '<div class="sub-block"><h3>Expression Pedals</h3>'
      '<table class="compact"><thead><tr>'
      "<th>EXP 1A</th><th>min→max</th>"
      "<th>EXP 1B</th><th>min→max</th>"
      "<th>EXP 2</th><th>min→max</th>"
      f"</tr></thead><tbody>{''.join(e_rows)}</tbody></table></div>"
    )

  author_html = (
    f'<p class="author">Author: {escape(v["author"])}</p>'
    if v["author"]
    else ""
  )

  return (
    '<section class="preset-card">'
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
    f"{author_html}"
    "</section>"
  )


def _wrap_html_document(
  folder_name: str,
  display_path: str,
  preset_count: int,
  timestamp: str,
  cards_html: str,
) -> str:
  """Wrap preset cards in a responsive, print-friendly standalone HTML page."""
  css = """
    :root {
      --bg: #111317; --card: #191d24; --border: #2a313d;
      --text: #e6ebf2; --muted: #8b95a5; --accent: #4ea1ff;
      --on-bg: #1e293b; --off-text: #7c8594;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; padding: 24px; background: var(--bg); color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
                   sans-serif;
      font-size: 14px; line-height: 1.45;
    }
    header.top {
      max-width: 1280px; margin: 0 auto 20px; padding-bottom: 12px;
      border-bottom: 1px solid var(--border);
    }
    header.top h1 { margin: 0 0 6px; font-size: 22px; }
    header.top .sub { color: var(--muted); font-size: 13px; }
    main { max-width: 1280px; margin: 0 auto; }
    .preset-card {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 10px; padding: 16px 18px; margin-bottom: 18px;
      break-inside: avoid;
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
    .chip-off { background: #14171d; color: var(--off-text); }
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
    th { background: #202630; font-weight: 700; color: #cbd5e1; }
    td.on { color: var(--text); }
    td.off { color: var(--off-text); font-style: italic; }
    tr.model-row td.on { font-weight: 700; }
    td.badge-on { color: #4ade80; font-weight: 700; }
    td.badge-off { color: var(--off-text); font-style: italic; }
    .p-lbl { font-size: 11px; opacity: 0.85; }
    .p-val { padding-left: 8px; }
    td.on .p-lbl, td.on .p-val { font-weight: 600; }
    .bottom-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 14px;
    }
    .sub-block h3 { margin: 4px 0 6px; font-size: 13px; color: #cbd5e1; }
    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
    .author {
      margin: 6px 0 0; font-size: 12px; color: var(--muted);
      font-style: italic;
    }
    @media print {
      @page { size: A4 landscape; margin: 10mm; }
      body { background: #fff; color: #111; padding: 0; font-size: 11px; }
      header.top { border-color: #ccc; }
      header.top .sub, .arrow, td.off, .chip-off, td.badge-off {
        color: #555;
      }
      .preset-card {
        background: #fff; border: 1px solid #bbb; page-break-inside: avoid;
      }
      .preset-card h2 { color: #0f4c81; }
      th { background: #eef2f6; color: #111; }
      th, td { border-color: #ccc; padding: 3px 5px; }
      .chip-on { background: #e2e8f0; color: #000; border-color: #64748b; }
      td.badge-on { color: #15803d; }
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
    '<header class="top">'
    f"<h1>Valeton GP-200 Presets Summary — <code>{escape(folder_name)}</code>"
    "</h1>"
    '<div class="sub">'
    f"<strong>Folder:</strong> <code>{escape(display_path)}</code> | "
    f"<strong>Presets:</strong> {preset_count} | "
    f"<strong>Generated:</strong> {escape(timestamp)}"
    "</div></header>\n"
    f"<main>{cards_html}</main>\n"
    "</body>\n</html>\n"
  )


def generate_summary(
  presets_dir: Path,
  output_path: Path,
  formats: tuple[str, ...] = ("md",),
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
    if fmt == "md":
      sections = [
        f"# Valeton GP-200 Presets Summary — `{folder_name}`\n",
        f"**Folder:** `{display_path}` | "
        f"**Presets:** {len(presets)} | **Generated:** {timestamp}\n",
        "---\n",
      ]
      sections.extend(render_preset_markdown(p) for p in presets)
      target.write_text("\n".join(sections), encoding="utf-8")
      written.append(target)
    elif fmt == "txt":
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
      cards = "\n".join(render_preset_html(p) for p in presets)
      html_doc = _wrap_html_document(
        folder_name, display_path, len(presets), timestamp, cards
      )
      target.write_text(html_doc, encoding="utf-8")
      written.append(target)

  return written

