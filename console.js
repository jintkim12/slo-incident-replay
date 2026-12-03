"use strict";
const { scenario, timeline, events, comparison, ingestion } = window.REPLAY;
const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("en-US");
const origin = Date.parse(scenario.start);
const clock = (seconds) => new Date(origin + seconds * 1000).toISOString().slice(11, 16);
const names = { opened: "Page opened", resolved: "Incident resolved", visibility_lost: "Visibility lost", visibility_restored: "Visibility restored" };
const colors = { short: "#2d6287", long: "#983c30", threshold: "#9b621a", missing: "#b6a795" };
const cursor = byId("cursor");
const canvas = byId("plot");
let policy = "dual";
cursor.max = timeline.length - 1;
const pool = scenario.faults.find(fault => fault.id === "pool");
const poolPage = pool && events.dual.find(event => event.action === "opened" && event.minute >= pool.start && event.minute < pool.stop);
cursor.value = poolPage?.minute ?? pool?.start ?? 0;
byId("objective").textContent = (scenario.slo * 100).toFixed(1) + "%";
byId("accepted").textContent = number.format(ingestion.accepted);
byId("capture-length").textContent = scenario.minutes + " virtual minutes";

function node(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}

function evidence() {
  const table = byId("comparison");
  for (const fault of scenario.faults) {
    const row = node("tr", "");
    const label = node("th", fault.label);
    label.scope = "row";
    row.append(label);
    for (const key of ["dual", "baseline"]) {
      const match = comparison[key].matches.find(m => m.fault === fault.id);
      const content = match.opened ? (match.delay_seconds / 60) + " min" : "No page";
      const cell = node("td", content);
      cell.dataset.fit = String(match.opened === fault.page_warranted);
      row.append(cell);
    }
    table.append(row);
  }
  for (const [name, value] of [["Exported rows", ingestion.rows], ["Accepted requests", ingestion.accepted],
        ["Duplicate rows", ingestion.duplicates], ["Beyond watermark", ingestion.late],
        ["Empty minutes", window.REPLAY.missing_minutes]]) {
    const item = node("div", "");
    item.append(node("dt", name), node("dd", number.format(value)));
    byId("ledger").append(item);
  }
}

function setMinute(minute) {
  cursor.value = Math.max(0, Math.min(timeline.length - 1, minute));
  details();
  draw();
}

function details() {
  const frame = timeline[Number(cursor.value)];
  const dual = policy === "dual";
  for (const entry of byId("journal").querySelectorAll("button")) {
    entry.setAttribute("aria-current", String(Number(entry.dataset.minute) === frame.minute));
  }
  byId("utc").textContent = clock(frame.minute * 60);
  byId("sealed").textContent = clock((frame.minute + 1) * 60 + scenario.grace_seconds);
  cursor.setAttribute("aria-valuetext", clock(frame.minute * 60) + " UTC, " + frame[policy]);
  byId("decision").textContent = {warmup:"Warming up", clear:"Clear", unknown:"Unknown", firing:"Firing"}[frame[policy]];
  byId("volume").textContent = frame.total + " / " + frame.errors;
  const burn = (x) => x == null ? "—" : x.toFixed(1) + "×";
  byId("reading-label").textContent = dual ? "5m / 60m burn" : "1m error rate";
  byId("reading").textContent = dual ? burn(frame.short) + " / " + burn(frame.long) :
    frame.total ? (frame.errors * 100 / frame.total).toFixed(1) + "%" : "—";
  byId("back").disabled = frame.minute === 0;
  byId("next").disabled = frame.minute === timeline.length - 1;
}

function selectPolicy(key) {
  policy = key;
  const dual = key === "dual";
  byId("dual").setAttribute("aria-pressed", String(dual));
  byId("baseline").setAttribute("aria-pressed", String(!dual));
  const actionable = scenario.faults.filter(f => f.page_warranted);
  const caught = actionable.filter(f => comparison[key].matches.find(m => m.fault === f.id)?.opened);
  byId("caught").textContent = caught.length + " / " + actionable.length;
  byId("policy-summary").textContent = dual ? "Multi-window policy" : "1-minute policy";
  byId("rule").textContent = dual ? "Page when both the 5-minute and 60-minute error-budget burn rates reach 14.4×." :
    "Page when at least 5% of responses in one minute return a server error.";
  const series = dual ? [["5m burn", colors.short], ["60m burn", colors.long], ["14.4× threshold", colors.threshold]] :
    [["1m error rate", colors.short], ["5% threshold", colors.threshold]];
  series.push(["Exporter offline", colors.missing]);
  byId("legend").replaceChildren(...series.map(([label, color]) => {
    const item = node("span", label);
    const swatch = node("i", ""); swatch.style.background = color; item.prepend(swatch); return item;
  }));
  byId("legend").append(node("span", dual ? "Square-root scale" : "Linear scale"));
  byId("journal").replaceChildren(...events[key].map(event => {
    const button = node("button", "");
    button.dataset.minute = event.minute;
    button.append(node("time", clock(event.observed_second)), node("span", names[event.action]));
    button.addEventListener("click", () => {setMinute(event.minute); cursor.focus();}); return button;
  }));
  details(); draw();
}

