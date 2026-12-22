// Renders the chart specs from healthsync/charts.py as SVG. No dependencies.
// Chart types: tiles, line, hbar, dumbbell, scatter, table. Each redraws to its container width.
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const PAD = { top: 18, right: 64, bottom: 30, left: 44 };

  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function html(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function fmt(v) {
    if (v == null || Number.isNaN(v)) return "";
    return Math.abs(v) >= 100 ? Math.round(v).toString() : (Math.round(v * 10) / 10).toString();
  }
  function fmtTick(v) {
    return String(Math.round(v * 100) / 100);
  }
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function parseDay(s) {
    const [y, m, d] = s.slice(0, 10).split("-").map(Number);
    return Date.UTC(y, m - 1, d);
  }
  function dayLabel(t, withYear) {
    const d = new Date(t);
    return MONTHS[d.getUTCMonth()] + " " + d.getUTCDate() + (withYear ? ", " + d.getUTCFullYear() : "");
  }

  // A weekly point is placed at the week's first day; name the whole week, and say when it is still under way.
  function weekLabel(t) {
    const end = t + 6 * 864e5;
    const now = new Date();
    const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
    return "Week of " + dayLabel(t, false) + " to " + dayLabel(end, true) + (end >= today ? " (so far)" : "");
  }

  // "Nice" ticks for a numeric range.
  function niceTicks(lo, hi, count) {
    if (lo === hi) { lo -= 1; hi += 1; }
    const raw = (hi - lo) / count;
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
    const nlo = Math.floor(lo / step) * step, nhi = Math.ceil(hi / step) * step;
    const out = [];
    for (let v = nlo; v <= nhi + step / 1e6; v += step) out.push(Math.round(v * 1e6) / 1e6);
    return { ticks: out, lo: nlo, hi: nhi };
  }

  function dateTicks(lo, hi, width) {
    const days = (hi - lo) / 864e5;
    const maxTicks = Math.max(2, Math.floor(width / 90));
    const ticks = [];
    const first = new Date(lo);
    if (days > 3 * 365) {
      const years = Math.ceil(days / 365);
      const step = Math.max(1, Math.ceil(years / maxTicks));
      for (let y = first.getUTCFullYear() + 1; ; y += step) {
        const t = Date.UTC(y, 0, 1);
        if (t > hi) break;
        ticks.push({ t, label: String(y) });
      }
    } else if (days > 120) {
      const months = days / 30.4;
      const step = [1, 2, 3, 6, 12].find((m) => months / m <= maxTicks) || 12;
      let y = first.getUTCFullYear(), m = first.getUTCMonth() + 1;
      m = Math.ceil(m / step) * step;
      for (;;) {
        if (m > 11) { y += Math.floor(m / 12); m %= 12; }
        const t = Date.UTC(y, m, 1);
        if (t > hi) break;
        ticks.push({ t, label: m === 0 ? String(y) : MONTHS[m] + (step >= 3 || ticks.length === 0 ? " " + y : "") });
        m += step;
      }
    } else {
      const step = Math.max(1, Math.ceil(days / maxTicks / 7)) * 7;
      for (let t = lo; t <= hi; t += step * 864e5) ticks.push({ t, label: dayLabel(t, false) });
    }
    return { ticks };
  }

  function tooltip(root) {
    const tip = html("div", "viz-tip");
    tip.hidden = true;
    root.appendChild(tip);
    return {
      show(x, y, lines) {
        tip.innerHTML = "";
        lines.forEach((l, i) => tip.appendChild(html("div", i === 0 ? "viz-tip-head" : "", l)));
        tip.hidden = false;
        const box = root.getBoundingClientRect();
        const w = tip.offsetWidth;
        tip.style.left = Math.min(Math.max(x + 12, 0), box.width - w - 4) + "px";
        tip.style.top = Math.max(y - tip.offsetHeight - 10, 0) + "px";
      },
      hide() { tip.hidden = true; },
    };
  }

  function legend(root, items) {
    const lg = html("div", "viz-legend");
    items.forEach((it) => {
      const k = html("span", "viz-key");
      const sw = html("span", "viz-swatch " + it.cls);
      k.appendChild(sw);
      k.appendChild(document.createTextNode(it.name));
      lg.appendChild(k);
    });
    root.appendChild(lg);
  }

  // ------------------------------------------------------------------ line
  function drawLine(root, spec, width) {
    const isDate = spec.x.kind === "date";
    const xv = (x) => (isDate ? parseDay(x) : x);
    const series = spec.series.map((s) => ({ ...s, pts: s.points.filter((p) => p[1] != null).map((p) => [xv(p[0]), p[1], p[2]]) }));
    const band = spec.band ? spec.band.points.map((p) => [xv(p[0]), p[1], p[2]]) : null;
    const all = series.flatMap((s) => s.pts);
    if (!all.length) return false;
    let xlo = Math.min(...all.map((p) => p[0])), xhi = Math.max(...all.map((p) => p[0]));
    if (xlo === xhi) { xlo -= isDate ? 864e5 * 3 : 1; xhi += isDate ? 864e5 * 3 : 1; }
    let ys = all.map((p) => p[1]).concat(band ? band.flatMap((b) => [b[1], b[2]]) : []).concat((spec.refs || []).map((r) => r.y));
    if (spec.zones && spec.zones.length) {
      // Stretch the axis to the nearest zone boundary above and below the data, so the reading is in context.
      const lo = Math.min(...ys), hi = Math.max(...ys), span = Math.max(hi - lo, Math.abs(hi) * 0.1, 1);
      const bounds = [...new Set(spec.zones.flatMap((z) => [z.min, z.max]).filter((b) => b != null))].sort((a, b) => a - b);
      const below = bounds.filter((b) => b <= lo && b >= lo - span * 1.5).pop();
      const above = bounds.find((b) => b >= hi && b <= hi + span * 1.5);
      ys = ys.concat([below, above].filter((b) => b != null));
    }
    let ylo = spec.y.min != null ? spec.y.min : Math.min(...ys), yhi = spec.y.max != null ? spec.y.max : Math.max(...ys);
    const padY = (yhi - ylo) * 0.08 || 1;
    if (spec.y.min == null) ylo -= padY;
    if (spec.y.max == null) yhi += padY;
    const yt = niceTicks(ylo, yhi, 4);
    if (spec.y.min == null) ylo = yt.lo; if (spec.y.max == null) yhi = yt.hi;
    const H = 240, W = width;
    // Room on the right for the end-of-line labels.
    const endLabel = (s) => fmt(s.pts[s.pts.length - 1][1]) + (series.length > 1 ? " " + s.name.toLowerCase() : "");
    const right = Math.max(PAD.right, ...series.filter((s) => s.pts.length).map((s) => endLabel(s).length * 6.6 + 14));
    const sx = (x) => PAD.left + ((x - xlo) / (xhi - xlo)) * (W - PAD.left - right);
    const sy = (y) => PAD.top + (1 - (y - ylo) / (yhi - ylo)) * (H - PAD.top - PAD.bottom);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": spec.title });

    // Reference zones: faint status-colored bands, each named at the right edge (never color alone).
    (spec.zones || []).forEach((z) => {
      const top = sy(Math.min(z.max != null ? z.max : yhi, yhi)), bot = sy(Math.max(z.min != null ? z.min : ylo, ylo));
      if (bot - top <= 0.5) return;
      el("rect", { x: PAD.left, y: top, width: W - PAD.left - right, height: bot - top, class: "viz-zone viz-zone-" + z.level }, svg);
      if (bot - top >= 12) {
        // Named at the left edge: the right edge carries the latest value's label.
        el("text", { x: PAD.left + 4, y: top + 11, class: "viz-zone-label" }, svg).textContent = z.label;
      }
    });
    (spec.spans || []).forEach((s) => {
      const x0 = Math.max(sx(xv(s.x0)), PAD.left), x1 = Math.min(sx(xv(s.x1)), W - right);
      if (x1 <= x0) return;
      el("rect", { x: x0, y: PAD.top, width: x1 - x0, height: H - PAD.top - PAD.bottom, class: "viz-span" }, svg);
      el("text", { x: x0 + 4, y: PAD.top + 12, class: "viz-annot" }, svg).textContent = s.label;
    });
    yt.ticks.forEach((t) => {
      if (t < ylo || t > yhi) return;
      el("line", { x1: PAD.left, x2: W - right, y1: sy(t), y2: sy(t), class: "viz-grid" }, svg);
      el("text", { x: PAD.left - 6, y: sy(t) + 4, class: "viz-tick", "text-anchor": "end" }, svg).textContent = fmtTick(t);
    });
    let xticks;
    if (isDate) xticks = dateTicks(xlo, xhi, W - PAD.left - right).ticks;
    else xticks = (spec.x.ticks || []).map((t) => ({ t, label: (spec.x.labels || {})[t] || String(t) }));
    xticks.forEach((t) => {
      el("text", { x: sx(t.t), y: H - 8, class: "viz-tick", "text-anchor": "middle" }, svg).textContent = t.label;
    });
    if (band && band.length) {
      const top = band.map((b) => `${sx(b[0])},${sy(b[2])}`).join(" ");
      const bot = band.slice().reverse().map((b) => `${sx(b[0])},${sy(b[1])}`).join(" ");
      el("polygon", { points: top + " " + bot, class: "viz-band" }, svg);
    }
    (spec.refs || []).forEach((r) => {
      el("line", { x1: PAD.left, x2: W - right, y1: sy(r.y), y2: sy(r.y), class: "viz-ref" }, svg);
      el("text", { x: W - right, y: sy(r.y) - 5, class: "viz-annot", "text-anchor": "end" }, svg).textContent = r.label;
    });
    // Context series first, so the primary line sits on top.
    const ordered = series.slice().sort((a, b) => (a.role === "primary") - (b.role === "primary"));
    ordered.forEach((s) => {
      if (!s.pts.length) return;
      const cls = s.role === "primary" ? "viz-line-primary" : "viz-line-context";
      el("polyline", { points: s.pts.map((p) => `${sx(p[0])},${sy(p[1])}`).join(" "), class: cls }, svg);
      if (s.markers || s.pts.length <= 16) {
        s.pts.forEach((p) => el("circle", { cx: sx(p[0]), cy: sy(p[1]), r: 4, class: cls + "-dot" + (p[2] === "calc" ? " viz-dot-calc" : "") }, svg));
      }
      const last = s.pts[s.pts.length - 1];
      el("text", { x: sx(last[0]) + 7, y: sy(last[1]) + 4, class: "viz-label" }, svg).textContent = endLabel(s);
    });
    // Crosshair and tooltip.
    const tip = tooltip(root);
    const cross = el("line", { y1: PAD.top, y2: H - PAD.bottom, class: "viz-cross", visibility: "hidden" }, svg);
    const hit = el("rect", { x: PAD.left, y: PAD.top, width: W - PAD.left - right, height: H - PAD.top - PAD.bottom, class: "viz-hit" }, svg);
    const xsAll = [...new Set(all.map((p) => p[0]))].sort((a, b) => a - b);
    function move(evt) {
      const box = svg.getBoundingClientRect();
      const px = ((evt.clientX - box.left) / box.width) * W;
      const xval = xlo + ((px - PAD.left) / (W - PAD.left - right)) * (xhi - xlo);
      let best = xsAll[0];
      xsAll.forEach((x) => { if (Math.abs(x - xval) < Math.abs(best - xval)) best = x; });
      cross.setAttribute("x1", sx(best)); cross.setAttribute("x2", sx(best)); cross.setAttribute("visibility", "visible");
      const head = isDate ? (spec.x.period === "week" ? weekLabel(best) : dayLabel(best, true)) : (spec.x.labels || {})[best] || String(best);
      const lines = [head];
      series.forEach((s) => {
        const p = s.pts.find((q) => q[0] === best);
        if (p) lines.push(`${s.name}: ${fmt(p[1])} ${spec.y.unit || ""}`.trim() + (p[2] === "calc" ? " (calculated)" : ""));
        const z = p && (spec.zones || []).find((q) => (q.min == null || p[1] >= q.min) && (q.max == null || p[1] < q.max));
        if (z) lines.push(`Zone: ${z.label}`);
      });
      if (band) {
        const b = band.find((q) => q[0] === best);
        if (b) lines.push(`${spec.band.name}: ${fmt(b[1])} to ${fmt(b[2])}`);
      }
      tip.show(((sx(best)) / W) * box.width, ((evt.clientY - box.top)), lines);
    }
    hit.addEventListener("pointermove", move);
    hit.addEventListener("pointerdown", move);
    hit.addEventListener("pointerleave", () => { tip.hide(); cross.setAttribute("visibility", "hidden"); });
    root.appendChild(svg);
    if (series.length > 1) {
      legend(root, series.map((s) => ({ name: s.name, cls: s.role === "primary" ? "viz-sw-primary" : "viz-sw-context" })));
    }
    return true;
  }

  // ------------------------------------------------------------------ horizontal bars
  // Plain rows, or tiered rows (level 0 = group, level 1 = item in the group). Rows marked
  // `few` are small samples and drawn lighter.
  function drawHbar(root, spec, width) {
    const rows = spec.rows || [];
    if (!rows.length) return false;
    const tiered = rows.some((r) => r.level != null);
    const labelW = Math.min(tiered ? 230 : 170, Math.max(110, width * (tiered ? 0.42 : 0.32)));
    const right = 92, top = 8;
    const heights = rows.map((r) => (tiered && r.level === 1 ? 24 : 30));
    const gaps = rows.map((r, i) => (tiered && r.level === 0 && i > 0 ? 10 : 0));
    const plotH = heights.reduce((a, h, i) => a + h + gaps[i], 0);
    const H = top + plotH + 26, W = width;
    const max = Math.max(...rows.map((r) => r.value), spec.ref ? spec.ref.value : 0) * 1.05;
    const sx = (v) => labelW + (v / max) * (W - labelW - right);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": spec.title });
    const tip = tooltip(root);
    const fit = (text, px) => {
      const chars = Math.floor(px / 6.8);
      return text.length > chars ? text.slice(0, Math.max(chars - 1, 4)) + "…" : text;
    };
    let y = top;
    rows.forEach((r, i) => {
      y += gaps[i];
      const rowH = heights[i];
      const child = tiered && r.level === 1;
      const lx = tiered ? (child ? 14 : 0) : labelW - 8;
      const label = el("text", { x: lx, y: y + rowH / 2 + 4, class: child ? "viz-cat-child" : tiered ? "viz-cat-group" : "viz-cat",
        "text-anchor": tiered ? "start" : "end" }, svg);
      label.textContent = tiered ? fit(r.label, labelW - lx - 10) : r.label;
      const w = Math.max(sx(r.value) - labelW, 2);
      const h = rowH - (child ? 8 : 10), by = y + (rowH - h) / 2;
      const cls = "viz-bar" + (child ? " viz-bar-child" : "") + (r.few ? " viz-bar-few" : "");
      // Bar anchored at the baseline, 4px rounded at the data end.
      el("path", { d: `M${labelW},${by} h${Math.max(w - 4, 0)} a4,4 0 0 1 4,4 v${h - 8} a4,4 0 0 1 -4,4 h${-Math.max(w - 4, 0)} z`, class: cls }, svg);
      const val = el("text", { x: labelW + w + 6, y: y + rowH / 2 + 4, class: child ? "viz-label-child" : "viz-label" }, svg);
      val.textContent = fmt(r.value);
      el("text", { x: labelW + w + 6 + 7.5 * fmt(r.value).length + 6, y: y + rowH / 2 + 4, class: "viz-tick" }, svg).textContent = r.note || "";
      const hit = el("rect", { x: 0, y, width: W, height: rowH, class: "viz-hit" }, svg);
      hit.addEventListener("pointermove", (e) => {
        const box = svg.getBoundingClientRect();
        const lines = [r.label, `Median rise: ${fmt(r.value)} mg/dL`, [r.note, r.detail].filter(Boolean).join(", ")];
        if (r.group) lines.push(`Group: ${r.group}`);
        if (r.few) lines.push("Small sample, read as an example");
        tip.show(e.clientX - box.left, e.clientY - box.top, lines);
      });
      hit.addEventListener("pointerleave", () => tip.hide());
      y += rowH;
    });
    if (spec.ref) {
      const x = sx(spec.ref.value);
      el("line", { x1: x, x2: x, y1: top, y2: top + plotH, class: "viz-ref" }, svg);
      el("text", { x, y: H - 6, class: "viz-annot", "text-anchor": "middle" }, svg).textContent = spec.ref.label;
    }
    root.appendChild(svg);
    if (spec.legend_note) root.appendChild(html("div", "viz-note", spec.legend_note));
    return true;
  }

  // ------------------------------------------------------------------ dumbbell
  function drawDumbbell(root, spec, width) {
    const rows = spec.rows || [];
    if (!rows.length) return false;
    const labelW = 96, rowH = 52, top = 10, H = top + rows.length * rowH + 30, W = width, right = 40;
    const vals = rows.flatMap((r) => [r.a, r.b]).concat(spec.ref ? [spec.ref.value] : []);
    const t = niceTicks(Math.min(...vals) - 8, Math.max(...vals) + 8, 4);
    const sx = (v) => labelW + ((v - t.lo) / (t.hi - t.lo)) * (W - labelW - right);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": spec.title });
    t.ticks.forEach((v) => {
      el("line", { x1: sx(v), x2: sx(v), y1: top, y2: top + rows.length * rowH, class: "viz-grid" }, svg);
      el("text", { x: sx(v), y: H - 8, class: "viz-tick", "text-anchor": "middle" }, svg).textContent = fmt(v);
    });
    if (spec.ref) {
      const x = sx(spec.ref.value);
      el("line", { x1: x, x2: x, y1: top, y2: top + rows.length * rowH, class: "viz-ref" }, svg);
    }
    const tip = tooltip(root);
    rows.forEach((r, i) => {
      const y = top + i * rowH + rowH / 2;
      el("text", { x: 0, y: y - 2, class: "viz-cat" }, svg).textContent = r.label;
      el("text", { x: 0, y: y + 13, class: "viz-tick" }, svg).textContent = r.note || "";
      el("line", { x1: sx(r.a), x2: sx(r.b), y1: y, y2: y, class: "viz-connector" }, svg);
      el("circle", { cx: sx(r.a), cy: y, r: 6, class: "viz-line-context-dot" }, svg);
      el("circle", { cx: sx(r.b), cy: y, r: 6, class: "viz-line-primary-dot" }, svg);
      el("text", { x: sx(r.a), y: y - 11, class: "viz-label", "text-anchor": "middle" }, svg).textContent = fmt(r.a);
      el("text", { x: sx(r.b), y: y - 11, class: "viz-label", "text-anchor": "middle" }, svg).textContent = fmt(r.b);
      const hit = el("rect", { x: 0, y: y - rowH / 2, width: W, height: rowH, class: "viz-hit" }, svg);
      hit.addEventListener("pointermove", (e) => {
        const box = svg.getBoundingClientRect();
        tip.show(e.clientX - box.left, e.clientY - box.top, [r.label, `${spec.names[0]}: ${fmt(r.a)}`, `${spec.names[1]}: ${fmt(r.b)}`, r.note || ""]);
      });
      hit.addEventListener("pointerleave", () => tip.hide());
    });
    root.appendChild(svg);
    legend(root, [{ name: spec.names[0], cls: "viz-sw-context" }, { name: spec.names[1], cls: "viz-sw-primary" }]);
    if (spec.ref) root.appendChild(html("div", "viz-note", "Dashed line: " + spec.ref.label));
    return true;
  }

  // ------------------------------------------------------------------ scatter
  function drawScatter(root, spec, width) {
    const pts = spec.points || [];
    if (!pts.length) return false;
    const H = 280, W = width;
    const xt = niceTicks(0, Math.max(...pts.map((p) => p.x)), 5);
    const yt = niceTicks(Math.min(0, ...pts.map((p) => p.y)), Math.max(...pts.map((p) => p.y)), 4);
    const pad = { ...PAD, right: 20, bottom: 40 };
    const sx = (x) => pad.left + ((x - xt.lo) / (xt.hi - xt.lo)) * (W - pad.left - pad.right);
    const sy = (y) => pad.top + (1 - (y - yt.lo) / (yt.hi - yt.lo)) * (H - pad.top - pad.bottom);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": spec.title });
    yt.ticks.forEach((t) => {
      el("line", { x1: pad.left, x2: W - pad.right, y1: sy(t), y2: sy(t), class: "viz-grid" }, svg);
      el("text", { x: pad.left - 6, y: sy(t) + 4, class: "viz-tick", "text-anchor": "end" }, svg).textContent = fmt(t);
    });
    xt.ticks.forEach((t) => {
      el("text", { x: sx(t), y: H - 22, class: "viz-tick", "text-anchor": "middle" }, svg).textContent = fmt(t);
    });
    el("text", { x: W - pad.right, y: H - 6, class: "viz-tick", "text-anchor": "end" }, svg).textContent = spec.x.unit;
    el("text", { x: pad.left, y: pad.top - 6, class: "viz-tick" }, svg).textContent = spec.y.unit;
    if (spec.trend) {
      const y0 = spec.trend.intercept + spec.trend.slope * xt.lo, y1 = spec.trend.intercept + spec.trend.slope * xt.hi;
      el("line", { x1: sx(xt.lo), x2: sx(xt.hi), y1: sy(y0), y2: sy(y1), class: "viz-ref" }, svg);
    }
    const tip = tooltip(root);
    pts.forEach((p) => {
      el("circle", { cx: sx(p.x), cy: sy(p.y), r: 4, class: "viz-scatter-dot" }, svg);
      const hit = el("circle", { cx: sx(p.x), cy: sy(p.y), r: 10, class: "viz-hit" }, svg);
      hit.addEventListener("pointermove", (e) => {
        const box = svg.getBoundingClientRect();
        tip.show(e.clientX - box.left, e.clientY - box.top, [p.label, `${fmt(p.x)} g carbs, rise ${fmt(p.y)} mg/dL`, (p.when || "").replace("T", " ")]);
      });
      hit.addEventListener("pointerleave", () => tip.hide());
    });
    root.appendChild(svg);
    return true;
  }

  // ------------------------------------------------------------------ tiles and tables
  function drawTiles(root, spec) {
    const wrap = html("div", "viz-tiles");
    spec.tiles.forEach((t) => {
      const tile = html("div", "viz-tile");
      tile.appendChild(html("div", "viz-tile-label", t.label));
      tile.appendChild(html("div", "viz-tile-value", t.value));
      tile.appendChild(html("div", "viz-tile-context", t.context));
      if (t.status) tile.appendChild(html("div", "viz-tile-status", t.status));
      wrap.appendChild(tile);
    });
    root.appendChild(wrap);
    return true;
  }

  function tableView(spec, open) {
    const det = html("details", "viz-table");
    if (open) det.open = true;
    det.appendChild(html("summary", "", open ? "Table" : "Show the numbers"));
    const box = html("div", "viz-table-scroll");
    const t = html("table");
    const head = html("tr");
    spec.table.columns.forEach((c) => head.appendChild(html("th", "", c)));
    t.appendChild(head);
    spec.table.rows.forEach((r) => {
      const tr = html("tr");
      r.forEach((c) => tr.appendChild(html("td", "", c == null ? "" : typeof c === "number" ? fmt(c) : String(c))));
      t.appendChild(tr);
    });
    box.appendChild(t);
    det.appendChild(box);
    return det;
  }

  const DRAW = { line: drawLine, hbar: drawHbar, dumbbell: drawDumbbell, scatter: drawScatter, tiles: drawTiles };

  function render(card, spec) {
    card.innerHTML = "";
    if (spec.type === "heading") {
      card.className = "viz-section";
      card.appendChild(html("h2", "viz-section-title", spec.title));
      return;
    }
    card.appendChild(html("h2", "viz-title", spec.title));
    if (spec.subtitle) card.appendChild(html("p", "viz-subtitle", spec.subtitle));
    const plot = html("div", "viz-plot");
    card.appendChild(plot);
    const width = Math.max(280, Math.floor(plot.clientWidth || card.clientWidth));
    let drawn = spec.type === "table";
    if (DRAW[spec.type]) drawn = DRAW[spec.type](plot, spec, width);
    if (!drawn) plot.appendChild(html("p", "viz-empty", spec.empty || "No data yet."));
    if (spec.note) card.appendChild(html("p", "viz-note", spec.note));
    if (spec.zone_source) {
      const p = html("p", "viz-note", "Zones: ");
      if (spec.zone_url && /^https:\/\//.test(spec.zone_url)) {
        const a = html("a", "", spec.zone_source);
        a.href = spec.zone_url; a.target = "_blank"; a.rel = "noopener noreferrer";
        p.appendChild(a);
      } else p.appendChild(document.createTextNode(spec.zone_source));
      if (spec.zone_note) p.appendChild(document.createTextNode(". " + spec.zone_note));
      card.appendChild(p);
    }
    if (spec.table && spec.table.rows.length) card.appendChild(tableView(spec, spec.type === "table"));
  }

  function renderAll() {
    const data = JSON.parse(document.getElementById("chart-data").textContent);
    const host = document.getElementById("charts");
    host.innerHTML = "";
    if (!data.length) {
      host.appendChild(html("p", "viz-empty", host.dataset.empty || "No data yet."));
      return;
    }
    data.forEach((spec) => {
      const card = html("section", "viz-card");
      card.id = spec.id;
      host.appendChild(card);
      render(card, spec);
    });
  }

  let lastWidth = 0, timer;
  window.addEventListener("resize", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (Math.abs(window.innerWidth - lastWidth) > 30) { lastWidth = window.innerWidth; renderAll(); }
    }, 150);
  });
  document.addEventListener("DOMContentLoaded", () => {
    lastWidth = window.innerWidth;
    renderAll();
    // The cards are drawn after the page loads, so go to a linked chart (#hrv from a home tile) now.
    const target = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (target) target.scrollIntoView();
  });
})();
