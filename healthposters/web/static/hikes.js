/* Hikes: one list of hiking workouts drives three views: trends across all hikes, one hike in
   detail (route map and elevation profile, linked), and a comparison of several hikes.
   Plain JS, no libraries. Data comes from /jobs/<jid>/api/hikes and /api/hikes/<id>. */
{
const JID = document.body.dataset.jid, $ = id => document.getElementById(id);
const INK = "#1d1d1b", ACC = "#d2572b", FAINT = "#a39c8e", FILL = "#d9d1c2", GREYS = ["#8c8475", "#b1a893", "#6f685c", "#c4bba7", "#9d9482"];
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
let HIKES = [], BYID = {}, ROUTES = {}, DETAIL = {}, IMP = true;
let S = {view: "all", one: null, sel: [], q: "", kind: "all", sort: "date", band: 3000, cur: null};
try { const s = JSON.parse(localStorage.getItem("hikes:" + JID) || "{}"); ["view", "one", "sel", "kind", "sort", "band"].forEach(k => { if (s[k] != null) S[k] = s[k] }) } catch (e) {}
const save = () => { try { localStorage.setItem("hikes:" + JID, JSON.stringify({view: S.view, one: S.one, sel: S.sel, kind: S.kind, sort: S.sort, band: S.band})) } catch (e) {} };

// ---------- units
const FT = 3.28084, MI = 1.609344;
const DU = () => IMP ? MI : 1, DL = () => IMP ? "mi" : "km", EF = () => IMP ? FT : 1, EL = () => IMP ? "ft" : "m";
const dist = km => { const v = km / DU(); return v.toFixed(v < 10 ? 1 : 0) + " " + DL() };
const elev = m => Math.round(m * EF()).toLocaleString() + " " + EL();
const rate = (m, s) => Math.round(m * EF() / (s / 3600)).toLocaleString() + " " + EL() + "/h";
const dur = s => { const t = Math.round(s / 60), h = Math.floor(t / 60), m = t % 60; return h ? h + " h " + String(m).padStart(2, "0") : m + " min" };
const clock = t => { const s = ((t % 86400) + 86400) % 86400, h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return (h % 12 || 12) + ":" + String(m).padStart(2, "0") + (h < 12 ? "am" : "pm") };
const pace = kmh => { if (!kmh || kmh < .3) return "–"; const p = 60 * DU() / kmh; return Math.floor(p) + ":" + String(Math.round(p % 1 * 60)).padStart(2, "0") + " /" + DL() };
const dateOf = h => new Date(h.start_local * 1000);      // local wall-clock time, read as UTC
const day = h => dateOf(h).toLocaleDateString(undefined, {day: "numeric", month: "short", year: "numeric", timeZone: "UTC"});
const longDay = h => dateOf(h).toLocaleDateString(undefined, {weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC"});
const year = h => dateOf(h).getUTCFullYear();
const BANDS = () => IMP ? [1000, 3000, 5000] : [300, 1000, 1500];

// ---------- data
async function getJSON(url) { const r = await fetch(url); if (!r.ok) throw new Error((await r.text()).slice(0, 200) || r.status); return r.json() }
async function detail(id) {
  if (!DETAIL[id]) DETAIL[id] = getJSON(`/jobs/${JID}/api/hikes/${id}`).then(derive);
  return DETAIL[id];
}
function derive(h) {   // points arrive as [x, y, elevation, local seconds, hr, day, km, climbed so far, descended so far]
  const P = h.pts.map(r => ({x: r[0], y: r[1], e: r[2], t: r[3], hr: r[4] < 0 ? null : r[4], day: r[5], d: r[6], cu: r[7] || 0, cd: r[8] || 0})), n = P.length;
  h.P = P; h.es = P.map(p => p.e); h.multi = h.days > 1;
  h.transfers = h.transfers || []; h.transfers.forEach(t => { if (P[t.i]) P[t.i].tr = t.km });
  h.gaps = h.gaps || []; h.gaps.forEach(i => { if (P[i]) P[i].gap = true });
  let pc = 0; P.forEach((p, i) => { if (i && (p.day !== P[i - 1].day || p.tr != null || p.gap)) pc++; p.pc = pc });   // a piece: walked without a night, a ride or a pause   // a piece: walked without a night or a ride
  h.spd = P.map((_, i) => { const a = Math.max(0, i - 4), b = Math.min(n - 1, i + 4); if (P[a].pc !== P[b].pc) return null; let dt = 0; for (let j = a + 1; j <= b; j++) { const x = P[j].t - P[j - 1].t; if (x < 300) dt += x } return dt > 0 ? (P[b].d - P[a].d) / (dt / 3600) : null });
  h.grd = P.map((_, i) => { const a = Math.max(0, i - 5), b = Math.min(n - 1, i + 5), dd = (P[b].d - P[a].d) * 1000; return P[a].pc === P[b].pc && dd > 0 ? (h.es[b] - h.es[a]) / dd : 0 });
  h.dayIdx = []; for (let d = 0; d < h.days; d++) { let a = -1, b = -1; for (let i = 0; i < n; i++) if (P[i].day === d) { if (a < 0) a = i; b = i } if (a >= 0) h.dayIdx.push([a, b]) }
  h.joins = []; h.recs.forEach((r, j) => { const nx = h.recs[j + 1]; if (nx && nx.day === r.day && !nx.transfer) { const i = P.findIndex(p => p.t >= nx.a); if (i > 0) h.joins.push(i) } });
  h.hi = h.es.indexOf(Math.max(...h.es));
  return h;
}

// ---------- the list
function visible() {
  const q = S.q.trim().toLowerCase();
  const L = HIKES.filter(h => (S.kind === "all" || (S.kind === "multi") === (h.days > 1)) && (!q || h.name.toLowerCase().includes(q) || h.date.includes(q)));
  const key = {date: h => h.start_local, dist: h => h.dist, up: h => h.up, top: h => h.top}[S.sort];
  return L.sort((a, b) => key(b) - key(a));
}
function glyph(h, size = 40) {
  const pts = h.glyph, pad = 5, s = size - 2 * pad;
  const w = Math.max(...pts.map(p => p[0])), hh = Math.max(...pts.map(p => p[1])), ox = (size - w * s) / 2, oy = (size - hh * s) / 2;
  const d = pts.map((p, i) => (i ? "L" : "M") + (ox + p[0] * s).toFixed(1) + " " + (size - oy - p[1] * s).toFixed(1)).join("");
  return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" aria-hidden="true" style="width:${size}px;height:${size}px;background:var(--card);border-radius:8px"><path d="${d}" fill="none" stroke="${INK}" stroke-width="1.1" stroke-linejoin="round"/></svg>`;
}
function list() {
  const L = visible();
  $("list").innerHTML = L.length ? L.map(h => `<div class="row${S.view === "one" && S.one === h.id ? " sel" : ""}" data-k="${h.id}" tabindex="0" role="button" aria-label="${esc(h.name)}, ${day(h)}">
    <input type="checkbox" aria-label="Add ${esc(h.name)}, ${day(h)}, to the comparison" data-c="${h.id}" ${S.sel.includes(h.id) ? "checked" : ""}>${glyph(h)}
    <div><b>${esc(h.name)}${h.repeats > 1 ? `<button class="rep" data-route="${h.route}" title="Compare all ${h.repeats}">×${h.repeats}</button>` : ""}</b><div class="m">${day(h)}${h.days > 1 ? ` · ${h.days} days` : ""}</div></div>
    <div class="r">${dist(h.dist)}<br>${elev(h.up)}</div></div>`).join("") : `<p class="empty" style="padding:20px 14px">No hikes match.</p>`;
  $("selinfo").textContent = S.sel.length ? `${S.sel.length} ticked` : "Tick hikes to compare them";
  $("cmp").disabled = S.sel.length < 2;
}
function tabs() {
  $("tabs").innerHTML = [["all", "All hikes"], ["one", "One hike"], ["cmp", `Compare${S.sel.length > 1 ? " (" + S.sel.length + ")" : ""}`]]
    .map(([k, l]) => `<button aria-pressed="${S.view === k}" data-v="${k}" ${k === "cmp" && S.sel.length < 2 ? "disabled" : ""}>${l}</button>`).join("");
}

// ---------- chart helpers
function frame(svg, h) { const W = svg.clientWidth || 700; svg.setAttribute("viewBox", `0 0 ${W} ${h}`); svg.style.height = h + "px"; return W }
function nice(lo, hi, n) { const span = hi - lo || 1, raw = span / n, p = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 2.5, 5, 10].map(x => x * p).find(x => span / x <= n) || p * 10; const out = []; for (let v = Math.ceil(lo / st) * st; v <= hi + 1e-9; v += st) out.push(+v.toFixed(6)); return out }
const T = (x, y, t, a = "start", c = "#6b665d", sz = 11.5, w = 400) => `<text x="${x}" y="${y}" text-anchor="${a}" font-size="${sz}" font-weight="${w}" fill="${c}">${esc(t)}</text>`;
const halo = (x, y, t, a = "middle") => `<text x="${x}" y="${y}" text-anchor="${a}" font-size="11.5" fill="${INK}" stroke="#e9e3d7" stroke-width="4" paint-order="stroke">${esc(t)}</text>`;
const mix = v => { v = Math.max(0, Math.min(1, v)); const a = [29, 29, 27], b = [210, 87, 43]; return `rgb(${a.map((x, j) => Math.round(x + (b[j] - x) * v)).join(",")})` };
const idxAt = (h, d) => { let lo = 0, hi = h.P.length - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (h.P[m].d < d) lo = m + 1; else hi = m } return lo };
const live = [];

// ---------- map: one route, or several overlaid
function drawMap(svg, hs, o = {}) {
  const all = []; hs.forEach(h => h.P.forEach(p => all.push(p)));
  let bb = [Math.min(...all.map(p => p.x)), Math.min(...all.map(p => p.y)), Math.max(...all.map(p => p.x)), Math.max(...all.map(p => p.y))];
  const pad = Math.max(bb[2] - bb[0], bb[3] - bb[1]) * .07 + .1; bb = [bb[0] - pad, bb[1] - pad, bb[2] + pad, bb[3] + pad];
  const W = svg.clientWidth || 600, Hh = o.zoom && svg._H ? svg._H : Math.round(W * Math.max(o.min || .55, Math.min(o.max || 1, (bb[3] - bb[1]) / (bb[2] - bb[0])))); svg._H = Hh; frame(svg, Hh);
  const sc0 = Math.min(W / (bb[2] - bb[0]), Hh / (bb[3] - bb[1])), fit = {cx: (bb[0] + bb[2]) / 2, cy: (bb[1] + bb[3]) / 2, k: 1};
  if (!o.zoom) svg._view = null;
  const v = svg._view || fit, sc = sc0 * v.k;
  const X = x => W / 2 + (x - v.cx) * sc, Y = y => Hh / 2 - (y - v.cy) * sc;
  let g = ""; const placed = [];
  const lbl = (x, y, t, side) => { const w = t.length * 6.2; for (const [dx, dy] of [[0, side > 0 ? 19 : -11], [0, side > 0 ? -11 : 19], [w / 2 + 9, 4], [-w / 2 - 9, 4]]) { const bx = [x + dx - w / 2, y + dy - 11, x + dx + w / 2, y + dy + 3]; if (!placed.some(q => bx[0] < q[2] && bx[2] > q[0] && bx[1] < q[3] && bx[3] > q[1])) { placed.push(bx); return halo(x + dx, y + dy, t) } } return "" };
  const marks = [];                          // hover details for each mark: our own tooltip (a <title> is slow, and the cursor dot covers the mark)
  const tip = (t, x, y, sub = "") => { marks.push({x, y, t, sub}); return "" };
  hs.forEach((h, j) => {
    const P = h.P, col = o.colors ? o.colors[j] : INK;
    let d = "", dash = "";
    for (let i = 0; i < P.length; i++) { const brk = i && P[i].pc !== P[i - 1].pc; d += (i && !brk ? "L" : "M") + X(P[i].x).toFixed(1) + " " + Y(P[i].y).toFixed(1);
      if (brk && Math.hypot(P[i].x - P[i - 1].x, P[i].y - P[i - 1].y) > .03) dash += `M${X(P[i - 1].x).toFixed(1)} ${Y(P[i - 1].y).toFixed(1)}L${X(P[i].x).toFixed(1)} ${Y(P[i].y).toFixed(1)}` }
    g += `<path d="${d}" stroke="${col}" stroke-width="${o.w || 1.6}" stroke-linejoin="round" stroke-linecap="round" fill="none"/>`;
    if (dash) g += `<path d="${dash}" stroke="${col}" stroke-width="1.2" stroke-dasharray="3 4" fill="none"/>`;
    if (o.marks) {
      const at = i => [X(P[i].x), Y(P[i].y)];
      h.transfers.forEach(t => { const [x0, y0] = at(t.i - 1), [x1, y1] = at(t.i); g += `<path d="M${x0} ${y0}L${x1} ${y1}" stroke="transparent" stroke-width="12">${tip("Transfer", (x0 + x1) / 2, (y0 + y1) / 2, `A ride of ${dist(t.km)} before day ${P[t.i].day + 1}`)}</path>` });
      h.gaps.forEach(i => { if (P[i].tr != null) return; const [x0, y0] = at(i - 1), [x1, y1] = at(i); g += `<path d="M${x0} ${y0}L${x1} ${y1}" stroke="transparent" stroke-width="12">${tip("Paused", (x0 + x1) / 2, (y0 + y1) / 2, `No points for ${dist(Math.hypot(P[i].x - P[i - 1].x, P[i].y - P[i - 1].y))}, ${clock(P[i - 1].t)} to ${clock(P[i].t)}`)}</path>` });
      h.joins.forEach(i => { const [x, y] = at(i); g += `<rect x="${x - 3.5}" y="${y - 3.5}" width="7" height="7" transform="rotate(45 ${x} ${y})" fill="#e9e3d7" stroke="${INK}" stroke-width="1.3">${tip("Recordings joined", x, y, `One stopped at ${clock(P[i - 1].t)}, the next began at ${clock(P[i].t)}`)}</rect>` });
      { const [x, y] = at(0), th = h.place && h.place.trailhead; g += `<circle cx="${x}" cy="${y}" r="5.5" fill="${ACC}">${tip(th ? "Start · " + th : "Start", x, y, `${clock(P[0].t)} · ${elev(h.es[0])}`)}</circle>` + lbl(x, y, th ? th : "Start", 1) }
      if (Math.hypot(P[0].x - P.at(-1).x, P[0].y - P.at(-1).y) > .15) { const [x, y] = at(P.length - 1); g += `<rect x="${x - 4}" y="${y - 4}" width="8" height="8" fill="${INK}">${tip("Finish", x, y, `${clock(P.at(-1).t)} · ${elev(h.es.at(-1))}`)}</rect>` + lbl(x, y, "Finish", 1) }
      const tp = (h.pois || []).find(q => P[q.i] && Math.abs(P[q.i].d - P[h.hi].d) < .3);
      { const [x, y] = at(h.hi); g += `<path d="M${x - 5} ${y + 4}L${x} ${y - 5}L${x + 5} ${y + 4}Z" fill="${INK}" stroke="#f3efe6" stroke-width="1">${tip((tp ? tp.name + " · " : "Top · ") + elev(h.top), x, y, `Highest point${h.multi ? " · day " + (P[h.hi].day + 1) : ""} · ${clock(P[h.hi].t)}`)}</path>` + lbl(x, y - 3, (tp ? tp.name + " " : "Top ") + elev(h.top), -1) }
      // summits and passes on the way: hover for the name and height; labelled where there's room
      (h.pois || []).forEach(q => { if (!P[q.i] || q === tp || (tp && q.name === tp.name)) return; const [x, y] = at(q.i), pass = q.kind === "saddle";
        g += pass ? `<path d="M${x - 5} ${y - 4}Q${x} ${y + 1} ${x + 5} ${y - 4}M${x - 5} ${y + 4}Q${x} ${y - 1} ${x + 5} ${y + 4}" stroke="${INK}" stroke-width="1.6" fill="none"/>`
                  : `<path d="M${x - 4} ${y + 3}L${x} ${y - 4}L${x + 4} ${y + 3}Z" fill="#f3efe6" stroke="${INK}" stroke-width="1.3"/>`;
        tip(`${q.name} · ${elev(q.ele)}`, x, y, `${{saddle: "Pass", peak: "Summit", volcano: "Volcano", hill: "Hill"}[q.kind] || ""} · ${dist(P[q.i].d)} in`);
        g += lbl(x, y, `${q.name} ${elev(q.ele)}`, -1) });
      // nights: numbered, no text on the map (the day-by-day table has them); hover for the height
      h.dayIdx.slice(0, -1).forEach(([, e], k) => { const [x, y] = at(e); const nx = P[e + 1];
        g += `<g>${tip(`${h.camps[k] || "Night " + (k + 1)} · ${elev(h.es[e])}`, x, y, `Day ${k + 1} ended ${clock(P[e].t)}${nx ? `, day ${k + 2} began ${clock(nx.t)}` : ""} · ${dist(P[e].d)} in`)}<circle cx="${x}" cy="${y}" r="7.5" fill="${INK}" stroke="#f3efe6" stroke-width="1.5"/><text x="${x}" y="${y + 3.4}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#f3efe6">${k + 1}</text></g>` });
    }
  });
  if (!o.small) { let n = .01; for (const c of [.01, .02, .05, .1, .2, .5, 1, 2, 5, 10, 20, 50]) if (c * DU() * sc < W * .2) n = c; const w = n * DU() * sc; g += `<g transform="translate(${W - w - 6},${Hh - 8})"><path d="M0 0H${w}" stroke="${INK}"/><path d="M0 -3V3M${w} -3V3" stroke="${INK}"/>${T(w / 2, -6, n + " " + DL(), "middle")}</g>` }
  g += `<g class="mpick"></g><g class="cur"></g>`; svg.innerHTML = g;
  for (let k = live.length - 1; k >= 0; k--) if (live[k].svg === svg) live.splice(k, 1);
  if (S.pick && hs.length === 1) pickOnMaps();
  live.push({kind: "map", svg, hs, X, Y});
  const pt = e => { const r = svg.getBoundingClientRect(); return [(e.clientX - r.left) * W / r.width, (e.clientY - r.top) * Hh / r.height] };
  const wrap = svg.parentElement && svg.parentElement.classList.contains("mapwrap") ? svg.parentElement : null;
  let tipEl = wrap && wrap.querySelector(".maptip"); if (wrap && !tipEl) { tipEl = document.createElement("div"); tipEl.className = "maptip"; wrap.appendChild(tipEl) }
  const showTip = (mx, my) => { if (!tipEl) return false; let m = null, md = 196; for (const q of marks) { const dd = (q.x - mx) ** 2 + (q.y - my) ** 2; if (dd < md) { md = dd; m = q } }
    if (!m) { tipEl.style.display = "none"; return false }
    const r = svg.getBoundingClientRect(), k = r.width / W; tipEl.innerHTML = `<b>${esc(m.t)}</b>${m.sub ? `<span>${esc(m.sub)}</span>` : ""}`; tipEl.style.display = "block";
    tipEl.style.left = Math.min(m.x * k + 12, r.width - tipEl.offsetWidth - 4) + "px"; tipEl.style.top = Math.max(0, m.y * k - tipEl.offsetHeight - 10) + "px"; return true };
  svg.onpointermove = e => { if (svg._drag) return; const [mx, my] = pt(e); if (showTip(mx, my)) { setCur(null); return } let best = null, bd = 700;
    hs.forEach(h => { for (let i = 0; i < h.P.length; i += 2) { const dx = X(h.P[i].x) - mx, dy = Y(h.P[i].y) - my, dd = dx * dx + dy * dy; if (dd < bd) { bd = dd; best = {h, i} } } });
    setCur(best ? best.h.P[best.i].d : null) };
  svg.onpointerleave = () => { if (!svg._drag) setCur(null); if (tipEl) tipEl.style.display = "none" };
  if (!o.zoomable) return;
  // zoom: the buttons, double-click, pinch or ⌘/Ctrl + scroll; drag to move once zoomed in
  const keep = vw => {   // some of the route always stays in the box: pull the view back to the nearest point if it all left
    const s1 = sc0 * vw.k, hx = W / 2 / s1 * .8, hy = Hh / 2 / s1 * .8; let best = null, bd = Infinity;
    for (let i = 0; i < all.length; i += 3) { const p = all[i], dx = Math.max(0, Math.abs(p.x - vw.cx) - hx), dy = Math.max(0, Math.abs(p.y - vw.cy) - hy), dd = dx * dx + dy * dy; if (dd < bd) { bd = dd; best = p } if (!dd) return vw }
    if (!best) return vw;
    return {...vw, cx: Math.max(best.x - hx, Math.min(best.x + hx, vw.cx)), cy: Math.max(best.y - hy, Math.min(best.y + hy, vw.cy))} };
  const redraw = () => { if (svg._raf) return; svg._raf = requestAnimationFrame(() => { svg._raf = 0; drawMap(svg, hs, {...o, zoom: true}); setCur(S.cur) }) };
  svg._zoom = (f, px = W / 2, py = Hh / 2) => { const cur = svg._view || fit, s1 = sc0 * cur.k, x = cur.cx + (px - W / 2) / s1, y = cur.cy - (py - Hh / 2) / s1;
    const k = Math.max(1, Math.min(200, cur.k * f)), s2 = sc0 * k;
    svg._view = k === 1 ? null : keep({k, cx: x - (px - W / 2) / s2, cy: y + (py - Hh / 2) / s2}); redraw() };
  svg._fit = () => { svg._view = null; redraw() };
  svg.onwheel = e => { if (!(e.ctrlKey || e.metaKey)) return; e.preventDefault(); const [px, py] = pt(e); svg._zoom(Math.exp(-e.deltaY * .01), px, py) };
  svg.ondblclick = e => { e.preventDefault(); const [px, py] = pt(e); svg._zoom(2, px, py) };
  svg.onpointerdown = e => { if (!svg._view) return; svg._drag = {p: pt(e), v: {...svg._view}}; svg.setPointerCapture(e.pointerId); svg.style.cursor = "grabbing" };
  svg.addEventListener("pointermove", e => { const dg = svg._drag; if (!dg) return; const [mx, my] = pt(e), s1 = sc0 * dg.v.k; svg._view = keep({...dg.v, cx: dg.v.cx - (mx - dg.p[0]) / s1, cy: dg.v.cy + (my - dg.p[1]) / s1}); redraw() });
  svg.onpointerup = svg.onpointercancel = () => { svg._drag = null; svg.style.cursor = "" };
  svg.style.cursor = svg._view ? "grab" : "";
}
function mapCard(id, h) {   // a map with zoom buttons and a key to its marks
  const key = [h && h.days > 1 ? `<span><i class="k-night">1</i>night</span>` : "", `<span><i class="k-top"></i>top</span>`,
    h && (h.pois || []).some(q => q.kind !== "saddle") ? `<span><i class="k-peak"></i>summit</span>` : "", h && (h.pois || []).some(q => q.kind === "saddle") ? `<span><i class="k-pass">)(</i>pass</span>` : "",
    h && h.joins && h.joins.length ? `<span><i class="k-join"></i>recordings joined</span>` : "", h && (h.transfers.length || h.gaps.length) ? `<span><i class="k-dash"></i>${h.transfers.length ? "ride" : ""}${h.transfers.length && h.gaps.length ? " or " : ""}${h.gaps.length ? "paused" : ""}</span>` : ""].filter(Boolean).join("");
  return `<div class="mapwrap"><svg id="${id}" role="img" aria-label="Route map"></svg>
    <div class="zoom" role="group" aria-label="Zoom the map"><button data-zoom="in" data-map="${id}" aria-label="Zoom in">+</button><button data-zoom="out" data-map="${id}" aria-label="Zoom out">−</button><button data-zoom="fit" data-map="${id}">Fit</button></div></div>
    <div class="mapkey">${h ? key : ""}<span class="dim">Pinch or ⌘/Ctrl-scroll to zoom, drag to move, hover a mark for details</span></div>`;
}
// ---------- elevation profile by distance: hover for the mile and height, drag to measure a stretch
function drawProfile(svg, hs, o = {}) {
  const one = hs.length === 1, Hh = (o.h || 190) + (one && hs[0].pois && hs[0].pois.length ? 16 : 0), W = frame(svg, Hh), ml = 50, mr = 6, mb = 22, mt = one && hs[0].pois && hs[0].pois.length ? (hs[0].multi ? 40 : 26) : 20;
  const d1 = Math.max(...hs.map(h => h.P.at(-1).d));
  let lo = Infinity, hi = -Infinity; hs.forEach(h => h.es.forEach(e => { lo = Math.min(lo, e); hi = Math.max(hi, e) })); const pe = (hi - lo) * .1 + 15; lo -= pe; hi += pe * .5;
  const X = d => ml + d / (d1 || 1) * (W - ml - mr), Y = e => mt + (hi - e) / (hi - lo) * (Hh - mt - mb); let g = "";
  nice(lo * EF(), hi * EF(), 4).forEach(v => { const y = Y(v / EF()); g += `<path d="M${ml} ${y}H${W - mr}" stroke="#d8d0c1"/>` + T(ml - 6, y + 4, v.toLocaleString(), "end") });
  nice(0, d1 / DU(), 6).forEach(v => g += T(X(v * DU()), Hh - 5, v + " " + DL(), "middle"));
  g += `<g class="pick"></g>`;
  hs.forEach((h, j) => { const P = h.P, col = o.colors ? o.colors[j] : INK;
    if (one) {
      if (h.multi) h.dayIdx.forEach(([a, b], k) => { const xa = X(P[a].d), xb = X(P[b].d); g += T((xa + xb) / 2, Math.min(mt - 6, 13), "Day " + (k + 1), "middle"); if (k) g += `<path d="M${xa} ${mt}V${Hh - mb}" stroke="${FAINT}" stroke-dasharray="2 3"/>` });
      h.transfers.forEach(t => { const x = X(P[t.i].d), ya = Y(h.es[t.i - 1]), yb = Y(h.es[t.i]); g += `<path d="M${x} ${ya}V${yb}" stroke="${INK}" stroke-dasharray="2 3"/>` + T(x + 5, Math.min(ya, yb) - 6, "Transfer", "start") });
      let f = `M${X(P[0].d)} ${Hh - mb}`; for (let i = 0; i < P.length; i++) f += `L${X(P[i].d).toFixed(1)} ${Y(h.es[i]).toFixed(1)}`; g += `<path d="${f}L${X(P.at(-1).d)} ${Hh - mb}Z" fill="${FILL}"/>`;
    }
    let d = ""; for (let i = 0; i < P.length; i++) d += (i && P[i].pc === P[i - 1].pc ? "L" : "M") + X(P[i].d).toFixed(1) + " " + Y(h.es[i]).toFixed(1);
    g += `<path d="${d}" stroke="${col}" stroke-width="${hs.length > 1 ? 1.3 : 1.5}" fill="none"/>`;
    if (one && h.pois) { const placed = [];   // summits and passes: a tick and a name, where they fit
      h.pois.forEach(q => { const p = P[q.i]; if (!p) return; const x = X(p.d), y = Y(h.es[q.i]), w = q.name.length * 6 + 8;
        g += `<path d="M${x} ${y - 3}V${y - 12}" stroke="${INK}"/>`;
        if (!placed.some(r => Math.abs(r - x) < w)) { placed.push(x); g += `<text x="${x}" y="${y - 15}" text-anchor="middle" font-size="11" fill="${INK}" stroke="#e9e3d7" stroke-width="3.5" paint-order="stroke">${esc(q.name)}</text>` } }) }
  });
  g += `<g class="cur"></g><rect x="${ml}" y="0" width="${W - ml - mr}" height="${Hh}" fill="transparent" style="cursor:crosshair"/>`; svg.innerHTML = g;
  for (let k = live.length - 1; k >= 0; k--) if (live[k].svg === svg) live.splice(k, 1);
  live.push({kind: "prof", svg, hs, X, Y, m: [mt, Hh - mb]});
  const wrap = svg.parentElement; wrap.classList.add("profwrap");
  let tipEl = wrap.querySelector(".maptip"); if (!tipEl) { tipEl = document.createElement("div"); tipEl.className = "maptip"; wrap.appendChild(tipEl) }
  let out = wrap.querySelector(".pickout"); if (one && !out) { out = document.createElement("div"); out.className = "pickout"; wrap.appendChild(out) }
  const at = e => { const r = svg.getBoundingClientRect(); return Math.max(0, Math.min(d1, ((e.clientX - r.left) * W / r.width - ml) / (W - ml - mr) * d1)) };
  const showTip = (e, d) => { const r = svg.getBoundingClientRect(), wr = wrap.getBoundingClientRect(), h = hs[0], i = idxAt(h, d), p = h.P[i];
    const rows = hs.length > 1 ? hs.map((h2, j) => d <= h2.P.at(-1).d ? `<span><i style="display:inline-block;width:10px;height:3px;vertical-align:middle;margin-right:5px;background:${o.colors ? o.colors[j] : INK}"></i>${elev(h2.es[idxAt(h2, d)])}</span>` : "").join("") : `<span>${h.multi ? "Day " + (p.day + 1) + " · " : ""}${clock(p.t)} · grade ${Math.round(h.grd[i] * 100)}%</span>`;
    tipEl.innerHTML = `<b>${dist(d)} · ${elev(h.es[i])}</b>${rows}`; tipEl.style.display = "block";
    const x = r.left - wr.left + X(d) * r.width / W; tipEl.style.left = Math.max(0, Math.min(x + 12, wr.width - tipEl.offsetWidth - 2)) + "px"; tipEl.style.top = "0px" };
  const pickG = svg.querySelector(".pick");
  const drawPick = (a, b) => { if (one) { S.pick = a == null ? null : (a < b ? [a, b] : [b, a]); pickOnMaps() }
    if (a == null) { pickG.innerHTML = ""; if (out) out.innerHTML = `<span class="dim">Drag across the profile to measure a stretch.</span>`; return }
    const [d0, d2] = a < b ? [a, b] : [b, a]; pickG.innerHTML = `<rect x="${X(d0)}" y="${mt}" width="${Math.max(1, X(d2) - X(d0))}" height="${Hh - mt - mb}" fill="${ACC}" fill-opacity=".14"/><path d="M${X(d0)} ${mt}V${Hh - mb}M${X(d2)} ${mt}V${Hh - mb}" stroke="${ACC}"/>`;
    if (!out) return; const h = hs[0], i = idxAt(h, d0), k = idxAt(h, d2), up = h.P[k].cu - h.P[i].cu, dn = h.P[k].cd - h.P[i].cd;
    let t = 0; for (let q = i + 1; q <= k; q++) { const dt = h.P[q].t - h.P[q - 1].t; if (h.P[q].pc === h.P[q - 1].pc && dt < 300) t += dt }
    const run = (h.P[k].d - h.P[i].d) * 1000, net = h.es[k] - h.es[i];
    out.innerHTML = `<b>${dist(d0)} to ${dist(d2)}</b> <span>${dist(d2 - d0)}</span><span>↑ ${elev(up)}</span><span>↓ ${elev(dn)}</span><span>${elev(h.es[i])} → ${elev(h.es[k])}</span>${run > 50 ? `<span>average grade ${(net / run * 100).toFixed(0)}%</span>` : ""}${t ? `<span>${dur(t)} moving${up > 20 && t > 120 ? " · " + rate(up, t) : ""}</span>` : ""}<button class="mini" data-clearpick>Clear</button>` };
  drawPick(svg._pick ? svg._pick[0] : null, svg._pick ? svg._pick[1] : null);
  svg.onpointerdown = e => { if (!one) return; svg._dragD = at(e); svg._moved = false; svg.setPointerCapture(e.pointerId) };
  svg.onpointermove = e => { const d = at(e); setCur(d); showTip(e, d);
    if (svg._dragD != null) { if (Math.abs(X(d) - X(svg._dragD)) > 3) svg._moved = true; if (svg._moved) { svg._pick = [svg._dragD, d]; drawPick(svg._dragD, d) } } };
  svg.onpointerup = svg.onpointercancel = () => { if (svg._dragD != null && !svg._moved) { svg._pick = null; drawPick(null) } svg._dragD = null };
  svg.onpointerleave = () => { if (svg._dragD == null) { setCur(null); tipEl.style.display = "none" } };
  svg._clearPick = () => { svg._pick = null; drawPick(null) };
}
// the stretch picked on the profile, drawn in orange on the map
function pickOnMaps() {
  for (const v of live) { if (v.kind !== "map") continue; const el = v.svg.querySelector(".mpick"); if (!el) continue;
    if (!S.pick || v.hs.length !== 1) { el.innerHTML = ""; continue }
    const h = v.hs[0], a = idxAt(h, S.pick[0]), b = idxAt(h, S.pick[1]); let d = "";
    for (let i = a; i <= b; i++) d += (i > a && h.P[i].pc === h.P[i - 1].pc ? "L" : "M") + v.X(h.P[i].x).toFixed(1) + " " + v.Y(h.P[i].y).toFixed(1);
    el.innerHTML = `<path d="${d}" stroke="${ACC}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" fill="none" opacity=".85"/>` }
}
// ---------- the cursor: a distance along the hike(s), drawn on every map and profile
function setCur(d) {
  S.cur = d;
  for (const v of live) { const el = v.svg.querySelector(".cur"); if (!el) continue; if (d == null) { el.innerHTML = ""; continue } let s = "";
    v.hs.forEach((h, j) => { if (d > h.P.at(-1).d + .05 || d < 0) return; const i = idxAt(h, d);
      if (v.kind === "map") s += `<circle cx="${v.X(h.P[i].x)}" cy="${v.Y(h.P[i].y)}" r="${v.hs.length > 1 ? 4.5 : 6}" fill="${ACC}" stroke="#f3efe6" stroke-width="2"/>`;
      else { const x = v.X(h.P[i].d); if (!j) s += `<path d="M${x} ${v.m[0]}V${v.m[1]}" stroke="${INK}" stroke-opacity=".35"/>`; s += `<circle cx="${x}" cy="${v.Y(h.es[i])}" r="4" fill="${ACC}" stroke="#f3efe6" stroke-width="1.5"/>` } });
    el.innerHTML = s }
  const h = S.view === "one" ? CURRENT : null;
  if (h) { document.querySelectorAll(".read").forEach(el => el.innerHTML = readout(h, d));
    document.querySelectorAll("tr[data-s]").forEach(tr => tr.classList.toggle("on", d != null && +tr.dataset.s === Math.floor(d / DU()) + 1)) }
}
function readout(h, d) {
  const it = (k, v) => `<div>${k}<b>${v}</b></div>`;
  if (d == null || d < 0) return it("Distance", "–") + it("Time", "–") + it("Elevation", "–") + it("Heart rate", "–") + it("Pace", "–") + it("Grade", "–");   // same size as the numbers: nothing moves
  const i = idxAt(h, d), p = h.P[i];
  return it("Distance", dist(p.d)) + it(h.multi ? "Day " + (p.day + 1) : "Time", clock(p.t)) + it("Elevation", elev(h.es[i])) + it("Heart rate", p.hr ? p.hr + " bpm" : "–") + it("Pace", pace(h.spd[i])) + it("Grade", Math.round(h.grd[i] * 100) + "%");
}

// ---------- one hike
function splits(h) {
  const P = h.P, U = DU(), out = []; let a = 0;
  for (let k = 1; ; k++) { let b = P.findIndex(p => p.d >= k * U); const last = b < 0; if (last) b = P.length - 1;
    let t = 0, hr = 0, n = 0, up = 0, dn = 0; for (let i = a + 1; i <= b; i++) { if (P[i].pc === P[i - 1].pc) { const dt = P[i].t - P[i - 1].t; if (dt < 300) t += dt; } if (P[i].hr) { hr += P[i].hr; n++ } }
    up = P[b].cu - P[a].cu; dn = P[b].cd - P[a].cd;
    const len = (P[b].d - P[a].d) / U; if (len > .05) out.push({k, len, t, up, dn, hr: n ? hr / n : null, day: P[b].day}); if (last || k > 400) break; a = b }
  return out;
}
let CURRENT = null;
function recNote(h) {   // how the recordings became one hike, in words
  const R = h.recs, out = [`${R.length} hiking workouts, one ${h.multi ? "trek" : "hike"}.`];
  const split = R.findIndex((r, j) => R[j + 1] && R[j + 1].day === r.day && !R[j + 1].transfer);
  if (split >= 0) out.push(`On day ${R[split].day + 1} a recording stopped and the next began soon after on the same spot (◇ on the map).`);
  R.forEach((r, j) => { if (r.transfer) { const t = h.transfers.find(x => h.P[x.i].day === r.day) || h.transfers[0]; out.push(`Before day ${r.day + 1}, a ride${t ? ` of ${dist(t.km)}` : ""} to where the walk went on (dashed on the map).`) } });
  const nights = R.filter((r, j) => ((R[j + 1] ? R[j + 1].day : h.days) - r.day) > 1).length;
  if (nights) out.push(`${nights === 1 ? "One recording" : nights + " recordings"} ran through a night, paused and resumed the next morning.`);
  else if (h.multi) out.push("Each day began within a kilometre of the previous day's finish.");
  return out.join(" ");
}
function oneView(h) {
  const sp = splits(h), mx = Math.max(...sp.map(s => s.up)) || 1, bestUp = sp.filter(s => s.t > 300).reduce((a, s) => s.up / s.t > a.up / a.t ? s : a, sp[0]);
  const fig = (v, k) => `<div><b>${v}</b><span>${k}</span></div>`;
  let zone = `<p class="dim">No heart rate was recorded on this hike.</p>`;
  if (h.hrAvg) { const Z = [[0, 110, "Easy"], [110, 125, "Steady"], [125, 140, "Working"], [140, 999, "Hard"]], zt = Z.map(() => 0); let tot = 0;
    for (let i = 1; i < h.P.length; i++) { const p = h.P[i]; if (p.pc !== h.P[i - 1].pc || !p.hr) continue; const dt = Math.min(300, p.t - h.P[i - 1].t); tot += dt; zt[Z.findIndex(z => p.hr >= z[0] && p.hr < z[1])] += dt }
    if (tot) zone = `<div style="display:flex;height:8px;border-radius:4px;overflow:hidden;gap:2px;margin:4px 0 6px">${Z.map((z, j) => `<div style="width:${zt[j] / tot * 100}%;background:${mix(j / 3)}"></div>`).join("")}</div>
      <div class="dim">${Z.map((z, j) => zt[j] ? `${z[2]} ${Math.round(zt[j] / tot * 100)}%` : "").filter(Boolean).join(" · ")} · highest ${Math.round(h.hrMax)} bpm</div>` }
  let recs = "";
  if (h.recs.length > 1) { const d0 = Math.floor(h.recs[0].a / 86400), span = Math.floor(h.recs.at(-1).b / 86400) - d0 + 1, pos = t => (Math.floor(t / 86400) - d0 + Math.max(0, Math.min(1, ((t % 86400) / 3600 - 4) / 16))) / span * 100;
    recs = `<div class="card"><h2>Joined from ${h.recs.length} recordings</h2><div style="position:relative;height:34px;margin:6px 0">${h.recs.map((r, j) => `<div style="position:absolute;left:${pos(r.a)}%;width:${Math.max(.8, pos(r.b) - pos(r.a))}%;top:${h.recs[j - 1] && h.recs[j - 1].day === r.day ? 12 : 2}px;height:7px;border-radius:4px;background:${INK}"></div>`).join("")}
      ${Array.from({length: span}, (_, k) => `<div style="position:absolute;left:${k / span * 100}%;top:22px;font-size:11px;color:var(--faint)">${k + 1}</div>`).join("")}</div>
      <p class="note">${recNote(h)} Days run 4am to 8pm.</p>
      <p class="note">Wrongly joined? Split it before ${h.recs.slice(1).map(r => `<button class="mini" data-split="${r.id}">day ${r.day + 1}${h.recs.filter(x => x.day === r.day).length > 1 ? `, ${clock(r.a)}` : ""}</button>`).join(" ")}</p></div>` }
  return `<div class="grid two"><div class="card">${mapCard("m1", h)}</div>
    <div class="card" style="display:flex;flex-direction:column;gap:16px"><div class="figs">${fig(dist(h.dist), h.multi ? h.days + " days" : "distance")}${fig(elev(h.up), "climbed · " + ({watch: "by your watch", mixed: "partly by your watch", gps: "from GPS altitude"}[h.climb_from] || "from GPS altitude"))}${fig(dur(h.mv), "moving" + (h.multi ? "" : " · " + dur(h.elapsed) + " in all"))}${fig(elev(h.top), "top")}
      ${fig(h.vam ? rate(h.vam, 3600) : "–", "climbing rate")}${fig(h.hrAvg ? Math.round(h.hrAvg) + " bpm" : "–", "average heart rate")}</div>
      <div class="read"></div><div><h2 style="margin:0 0 4px">Heart rate</h2>${zone}</div></div></div>
  <div class="card" style="margin-top:16px"><div><svg id="p1" role="img" aria-label="Elevation profile"></svg></div></div>
  <div class="grid two" style="margin-top:16px;align-items:start"><div class="card"><h2>${IMP ? "Mile" : "Kilometre"} splits</h2><div class="scroll"><table><thead><tr><th>${IMP ? "Mile" : "Km"}</th><th>Time</th><th>Pace</th><th>Up</th><th></th><th>Down</th><th>HR</th></tr></thead><tbody>
    ${sp.map(s => `<tr data-s="${s.k}"><td>${s.k}${s.len < .95 ? ` <span class="dim">${s.len.toFixed(2)}</span>` : ""}${h.multi && sp.find(x => x.day === s.day) === s ? ` <span class="dim">day ${s.day + 1}</span>` : ""}</td><td>${dur(s.t)}</td><td>${s.t ? pace(s.len * DU() / (s.t / 3600)) : "–"}</td><td>${Math.round(s.up * EF())}</td>
    <td style="width:40px"><i style="display:block;height:5px;border-radius:3px;background:${s === bestUp ? ACC : INK};width:${(s.up / mx * 100).toFixed(0)}%"></i></td><td>${Math.round(s.dn * EF())}</td><td>${s.hr ? Math.round(s.hr) : "–"}</td></tr>`).join("")}</tbody></table></div>
    <p class="note">${IMP ? "Feet" : "Metres"} up and down. <span style="color:var(--acc)">Orange</span>: fastest climbing ${IMP ? "mile" : "kilometre"}.</p></div>
    <div class="grid">${h.multi ? `<div class="card"><h2>Day by day</h2><div class="scroll" style="max-height:none"><table><thead><tr><th>Day</th><th>${DL()}</th><th>Up</th><th>Hours</th><th style="text-align:left">Slept at</th></tr></thead><tbody>${h.dayIdx.map(([a, b], k) => { const up = h.P[b].cu - h.P[a].cu;
      return `<tr><td>${k + 1}</td><td>${((h.P[b].d - h.P[a].d) / DU()).toFixed(1)}</td><td>${Math.round(up * EF()).toLocaleString()}</td><td>${((h.P[b].t - h.P[a].t) / 3600).toFixed(1)}</td><td style="text-align:left;white-space:normal">${k < h.dayIdx.length - 1 ? `${esc(h.camps[k] || "")}<span class="dim"> · ${elev(h.es[b])}</span>` : "Finish"}</td></tr>` }).join("")}</tbody></table></div></div>` : ""}
    <div class="card"><h2>Going up and coming down</h2><div class="figs">${fig(dur(h.aT), "going up · " + (h.aT ? rate(h.aUp, h.aT) : "–"))}${fig(dur(h.dT), "coming down · " + (h.dT ? rate(h.dDn, h.dT) : "–"))}</div>
      ${bestUp ? `<p class="note">Fastest climbing ${IMP ? "mile" : "kilometre"}: ${bestUp.k}, ${elev(bestUp.up)} in ${dur(bestUp.t)}.</p>` : ""}</div>
    ${recs}</div></div>`;
}

// ---------- all hikes: trends
function allView() {
  const sum = f => HIKES.reduce((a, h) => a + f(h), 0), fig = (v, k) => `<div><b>${v}</b><span>${k}</span></div>`, yrs = [...new Set(HIKES.map(year))].sort();
  const Y = yrs.map(y => { const hs = HIKES.filter(h => year(h) === y); return {y, n: hs.length, d: hs.reduce((a, h) => a + h.dist, 0) / DU(), u: hs.reduce((a, h) => a + h.up, 0) * EF()} }), md = Math.max(...Y.map(r => r.d)), mu = Math.max(...Y.map(r => r.u));
  const oldest = HIKES.reduce((a, h) => h.start_local < a.start_local ? h : a, HIKES[0]), newest = HIKES.reduce((a, h) => h.start_local > a.start_local ? h : a, HIKES[0]);
  return `<div class="figs" style="margin-bottom:16px">${fig(HIKES.length, "hikes")}${fig(Math.round(sum(h => h.dist) / DU()).toLocaleString() + " " + DL(), "walked")}${fig(Math.round(sum(h => h.up) * EF()).toLocaleString() + " " + EL(), "climbed")}${fig(elev(Math.max(...HIKES.map(h => h.top))), "highest point")}${fig(Math.round(sum(h => h.mv) / 3600) + " h", "moving")}</div>
  <div class="grid two"><div class="card"><h2 style="margin:0">Climbing rate, hike by hike</h2><div class="dim">${IMP ? "Feet" : "Metres"} gained per hour on slopes steeper than 4%. Each dot is a hike; the line is the trend.</div><div><svg id="vam" role="img" aria-label="Climbing rate over time"></svg></div></div>
  <div class="card"><div class="head"><div><h2 style="margin:0">Climbing rate by altitude</h2><div class="dim">${IMP ? "Feet" : "Metres"} gained per hour in each band of height above sea level, year by year. Each line is a band.</div></div>
    <div class="seg" role="group" aria-label="Altitude bands">${BANDS().map(b => `<button aria-pressed="${S.band === b}" data-band="${b}">${b.toLocaleString()} ${EL()}</button>`).join("")}</div></div><div><svg id="alt" role="img" aria-label="Climbing rate by altitude band, per year"></svg></div></div></div>
  <div class="card" style="margin-top:16px"><h2 style="margin:0">How high, each day</h2><div class="dim">The highest point you stood on, every day of every hike. Hover a stem for the day, click to open the hike.</div><div class="regkey" id="topsKey"></div><div><svg id="tops" role="img" aria-label="Highest point of each hiking day, over time, coloured by region"></svg></div></div>
  <div class="grid two" style="margin-top:16px"><div class="card"><h2 style="margin:0">Average heart rate, hike by hike</h2><div class="dim">Each dot is a hike; the line is the trend.</div><div><svg id="hra" role="img" aria-label="Average heart rate over time"></svg></div></div>
  <div class="card"><h2>Year by year</h2><div class="yrs"><div class="y dim"><span></span><span>${IMP ? "Miles" : "Kilometres"}</span><span>${IMP ? "Feet" : "Metres"} climbed</span></div>${Y.reverse().map(r => `<div class="y"><b style="font-weight:500">${r.y}</b><div><i style="width:${r.d / md * 100}%"></i><span class="dim">${Math.round(r.d)} ${DL()} · ${r.n} hike${r.n === 1 ? "" : "s"}</span></div><div><i class="c" style="width:${r.u / mu * 100}%"></i><span class="dim">${Math.round(r.u).toLocaleString()} ${EL()}</span></div></div>`).join("")}</div></div></div>
  <p class="note">From ${day(oldest)} to ${day(newest)}. Hover a dot for the hike, click to open it.</p>`;
}
// hover tooltips for a chart: the nearest point within reach; ``pts`` are [{x, y, html, open}] in chart units
function chartTip(svg, pts, W, Hh) {
  const wrap = svg.parentElement; wrap.classList.add("profwrap");
  let el = wrap.querySelector(".maptip"); if (!el) { el = document.createElement("div"); el.className = "maptip"; wrap.appendChild(el) }
  let ring = svg.querySelector(".hl"); if (!ring) { svg.insertAdjacentHTML("beforeend", `<circle class="hl" r="7" fill="none" stroke="${ACC}" stroke-width="2" style="display:none;pointer-events:none"/>`); ring = svg.querySelector(".hl") }
  const near = e => { const r = svg.getBoundingClientRect(), mx = (e.clientX - r.left) * W / r.width, my = (e.clientY - r.top) * Hh / r.height; let m = null, md = 400; for (const q of pts) { const dd = (q.x - mx) ** 2 + (q.y - my) ** 2; if (dd < md) { md = dd; m = q } } return m };
  svg.onpointermove = e => { const m = near(e); if (!m) { el.style.display = "none"; ring.style.display = "none"; svg.style.cursor = ""; return }
    const r = svg.getBoundingClientRect(), wr = wrap.getBoundingClientRect(), k = r.width / W;
    el.innerHTML = m.html; el.style.display = "block"; ring.setAttribute("cx", m.x); ring.setAttribute("cy", m.y); ring.style.display = "";
    const x = r.left - wr.left + m.x * k, y = r.top - wr.top + m.y * k;
    el.style.left = (x + 14 + el.offsetWidth > wr.width ? x - el.offsetWidth - 14 : x + 14) + "px"; el.style.top = Math.max(0, y - el.offsetHeight / 2) + "px"; svg.style.cursor = m.open ? "pointer" : "" };
  svg.onpointerleave = () => { el.style.display = "none"; ring.style.display = "none" };
  svg.onclick = e => { const m = near(e); if (m && m.open) { S.one = m.open; S.view = "one"; save(); render(); window.scrollTo({top: 0}) } };
}
const hikeTip = (h, extra = "") => `<b>${esc(h.name)}</b><span>${day(h)}${h.days > 1 ? ` · ${h.days} days` : ""}</span><span>${dist(h.dist)} · ${elev(h.up)} climbed · top ${elev(h.top)}</span>${extra ? `<span>${extra}</span>` : ""}`;
function yearAxis(g, x0, x1, X, mt, Hh, mb) {
  for (let y = new Date(x0).getUTCFullYear(); y <= new Date(x1).getUTCFullYear() + 1; y++) { const t = Date.UTC(y, 0, 1); if (t > x0 && t < x1) g.push(`<path d="M${X(t)} ${mt}V${Hh - mb}" stroke="#d8d0c1"/>` + T(X(t) + 4, Hh - 6, String(y))) }
}
function scatter(svg, f, o) {
  const Hh = 240, W = frame(svg, Hh), ml = 50, mr = 10, mt = 10, mb = 24;
  const pts = HIKES.map(h => ({h, x: +dateOf(h), y: f(h)})).filter(p => p.y > 0).sort((a, b) => a.x - b.x);
  if (pts.length < 2) { svg.innerHTML = T(ml, 40, "Not enough hikes yet."); return }
  const x0 = pts[0].x - 1e9, x1 = pts.at(-1).x + 1e9, ys = pts.map(p => p.y), lo = Math.min(...ys) * .92, hi = Math.max(...ys) * 1.05;
  const X = t => ml + (t - x0) / (x1 - x0) * (W - ml - mr), Yf = v => mt + (hi - v) / (hi - lo) * (Hh - mt - mb);
  let g = ""; nice(lo, hi, 4).forEach(v => { g += `<path d="M${ml} ${Yf(v)}H${W - mr}" stroke="#d8d0c1"/>` + T(ml - 6, Yf(v) + 4, Math.round(v).toLocaleString(), "end") });
  const ax = []; yearAxis(ax, x0, x1, X, mt, Hh, mb); g += ax.join("");
  let d = ""; pts.forEach((p, i) => { const w = pts.filter(q => Math.abs(q.x - p.x) < 1.6e10).map(q => q.y).sort((a, b) => a - b); d += (i ? "L" : "M") + X(p.x).toFixed(1) + " " + Yf(w[w.length >> 1]).toFixed(1) });
  g += `<path d="${d}" stroke="${ACC}" stroke-width="2" fill="none" stroke-linejoin="round"/>`;
  pts.forEach(p => g += `<circle cx="${X(p.x)}" cy="${Yf(p.y)}" r="${p.h.days > 1 ? 5 : 3.6}" fill="${p.h.days > 1 ? "none" : INK}" stroke="${INK}" stroke-width="1.3"/>`);
  svg.innerHTML = g;
  chartTip(svg, pts.map(p => ({x: X(p.x), y: Yf(p.y), open: p.h.id, html: hikeTip(p.h, `${o.label}: ${o.fmt(p.y)}`)})), W, Hh);
  if (pts.length >= 6) { const k = Math.ceil(pts.length / 3), med = v => v.sort((a, b) => a - b)[v.length >> 1], a = med(pts.slice(0, k).map(p => p.y)), b = med(pts.slice(-k).map(p => p.y)); svg.parentElement.insertAdjacentHTML("afterend", `<p class="note">${o.say((b - a) / a * 100, a, b)}</p>`) }
}
// climbing rate in each altitude band, year by year: one line per band
function altChart(svg) {
  const Hh = 250, W = frame(svg, Hh), ml = 50, mr = 92, mt = 12, mb = 24, band = S.band, key = (IMP ? "ft" : "m") + band, yrs = [...new Set(HIKES.map(year))].sort();
  const cell = {};   // band -> year -> [climbed, seconds, hikes]
  HIKES.forEach(h => { for (const [b, v] of Object.entries((h.bands || {})[key] || {})) { const c = ((cell[b] = cell[b] || {})[year(h)] = cell[b][year(h)] || [0, 0, 0]); c[0] += v[0]; c[1] += v[1]; c[2]++ } });
  const bands = Object.keys(cell).map(Number).sort((a, b) => a - b).map(b => ({b, pts: yrs.filter(y => cell[b][y] && cell[b][y][1] > 900).map(y => ({y, v: cell[b][y][0] * EF() / (cell[b][y][1] / 3600), s: cell[b][y][1], n: cell[b][y][2]}))})).filter(r => r.pts.length);
  if (!bands.length) { svg.innerHTML = T(ml, 40, "Not enough climbing yet."); frame(svg, 60); return }
  const vs = bands.flatMap(r => r.pts.map(q => q.v)), lo = Math.min(...vs) * .85, hi = Math.max(...vs) * 1.08, y0 = yrs[0], y1 = yrs.at(-1);
  const X = y => y1 === y0 ? (ml + W - mr) / 2 : ml + 10 + (y - y0) / (y1 - y0) * (W - ml - mr - 20), Yf = v => mt + (hi - v) / (hi - lo) * (Hh - mt - mb); let g = "";
  nice(lo, hi, 4).forEach(v => { g += `<path d="M${ml} ${Yf(v)}H${W - mr}" stroke="#d8d0c1"/>` + T(ml - 6, Yf(v) + 4, Math.round(v).toLocaleString(), "end") });
  yrs.forEach(y => g += T(X(y), Hh - 6, String(y), "middle"));
  const k = v => v >= 1000 ? (v / 1000).toLocaleString() + "k" : String(v), name = b => `${k(b * band)}–${k((b + 1) * band)} ${EL()}`;
  const col = j => bands.length === 1 ? INK : mix(j / (bands.length - 1)), tips = [], ends = [];
  bands.forEach((r, j) => { const c = col(j);
    g += `<path d="${r.pts.map((q, i) => (i ? "L" : "M") + X(q.y) + " " + Yf(q.v)).join("")}" stroke="${c}" stroke-width="1.8" fill="none"/>` + r.pts.map(q => `<circle cx="${X(q.y)}" cy="${Yf(q.v)}" r="3.2" fill="${c}"/>`).join("");
    r.pts.forEach(q => tips.push({x: X(q.y), y: Yf(q.v), html: `<b>${name(r.b)} · ${q.y}</b><span>${Math.round(q.v).toLocaleString()} ${EL()}/h climbing</span><span>${dur(q.s)} climbing on ${q.n} hike${q.n === 1 ? "" : "s"}</span>`}));
    const e = r.pts.at(-1); ends.push({y: Yf(e.v), x: X(e.y), t: name(r.b), c}) });
  ends.sort((a, b) => a.y - b.y); for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 13) ends[i].y = ends[i - 1].y + 13;
  ends.forEach(e => g += T(W - mr + 8, e.y + 4, e.t, "start", e.c, 11.5, 500));
  svg.innerHTML = g; chartTip(svg, tips, W, Hh);
}
// how high, each day: a stem for every day of every hike up to that day's high point, coloured by
// region of the world; the highest hikes are labelled
const REGION_COL = {"Americas": "#2f6b55", "Europe": "#d2572b", "South Asia": "#d9a43a", "East & Southeast Asia": "#3f7cb0",
  "Middle East & Africa": "#8e5ea2", "Oceania": "#4f9c97", "Unknown": "#b8ae98"};
