"""Self-contained static HTML gallery for a set of rendered footprints.

Opens from ``file://``. No server, no build step, no rasterizer.

The structure follows `kicad-symbol-generation`'s symbol gallery, which is proven. One
thing differs and it is the point of a footprint review: every entry carries a facts table
beside its render. A reviewer checking a land pattern needs the pad size, the courtyard
extent and any check finding next to the picture, because none of those can be read off
an SVG reliably.

**A gallery never goes into a footprint folder.** It is written under `.preview/` by
default.
"""

from __future__ import annotations

import base64
import html
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ZOOM = 1.0
"""Detail-pane image size, as a fraction of the pane's usable width.

**A footprint is sized in millimeters, so a multiple of its natural size cannot work.**
`kicad-cli` writes an SVG whose width is the real part width. A 1005 chip is 1.9 mm, which
a browser renders at about 7 pixels. The symbol gallery multiplies natural size, and that
approach put a chip resistor at roughly 20 pixels across.

The image therefore fits the pane instead, so a 1 mm chip and a 50 mm connector are both
legible. The facts table carries the true dimensions, which is where a reviewer reads scale.
The zoom control multiplies this fraction.
"""

ZOOM_STEP = 1.5
"""What one zoom press multiplies by."""


@dataclass
class GalleryEntry:
    """One footprint, its render, and the facts a reviewer checks against it."""

    name: str
    category: str
    svg_path: Path | None = None
    glb_path: Path | None = None
    model_name: str | None = None
    facts: dict[str, dict[str, str]] = field(default_factory=dict)
    width_mm: float | None = None
    height_mm: float | None = None
    content_width_mm: float | None = None
    content_height_mm: float | None = None
    margin_mm: float | None = None
    findings: list[str] = field(default_factory=list)
    error: str | None = None


