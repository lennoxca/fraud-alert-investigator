const $ = (id) => document.getElementById(id);
const money = (n, currency = "CAD") => {
  try { return new Intl.NumberFormat("en-CA", { style: "currency", currency, currencyDisplay: "code" }).format(n); }
  catch { return `${n.toFixed(2)} ${currency}`; }
};
const day = (d) => new Date(d).toLocaleDateString("en-CA", { month: "short", day: "numeric" });
const words = (s) => s.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
let alerts = [];
let current = null;

// Text is always set with textContent, so nothing from the data can run as HTML.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  if (props.dataLabel) node.dataset.label = props.dataLabel;
  node.append(...children);
  return node;
}
function svg(tag, attrs, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text) node.textContent = text;
  return node;
}
async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error((await response.json()).detail || "Request failed");
  return response.json();
}

function drawList() {
  const ready = alerts.filter((a) => a.recommendation && !a.decision);
  const decided = alerts.filter((a) => a.decision);
  $("counts").textContent = `${alerts.length} alerts, ${ready.length} ready to review, ${decided.length} decided`;
  const term = $("search").value.trim().toLowerCase();
  const shown = { ready, decided, all: alerts }[$("filter").value]
    .filter(a => a.customer_id.toLowerCase().includes(term) || words(a.pattern).toLowerCase().includes(term));
  $("alerts").replaceChildren(...shown.map((a) => {
    const status = a.decision || (a.recommendation ? `suggests ${words(a.recommendation).toLowerCase()}` : "not investigated");
    const button = el("button", { onclick: () => open(a.alert_id) },
      el("span", {}, el("strong", { textContent: words(a.pattern) }), el("b", { textContent: `Score ${a.priority.toFixed(3)}`, title: "Review priority, not proof of fraud" })),
      el("span", { className: "soft" }, `${a.customer_id}, ${day(a.window_start)}`, el("em", { textContent: status })));
    button.setAttribute("aria-current", a.alert_id === current);
    return el("li", {}, button);
  }));
  if (!shown.length) $("alerts").append(el("li", { className: "soft", textContent: "Nothing here yet." }));
}

function chart(transactions) {
  const narrow = innerWidth <= 760;
  const W = narrow ? 530 : 860, H = 260, L = narrow ? 95 : 64, R = 12, T = 12, B = 28;
  const times = transactions.map((t) => +new Date(t.occurred_at));
  const [first, last] = [Math.min(...times), Math.max(...times)];
  const largest = Math.max(...transactions.map((t) => t.amount));
  const step = [50, 100, 250, 500, 1000, 2500, 5000, 10000, 25000].find((s) => largest / s <= 5) || 50000;
  const top = Math.ceil(largest / step) * step;
  const x = (t) => L + 8 + ((t - first) / (last - first || 1)) * (W - L - R - 16);
  const y = (v) => H - B - (v / top) * (H - T - B);
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Transaction amounts over time. The table below has the same data." });
  for (let v = 0; v <= top; v += step) {
    root.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: v ? "var(--line)" : "var(--axis)" }),
      svg("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, `$${v.toLocaleString("en-CA")}`));
  }
  const ticks = narrow ? 2 : 4;
  for (let i = 0; i <= ticks; i++) {
    const t = first + ((last - first) * i) / ticks;
    root.append(svg("text", { x: x(t), y: H - 8, "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle" }, day(t)));
  }
  for (const t of [...transactions].sort((a, b) => a.flagged - b.flagged)) {
    const cx = x(+new Date(t.occurred_at)), cy = y(t.amount);
    root.append(t.flagged
      ? svg("rect", { x: cx - 5, y: cy - 5, width: 10, height: 10, transform: `rotate(45 ${cx} ${cy})`, fill: "var(--flag)", stroke: "var(--surface)", "stroke-width": 2 })
      : svg("circle", { cx, cy, r: 5, fill: "var(--normal)", stroke: "var(--surface)", "stroke-width": 2 }));
    const target = svg("circle", { cx, cy, r: 12, fill: "transparent" });
    target.onpointermove = (event) => {
      $("tooltip").hidden = false;
      $("tooltip").textContent = `${money(t.amount, t.currency)}, ${words(t.type).toLowerCase()}, ${t.country}, ${day(t.occurred_at)}`;
      $("tooltip").style.left = `${Math.min(event.clientX + 12, innerWidth - 280)}px`;
      $("tooltip").style.top = `${event.clientY + 12}px`;
    };
    target.onpointerleave = () => { $("tooltip").hidden = true; };
    root.append(target);
  }
  return root;
}