function topChart(svg) {
  const pts = []; HIKES.forEach(h => (h.dayTops || []).forEach((d, k) => pts.push({h, k, t: d[0] * 1000, e: d[1]})));
  if (!pts.length) { svg.innerHTML = T(10, 30, "No hikes yet."); frame(svg, 50); return }
  const regs = Object.keys(REGION_COL).filter(r => HIKES.some(h => (h.region || "Unknown") === r));
  const leg = $("topsKey"); if (leg) leg.innerHTML = regs.map(r => `<span><i style="background:${REGION_COL[r]}"></i>${r === "East & Southeast Asia" ? "Southeast Asia" : r}</span>`).join("");
  const Hh = 400, W = frame(svg, Hh), ml = 56, mr = 12, mt = 20, mb = 24;
  const ts = pts.map(p => p.t), x0 = Math.min(...ts) - 2e9, x1 = Math.max(...ts) + 2e9, hi = Math.max(...pts.map(p => p.e), 1) * 1.1;
  const X = t => ml + (t - x0) / (x1 - x0) * (W - ml - mr), Yf = m => mt + (hi - Math.max(0, m)) / hi * (Hh - mt - mb); let g = "";
  nice(0, hi * EF(), 6).forEach(v => { const y = Yf(v / EF()); g += `<path d="M${ml} ${y}H${W - mr}" stroke="#d8d0c1"/>` + T(ml - 6, y + 4, v.toLocaleString() + " " + EL(), "end") });
  const ax = []; yearAxis(ax, x0, x1, X, mt, Hh, mb); g += ax.join("").replace(/<path[^>]*>/g, "");   // years only, no lines
  const col = h => REGION_COL[h.region] || REGION_COL.Unknown;
  pts.sort((a, b) => a.e - b.e).forEach(p => { const x = X(p.t).toFixed(1), y = Yf(p.e).toFixed(1), c = col(p.h);
    g += `<path d="M${x} ${Yf(0)}V${y}" stroke="${c}" stroke-width="1.4" opacity=".75"/><circle cx="${x}" cy="${y}" r="2.8" fill="${c}"/>` });
  g += `<path d="M${ml} ${Yf(0)}H${W - mr}" stroke="#bdb4a3"/>`;
  // labels: each hike's top, highest first, where there's room
  const tops = HIKES.map(h => { const d = (h.dayTops || []).reduce((a, q) => q[1] > a[1] ? q : a, [0, -1]); return {h, t: d[0] * 1000, e: d[1]} }).filter(q => q.e > 0).sort((a, b) => b.e - a.e);
  const seen = new Set(), named = q => !/, /.test(q.h.name);   // real hike names get first pick of the space, then place names
  tops.sort((a, b) => named(b) - named(a));
  const placed = [], cut = tops.length > 12 ? tops.map(q => q.e).sort((a, b) => b - a)[Math.min(tops.length - 1, 40)] : 0;
  for (const q of tops) { if (q.e < cut || placed.length >= 18 || seen.has(q.h.name)) continue; seen.add(q.h.name);
    const x = X(q.t), y = Yf(q.e), t = `${q.h.name.length > 26 ? q.h.name.slice(0, 25) + "…" : q.h.name} · ${Math.round(q.e * EF()).toLocaleString()}`, w = t.length * 6.3;
    // beside the dot first, then lifted or dropped with a thin leader line, where the cluster is busy
    for (const [dx, dy] of [[6, 0], [-6, 0], [10, -16], [-10, -16], [10, 16], [-10, 16], [14, -32], [-14, -32], [14, 32], [-14, 32], [18, -48], [-18, -48], [18, 48], [-18, 48]]) {
      const lx = x + dx, ly = y + dy, a = dx > 0 ? "start" : "end", bx = a === "start" ? [lx, ly - 13, lx + w, ly + 1] : [lx - w, ly - 13, lx, ly + 1];
      if (bx[0] < ml || bx[2] > W - mr || bx[1] < 2 || bx[3] > Yf(0) - 4 || placed.some(r => bx[0] < r[2] && bx[2] > r[0] && bx[1] < r[3] && bx[3] > r[1])) continue;
      placed.push(bx); if (dy) g += `<path d="M${x} ${y}L${lx} ${ly - 4}" stroke="${FAINT}" stroke-width=".8"/>`;
      g += `<text x="${lx}" y="${ly - 3}" text-anchor="${a}" font-size="11.5" font-weight="500" fill="${INK}" stroke="#e9e3d7" stroke-width="3.5" paint-order="stroke">${esc(t)}</text>`; break } }
  svg.innerHTML = g;
  chartTip(svg, pts.map(p => ({x: X(p.t), y: Yf(p.e), open: p.h.id,
    html: `<b>${esc(p.h.name)}</b><span>${new Date(p.t).toLocaleDateString(undefined, {day: "numeric", month: "short", year: "numeric", timeZone: "UTC"})}${p.h.days > 1 ? ` · day ${p.k + 1} of ${p.h.days}` : ""}</span><span>Highest point ${elev(p.e)}</span>`})), W, Hh);
}