_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{title}</title>
<style>
  body {{ font-family: monospace; background: #111; color: #ddd; margin: 0; padding: 1rem; }}
  h1 {{ color: #fff; margin: 0 0 0.25rem 0; font-size: 1.1rem; }}
  #stamp {{ color: #888; font-size: 0.8rem; margin-bottom: 0.75rem; }}
  #toolbar {{ display: flex; gap: 1rem; align-items: center; margin-bottom: 1rem;
              flex-wrap: wrap; }}
  #jump-input, #category-select {{ background: #222; color: #eee; border: 1px solid #555;
                                   padding: 0.25rem 0.5rem; }}
  #category-select {{ min-width: 280px; }}
  #list {{ width: 43vw; }}
  .fp-card {{ border: 1px solid #444; padding: 0.4rem 0.6rem; margin-bottom: 0.3rem;
              cursor: pointer; }}
  .fp-card.selected {{ border-color: #8af; background: #1a2030; }}
  .fp-card.has-error {{ border-left: 4px solid #f55; }}
  .fp-card.has-finding {{ border-left: 4px solid #fc3; }}
  .card-sub {{ color: #888; font-size: 0.8rem; }}
  #detail {{ position: fixed; top: 0; right: 0; width: 55vw; height: 100vh;
             background: #181818; border-left: 2px solid #444; overflow-y: auto;
             padding: 1rem; display: none; box-sizing: border-box; }}
  #detail.open {{ display: block; }}
  /* The buffer border is padding on the wrapper, so the drawing never touches an edge
     and the ruler has somewhere to sit. */
  #stage {{ display: flex; align-items: flex-start; gap: 0.35rem; margin: 0.5rem 0; }}
  /* flex: 0 0 auto stops the wrapper stretching past the image, which made the buffer
     border read uneven, wide on the right and thin on the left. */
  #imgcol {{ display: flex; flex-direction: column; flex: 0 0 auto; }}
  /* The SVG already carries its own millimetre margin, added by `add_margin`, so the
     wrapper needs no padding. Padding here would sit between the ruler and the drawing
     and put the two out of step. */
  #imgwrap {{ position: relative; flex: 0 0 auto; align-self: flex-start;
              background: #fff; border: 1px solid #333; padding: 0;
              box-sizing: content-box; width: max-content; line-height: 0; }}
  #detail img {{ height: auto; display: block; image-rendering: auto; }}
  /* Below the image, never inside it. Inside the wrapper the ruler drew over the render. */
  #xruler {{ position: relative; height: 30px; margin-top: 3px; }}
  #yruler {{ position: relative; width: 72px; margin-top: 1px; }}
  .tick-x {{ position: absolute; top: 0; width: 1px; height: 6px; background: #888; }}
  .tick-x.origin {{ background: #8af; height: 10px; width: 2px; }}
  .tick-x.origin span {{ color: #fff; font-weight: bold; }}
  .tick-x span {{ position: absolute; top: 8px; left: 0; transform: translateX(-50%);
                  color: #8af; font-size: 0.8rem; white-space: nowrap; }}
  .tick-y {{ position: absolute; right: 0; width: 6px; height: 1px; background: #888; }}
  .tick-y.origin {{ background: #8af; width: 10px; height: 2px; }}
  .tick-y.origin span {{ color: #fff; font-weight: bold; }}
  .tick-y span {{ position: absolute; right: 9px; top: 0; transform: translateY(-50%);
                  color: #8af; font-size: 0.8rem; white-space: nowrap; }}
  .facts-head {{ color: #fff; font-size: 0.8rem; margin: 0.9rem 0 0.2rem 0;
                 border-bottom: 1px solid #444; padding-bottom: 0.15rem; }}
  #zoombar {{ display: flex; gap: 0.4rem; align-items: center; margin: 0.5rem 0; }}
  #zoombar button {{ background: #333; color: #ccc; border: 1px solid #555;
                     padding: 0.15rem 0.6rem; cursor: pointer; }}
  #zoom-level {{ color: #888; font-size: 0.8rem; }}
  table.facts {{ border-collapse: collapse; margin: 0.75rem 0; font-size: 0.85rem; }}
  table.facts td {{ border: 1px solid #333; padding: 0.2rem 0.6rem; }}
  table.facts td:first-child {{ color: #8af; }}
  .finding {{ color: #fc3; margin: 0.2rem 0; }}
  .error-text {{ color: #f77; white-space: pre-wrap; }}
  .pager {{ margin-top: 1rem; display: flex; gap: 0.5rem; align-items: center; }}
  .pager button {{ background: #333; color: #ccc; border: 1px solid #555;
                   padding: 0.3rem 0.8rem; cursor: pointer; }}
  .pager button:disabled {{ opacity: 0.35; cursor: default; }}
  #glb-head {{ margin: 1rem 0 0.35rem 0; color: #9ad; font-size: 0.85rem;
               text-transform: uppercase; letter-spacing: 0.05em; }}
  #glb-host {{ width: 100%; height: 340px; background: #1a1a1a; border: 1px solid #444;
               position: relative; cursor: grab; }}
  #glb-host:active {{ cursor: grabbing; }}
  #glb-host canvas {{ display: block; }}
  #glb-hint {{ color: #777; font-size: 0.72rem; margin-top: 0.25rem; }}
  #glb-views {{ display: flex; flex-wrap: wrap; gap: 0.25rem; align-items: center;
               margin-top: 0.4rem; }}
  #glb-views button {{ background: #222; color: #bbb; border: 1px solid #555;
                      padding: 0.15rem 0.5rem; font: inherit; font-size: 0.75rem;
                      cursor: pointer; }}
  #glb-views button:hover {{ background: #2c2c2c; color: #eee; }}
  #glb-views button.on {{ background: #9ad; color: #111; border-color: #9ad; }}
  #glb-views .proj {{ display: flex; align-items: center; gap: 0.3rem; margin-left: auto;
                     color: #9ad; font-size: 0.75rem; cursor: pointer; }}
  #glb-controls {{ display: grid; grid-template-columns: auto 1fr auto; gap: 0.3rem 0.6rem;
                   align-items: center; margin-top: 0.4rem; font-size: 0.78rem; }}
  #glb-controls label {{ display: flex; align-items: center; gap: 0.35rem;
                         white-space: nowrap; cursor: pointer; }}
  #glb-controls input[type=range] {{ width: 100%; accent-color: #9ad; }}
  #glb-controls .val {{ color: #888; min-width: 3ch; text-align: right;
                        font-variant-numeric: tabular-nums; }}
</style>
</head>
<body>
<h1>{title}</h1>
<div id="stamp">{stamp}</div>
<div id="toolbar">
  <select id="category-select" onchange="selectCategoryByIndex(this.selectedIndex)"></select>
  <span id="page-info"></span>
  <input id="jump-input" type="text" placeholder="jump to name..." size="40">
  <button onclick="doJump()">Go</button>
</div>
<div id="list"></div>
<div class="pager">
  <button id="btn-prev" onclick="changeCategory(-1)">&#8592; Prev category</button>
  <button id="btn-next" onclick="changeCategory(+1)">Next category &#8594;</button>
</div>
<div id="detail">
  <button onclick="closeDetail()" style="float:right">&#x2715; Close</button>
  <div id="detail-content"></div>
</div>

<script>{three_bundle}</script>
<script>
const CATEGORIES = {data_json};
const DEFAULT_ZOOM = {default_zoom};
const ZOOM_STEP = {zoom_step};
let zoom = DEFAULT_ZOOM;
let CURRENT = null;
const Y_RULER_PX = 72;   // matched to #yruler width

let currentCat = 0;
let selectedIdx = -1;

function init() {{
  const sel = document.getElementById("category-select");
  CATEGORIES.forEach((c, i) => {{
    const opt = document.createElement("option");
    opt.textContent = c.name + "  (" + c.items.length + ")";
    opt.value = String(i);
    sel.appendChild(opt);
  }});
  renderCategory(0);
  document.addEventListener("keydown", onKey);
}}

function renderCategory(c) {{
  currentCat = c;
  const cat = CATEGORIES[c];
  document.getElementById("category-select").selectedIndex = c;
  const container = document.getElementById("list");
  container.innerHTML = "";
  document.getElementById("page-info").textContent =
    "Category " + (c + 1) + " / " + CATEGORIES.length +
    ": " + cat.name + " (" + cat.items.length + " footprints)";
  document.getElementById("btn-prev").disabled = c === 0;
  document.getElementById("btn-next").disabled = c >= CATEGORIES.length - 1;

  cat.items.forEach((item, i) => {{
    const card = document.createElement("div");
    let cls = "fp-card";
    if (item.error) cls += " has-error";
    else if (item.findings.length) cls += " has-finding";
    if (i === selectedIdx) cls += " selected";
    card.className = cls;
    card.id = "card-" + i;
    let sub = item.error ? "export failed"
            : item.findings.length ? item.findings.length + " finding(s)"
            : "clean";
    card.innerHTML = "<b>" + escHtml(item.name) + "</b>" +
      "<div class=\\"card-sub\\">" + escHtml(sub) + "</div>";
    card.onclick = () => openDetail(i, item);
    container.appendChild(card);
  }});
}}

function changeCategory(delta) {{
  const next = currentCat + delta;
  if (next < 0 || next >= CATEGORIES.length) return;
  selectedIdx = -1;
  renderCategory(next);
  closeDetail();
}}

function selectCategoryByIndex(i) {{
  selectedIdx = -1;
  renderCategory(i);
  closeDetail();
}}

function openDetail(idx, item) {{
  dispose3d();
  selectedIdx = idx;
  document.getElementById("detail").classList.add("open");

  let body = "<h2>" + escHtml(item.name) + "</h2>";
  if (item.error) {{
    body += "<p class=\\"error-text\\">" + escHtml(item.error) + "</p>";
  }}
  item.findings.forEach(f => {{
    body += "<div class=\\"finding\\">" + escHtml(f) + "</div>";
  }});
  if (item.svg_path) {{
    body += "<div id=\\"zoombar\\">" +
      "<button onclick=\\"changeZoom(1/ZOOM_STEP)\\">&#8722;</button>" +
      "<button onclick=\\"changeZoom(ZOOM_STEP)\\">+</button>" +
      "<button onclick=\\"resetZoom()\\">fit</button>" +
      "<span id=\\"zoom-level\\"></span></div>";
    body += "<div id=\\"stage\\">" +
      "<div id=\\"yruler\\"></div>" +
      "<div id=\\"imgcol\\">" +
      "<div id=\\"imgwrap\\">" +
      "<img id=\\"fpimg\\" src=\\"" + escHtml(item.svg_path) + "\\" alt=\\"" +
      escHtml(item.name) + "\\" onload=\\"resizeAll();\\">" +
      "</div>" +
      "<div id=\\"xruler\\"></div>" +
      "</div></div>";
    CURRENT = item;
  }} else if (!item.error) {{
    body += "<p><em>No SVG produced</em></p>";
  }}
  if (item.glb_b64) {{
    body += "<div id=\\"glb-head\\">3D</div><div id=\\"glb-host\\"></div>" +
      "<div id=\\"glb-hint\\">drag to orbit, wheel to zoom, right-drag to pan</div>" +
      controlsHtml();
  }}
  Object.keys(item.facts).forEach(section => {{
    body += "<div class=\\"facts-head\\">" + escHtml(section) + "</div>";
    body += "<table class=\\"facts\\">";
    const rows = item.facts[section];
    Object.keys(rows).forEach(k => {{
      body += "<tr><td>" + escHtml(k) + "</td><td>" + escHtml(rows[k]) + "</td></tr>";
    }});
    body += "</table>";
  }});
  if (item.model_name) {{
    body += "<div class=\\"card-sub\\">model: " + escHtml(item.model_name) + "</div>";
  }}
  document.getElementById("detail-content").innerHTML = body;
  if (item.glb_b64) {{
    mount3d(document.getElementById("glb-host"), item.glb_b64);
    bindControls(document.getElementById("glb-views"));
    bindControls(document.getElementById("glb-controls"));
  }}
  renderCategory(currentCat);
}}

function sizeDetailImg(img) {{
  // Fit the pane, times the zoom. Natural size is the part's real width in millimetres,
  // so a multiple of it renders a chip resistor at about twenty pixels.
  const pane = document.getElementById("detail");
  const s = getComputedStyle(pane);
  const usable = pane.clientWidth - (parseFloat(s.paddingLeft) || 0)
                                  - (parseFloat(s.paddingRight) || 0)
                                  - Y_RULER_PX - 8;
  img.style.width = Math.max(40, usable * zoom) + "px";
}}

function resizeAll() {{
  document.querySelectorAll("#detail img").forEach(sizeDetailImg);
  const level = document.getElementById("zoom-level");
  if (level) level.textContent = Math.round(zoom * 100) + "%";
  drawRulers();
}}

function niceStep(spanMm, targetTicks) {{
  // A round step near span/targetTicks, from the 1-2-5 sequence.
  const raw = spanMm / targetTicks;
  const power = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 5, 10]) {{
    if (power * m >= raw) return power * m;
  }}
  return power * 10;
}}

function drawRulers() {{
  const img = document.getElementById("fpimg");
  const xr = document.getElementById("xruler");
  const yr = document.getElementById("yruler");
  if (!img || !xr || !yr || !CURRENT || !CURRENT.width_mm) return;

  const wPx = img.clientWidth;
  const hPx = img.clientHeight;
  if (!wPx || !hPx) return;

  // The image carries a margin on every side, and the footprint origin is the centre of
  // the drawing. The ruler therefore reads in footprint coordinates: zero at the origin,
  // negative left and above, positive right and below. That matches the numbers in the
  // facts table, so a pad centre of +/- 0.485 can be read straight off the scale.
  const contentW = CURRENT.content_width_mm || CURRENT.width_mm;
  const contentH = CURRENT.content_height_mm || CURRENT.height_mm;
  const margin = CURRENT.margin_mm || 0;

  xr.innerHTML = ticks(contentW, niceStep(contentW, 4), wPx, CURRENT.width_mm, margin, "x");
  xr.style.width = wPx + "px";

  yr.innerHTML = ticks(contentH, niceStep(contentH, 4), hPx, CURRENT.height_mm, margin, "y");
  yr.style.height = hPx + "px";
}}

function ticks(contentMm, stepMm, spanPx, totalMm, marginMm, axis) {{
  // Centred on the origin. Walk outward from zero in both directions, then close on each
  // edge so the scale states the true extent.
  const half = contentMm / 2;
  const marks = [0];
  for (let mm = stepMm; mm < half - stepMm * 0.35; mm += stepMm) {{
    marks.push(mm, -mm);
  }}
  marks.push(half, -half);
  marks.sort((a, b) => a - b);

  const edge = axis === "x" ? "left" : "top";
  let html = "";
  for (const mm of marks) {{
    // KiCad Y increases downward, so a positive Y tick sits below the origin.
    const at = ((mm + half + marginMm) / totalMm) * spanPx;
    const label = (mm === 0 ? "0" : (+mm.toFixed(3))) + " mm";
    const cls = mm === 0 ? " origin" : "";
    html += "<div class=\\"tick-" + axis + cls + "\\" style=\\"" + edge + ":" + at +
            "px\\"><span>" + label + "</span></div>";
  }}
  return html;
}}

function changeZoom(factor) {{
  zoom = Math.min(8, Math.max(0.25, zoom * factor));
  resizeAll();
}}

function resetZoom() {{
  zoom = DEFAULT_ZOOM;
  resizeAll();
}}

// The group is read, never guessed. `recolour_glb` stamps it into each material's
// glTF extras at export time, and the loader hands it back as userData. Deriving it here
// from the mesh name does not work: three.js names a mesh from the glTF node, and KiCad
// writes a node name of `=>[0:1:1:7]` for every board layer.
const VIEWS = ["iso", "top", "bottom", "front", "back", "left", "right"];

// The camera setting travels with the reviewer, like the group switches do.
const VIEW_STATE = {{ view: "iso", orthographic: true }};

const GROUPS = [
  {{ key: "board", label: "board, mask, silk" }},
  {{ key: "pads", label: "pads" }},
  {{ key: "part", label: "part" }}
];

// The setting survives a move to another footprint, because a reviewer who hid the board
// to look at a land pattern wants it hidden on the next one too.
const GROUP_STATE = {{
  board: {{ on: true, opacity: 1 }},
  pads: {{ on: true, opacity: 1 }},
  part: {{ on: true, opacity: 1 }}
}};

function controlsHtml() {{
  // Every attribute is single quoted and no handler is inline, so nothing in this string
  // needs a backslash. An earlier version escaped its double quotes and shipped a stray
  // identifier, which threw a ReferenceError and left the strip blank.
  let html = "<div id='glb-views'>";
  VIEWS.forEach(function (v) {{
    html += "<button type='button' data-view='" + v + "'" +
      (v === VIEW_STATE.view ? " class='on'" : "") + ">" + escHtml(v) + "</button>";
  }});
  html += "<label class='proj'><input type='checkbox' data-role='ortho'" +
    (VIEW_STATE.orthographic ? " checked" : "") + ">orthographic</label>";
  html += "</div><div id='glb-controls'>";
  GROUPS.forEach(function (g) {{
    const s = GROUP_STATE[g.key];
    const pct = Math.round(s.opacity * 100);
    html +=
      "<label><input type='checkbox' data-group='" + g.key + "' data-role='on'" +
      (s.on ? " checked" : "") + ">" + escHtml(g.label) + "</label>" +
      "<input type='range' min='0' max='100' value='" + pct +
      "' data-group='" + g.key + "' data-role='opacity'>" +
      "<span class='val' id='val-" + g.key + "'>" + pct + "%</span>";
  }});
  return html + "</div>";
}}

function bindControls(root) {{
  //Attach the listeners the markup deliberately leaves off.//
  if (!root) return;
  root.querySelectorAll("[data-view]").forEach(function (el) {{
    el.addEventListener("click", function () {{ setView(el.getAttribute("data-view")); }});
  }});
  root.querySelectorAll("[data-role='ortho']").forEach(function (el) {{
    el.addEventListener("change", function () {{ setProjection(el.checked); }});
  }});
  root.querySelectorAll("[data-role='on']").forEach(function (el) {{
    el.addEventListener("change", function () {{
      setGroupOn(el.getAttribute("data-group"), el.checked);
    }});
  }});
  root.querySelectorAll("[data-role='opacity']").forEach(function (el) {{
    el.addEventListener("input", function () {{
      setGroupOpacity(el.getAttribute("data-group"), el.value);
    }});
  }});
}}

function applyGroup(key) {{
  if (!VIEW3D || !VIEW3D.groups) return;
  const s = GROUP_STATE[key];
  (VIEW3D.groups[key] || []).forEach(function (entry) {{
    entry.mesh.visible = s.on;
    const alpha = entry.baseOpacity * s.opacity;
    entry.material.opacity = alpha;
    entry.material.transparent = alpha < 1;
    // A fully opaque mesh must write depth, or it stops occluding what is behind it. A
    // translucent one must not, or the part inside the board disappears.
    entry.material.depthWrite = alpha >= 1;
    entry.material.needsUpdate = true;
  }});
}}

function setGroupOn(key, on) {{
  GROUP_STATE[key].on = on;
  applyGroup(key);
}}

function setGroupOpacity(key, value) {{
  const pct = Math.max(0, Math.min(100, Number(value)));
  GROUP_STATE[key].opacity = pct / 100;
  const readout = document.getElementById("val-" + key);
  if (readout) readout.textContent = pct + "%";
  applyGroup(key);
}}

let VIEW3D = null;

function dispose3d() {{
  if (!VIEW3D) return;
  cancelAnimationFrame(VIEW3D.raf);
  VIEW3D.controls.dispose();
  VIEW3D.renderer.dispose();
  VIEW3D.renderer.forceContextLoss();
  VIEW3D = null;
}}

function b64bytes(b64) {{
  // A gallery opens from file://, where fetch is blocked. The GLB therefore travels as
  // base64 inside this page, and GLTFLoader parses the decoded bytes directly.
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out.buffer;
}}

function makeCamera(ortho, aspect) {{
  const T = EEDESIGNFOOTPRINTS3D.THREE;
  return ortho
    ? new T.OrthographicCamera(-1, 1, 1, -1, 0.001, 1000)
    : new T.PerspectiveCamera(35, aspect, 0.001, 1000);
}}

// Two hundredths of a radian, about 0.6 degrees.
const POLE_MARGIN = 0.02;

function makeControls(camera, element) {{
  // OrbitControls reads camera.up when it is constructed. Set the up vector first, or the
  // orbit axis and the rendered axis disagree and dragging feels wrong in every view.
  const controls = new EEDESIGNFOOTPRINTS3D.OrbitControls(camera, element);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  // Never let a drag reach the pole. Azimuth is undefined there, so the view snaps and
  // then locks. The margin is far below what an eye can see on a chip package.
  controls.minPolarAngle = POLE_MARGIN;
  controls.maxPolarAngle = Math.PI - POLE_MARGIN;
  return controls;
}}

function boardUp() {{
  const T = EEDESIGNFOOTPRINTS3D.THREE;
  const v = new T.Vector3();
  v.setComponent(VIEW3D ? VIEW3D.upAxis : 2, 1);
  return v;
}}

function axisVectors() {{
  // The board is thin in exactly one axis. That axis is up, and the other two span it.
  const T = EEDESIGNFOOTPRINTS3D.THREE;
  const u = VIEW3D.upAxis;
  const plane = [0, 1, 2].filter(function (i) {{ return i !== u; }});
  function unit(i) {{ const v = new T.Vector3(); v.setComponent(i, 1); return v; }}
  return {{ U: unit(u), P: unit(plane[0]), Q: unit(plane[1]) }};
}}

function viewDirection(key) {{
  // Only a direction. The up vector is the board normal in every view, and it never
  // changes, so orbiting behaves the same way whichever button was pressed last.
  const a = axisVectors();
  const tilt = Math.sin(POLE_MARGIN * 1.5);
  if (key === "top") return a.U.clone().addScaledVector(a.Q, tilt).normalize();
  if (key === "bottom") return a.U.clone().negate().addScaledVector(a.Q, tilt).normalize();
  if (key === "front") return a.Q.clone().negate();
  if (key === "back") return a.Q.clone();
  if (key === "left") return a.P.clone().negate();
  if (key === "right") return a.P.clone();
  return a.P.clone().multiplyScalar(0.62)
    .add(a.Q.clone().multiplyScalar(0.62))
    .add(a.U.clone().multiplyScalar(0.85)).normalize();
}}

function frameView(dir) {{
  // The frame covers the pads and the part, never the board. The board is scenery, and
  // fitting to it pushed the part down to a speck in the middle of a slab.
  if (!VIEW3D || !VIEW3D.contentBox) return;
  const T = EEDESIGNFOOTPRINTS3D.THREE;
  const cam = VIEW3D.camera;
  const box = VIEW3D.contentBox;
  const mid = box.getCenter(new T.Vector3());

  const forward = dir.clone().normalize();
  // The screen basis must match what the camera will show, and the camera up is always
  // the board normal. A top view is nudged off the pole, so the two are never parallel.
  let hint = boardUp();
  if (Math.abs(hint.dot(forward)) > 0.9999) hint = axisVectors().Q.clone();
  const right = new T.Vector3().crossVectors(hint, forward).normalize();
  const trueUp = new T.Vector3().crossVectors(forward, right).normalize();

  // Project all eight corners onto the camera basis, so the fit is tight for this angle
  // rather than for a bounding sphere that pads every view by the worst case.
  let halfW = 0, halfH = 0, halfD = 0;
  for (let i = 0; i < 8; i++) {{
    const corner = new T.Vector3(
      (i & 1) ? box.max.x : box.min.x,
      (i & 2) ? box.max.y : box.min.y,
      (i & 4) ? box.max.z : box.min.z
    ).sub(mid);
    halfW = Math.max(halfW, Math.abs(corner.dot(right)));
    halfH = Math.max(halfH, Math.abs(corner.dot(trueUp)));
    halfD = Math.max(halfD, Math.abs(corner.dot(forward)));
  }}
  const MARGIN = 1.14;
  halfW = Math.max(halfW * MARGIN, 1e-4);
  halfH = Math.max(halfH * MARGIN, 1e-4);
  halfD = Math.max(halfD, 1e-4);

  const aspect = VIEW3D.width / VIEW3D.height;
  if (halfW / aspect > halfH) halfH = halfW / aspect;
  halfW = halfH * aspect;

  const distance = cam.isOrthographicCamera
    ? halfD * 6 + 1
    : halfH / Math.tan((cam.fov * Math.PI) / 360) + halfD;

  // The up vector is never reassigned here. OrbitControls captured it already.
  cam.position.copy(mid).addScaledVector(forward, distance);
  if (cam.isOrthographicCamera) {{
    cam.left = -halfW;
    cam.right = halfW;
    cam.top = halfH;
    cam.bottom = -halfH;
    cam.zoom = 1;
  }}
  cam.near = Math.max(1e-4, distance * 0.005);
  cam.far = distance * 40 + 100;
  cam.updateProjectionMatrix();

  VIEW3D.controls.target.copy(mid);
  if (cam.isOrthographicCamera) {{
    // An orthographic camera dollies by changing zoom, so a distance limit does nothing.
    VIEW3D.controls.minZoom = 0.05;
    VIEW3D.controls.maxZoom = 200;
  }} else {{
    VIEW3D.controls.minDistance = distance / 20;
    VIEW3D.controls.maxDistance = distance * 20;
  }}
  VIEW3D.controls.update();
}}

function setView(key) {{
  if (!VIEW3D) return;
  VIEW_STATE.view = key;
  frameView(viewDirection(key));
  markActiveView();
}}

function markActiveView() {{
  const strip = document.getElementById("glb-views");
  if (!strip) return;
  strip.querySelectorAll("[data-view]").forEach(function (el) {{
    el.classList.toggle("on", el.getAttribute("data-view") === VIEW_STATE.view);
  }});
}}

function setProjection(ortho) {{
  // A land pattern is measured, not admired. Parallel edges stay parallel under an
  // orthographic camera, so two pads can be compared by eye. That is why it is default.
  VIEW_STATE.orthographic = ortho;
  if (!VIEW3D) return;
  const T = EEDESIGNFOOTPRINTS3D.THREE;
  const previous = VIEW3D.camera;
  const forward = new T.Vector3().subVectors(previous.position, VIEW3D.controls.target);

  VIEW3D.camera = makeCamera(ortho, VIEW3D.width / VIEW3D.height);
  VIEW3D.camera.up.copy(boardUp());
  VIEW3D.controls.dispose();
  VIEW3D.controls = makeControls(VIEW3D.camera, VIEW3D.renderer.domElement);
  // Keep the angle the reviewer was already looking from, and refit for the new lens.
  frameView(forward.lengthSq() > 1e-12 ? forward : viewDirection(VIEW_STATE.view));
}}

function mount3d(host, b64) {{
  if (!window.EEDESIGNFOOTPRINTS3D) {{ host.textContent = "three.js bundle missing"; return; }}
  const T = EEDESIGNFOOTPRINTS3D.THREE;
  const w = host.clientWidth || 600;
  const h = host.clientHeight || 340;

  const renderer = new T.WebGLRenderer({{ antialias: true }});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(w, h);
  // The GLB carries a linear baseColorFactor, per the glTF specification, so the renderer
  // converts to sRGB on the way out and the board reads as the colour KiCad names.
  renderer.outputColorSpace = T.SRGBColorSpace;
  renderer.toneMapping = T.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.1;
  host.appendChild(renderer.domElement);

  const scene = new T.Scene();
  scene.background = new T.Color(0x1a1a1a);
  const pmrem = new T.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new EEDESIGNFOOTPRINTS3D.RoomEnvironment(), 0.04).texture;

  const camera = makeCamera(VIEW_STATE.orthographic, w / h);
  const controls = makeControls(camera, renderer.domElement);

  VIEW3D = {{ renderer: renderer, controls: controls, camera: camera, scene: scene,
             width: w, height: h, raf: 0 }};

  new EEDESIGNFOOTPRINTS3D.GLTFLoader().parse(b64bytes(b64), "", function (gltf) {{
    scene.add(gltf.scene);

    // Each mesh gets its own material copy, so a slider on one group never moves another.
    VIEW3D.groups = {{ board: [], pads: [], part: [] }};
    gltf.scene.traverse(function (node) {{
      if (!node.isMesh || !node.material) return;
      // Read the group before the clone, so nothing depends on userData surviving it.
      const key = (node.material.userData || {{}}).partGroup || "part";
      node.material = node.material.clone();
      VIEW3D.groups[key].push({{
        mesh: node,
        material: node.material,
        baseOpacity: node.material.opacity
      }});
    }});

    const whole = new T.Box3().setFromObject(gltf.scene);
    const size = whole.getSize(new T.Vector3());
    const dims = [size.x, size.y, size.z];
    VIEW3D.upAxis = dims.indexOf(Math.min.apply(null, dims));

    const content = new T.Box3();
    ["pads", "part"].forEach(function (g) {{
      VIEW3D.groups[g].forEach(function (entry) {{ content.expandByObject(entry.mesh); }});
    }});
    VIEW3D.contentBox = content.isEmpty() ? whole : content;

    // The orbit axis is the board normal, and that is not known until the model is
    // measured. Rebind the controls now, because OrbitControls reads camera.up once.
    VIEW3D.camera.up.copy(boardUp());
    VIEW3D.controls.dispose();
    VIEW3D.controls = makeControls(VIEW3D.camera, VIEW3D.renderer.domElement);

    GROUPS.forEach(function (g) {{ applyGroup(g.key); }});
    setView(VIEW_STATE.view);
  }}, function () {{
    host.innerHTML = "<p class='error-text'>GLB failed to parse</p>";
  }});

  function loop() {{
    if (!VIEW3D) return;
    VIEW3D.raf = requestAnimationFrame(loop);
    VIEW3D.controls.update();
    VIEW3D.renderer.render(VIEW3D.scene, VIEW3D.camera);
  }}
  loop();
}}

function closeDetail() {{
  dispose3d();
  document.getElementById("detail").classList.remove("open");
  selectedIdx = -1;
  renderCategory(currentCat);
}}

function moveSelection(delta) {{
  const items = CATEGORIES[currentCat].items;
  const next = (selectedIdx < 0) ? (delta > 0 ? 0 : items.length - 1) : selectedIdx + delta;
  if (next < 0 || next >= items.length) return;
  openDetail(next, items[next]);
  const card = document.getElementById("card-" + next);
  if (card) card.scrollIntoView({{block: "nearest"}});
}}

function doJump() {{
  const query = document.getElementById("jump-input").value.trim().toLowerCase();
  if (!query) return;
  for (let ci = 0; ci < CATEGORIES.length; ci++) {{
    const items = CATEGORIES[ci].items;
    for (let i = 0; i < items.length; i++) {{
      if (items[i].name.toLowerCase().includes(query)) {{
        renderCategory(ci);
        openDetail(i, items[i]);
        const card = document.getElementById("card-" + i);
        if (card) card.scrollIntoView({{block: "center"}});
        return;
      }}
    }}
  }}
  alert("Not found: " + query);
}}

function onKey(e) {{
  const tag = document.activeElement ? document.activeElement.tagName : "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if (e.key === "j" || e.key === "ArrowDown") moveSelection(+1);
  else if (e.key === "k" || e.key === "ArrowUp") moveSelection(-1);
  else if (e.key === "PageDown") changeCategory(+1);
  else if (e.key === "PageUp") changeCategory(-1);
  else if (e.key === "Escape") closeDetail();
  else if (e.key === "+" || e.key === "=") changeZoom(ZOOM_STEP);
  else if (e.key === "-") changeZoom(1 / ZOOM_STEP);
  else if (e.key === "0") resetZoom();
}}

function escHtml(s) {{
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;")
                  .replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}}

init();
</script>
</body>
</html>
"""


VENDOR_DIR = Path(__file__).parent / "vendor"
"""Where the bundled three.js lives. Its README states how the bundle is built."""


def _three_bundle() -> str:
    """The vendored three.js bundle, inlined.

    A gallery is one self-contained file that opens from `file://`, where a browser blocks
    both a module import and a `fetch`. The bundle is therefore an IIFE pasted into a plain
    script tag. It costs about 750 KB per gallery, once, not once per footprint.

    A missing bundle degrades the page rather than failing the build. Every other panel
    still works, and the 3D panel reports what is wrong.
    """
    bundle = VENDOR_DIR / "three-bundle.js"
    if not bundle.is_file():
        return "/* three-bundle.js is not vendored, so the 3D panel stays empty */"
    return bundle.read_text(encoding="utf-8")


def _glb_base64(path: Path | None) -> str | None:
    """A GLB as base64, or None when there is nothing to show.

    The bytes are embedded rather than linked, for the `file://` reason above.
    """
    if path is None or not path.is_file():
        return None
    return base64.b64encode(path.read_bytes()).decode("ascii")


def build_gallery(
    entries: Sequence[GalleryEntry],
    output_path: Path | str,
    *,
    title: str = "Footprint Preview Gallery",
    stamp: str = "",
) -> Path:
    """Write a self-contained HTML gallery to ``output_path``.

    Every path is written relative to ``output_path``'s own directory, so the page keeps
    working if the whole `.preview/` tree moves as a unit.

    Args:
        entries: One entry per footprint.
        output_path: Where to write the HTML.
        title: Page title and heading.
        stamp: A provenance line under the heading. The caller supplies the time, because
            this module takes no clock reading of its own.

    Returns:
        ``output_path``.
    """
    out = Path(output_path)
    base_dir = out.parent

    def relative(path: Path | None) -> str | None:
        if path is None:
            return None
        return os.path.relpath(path, base_dir).replace("\\", "/")

    by_category: dict[str, list[dict[str, object]]] = {}
    for entry in entries:
        by_category.setdefault(entry.category, []).append(
            {
                "name": entry.name,
                "error": entry.error,
                "findings": list(entry.findings),
                "facts": dict(entry.facts),
                "svg_path": relative(entry.svg_path),
                "glb_b64": _glb_base64(entry.glb_path),
                # The total is the image. The content is the drawing inside it, and the
                # margin is the border between them. The ruler needs all three to place its
                # zero on the footprint origin rather than on the image corner.
                "width_mm": entry.width_mm,
                "height_mm": entry.height_mm,
                "content_width_mm": entry.content_width_mm,
                "content_height_mm": entry.content_height_mm,
                "margin_mm": entry.margin_mm,
                "model_name": entry.model_name,
            }
        )

    categories = [{"name": name, "items": items} for name, items in sorted(by_category.items())]

    document = _HTML_TEMPLATE.format(
        title=html.escape(title),
        stamp=html.escape(stamp),
        three_bundle=_three_bundle(),
        data_json=json.dumps(categories)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026"),
        default_zoom=DEFAULT_ZOOM,
        zoom_step=ZOOM_STEP,
    )

    base_dir.mkdir(parents=True, exist_ok=True)
    out.write_text(document, encoding="utf-8")
    return out