function table(transactions) {
  const labels = ["Transaction", "Date", "Type", "Country"];
  const head = el("tr", {}, ...labels.map((t) => el("th", { textContent: t })), el("th", { textContent: "Amount", className: "num" }));
  return el("div", { className: "scroll" }, el("table", {}, el("thead", {}, head), el("tbody", {}, ...transactions.map((t) =>
    el("tr", {}, ...[t.transaction_id, new Date(t.occurred_at).toLocaleString("en-CA", { dateStyle: "medium", timeStyle: "short" }), words(t.type), t.country]
      .map((v, i) => el("td", { textContent: v, "dataLabel": labels[i] })), el("td", { textContent: money(t.amount, t.currency), className: "num", dataLabel: "Amount" }))))));
}

function report(a) {
  if (!a.summary) return el("div", { className: "card soft", textContent: "This alert has not been investigated yet. Run src/investigate.py with a higher --limit." });
  const card = el("div", { className: "card" },
    el("p", {}, el("strong", { textContent: `Suggested: ${words(a.recommendation).toLowerCase()}` })),
    el("p", { textContent: a.summary }),
    el("h3", { textContent: "Check next" }),
    el("ul", {}, ...a.open_questions.map((q) => el("li", { textContent: q }))),
    el("p", { className: "soft", textContent: `Source: ${a.written_by} · ${a.steps.length} lookups` }));
  card.append(el("details", {}, el("summary", { textContent: `Cited transactions (${a.evidence.length})` }), table(a.evidence)));
  if (a.decision) card.append(el("p", { className: "actions" }, el("strong", { textContent: `Decision: ${a.decision} · ${new Date(a.decided_at).toLocaleString("en-CA")}` })));
  else card.append(el("div", { className: "actions" },
    el("button", { className: "main", textContent: "Escalate", onclick: () => decide(a.alert_id, "escalated") }),
    el("button", { textContent: "Dismiss", onclick: () => decide(a.alert_id, "dismissed") })));
  return card;
}

async function open(id) {
  current = id;
  let a;
  try { a = await api(`/api/alerts/${id}`); }
  catch (error) {
    if (current === id) $("detail").textContent = error.message;
    return;
  }
  if (current !== id) return;
  const flagged = a.transactions.filter((t) => t.flagged);
  $("detail").replaceChildren(
    el("h2", { textContent: words(a.pattern) }),
    el("p", { className: "soft", textContent: `Customer ${a.customer_id}, account opened ${a.opened_on.slice(0, 4)}. ${flagged.length} flagged transactions totalling ${money(a.total_amount)}.` }),
    el("p", { className: "soft", textContent: `Priority score: ${a.priority.toFixed(3)} · ${words(a.score_source)}. Review the evidence before deciding.` }),
    el("h3", { textContent: "Case report" }), report(a),
    el("h3", { textContent: "CAD activity · 30 days either side" }),
    el("div", { className: "legend" }, el("span", {}, el("i"), "Other activity"), el("span", {}, el("i", { className: "flag" }), "Flagged")),
    chart(a.transactions.filter(t => t.currency === "CAD")),
    el("h3", { textContent: "Flagged transactions" }), table(flagged),
    el("details", {}, el("summary", { textContent: "All nearby transactions, including other currencies" }), table(a.transactions)));
  $("detail").scrollTop = 0;
  drawList();
}

async function decide(id, decision) {
  if (!confirm(`Record this decision as ${decision}? It cannot be overwritten.`)) return;
  const buttons = document.querySelectorAll(".actions button");
  buttons.forEach(b => b.disabled = true);
  try {
    await api(`/api/alerts/${id}/decision`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ decision }) });
    alerts.find((a) => a.alert_id === id).decision = decision;
    drawList();
    if (current === id) await open(id);
  } catch (error) {
    if (current === id) $("detail").prepend(el("p", { role: "alert", textContent: error.message }));
    buttons.forEach(b => b.disabled = false);
  }
}

$("filter").onchange = drawList;
$("search").oninput = drawList;
api("/api/alerts").then((data) => {
  alerts = data;
  drawList();
  const start = alerts.find((a) => a.recommendation && !a.decision) || alerts[0];
  if (start) open(start.alert_id);
  else $("detail").textContent = "No alerts to review.";
}).catch((error) => { $("detail").textContent = `Could not load alerts: ${error.message}`; });
