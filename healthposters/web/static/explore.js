/* Explore dashboard: views, filters, settings, tooltips, click-to-filter and the day drawer.
   No dependencies. State lives in the URL hash so every view can be bookmarked and shared. */
(() => {
  "use strict";
  const JOB = document.body.dataset.job;
  const API = `/jobs/${JOB}/api`;
  const $ = (s, el = document) => el.querySelector(s);
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") n.className = v; else if (k === "text") n.textContent = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids.flat()) if (c !== null && c !== undefined) n.append(c.nodeType ? c : document.createTextNode(c));
    return n;
  };
  const SVGNS = "http://www.w3.org/2000/svg";
  const sv = (tag, attrs = {}) => { const n = document.createElementNS(SVGNS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; };
  const fmtDate = (s) => new Date(s + "T12:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

  let META = null;
  const state = { view: null, start: "", end: "", days: "all", countries: [], params: {} };
  const paramsByView = {};
  let inflight = null, lastViewJSON = null;

  // ---------------------------------------------------------------- URL state
  function readHash() {
    const q = new URLSearchParams(location.hash.slice(1));
    state.view = q.get("view") || state.view;
    state.start = q.get("start") || ""; state.end = q.get("end") || "";
    state.days = q.get("days") || "all";
    state.countries = (q.get("countries") || "").split(",").filter(Boolean);
    state.params = {};
    for (const [k, v] of q) if (k.startsWith("p.")) state.params[k.slice(2)] = v;
    paramsByView[state.view] = { ...state.params };
  }
  function query(withView = false) {
    const q = new URLSearchParams();
    if (withView) q.set("view", state.view);
    if (state.start) q.set("start", state.start);
    if (state.end) q.set("end", state.end);
    if (state.days !== "all") q.set("days", state.days);
    if (state.countries.length) q.set("countries", state.countries.join(","));
    for (const [k, v] of Object.entries(state.params)) q.set("p." + k, v);
    return q;
  }
  function writeHash(push) {
    const h = "#" + query(true).toString();
    if (h !== location.hash) (push ? history.pushState : history.replaceState).call(history, null, "", h);
  }

  // ---------------------------------------------------------------- sidebar
  const GROUPS = ["Overview", "Fitness", "Movement", "Heart", "Sleep", "Workouts", "Places", "Explore"];
  function buildViews() {
    const nav = $("#views"); nav.replaceChildren();
    for (const g of GROUPS) {
      const vs = META.views.filter((v) => v.group === g);
      if (!vs.length) continue;
      nav.append(el("h3", { text: g }));
      for (const v of vs) {
        nav.append(el("button", { type: "button", "data-view": v.id, disabled: !v.available, title: v.available ? v.description : v.reason,
          onclick: () => selectView(v.id) }, v.title));
      }
    }
  }
  function markView() {
    for (const b of document.querySelectorAll("#views button")) b.setAttribute("aria-current", String(b.dataset.view === state.view));
  }
  function buildFilters() {
    const yrs = $("#years"); yrs.replaceChildren();
    const chip = (label, a, b) => el("button", { type: "button", "data-a": a, "data-b": b, onclick: () => { setRange(a, b); } }, label);
    yrs.append(chip("All", "", ""));
    if (META.last) {
      const last = new Date(META.last + "T12:00:00"); const a = new Date(last); a.setFullYear(a.getFullYear() - 1); a.setDate(a.getDate() + 1);
      yrs.append(chip("Last 12 months", a.toISOString().slice(0, 10), META.last));
    }
    for (const y of META.years) yrs.append(chip(String(y), `${y}-01-01`, `${y}-12-31`));
    $("#start").min = $("#end").min = META.first || ""; $("#start").max = $("#end").max = META.last || "";
    $("#start").addEventListener("change", (e) => { state.start = e.target.value; refresh(); });
    $("#end").addEventListener("change", (e) => { state.end = e.target.value; refresh(); });
    for (const b of document.querySelectorAll(".seg button")) b.addEventListener("click", () => { state.days = b.dataset.days; refresh(); });
    const cl = $("#countries"); cl.replaceChildren();
    for (const c of META.countries) {
      const id = "c-" + c.code.replace(/\W/g, "_");
      cl.append(el("label", { for: id }, el("input", { type: "checkbox", id, value: c.code, onchange: (e) => {
        state.countries = e.target.checked ? [...new Set([...state.countries, c.code])] : state.countries.filter((x) => x !== c.code); refresh();
      } }), c.name, el("span", { class: "n" }, c.days.toLocaleString() + "d")));
    }
    if (META.countries.length < 2) $("#countries-box").hidden = true;
    $("#reset").addEventListener("click", () => { state.start = state.end = ""; state.days = "all"; state.countries = []; refresh(); });
  }
  function syncFilters() {
    $("#start").value = state.start; $("#end").value = state.end;
    for (const b of document.querySelectorAll("#years button")) b.setAttribute("aria-pressed", String(b.dataset.a === state.start && b.dataset.b === state.end));
    for (const b of document.querySelectorAll(".seg button")) b.setAttribute("aria-checked", String(b.dataset.days === state.days));
    for (const i of document.querySelectorAll("#countries input")) i.checked = state.countries.includes(i.value);
    $("#ccount").textContent = state.countries.length ? `(${state.countries.length} chosen)` : "";
    if (state.countries.length) $("#countries-box").open = true;
    $("#reset").hidden = !(state.start || state.end || state.days !== "all" || state.countries.length);
    drawBrushSel();
  }
  function setRange(a, b) { state.start = a; state.end = b; refresh(); }

  function buildSettings(specs) {
    const box = $("#settings"); box.replaceChildren();
    $("#settings-panel").hidden = !specs.length;
    for (const s of specs) {
      const id = "s-" + s.key;
      const wrap = el("div", { class: "setting" });
      if (s.type === "select") {
        const sel = el("select", { id, onchange: (e) => setParam(s.key, e.target.value) });
        for (const [v, l] of s.options) sel.append(el("option", { value: v, selected: String(v) === String(s.value) }, l));
        wrap.append(el("label", { for: id }, s.label), sel);
      } else if (s.type === "range") {
        const out = el("span", { class: "val" }, String(s.value));
        let t = null;
        const inp = el("input", { type: "range", id, min: s.min, max: s.max, step: s.step || 1, value: s.value,
          oninput: (e) => { out.textContent = e.target.value; clearTimeout(t); t = setTimeout(() => setParam(s.key, e.target.value), 280); } });
        wrap.append(el("label", { for: id }, s.label, out), inp);
      } else if (s.type === "toggle") {
        const inp = el("input", { type: "checkbox", id, checked: !!s.value, onchange: (e) => setParam(s.key, e.target.checked ? "1" : "0") });
        wrap.append(el("label", { for: id, class: "toggle" }, inp, s.label));
      }
      box.append(wrap);
    }
    if (Object.keys(state.params).length) box.append(el("button", { type: "button", class: "ghost", onclick: () => { state.params = {}; paramsByView[state.view] = {}; refresh(); } }, "Reset settings"));
  }
  function setParam(k, v) { state.params[k] = v; paramsByView[state.view] = { ...state.params }; refresh(); }

  // ---------------------------------------------------------------- views
  function selectView(id) {
    paramsByView[state.view] = { ...state.params };
    state.view = id; state.params = { ...(paramsByView[id] || {}) };
    refresh(true);
  }
  async function refresh(push = false) {
    syncFilters(); markView(); writeHash(push);
    const stage = $("#stage");
    stage.classList.add("busy");
    if (inflight) inflight.abort();
    inflight = new AbortController();
    const q = query();
    exportLinks(q);
    try {
      const r = await fetch(`${API}/view/${state.view}?${q}`, { signal: inflight.signal });
      if (!r.ok) throw new Error(await r.text());
      const j = await r.json();
      lastViewJSON = j;
      render(j);
    } catch (e) {
      if (e.name === "AbortError") return;
      stage.replaceChildren(el("div", { class: "empty" }, el("b", { text: "Couldn’t draw this view." }), String(e.message || e).slice(0, 300)));
    } finally { stage.classList.remove("busy"); }
  }
  function render(j) {
    const stage = $("#stage");
    const scope = $("#scope"); scope.replaceChildren();
    if (j.scope) scope.append("Showing ", el("b", { text: j.scope }));
    buildSettings(j.params || []);
    if (!j.available) {
      stage.replaceChildren(el("div", { class: "empty" }, el("b", { text: "Not enough data for this view with these filters." }), j.reason || "",
        el("div", { style: "margin-top:14px" }, el("button", { type: "button", onclick: () => $("#reset").click() }, "Clear filters"))));
      $("#export-panel").hidden = true;
      return;
    }
    $("#export-panel").hidden = false;
    const pages = el("div", { class: "pages" });
    j.pages.forEach((p, i) => {
      const inner = el("div", { class: "inner" }); inner.innerHTML = p.html;
      const frame = el("div", { class: "frame", "data-slug": p.slug }, inner);
      if (j.pages.length > 1) {
        const bar = el("div", { class: "pagebar" }, `Page ${i + 1} of ${j.pages.length}`);
        if (document.body.dataset.canExport === "1") bar.append(
          el("a", { class: "btn ghost", download: "", href: `${API}/export/${state.view}.pdf?${query()}&page=${i}` }, "PDF"),
          el("a", { class: "btn ghost", download: "", href: `${API}/export/${state.view}.png?${query()}&page=${i}` }, "PNG"));
        pages.append(bar);
      }
      pages.append(frame);
    });
    stage.replaceChildren(pages);
    fit();
  }
  function fit() {
    const stage = $("#stage");
    const w = Math.min(stage.clientWidth, 940);
    for (const f of stage.querySelectorAll(".frame")) {
      const s = w / 816;
      f.style.width = `${w}px`; f.style.height = `${1088 * s}px`;
      f.firstChild.style.transform = `scale(${s})`;
    }
  }
  function exportLinks(q) {
    const can = document.body.dataset.canExport === "1";
    $("#dl-pdf").href = `${API}/export/${state.view}.pdf?${q}`;
    $("#dl-png").href = `${API}/export/${state.view}.png?${q}&dpi=300`;
    for (const id of ["#dl-pdf", "#dl-png"]) { $(id).hidden = !can; }
    if (!can && !$("#export-panel .warn")) $("#export-panel").append(el("p", { class: "muted warn" }, "PDF and PNG need Playwright: pip install playwright && playwright install chromium"));
  }
  $("#dl-link").addEventListener("click", async (e) => {
    e.preventDefault();
    try { await navigator.clipboard.writeText(location.href); e.target.textContent = "Copied"; } catch { e.target.textContent = "Copy the address bar"; }
    setTimeout(() => (e.target.textContent = "Copy link"), 1600);
  });

  // ---------------------------------------------------------------- tooltips & clicks
  const tip = $("#tip");
  function target(node) { return node && node.closest ? node.closest("[data-tip],[data-day],[data-filter],[data-param]") : null; }
  function hint(t) {
    if (t.dataset.day) return "Click to see this day";
    if (t.dataset.filter) {
      const [k, v] = t.dataset.filter.split("=");
      return k === "country" ? "Click to show only this place" : k === "year" ? `Click to show only ${v}` : "Click to show only this month";
    }
    if (t.dataset.param) return "Click to look closer";
    return "";
  }
  $("#stage").addEventListener("mousemove", (e) => {
    const t = target(e.target);
    if (!t || !(t.dataset.tip || hint(t))) { tip.hidden = true; return; }
    const lines = (t.dataset.tip || "").split(" | ").filter(Boolean);
    tip.replaceChildren(...lines.map((l, i) => (i === 0 ? el("b", { text: l }) : el("div", { text: l }))));
    const h = hint(t); if (h) tip.append(el("div", { class: "hint", text: h }));
    tip.hidden = false;
    const r = tip.getBoundingClientRect();
    let x = e.clientX + 14, y = e.clientY + 14;
    if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
    if (y + r.height > innerHeight - 8) y = e.clientY - r.height - 14;
    tip.style.left = `${x}px`; tip.style.top = `${y}px`;
  });
  $("#stage").addEventListener("mouseleave", () => (tip.hidden = true));
  $("#stage").addEventListener("click", (e) => {
    const t = target(e.target); if (!t) return;
    tip.hidden = true;
    if (t.dataset.day) return openDay(t.dataset.day);
    if (t.dataset.filter) {
      const [k, v] = t.dataset.filter.split("=");
      if (k === "country") state.countries = [v];
      else if (k === "year") { state.start = `${v}-01-01`; state.end = `${v}-12-31`; }
      else if (k === "month") {
        const [y, m] = v.split("-").map(Number); const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
        state.start = `${v}-01`; state.end = `${v}-${String(last).padStart(2, "0")}`;
      }
      return refresh();
    }
    if (t.dataset.param) {
      for (const [k, v] of new URLSearchParams(t.dataset.param)) state.params[k] = v;
      paramsByView[state.view] = { ...state.params };
      return refresh();
    }
  });

  // ---------------------------------------------------------------- timeline brush
  const brush = $("#brush");
  let bx = null, series = [], t0 = 0, t1 = 1;
  const day = (s) => Date.parse(s + "T00:00:00Z") / 864e5;
  const iso = (d) => new Date(Math.round(d) * 864e5).toISOString().slice(0, 10);
  function drawBrush() {
    brush.replaceChildren();
    const W = brush.clientWidth || 800, H = 64;
    brush.setAttribute("viewBox", `0 0 ${W} ${H}`);
    series = META.overview.series;
    $("#brush-title").textContent = META.overview.label ? `${META.overview.label}, every day` : "";
    if (!series.length) return;
    t0 = day(series[0][0]); t1 = day(series[series.length - 1][0]) + 1;
    const bins = Math.max(20, Math.floor(W / 3)), per = (t1 - t0) / bins, sums = new Array(bins).fill(0), ns = new Array(bins).fill(0);
    for (const [d, v] of series) { const i = Math.min(bins - 1, Math.floor((day(d) - t0) / per)); sums[i] += v; ns[i]++; }
    const avg = sums.map((s, i) => (ns[i] ? s / ns[i] : null)), mx = Math.max(...avg.filter((v) => v !== null)) || 1;
    const g = sv("g");
    avg.forEach((v, i) => { if (v === null) return; const h = (v / mx) * (H - 18); g.append(sv("rect", { x: (i * W) / bins, y: H - 14 - h, width: Math.max(W / bins - 0.6, 0.5), height: h, fill: "#C9BFAE" })); });
    brush.append(g);
    for (let y = new Date(series[0][0]).getUTCFullYear() + 1; y <= new Date(series[series.length - 1][0]).getUTCFullYear(); y++) {
      const x = ((day(`${y}-01-01`) - t0) / (t1 - t0)) * W;
      brush.append(sv("line", { x1: x, x2: x, y1: 0, y2: H - 12, stroke: "#8C8577", "stroke-width": 0.6 }));
      const t = sv("text", { x: x + 3, y: H - 2, "font-size": 10, fill: "#5E6660" }); t.textContent = y; brush.append(t);
    }
    brush.append(sv("rect", { id: "bsel", x: 0, y: 0, width: 0, height: H - 12, fill: "#D2572B", "fill-opacity": 0.18, stroke: "#D2572B", "stroke-width": 1.2 }));
    drawBrushSel();
  }
  function drawBrushSel() {
    const r = $("#bsel"); if (!r || !series.length) return;
    const W = brush.clientWidth || 800;
    if (!state.start && !state.end) { r.setAttribute("width", 0); return; }
    const a = state.start ? day(state.start) : t0, b = state.end ? day(state.end) + 1 : t1;
    const x1 = ((Math.max(a, t0) - t0) / (t1 - t0)) * W, x2 = ((Math.min(b, t1) - t0) / (t1 - t0)) * W;
    r.setAttribute("x", x1); r.setAttribute("width", Math.max(1, x2 - x1));
  }
  const toDay = (clientX) => { const b = brush.getBoundingClientRect(); return t0 + Math.min(1, Math.max(0, (clientX - b.left) / b.width)) * (t1 - t0); };
  brush.addEventListener("pointerdown", (e) => { if (!series.length) return; bx = toDay(e.clientX); brush.setPointerCapture(e.pointerId); });
  brush.addEventListener("pointermove", (e) => {
    if (bx === null) return;
    const c = toDay(e.clientX), a = Math.min(bx, c), b = Math.max(bx, c), W = brush.clientWidth, r = $("#bsel");
    r.setAttribute("x", ((a - t0) / (t1 - t0)) * W); r.setAttribute("width", ((b - a) / (t1 - t0)) * W);
  });
  brush.addEventListener("pointerup", (e) => {
    if (bx === null) return;
    const c = toDay(e.clientX), a = Math.min(bx, c), b = Math.max(bx, c); bx = null;
    if (b - a < 3) { drawBrushSel(); return; }       // a click, not a drag
    setRange(iso(a), iso(b - 1));
  });
  brush.addEventListener("dblclick", () => setRange("", ""));

  // ---------------------------------------------------------------- day drawer
  const STAGE = { deep: "#3D4FC4", core: "#5EA6E8", rem: "#C08BD6", awake: "#FF7A45", asleep: "#7FB0D9", inbed: "#9AA7AE" };
  const KIND = { walking: "#D9A12B", running: "#3B73A8", hiking: "#D2572B", cycling: "#2F6B5A", swimming: "#2AA3B8", strength: "#B0476B", cardio: "#E04E39", "mind & body": "#8A5A97", sports: "#6E9B3A", outdoor: "#C07A35", other: "#7A858B" };
  let dayCur = null;
  async function openDay(d) {
    dayCur = d;
    const box = $("#day"); box.hidden = false;
    $("#day-title").textContent = fmtDate(d);
    $("#day-body").replaceChildren(el("p", { class: "muted", text: "Loading…" }));
    const r = await fetch(`${API}/day/${d}`); const j = await r.json();
    if (dayCur !== d) return;
    $("#day-title").textContent = j.label;
    $("#day-prev").disabled = !j.prev; $("#day-next").disabled = !j.next;
    $("#day-prev").onclick = () => j.prev && openDay(j.prev); $("#day-next").onclick = () => j.next && openDay(j.next);
    const body = [];
    if (j.place) body.push(el("div", { class: "place" }, "📍 ", el("b", { text: j.place.name }), el("span", { class: "muted" }, ` · from ${j.place.how}`)));
    if (j.night) {
      body.push(el("h3", { text: "The night before" }));
      body.push(el("div", {}, el("b", { text: `${j.night.hours} h asleep` }), el("span", { class: "muted" }, ` · ${j.night.onset} → ${j.night.wake}`)));
      body.push(hypnogram(j.night));
    }
    if (j.metrics.length) {
      body.push(el("h3", { text: "The day in numbers" }), el("p", { class: "muted", style: "margin:0 0 4px" }, "Marker: where the day sits among all your days (left = lowest)."));
      for (const m of j.metrics) {
        body.push(el("div", { class: "m" }, el("span", { text: m.label }), el("span", { class: "v", text: m.value }),
          el("div", { class: "t" }, el("span", { text: `typical ${m.typical}` }), el("span", { class: "pct" }, el("i", { style: `left:calc(${(m.pct * 100).toFixed(0)}% - 1px)` })),
            el("span", { text: rankWord(m.pct) }))));
      }
    }
    if (j.hourly_steps) body.push(el("h3", { text: "Steps, hour by hour" }), bars(j.hourly_steps, "#D2572B", 24));
    if (j.heart) body.push(el("h3", { text: "Heart rate through the day" }), line(j.heart));
    if (j.workouts.length) {
      body.push(el("h3", { text: "Workouts" }));
      for (const w of j.workouts) body.push(el("div", { class: "wk", style: `border-left:4px solid ${KIND[w.kind] || "#7A858B"}` }, el("b", { text: `${w.type} · ${w.start}` }),
        [w.duration, w.distance, w.kcal, w.hr].filter(Boolean).join(" · ")));
    }
    for (const rt of j.routes || []) body.push(route(rt));
    if (!body.length) body.push(el("p", { class: "muted", text: "Nothing was recorded on this day." }));
    $("#day-body").replaceChildren(...body);
  }
  const rankWord = (p) => (p >= 0.9 ? "top 10%" : p >= 0.75 ? "high" : p <= 0.1 ? "bottom 10%" : p <= 0.25 ? "low" : "usual");
  function hypnogram(n) {
    const W = 400, H = 70, a = Math.min(n.onset_h, 22) - 0.5, b = Math.max(n.wake_h, 31) + 0.5;
    const X = (h) => ((h - a) / (b - a)) * W, rows = { awake: 0, rem: 1, core: 2, deep: 3, asleep: 2, inbed: 1 };
    const s = sv("svg", { viewBox: `0 0 ${W} ${H + 14}`, width: "100%", role: "img", "aria-label": "Sleep stages through the night" });
    const segs = n.segments.length ? n.segments : [[n.onset_h, n.wake_h, "asleep"]];
    for (const [x0, x1, st] of segs) s.append(sv("rect", { x: X(x0), y: 4 + rows[st] * 15, width: Math.max(0.8, X(x1) - X(x0)), height: 13, rx: 2, fill: STAGE[st] || "#7FB0D9" }));
    for (let h = Math.ceil(a); h <= b; h += 2) {
      const t = sv("text", { x: X(h), y: H + 12, "font-size": 10, "text-anchor": "middle", fill: "#5E6660" });
      const hh = h % 24; t.textContent = hh === 0 ? "12a" : hh === 12 ? "12p" : `${hh % 12}${hh < 12 ? "a" : "p"}`; s.append(t);
    }
    const leg = el("div", { class: "muted", style: "display:flex;gap:10px;flex-wrap:wrap" }, ...["awake", "rem", "core", "deep"].map((k) =>
      el("span", {}, el("i", { style: `display:inline-block;width:10px;height:10px;border-radius:2px;background:${STAGE[k]};margin-right:4px` }), k === "rem" ? "REM" : k[0].toUpperCase() + k.slice(1),
        n.stages[k] !== undefined ? ` ${k === "awake" ? Math.round(n.stages[k] * 60) + " min" : n.stages[k] + " h"}` : "")));
    return el("div", {}, s, n.segments.length ? leg : null);
  }
  function bars(vals, color, n) {
    const W = 400, H = 70, mx = Math.max(...vals.map((v) => v || 0)) || 1, s = sv("svg", { viewBox: `0 0 ${W} ${H + 14}`, width: "100%", role: "img", "aria-label": "Steps per hour" });
    vals.forEach((v, i) => { const h = ((v || 0) / mx) * H; const r = sv("rect", { x: (i * W) / n + 1, y: H - h, width: W / n - 2, height: h, fill: color, rx: 1.5 }); const t = sv("title"); t.textContent = `${i}:00 · ${Math.round(v || 0).toLocaleString()} steps`; r.append(t); s.append(r); });
    for (const h of [0, 6, 12, 18]) { const t = sv("text", { x: (h * W) / n + 2, y: H + 12, "font-size": 10, fill: "#5E6660" }); t.textContent = ["12a", "6a", "12p", "6p"][h / 6]; s.append(t); }
    return s;
  }
  function line(vals) {
    const W = 400, H = 70, pts = vals.map((v, i) => [i, v]).filter((p) => p[1] !== null);
    const s = sv("svg", { viewBox: `0 0 ${W} ${H + 14}`, width: "100%", role: "img", "aria-label": "Heart rate through the day" });
    if (pts.length < 2) return s;
    const lo = Math.min(...pts.map((p) => p[1])) - 5, hi = Math.max(...pts.map((p) => p[1])) + 5;
    const X = (i) => (i / 47) * W, Y = (v) => 4 + (1 - (v - lo) / (hi - lo)) * (H - 8);
    s.append(sv("path", { d: "M" + pts.map((p) => `${X(p[0]).toFixed(1)} ${Y(p[1]).toFixed(1)}`).join(" L"), fill: "none", stroke: "#B0476B", "stroke-width": 2, "stroke-linejoin": "round" }));
    for (const [v, y] of [[Math.round(hi - 5), Y(hi - 5)], [Math.round(lo + 5), Y(lo + 5)]]) { const t = sv("text", { x: 2, y: y - 2, "font-size": 10, fill: "#5E6660" }); t.textContent = `${v} bpm`; s.append(t); }
    for (const h of [0, 6, 12, 18]) { const t = sv("text", { x: X(h * 2) + 2, y: H + 12, "font-size": 10, fill: "#5E6660" }); t.textContent = ["12a", "6a", "12p", "6p"][h / 6]; s.append(t); }
    return s;
  }
  function route(rt) {
    const W = 400, H = 220, la = rt.pts.map((p) => p[0]), lo = rt.pts.map((p) => p[1]);
    const k = Math.cos(((Math.min(...la) + Math.max(...la)) / 2) * Math.PI / 180);
    const xs = lo.map((v) => v * k), w = Math.max(...xs) - Math.min(...xs) || 1e-4, h = Math.max(...la) - Math.min(...la) || 1e-4, sc = Math.min((W - 20) / w, (H - 20) / h);
    const s = sv("svg", { viewBox: `0 0 ${W} ${H}`, width: "100%", role: "img", "aria-label": "GPS route", style: "background:#0E1A22;border-radius:8px" });
    s.append(sv("path", { d: "M" + rt.pts.map((p, i) => `${(W / 2 + (xs[i] - (Math.max(...xs) + Math.min(...xs)) / 2) * sc).toFixed(1)} ${(H / 2 - (p[0] - (Math.max(...la) + Math.min(...la)) / 2) * sc).toFixed(1)}`).join(" L"),
      fill: "none", stroke: KIND[rt.kind] || "#FF7A45", "stroke-width": 2.2, "stroke-linejoin": "round" }));
    return el("div", { style: "margin-top:8px" }, s, el("div", { class: "muted", text: `${rt.kind} · ${rt.km}` }));
  }
  $("#day-close").addEventListener("click", () => { $("#day").hidden = true; dayCur = null; });
  document.addEventListener("keydown", (e) => {
    if ($("#day").hidden) return;
    if (e.key === "Escape") $("#day-close").click();
    else if (e.key === "ArrowLeft" && !$("#day-prev").disabled) $("#day-prev").click();
    else if (e.key === "ArrowRight" && !$("#day-next").disabled) $("#day-next").click();
  });

  // ---------------------------------------------------------------- start
  addEventListener("resize", () => { fit(); drawBrush(); });
  addEventListener("popstate", () => { readHash(); refresh(); });
  (async () => {
    const r = await fetch(`${API}/meta`);
    if (!r.ok) { $("#stage").replaceChildren(el("div", { class: "empty" }, el("b", { text: "Couldn’t open this export." }), await r.text())); return; }
    META = await r.json();
    buildViews(); buildFilters();
    readHash();
    const ok = META.views.filter((v) => v.available);
    if (!state.view || !ok.find((v) => v.id === state.view)) state.view = (ok.find((v) => v.id === "fitness") || ok[0] || {}).id;
    if (!state.view) { $("#stage").replaceChildren(el("div", { class: "empty" }, el("b", { text: "No views can be made from this export yet." }))); return; }
    drawBrush();
    refresh();
  })();
})();