// ---------- compare
function roleColors(hs) { const fast = hs.reduce((a, h) => h.mv < a.mv ? h : a, hs[0]), late = hs.reduce((a, h) => h.start_local > a.start_local ? h : a, hs[0]); let g = 0; return hs.map(h => h === fast ? ACC : h === late ? INK : GREYS[g++ % GREYS.length]) }
const sameRoute = hs => new Set(hs.map(h => h.route)).size === 1;
function cmpView(hs) {
  const same = sameRoute(hs), CC = roleColors(hs);
  const cols = [["Date", h => day(h), null], ["Distance", h => dist(h.dist), null], ["Moving", h => dur(h.mv), h => -h.mv], ["Climbed", h => elev(h.up), null], ["Climbing rate", h => h.vam ? rate(h.vam, 3600) : "–", h => h.vam],
    ["Avg HR", h => h.hrAvg ? Math.round(h.hrAvg) + " bpm" : "–", h => h.hrAvg ? -h.hrAvg : -1e9], ["Going up", h => dur(h.aT), h => -h.aT], ["Coming down", h => dur(h.dT), h => -h.dT]];
  const best = cols.map(([, , f]) => f ? hs.reduce((a, h) => f(h) > f(a) ? h : a, hs[0]) : null);
  return `<div class="card"><h2>${same ? `${esc(hs[0].name)}, ${hs.length} times` : `${hs.length} hikes side by side`}</h2><div class="scroll" style="max-height:none"><table><thead><tr><th>Hike</th>${cols.map(c => `<th>${c[0]}</th>`).join("")}</tr></thead><tbody>
    ${hs.map((h, j) => `<tr><td><span style="display:inline-block;width:14px;height:3px;background:${CC[j]};vertical-align:middle;margin-right:7px"></span>${esc(h.name)}</td>${cols.map((c, i) => `<td class="${best[i] === h ? "best" : ""}">${c[1](h)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    <p class="note"><span class="best">Orange</span> marks the best in each column and the fastest time's line; black is the most recent.</p></div>
  <div class="grid" style="margin-top:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr))"><div class="card" style="grid-column:span 2;order:-1"><h2>Elevation gained over time</h2><div class="dim">${IMP ? "Feet" : "Metres"} climbed so far against hours moving, every hike on the same scale. A steeper line gained height faster.</div><svg id="cg" role="img" aria-label="Elevation gained against time moving, for each hike"></svg></div>
    <div class="card">${same ? `<h2>The route</h2>${mapCard("cm", null)}` : `<h2>The routes</h2><div id="cms" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px"></div>`}</div></div>
  ${updown(hs, CC)}
  ${same ? `<div id="miles"></div>` : `<div class="card" style="margin-top:16px"><h2>Elevation profiles</h2><div><svg id="cp" role="img" aria-label="Elevation profiles overlaid"></svg></div></div>`}`;
}
function updown(hs, CC) {
  const mx = Math.max(...hs.map(h => h.aT + h.dT)) || 1, r = h => h.aT ? h.aUp / h.aT : 0, rd = h => h.dT ? h.dDn / h.dT : 0;
  const fu = hs.reduce((a, h) => r(h) > r(a) ? h : a, hs[0]), fd = hs.reduce((a, h) => rd(h) > rd(a) ? h : a, hs[0]), same = sameRoute(hs);
  return `<div class="card" style="margin-top:16px"><h2 style="margin:0">Going up and coming down</h2><div class="dim">Moving time on slopes steeper than 3%, up (black) and down (grey), with the rate of each.</div>
  <div style="display:grid;gap:12px;margin-top:10px">${hs.map((h, j) => `<div style="display:grid;grid-template-columns:minmax(0,150px) minmax(0,1fr);gap:12px;align-items:center">
    <div style="font-size:13.5px"><span style="display:inline-block;width:12px;height:3px;background:${CC[j]};vertical-align:middle;margin-right:6px"></span>${same ? day(h) : esc(h.name)}</div>
    <div><div style="display:flex;gap:2px;height:12px"><div style="width:${h.aT / mx * 100}%;background:${INK};border-radius:6px 0 0 6px"></div><div style="width:${h.dT / mx * 100}%;background:${FAINT};border-radius:0 6px 6px 0"></div></div>
    <div style="display:flex;justify-content:space-between;gap:10px;font-size:12.5px;color:var(--sub);margin-top:3px;flex-wrap:wrap"><span>Up ${dur(h.aT)} · <span class="${h === fu ? "best" : ""}">${h.aT ? rate(h.aUp, h.aT) : "–"}</span></span><span>Down ${dur(h.dT)} · <span class="${h === fd ? "best" : ""}">${h.dT ? rate(h.dDn, h.dT) : "–"}</span></span></div></div></div>`).join("")}</div>
  <p class="note">Fastest climbing and descending rates in orange.</p></div>`;
}
function mileTable(hs, CC) {
  const S2 = hs.map(splits), n = Math.min(...S2.map(x => x.length));
  return `<div class="card" style="margin-top:16px"><h2>${IMP ? "Mile by mile" : "Kilometre by kilometre"}</h2><div class="scroll" style="max-height:none"><table><thead><tr><th>${IMP ? "Mile" : "Km"}</th><th>Up</th>${hs.map((h, j) => `<th><span style="display:inline-block;width:12px;height:3px;background:${CC[j]};vertical-align:middle;margin-right:5px"></span>${day(h)}</th>`).join("")}</tr></thead><tbody>
  ${Array.from({length: n}, (_, k) => { const ts = S2.map(x => x[k].t), b = Math.min(...ts); return `<tr><td>${k + 1}</td><td>${elev(S2[0][k].up)}</td>${ts.map(t => `<td class="${t === b ? "best" : ""}">${dur(t)}</td>`).join("")}</tr>` }).join("")}</tbody></table></div>
  <p class="note">Time for each ${IMP ? "mile" : "kilometre"}, fastest in orange.</p></div>`;
}
function movingAt(h) { const P = h.P, out = [0]; let t = 0; for (let i = 1; i < P.length; i++) { const dt = P[i].t - P[i - 1].t; if (P[i].pc === P[i - 1].pc && dt < 300) t += dt; out.push(t) } return out }
function gainChart(svg, hs) {
  const CC = roleColors(hs), same = sameRoute(hs), Hh = 270, W = frame(svg, Hh), ml = 56, mr = 100, mt = 12, mb = 22; let g = "";
  const ser = hs.map(h => { const m = movingAt(h); return h.P.map((p, i) => [m[i] / 3600, (p.cu - h.P[0].cu) * EF()]).filter((_, i, a) => i % 3 === 0 || i === a.length - 1) });
  const xm = Math.max(...ser.map(s => s.at(-1)[0])) || 1, ym = Math.max(...ser.map(s => s.at(-1)[1])) * 1.04 || 1, X = v => ml + v / xm * (W - ml - mr), Yf = v => mt + (1 - v / ym) * (Hh - mt - mb);
  nice(0, ym, 4).forEach(v => { g += `<path d="M${ml} ${Yf(v)}H${W - mr}" stroke="#d8d0c1"/>` + T(ml - 6, Yf(v) + 4, Math.round(v).toLocaleString() + " " + EL(), "end") });
  nice(0, xm, 6).forEach(v => g += T(X(v), Hh - 5, v + " h", "middle"));
  const order = ser.map((_, j) => j).sort((a, b) => (CC[a] === ACC) - (CC[b] === ACC) || (CC[a] === INK) - (CC[b] === INK));
  order.forEach(j => g += `<path d="${ser[j].map((q, k) => (k ? "L" : "M") + X(q[0]).toFixed(1) + " " + Yf(q[1]).toFixed(1)).join("")}" stroke="${CC[j]}" stroke-width="${CC[j] === ACC || CC[j] === INK ? 2 : 1.4}" fill="none" stroke-linejoin="round"/>`);
  ser.forEach((s, j) => g += `<circle cx="${X(s.at(-1)[0])}" cy="${Yf(s.at(-1)[1])}" r="${CC[j] === ACC || CC[j] === INK ? 3 : 2}" fill="${CC[j]}"/>`);
  const many = ser.length > 8, ends = ser.map((s, j) => ({j, x: X(s.at(-1)[0]), y: Yf(s.at(-1)[1])})).filter(e => !many || CC[e.j] === ACC || CC[e.j] === INK).sort((a, b) => Math.abs(a.y - b.y) > 4 ? a.y - b.y : a.x - b.x);
  for (let k = 1; k < ends.length; k++) if (ends[k].y - ends[k - 1].y < 15) ends[k].y = ends[k - 1].y + 15;
  ends.forEach(e => { const h = hs[e.j]; g += T(W - mr + 10, e.y + 4, same ? day(h) : h.name.slice(0, 14), "start", CC[e.j] === ACC ? ACC : "#4a463f", 11.5, CC[e.j] === ACC || CC[e.j] === INK ? 500 : 400) });
  svg.innerHTML = g;
}

// ---------- render
let token = 0;
async function render() {
  live.length = 0; S.pick = null; const m = $("main"), my = ++token; tabs(); list();
  if (!HIKES.length) return;
  if (S.view === "cmp" && S.sel.length < 2) S.view = "all";
  if (S.view === "one" && !BYID[S.one]) S.one = HIKES[0].id;
  if (S.view === "all") {
    $("title").textContent = "Hikes"; $("lede").textContent = `${HIKES.length} hiking workout${HIKES.length === 1 ? "" : "s"} with a GPS route`; m.innerHTML = allView();
    scatter($("vam"), h => h.vam * EF(), {label: "Climbing rate", fmt: v => Math.round(v) + " " + EL() + "/h", say: c => `Your recent hikes climb ${Math.abs(c).toFixed(0)}% ${c >= 0 ? "faster" : "slower"} than your first ones.`});
    scatter($("hra"), h => h.hrAvg || 0, {label: "Average heart rate", fmt: v => Math.round(v) + " bpm", say: (c, a, b) => `Typical average heart rate: ${Math.round(a)} bpm on your first hikes, ${Math.round(b)} bpm on your recent ones.`});
    altChart($("alt")); topChart($("tops"));
  } else if (S.view === "one") {
    const s = BYID[S.one], pv = prevNear(s); $("title").innerHTML = `${esc(s.name)}<button class="rename" id="rename" aria-label="Rename this hike">Rename</button>${pv ? `<button class="rename" data-join="${s.id}" title="Join with ${esc(pv.name)} (${esc(day(pv))}): one trek">Join with the hike before</button>` : ""}`;
    $("lede").innerHTML = esc(`${longDay(s)}${s.days > 1 ? ` · ${s.days} days, ${s.days - 1} night${s.days > 2 ? "s" : ""} out` : ""}${s.repeats > 1 ? ` · walked ${s.repeats} times` : ""}`) + placeLine(s);
    m.innerHTML = `<p class="empty">Loading the route…</p>`;
    const h = await detail(S.one); if (my !== token) return; Object.assign(h, {name: s.name}); CURRENT = h;
    m.innerHTML = oneView(h); drawMap($("m1"), [h], {marks: true, min: .6, max: 1, zoomable: true}); drawProfile($("p1"), [h], {h: 200});
  } else {
    const ss = S.sel.map(id => BYID[id]).filter(Boolean).sort((a, b) => a.start_local - b.start_local); $("title").textContent = "Compare"; $("lede").textContent = `${ss.length} hikes`;
    m.innerHTML = `<p class="empty">Loading the routes…</p>`;
    const hs = await Promise.all(ss.map(s => detail(s.id).then(h => Object.assign(h, {name: s.name})))); if (my !== token) return;
    const same = sameRoute(hs), CC = roleColors(hs); m.innerHTML = cmpView(hs);
    gainChart($("cg"), hs);
    if (same) { drawMap($("cm"), hs, {colors: CC, w: 1.3, min: .6, max: .9, zoomable: true}); $("miles").innerHTML = mileTable(hs, CC) }
    else { hs.forEach((h, j) => { const c = document.createElement("div"); c.innerHTML = `<svg role="img" aria-label="${esc(h.name)}"></svg><div class="dim">${esc(h.name)}</div>`; $("cms").appendChild(c); drawMap(c.firstChild, [h], {colors: [CC[j]], small: true, min: .8, max: .8}) }); drawProfile($("cp"), hs, {h: 200, colors: CC}) }
  }
  setCur(null);
}
function placeLine(s) {   // country, state or province, national park, trailhead
  const p = s.place || {}, bits = [];
  if (p.parks && p.parks.length) bits.push(esc(p.parks.join(" · ")));
  if (p.region) bits.push(esc(p.region.name));
  if (p.country) bits.push(esc(p.country));
  const parts = bits;
  return parts.length || p.trailhead ? `<div class="place">${parts.join(", ")}${p.trailhead ? `${parts.length ? " · " : ""}from ${esc(p.trailhead)}` : ""}</div>` : "";
}
function prevNear(s) {   // the hike before this one, if it ended at most four days earlier
  const pv = HIKES.filter(h => h.start_local < s.start_local).sort((a, b) => b.start_local - a.start_local)[0];
  return pv && s.start_local - (pv.start_local + pv.elapsed) < 4 * 86400 ? pv : null;
}
async function link(rec, action) {   // join a recording to the one before, or split a hike at it; then reload
  const r = await fetch(`/jobs/${JID}/api/hikes/link`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({rec, action})});
  if (!r.ok) return;
  const j = await r.json(); await loadHikes(); if (j.id && BYID[j.id]) S.one = j.id; S.view = "one"; save(); render();
}
async function rename() {
  const s = BYID[S.one], t = $("title"); t.innerHTML = `<input class="rename-in" id="rn" value="${esc(s.name)}" aria-label="Hike name" maxlength="80">`;
  const inp = $("rn"); inp.focus(); inp.select(); let done = false;
  const finish = async ok => { if (done) return; done = true; if (ok && inp.value.trim() !== s.name) {
      const r = await fetch(`/jobs/${JID}/api/hikes/${s.id}/name`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({name: inp.value})});
      if (r.ok) { const j = await r.json(); HIKES.filter(h => h.route === j.route).forEach(h => { h.name = j.name; if (DETAIL[h.id]) DETAIL[h.id].then(d => d.name = j.name) }) } }
    render() };
  inp.addEventListener("keydown", e => { if (e.key === "Enter") finish(true); else if (e.key === "Escape") finish(false) });
  inp.addEventListener("blur", () => finish(true));
}

// ---------- events
document.addEventListener("click", e => {
  const t = e.target;
  if (t.dataset && t.dataset.c != null) { const k = t.dataset.c; S.sel = t.checked ? [...new Set([...S.sel, k])] : S.sel.filter(x => x !== k); save(); list(); tabs(); return }
  const rep = t.closest(".rep"); if (rep) { e.stopPropagation(); S.sel = (ROUTES[rep.dataset.route] || []).map(h => h.id); S.view = "cmp"; save(); render(); return }
  if (t.closest("#rename")) { rename(); return }
  const jb = t.closest("[data-join]"); if (jb) { link(jb.dataset.join, "join"); return }
  const sb = t.closest("[data-split]"); if (sb) { link(sb.dataset.split, "split"); return }
  const zb = t.closest("[data-zoom]"); if (zb) { const m = $(zb.dataset.map); if (m && m._zoom) zb.dataset.zoom === "fit" ? m._fit() : m._zoom(zb.dataset.zoom === "in" ? 2 : .5); return }
  const row = t.closest(".row"); if (row) { S.one = row.dataset.k; S.view = "one"; save(); render(); window.scrollTo({top: 0}); return }
  if (t.closest("[data-clearpick]")) { const p = $("p1"); if (p && p._clearPick) p._clearPick(); return }
  const dot = t.closest("[data-open]"); if (dot) { S.one = dot.dataset.open; S.view = "one"; save(); render(); window.scrollTo({top: 0}); return }
  const b = t.closest("button"); if (!b) return;
  if (b.dataset.v) S.view = b.dataset.v; else if (b.dataset.band) S.band = +b.dataset.band; else if (b.dataset.kind) { S.kind = b.dataset.kind; document.querySelectorAll("#kinds button").forEach(x => x.setAttribute("aria-pressed", x.dataset.kind === S.kind)) } else if (b.id === "cmp") S.view = "cmp"; else return;
  save(); render();
});
document.addEventListener("keydown", e => { const row = e.target.closest && e.target.closest(".row"); if (row && e.target === row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); row.click() } });
$("sort").addEventListener("change", e => { S.sort = e.target.value; save(); list() });
$("q").addEventListener("input", e => { S.q = e.target.value; list() });

// The first visit reads every hike (routes, climbs, parks and trail names), which can take a while:
// a ridge draws itself and a walker climbs it as the app reports how far it has got.
const RIDGE = "M0 150 L40 128 L62 136 L96 104 L118 112 L150 74 L170 86 L196 52 L214 62 L240 26 L262 44 L288 34 L318 70 L340 62 L372 98 L400 92 L440 122 L480 116 L520 150";
function loader() {
  $("main").innerHTML = `<div class="trek" role="status" aria-live="polite">
    <svg viewBox="-10 0 540 170" aria-hidden="true"><path class="r0" d="${RIDGE} Z"/><path class="r1" d="${RIDGE}"/><path class="r2" id="ridge" d="${RIDGE}"/>
    <g id="walker"><circle r="7" class="halo"/><circle r="4"/></g></svg>
    <div class="trek-msg" id="trekmsg">Opening your export…</div><div class="dim" id="trekwhy">Only the first visit is slow: the app reads every route, climb and trail name, right here on this computer.</div></div>`;
  const ridge = $("ridge"), L = ridge.getTotalLength(), walker = $("walker");
  ridge.style.strokeDasharray = L; let shown = 0, want = .02, stop = false;
  const place = f => { ridge.style.strokeDashoffset = L * (1 - f); const p = ridge.getPointAtLength(L * f); walker.setAttribute("transform", `translate(${p.x},${p.y})`) };
  const frame = () => { if (stop) return; shown += (want - shown) * .08 + .0004; shown = Math.min(shown, want + .01, .99); place(shown); requestAnimationFrame(frame) };
  requestAnimationFrame(frame);
  const say = p => {
    const n = p.total, k = Math.min(p.done + 1, n);
    if (p.stage === "measure" && n) { want = .06 + .5 * p.done / n; return `Measuring your hikes · ${k} of ${n}` }
    if (p.stage === "place" && n) { want = .56 + .42 * p.done / n; return `Finding the parks and trails · ${k} of ${n}` }
    if (p.stage === "done") { want = 1; return "Laying out the trail…" }
    return "Opening your export…" };
  const poll = async () => {
    if (stop) return;
    try { const p = await getJSON(`/jobs/${JID}/api/hikes/progress`); if (!stop && $("trekmsg")) $("trekmsg").textContent = say(p) } catch (e) {}
    setTimeout(poll, 400) };
  setTimeout(poll, 250);
  return () => { stop = true };
}

async function loadHikes() {
  const done = loader();
  let j; try { j = await getJSON(`/jobs/${JID}/api/hikes`) } finally { done() }
  IMP = j.units !== "metric"; HIKES = j.hikes; BYID = {}; ROUTES = {}; DETAIL = {};
  HIKES.forEach(h => { BYID[h.id] = h; (ROUTES[h.route] = ROUTES[h.route] || []).push(h) });
  return j;
}
(async () => {
  $("kinds").innerHTML = [["all", "All"], ["day", "Day hikes"], ["multi", "Multi-day"]].map(([k, l]) => `<button aria-pressed="${S.kind === k}" data-kind="${k}">${l}</button>`).join("");
  $("sort").value = S.sort;
  try {
    const j = await loadHikes();
    if (!BANDS().includes(S.band)) S.band = BANDS()[1];
    S.sel = S.sel.filter(id => BYID[id]);
    if (!HIKES.length) { $("lede").textContent = ""; $("main").innerHTML = `<p class="empty">${esc(j.reason || "No hikes.")}</p>`; list(); tabs(); return }
    render();
  } catch (err) { $("lede").textContent = ""; $("main").innerHTML = `<p class="empty">Couldn't load your hikes: ${esc(err.message)}</p>` }
  let rt, lw = $("main").clientWidth;
  const ro = new ResizeObserver(en => { const w = en[0].contentRect.width; if (Math.abs(w - lw) < 2) return; lw = w; clearTimeout(rt); rt = setTimeout(render, 150) });
  ro.observe($("main"));
})();
}