function draw() {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const left = 44, right = w - 12, top = 10, bottom = h - 23;
  const dual = policy === "dual";
  const x = m => left + (right - left) * m / (timeline.length - 1);
  const series = dual ? [timeline.map(f => f.short), timeline.map(f => f.long)] :
    [timeline.map(f => f.total ? 100 * f.errors / f.total : null)];
  const max = Math.max(dual ? 500 : 50, ...series.flat().filter(v => v !== null));
  const y = value => bottom - (bottom - top) * (dual ? Math.sqrt(value / max) : value / max);
  const line = (x1, y1, x2, y2) => {ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();};
  ctx.font = '10px Consolas, monospace'; ctx.textAlign = "right"; ctx.fillStyle = "#4b565b";
  for (const tick of dual ? [0, 50, 150, 300, 500] : [0, 10, 20, 30, 40, 50]) {
    ctx.fillText(tick + (dual ? "×" : "%"), left - 6, y(tick) + 3);
    ctx.strokeStyle = "#d7d9d2"; ctx.lineWidth = 1; line(left, y(tick), right, y(tick));
  }
  ctx.textAlign = "center";
  for (let i = 0; i < timeline.length; i += (w < 550 ? 60 : 30)) {
    ctx.fillStyle = "#4b565b"; ctx.fillText(clock(i * 60), x(i), h - 5);
  }
  const gap = scenario.exporter_gap;
  ctx.fillStyle = colors.missing + "a0"; ctx.fillRect(x(gap.start), top, x(gap.stop) - x(gap.start), bottom - top);
  ctx.strokeStyle = colors.threshold; ctx.lineWidth = 1.2; ctx.setLineDash([5,4]);
  const limit = dual ? scenario.burn_threshold : scenario.baseline_error_threshold * 100;
  line(left, y(limit), right, y(limit)); ctx.setLineDash([]);
  series.forEach((values, idx) => {
    ctx.beginPath(); ctx.strokeStyle = idx ? colors.long : colors.short; ctx.lineWidth = idx ? 2.6 : 2;
    let connected = false;
    values.forEach((value, i) => {
      if (value === null) {connected = false; return;}
      if (connected) ctx.lineTo(x(i), y(value)); else ctx.moveTo(x(i), y(value));
      connected = true;
    }); ctx.stroke();
  });
  const index = Number(cursor.value);
  ctx.strokeStyle = "#283c42"; ctx.setLineDash([2,3]); line(x(index), top, x(index), bottom); ctx.setLineDash([]);
  series.forEach((values, i) => {
    const v = values[index]; if (v == null) return;
    ctx.beginPath(); ctx.fillStyle = i ? colors.long : colors.short; ctx.arc(x(index), y(v), 3.8, 0, 2*Math.PI); ctx.fill();
  });
}

for (const key of ["dual", "baseline"]) byId(key).addEventListener("click", () => selectPolicy(key));
byId("back").addEventListener("click", () => setMinute(Number(cursor.value) - 1));
byId("next").addEventListener("click", () => setMinute(Number(cursor.value) + 1));
cursor.addEventListener("input", () => setMinute(Number(cursor.value)));
canvas.addEventListener("click", event => {
  const raw = event.clientX - canvas.getBoundingClientRect().left;
  setMinute(Math.round((raw - 44) * (timeline.length - 1) / (canvas.clientWidth - 56)));
});
document.querySelectorAll("[data-focus]").forEach(button => button.addEventListener("click", () => {
  const focus = button.dataset.focus;
  if (focus === "gap") return setMinute(scenario.exporter_gap.start);
  const fault = scenario.faults.find(f => f.id === focus);
  const event = events[policy].find(e => e.action === "opened" && e.minute >= fault.start && e.minute < fault.stop);
  setMinute(event?.minute ?? fault.start);
}));
evidence(); selectPolicy("dual");
new ResizeObserver(draw).observe(canvas.parentElement);
