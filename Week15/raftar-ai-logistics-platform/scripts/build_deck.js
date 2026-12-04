// RaftarExpress capstone deck (docs/RaftarExpress_Capstone.pptx).
// Usage: npm install pptxgenjs, then NODE_PATH=<node_modules> node scripts/build_deck.js <out.pptx> <pptx-skill-dir>
const pptxgen = require("pptxgenjs");
const path = require("path");
const OUT = process.argv[2];
const { applyTheme } = require(path.join(process.argv[3], "scripts", "apply_theme.js"));

const THEME = {
  name: "Raftar",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "1C1A16", lt1: "FFFFFF", dk2: "5C5549", lt2: "F4F1EC",
    accent1: "D9771A", accent2: "1F6B4F", accent3: "9A520A", accent4: "2F5D8A", accent5: "B3361F", accent6: "B8AF9F",
    hlink: "2F5D8A", folHlink: "6B4E8A",
  },
};
const HEX = THEME.colors;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.title = "RaftarExpress: AI last-mile logistics for Lahore";
pres.author = "SairaF-Dev";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;
const W = 13.333;

// ---------------------------------------------------------------- layouts
pres.defineSlideMaster({
  title: "Dark title",
  background: { color: C.text1 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 2.3, w: 8.2, h: 1.4, fontFace: THEME.headFontFace, fontSize: 48, bold: true, color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.85, w: 8.2, h: 1.6, fontSize: 20, color: C.accent6, valign: "top", margin: 0 }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "Content",
  background: { color: C.background1 },
  margin: [0.5, 0.6, 0.7, 0.6],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.9, fontFace: THEME.headFontFace, fontSize: 34, bold: true, color: C.text1, valign: "middle", align: "left", margin: 0 }, text: "" } },
    { text: { text: "RaftarExpress · Week 15 capstone", options: { x: 0.6, y: 7.0, w: 6, h: 0.3, fontSize: 10, color: C.text2, margin: 0 } } },
  ],
  slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: C.text2, align: "right" },
});

// ---------------------------------------------------------------- helpers
let n = 0;
const nm = (s) => `${s}_${++n}`;
function hexBadge(slide, x, y, d, label, fill, fontSize = 16) {
  slide.addText(label, {
    shape: pres.shapes.HEXAGON, x, y, w: d, h: d * 0.88, fill: { color: fill }, line: { color: fill },
    color: C.background1, fontSize, bold: true, align: "center", valign: "middle", margin: 0, objectName: nm("hex"),
  });
}
function card(slide, x, y, w, h, fill = C.background2) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color: fill }, line: { color: fill }, objectName: nm("card") });
}
function text(slide, t, o) {
  slide.addText(t, { isTextBox: true, margin: 0, fontSize: 15, color: C.text1, valign: "top", ...o, objectName: nm("txt") });
}
function stat(slide, x, y, w, big, label, color = C.accent1, bigSize = 44) {
  text(slide, big, { x, y, w, h: 0.85, fontSize: bigSize, bold: true, color, fontFace: THEME.headFontFace, valign: "bottom" });
  text(slide, label, { x, y: y + 0.92, w, h: 0.75, fontSize: 14, color: C.text2 });
}
const chartText = { catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", dataLabelFontFace: "+mn-lt", legendFontFace: "+mn-lt", titleFontFace: "+mn-lt" };
function chartBase(extra) {
  return {
    ...chartText,
    catAxisLabelColor: HEX.dk2, valAxisLabelColor: HEX.dk2, catAxisLabelFontSize: 12, valAxisLabelFontSize: 11,
    dataLabelFontSize: 12, dataLabelColor: HEX.dk1, showValue: true,
    valGridLine: { color: "E6E1D8", size: 0.75 }, catGridLine: { style: "none" },
    catAxisLineShow: false, valAxisLineShow: false,
    showTitle: true, titleFontSize: 14, titleColor: HEX.dk1,
    ...extra,
  };
}
function slideOf(section, title) {
  const s = pres.addSlide({ masterName: "Content", sectionTitle: section });
  s.addText(title, { placeholder: "title" });
  return s;
}

// ================================================================ 1. Title
pres.addSection({ title: "Opening" });
{
  const s = pres.addSlide({ masterName: "Dark title", sectionTitle: "Opening" });
  s.addText("RaftarExpress", { placeholder: "title" });
  s.addText([
    { text: "An AI platform for last-mile delivery in Lahore", options: { breakLine: true } },
    { text: "Week 15 capstone · 25,000 orders a day · 800 riders · 15 hubs", options: { fontSize: 15 } },
  ], { placeholder: "body" });
  // hexagon cluster: the H3 grid the whole platform is built on
  const cells = [[10.0, 1.6, C.accent1], [11.15, 2.25, C.accent3], [10.0, 2.9, C.accent2], [11.15, 3.55, C.accent1], [10.0, 4.2, C.text2], [11.15, 4.85, C.accent2], [8.85, 2.25, C.text2]];
  for (const [x, y, c] of cells) s.addShape(pres.shapes.HEXAGON, { x, y, w: 1.3, h: 1.14, fill: { color: c }, line: { color: C.text1, width: 2 }, objectName: nm("hexmotif") });
  s.addNotes("RaftarExpress runs 25,000 orders a day in Lahore with 800 riders and 15 hubs. Over five days we built the data foundation, the predictions, the routing, a simulated city to test in, and a live system. This deck shows what each part does, what it is worth, and what is still missing.");
}

// ================================================================ 2. Problem
pres.addSection({ title: "Problem" });
{
  const s = slideOf("Problem", "Four problems cost money every day");
  const items = [
    ["1", C.accent1, "Promises customers can't trust", "3.7 min", "average error of today's straight-line ETA; 1 in 4 orders is off by more than 5 minutes"],
    ["2", C.accent5, "Cash orders refused at the door", "6.3%", "of cash-on-delivery orders are refused, each one a wasted rider trip and a return"],
    ["3", C.accent3, "Addresses maps can't read", "\"Masjid ke samne\"", "landmarks and short forms instead of house numbers; riders call, wait and guess"],
    ["4", C.accent2, "Riders ride empty", "2.4 km", "of every 7.2 km a rider covers per order is the empty trip back to a hub"],
  ];
  items.forEach(([num, col, head, big, sub], i) => {
    const x = 0.6 + (i % 2) * 6.15, y = 1.5 + Math.floor(i / 2) * 2.7;
    card(s, x, y, 5.95, 2.45);
    hexBadge(s, x + 0.3, y + 0.3, 0.7, num, col);
    text(s, head, { x: x + 1.2, y: y + 0.35, w: 4.5, h: 0.5, fontSize: 18, bold: true, valign: "middle" });
    text(s, big, { x: x + 1.2, y: y + 0.95, w: 4.5, h: 0.65, fontSize: big.length > 8 ? 24 : 32, bold: true, color: col, fontFace: THEME.headFontFace, valign: "middle" });
    text(s, sub, { x: x + 1.2, y: y + 1.65, w: 4.5, h: 0.7, fontSize: 14, color: C.text2 });
  });
  s.addNotes("All figures come from the 60-day simulated order history built on Day 1. No real customer data is used. The four problems: ETAs off by almost 4 minutes on average, 6.3% of cash orders refused, addresses written as landmarks, and a third of rider km ridden empty.");
}

// ================================================================ 3. Five days
{
  const s = slideOf("Problem", "Five days, one platform");
  const days = [
    ["Day 1", "Map and addresses", "Lahore road network, H3 hexagon grid, address geocoder, 60 days of simulated orders"],
    ["Day 2", "Predictions", "Kitchen prep time, ETA ranges, tomorrow's demand, COD refusal risk"],
    ["Day 3", "Routes", "OR-Tools routing, re-planning every 5 minutes, fair work and prayer breaks"],
    ["Day 4", "Simulated city", "City twin, dispatch policies, RL repositioning, chat agent and ops copilot"],
    ["Day 5", "Live platform", "Real-time dispatch, dashboards, impact, A/B design, Docker and CI"],
  ];
  const cols = [C.text2, C.accent3, C.accent1, C.accent2, C.text1];
  days.forEach(([d, head, sub], i) => {
    const x = 0.6 + i * 2.48;
    hexBadge(s, x + 0.45, 1.75, 1.3, d, cols[i], 16);
    if (i < 4) s.addShape(pres.shapes.RIGHT_ARROW, { x: x + 1.9, y: 2.22, w: 0.45, h: 0.32, fill: { color: C.accent6 }, line: { color: C.accent6 }, objectName: nm("arrow") });
    text(s, head, { x, y: 3.1, w: 2.2, h: 0.5, fontSize: 18, bold: true, align: "center" });
    text(s, sub, { x, y: 3.65, w: 2.2, h: 1.6, fontSize: 14, color: C.text2, align: "center" });
  });
  card(s, 0.6, 5.55, 12.1, 1.05);
  text(s, "Each day builds on the one before: the live service on Day 5 loads the exact models trained on Day 2 and the policy trained on Day 4, and a test checks that live features match training.",
    { x: 0.9, y: 5.7, w: 11.5, h: 0.8, fontSize: 15, valign: "middle" });
  s.addNotes("One codebase, one database, built day by day. Day 5 does not retrain anything; it serves the Day 2 models and the Day 4 policy in real time.");
}

// ================================================================ 4. Architecture
pres.addSection({ title: "Platform" });
{
  const s = slideOf("Platform", "How the live system fits together");
  const box = (x, y, w, h, title, sub, fill, tc = C.background1) => {
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color: fill }, line: { color: fill }, objectName: nm("arch") });
    text(s, title, { x: x + 0.15, y: y + 0.12, w: w - 0.3, h: 0.4, fontSize: 16, bold: true, color: tc });
    if (sub) text(s, sub, { x: x + 0.15, y: y + 0.52, w: w - 0.3, h: h - 0.6, fontSize: 13, color: tc });
  };
  const line = (x1, y1, x2, y2) => s.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001, h: Math.abs(y2 - y1) || 0.001, flipV: (y2 < y1) !== (x2 < x1), line: { color: HEX.accent6, width: 1.5, endArrowType: "triangle" }, objectName: nm("link") });
  // clients
  const clients = [["Rider app", "position every 10 s"], ["Customer page", "live ETA and chat"], ["Ops map", "riders, holds, events"], ["Management KPIs", "today, tomorrow, savings"]];
  clients.forEach(([t, sub], i) => box(0.6, 1.5 + i * 1.3, 2.7, 1.1, t, sub, C.background2, C.text1));
  // API
  box(4.2, 2.3, 2.9, 2.6, "Real-time API", "FastAPI + WebSockets\nnew orders, ETA, COD risk\ngeofenced pickup and drop\nchat with the agent", C.accent1);
  for (let i = 0; i < 4; i++) line(3.3, 2.05 + i * 1.3, 4.2, 3.6);
  // Redis
  box(8.0, 2.3, 2.4, 2.6, "Redis", "rider positions (geo)\norder state\nevent stream\npub/sub fan-out", C.text1);
  line(7.1, 3.6, 8.0, 3.6);
  // dispatcher
  box(8.0, 5.3, 2.4, 1.4, "Dispatcher", "match every 2 s\nPPO moves riders", C.accent2);
  line(9.2, 5.3, 9.2, 4.9);
  // right column
  box(11.0, 1.5, 1.75, 1.6, "Models", "ETA P10-P90\nCOD risk\nPPO policy", C.accent3);
  box(11.0, 3.35, 1.75, 1.2, "OSRM", "road routes", C.text2);
  box(11.0, 4.8, 1.75, 1.9, "Monitoring", "Prometheus and Grafana: pings, dispatch time, moves", C.accent4);
  text(s, "All services run with Docker Compose. Redis instead of Kafka: one process does positions, state, events and fan-out at this fleet size.",
    { x: 4.2, y: 5.3, w: 3.5, h: 1.4, fontSize: 13, color: C.text2 });
  s.addNotes("Riders, customers and ops each hold one WebSocket. The API scores each new order with the Day 2 models and writes state to Redis. Every 2 seconds the dispatcher matches waiting orders to free riders with the Hungarian method, and every 20 simulated minutes the PPO policy may move idle riders. Kafka would add a broker for throughput we don't need at 800 riders; if the fleet grows tenfold, the event stream is the part to move.");
}

// ================================================================ 5. Addresses and ETAs
{
  const s = slideOf("Platform", "Addresses and ETAs customers can trust");
  card(s, 0.6, 1.5, 4.6, 5.1);
  text(s, "Address geocoder", { x: 0.9, y: 1.7, w: 4.0, h: 0.4, fontSize: 18, bold: true });
  stat(s, 0.9, 2.2, 4.0, "95%", "of 200 messy test addresses placed within 100 m (median error 41 m)");
  text(s, "\"H# 24/B, 7 wali gali, Jamia Masjid ke samne, Blk G1, Jhr Twn, Lhr\"", { x: 0.9, y: 4.15, w: 4.0, h: 0.9, fontSize: 14, italic: true, color: C.text2 });
  text(s, "→ short forms expanded, house, street, block and area picked out, landmark matched, pin placed", { x: 0.9, y: 5.05, w: 4.0, h: 0.9, fontSize: 14, bold: true, color: C.accent2 });
  s.addChart(pres.charts.BAR, [{ name: "Average error (min)", labels: ["Straight-line rule (today)", "OSRM road time", "LightGBM (platform)"], values: [3.68, 3.19, 1.68] }],
    chartBase({ x: 5.6, y: 1.5, w: 7.1, h: 3.9, barDir: "bar", title: "ETA error, minutes (63,385 test orders)", chartColors: [HEX.accent6, HEX.accent6, HEX.accent1], varyColors: true, showLegend: false, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0", valAxisMinVal: 0, valAxisMaxVal: 4, valAxisHidden: true, valGridLine: { style: "none" }, catAxisOrientation: "maxMin", objectName: "eta_chart" }));
  text(s, [
    { text: "A range, not one number: ", options: { bold: true } },
    { text: "\"16–21 min\". 90.7% of test orders arrived before the top of the quoted range (target 90%), and the range updates as the rider moves." },
  ], { x: 5.8, y: 5.55, w: 6.9, h: 1.0, fontSize: 15 });
  s.addNotes("The geocoder parses Roman Urdu addresses and matches them to 5,450 OpenStreetMap landmarks. The ETA model halves the error of today's rule and gives a calibrated range: P10, P50 and P90 cover 10.5%, 51.2% and 90.7% of orders.");
}

// ================================================================ 6. Demand and COD
{
  const s = slideOf("Platform", "Knowing tomorrow's demand and today's risk");
  s.addChart(pres.charts.BAR, [
    { name: "Same hour yesterday", labels: ["Regular", "Ramadan", "Sale", "Rain"], values: [73.4, 68.9, 59.4, 63.0] },
    { name: "LightGBM forecast", labels: ["Regular", "Ramadan", "Sale", "Rain"], values: [53.9, 54.8, 46.8, 51.1] },
  ], chartBase({ x: 0.6, y: 1.45, w: 6.3, h: 4.3, barDir: "col", barGrouping: "clustered", title: "Forecast error per hexagon-hour, WAPE % (lower is better)", chartColors: [HEX.accent6, HEX.accent1], showLegend: true, legendPos: "b", legendFontSize: 12, legendColor: HEX.dk2, dataLabelPosition: "outEnd", dataLabelFormatCode: "0", valAxisHidden: true, valGridLine: { style: "none" }, valAxisMinVal: 0, valAxisMaxVal: 85, objectName: "demand_chart" }));
  text(s, "City total per hour: within 4% of what happened. Shown as a heatmap of tomorrow on the KPI page.", { x: 0.8, y: 5.95, w: 6.0, h: 0.7, fontSize: 14, color: C.text2 });
  card(s, 7.3, 1.5, 5.4, 5.1);
  text(s, "Cash-on-delivery risk at checkout", { x: 7.6, y: 1.7, w: 4.9, h: 0.4, fontSize: 18, bold: true });
  stat(s, 7.6, 2.15, 4.9, "23%", "of all refusals sit in the riskiest 10% of COD orders (2.3 × average)", C.accent5);
  const tiers = [["CRITICAL", "≥ 17%", "held until the customer confirms or prepays", C.accent5], ["HIGH", "≥ 11%", "flagged on the ops map", C.accent1], ["MEDIUM", "≥ 6%", "flagged", C.accent3]];
  tiers.forEach(([t, th, act, col], i) => {
    const y = 4.15 + i * 0.75;
    s.addText(t, { shape: pres.shapes.ROUNDED_RECTANGLE, rectRadius: 0.06, x: 7.6, y, w: 1.35, h: 0.45, fill: { color: col }, line: { color: col }, color: C.background1, fontSize: 12, bold: true, align: "center", valign: "middle", margin: 0, objectName: nm("tier") });
    text(s, [{ text: th + "  ", options: { bold: true } }, { text: act }], { x: 9.1, y, w: 3.4, h: 0.6, fontSize: 14, valign: "middle" });
  });
  s.addNotes("Demand: LightGBM with a Tweedie loss on H3 hexagons cuts error by 23% against 'same hour yesterday', in every kind of day. COD: refusals are hard to predict before the door, so the model is modest (ROC AUC 0.66), but the top 10% hold 23% of refusals. Holding an order only asks for a confirmation; it never refuses service.");
}

// ================================================================ 7. Routes
{
  const s = slideOf("Platform", "Better routes for the same parcels");
  const panel = (x, head, km, sub, col, fill) => {
    card(s, x, 1.55, 5.0, 3.6, fill);
    text(s, head, { x: x + 0.35, y: 1.8, w: 4.3, h: 0.45, fontSize: 18, bold: true });
    text(s, km, { x: x + 0.35, y: 2.35, w: 4.3, h: 1.2, fontSize: 60, bold: true, color: col, fontFace: THEME.headFontFace, valign: "middle" });
    text(s, sub, { x: x + 0.35, y: 3.7, w: 4.3, h: 1.2, fontSize: 15, color: C.text2 });
  };
  panel(0.6, "The rider's own order", "152.7 km", "1 of 3 express parcels on time\n61% of all 18 parcels on time", C.accent5, C.background2);
  s.addShape(pres.shapes.RIGHT_ARROW, { x: 5.9, y: 3.05, w: 0.9, h: 0.6, fill: { color: C.accent6 }, line: { color: C.accent6 }, objectName: nm("arrow") });
  panel(7.1, "Optimized with OR-Tools", "72.3 km", "3 of 3 express parcels on time\nall 18 parcels on time, under 25 kg", C.accent2, C.background2);
  text(s, [
    { text: "One rider, 18 parcels, three promised before 1 pm. ", options: { bold: true } },
    { text: "The shortest route a simple heuristic finds is 64 km but breaks the express promises; OR-Tools rides 8 km more to keep them. Grouping orders by direction cuts batch distance by 31%." },
  ], { x: 0.6, y: 5.5, w: 12.1, h: 1.1, fontSize: 15 });
  s.addNotes("Day 3 scenario: 18 parcels, one rider, 25 kg limit, three express parcels due before 1 pm. OR-Tools halves the distance of the rider's own order and keeps every promise. Against the best deadline-blind heuristic it rides 8 km more, which is the price of the promises.");
}

// ================================================================ 8. Simulator and RL
{
  const s = slideOf("Platform", "Testing in a simulated city first");
  card(s, 0.6, 1.5, 3.9, 5.1);
  stat(s, 0.9, 1.75, 3.4, "~6%", "the city twin's gap to 60 days of order history on time, distance and on-time rate", C.accent2);
  text(s, "Every policy runs on the same 10 days: 6 normal, 2 Ramadan, 1 rain, 1 sale.", { x: 0.9, y: 3.75, w: 3.4, h: 1.0, fontSize: 14 });
  text(s, "RL repositioning (PPO) moves idle riders every 20 minutes before queues build.", { x: 0.9, y: 4.9, w: 3.4, h: 1.2, fontSize: 14 });
  const L = ["Overall", "Dinner peak", "Pre-iftar", "Sale", "Sudden rain"];
  s.addChart(pres.charts.BAR, [
    { name: "No repositioning", labels: L, values: [81.1, 89.1, 86.4, 76.8, 71.8] },
    { name: "PPO policy", labels: L, values: [90.0, 99.1, 96.0, 91.3, 73.6] },
  ], chartBase({ x: 4.9, y: 1.45, w: 7.8, h: 4.4, barDir: "col", barGrouping: "clustered", title: "Orders delivered on time, % (18 simulated days per bar)", chartColors: [HEX.accent6, HEX.accent2], showLegend: true, legendPos: "b", legendFontSize: 12, legendColor: HEX.dk2, dataLabelPosition: "outEnd", dataLabelFormatCode: "0", valAxisHidden: true, valGridLine: { style: "none" }, valAxisMinVal: 50, valAxisMaxVal: 105, objectName: "rl_chart" }));
  text(s, "Where it doesn't help: sudden rain hits every hub at once, so there are no spare riders to move.", { x: 5.1, y: 6.0, w: 7.5, h: 0.6, fontSize: 14, color: C.text2 });
  s.addNotes("The twin is validated against the PostGIS history within about 6%. PPO helps most on predictable peaks and makes no wasted moves off-peak. In sudden rain it barely helps, because the problem is too few riders everywhere, not riders in the wrong place.");
}

// ================================================================ 9. Load test
pres.addSection({ title: "Results" });
{
  const s = slideOf("Results", "The live system keeps up with 800 riders");
  text(s, "Load test at real speed: 800 riders sending a position every 10 seconds, orders at 25,000 a day, 10 minutes.", { x: 0.6, y: 1.4, w: 12.1, h: 0.5, fontSize: 16, color: C.text2 });
  const st = [
    ["49,761", "pings handled, 0 errors (83 a second)", C.accent1],
    ["79 ms", "ping round trip, 95th percentile (p50 29 ms)", C.accent2],
    ["2.1 s", "order placed to rider assigned, 95th percentile", C.accent3],
    ["8 MB", "Redis memory for the whole fleet", C.accent4],
  ];
  st.forEach(([big, lab, col], i) => {
    const x = 0.6 + i * 3.08;
    card(s, x, 2.2, 2.88, 2.2);
    stat(s, x + 0.3, 2.4, 2.4, big, lab, col, 40);
  });
  hexBadge(s, 0.6, 4.9, 0.75, "6×", C.text2, 16);
  text(s, [
    { text: "At six times real speed ", options: { bold: true } },
    { text: "(1,903 orders in 10 minutes) there were still 0 errors; dispatch stays at 1.2 s for the median order, while the slowest wait for a free rider. A dispatch cycle takes 38 ms on average." },
  ], { x: 1.6, y: 4.8, w: 11.1, h: 0.9, fontSize: 15, valign: "middle" });
  s.addNotes("The load test runs the brief's scale through the real API, Redis and dispatcher. The 2.1-second p95 is mostly the 2-second dispatch cycle itself. At six times speed the system still has no errors; the long tail is orders waiting for a rider, which is fleet capacity, not software.");
}

// ================================================================ 10. Demo moments
{
  const s = slideOf("Results", "What the 10-minute demo shows");
  const m = [
    ["Messy address", "geocoded to a pin"], ["ETA range", "16–21 min, live updates"], ["Tomorrow's demand", "hexagon heatmap by hour"], ["Risky COD order", "held at 21% risk"],
    ["Optimized route", "72 km vs the rider's 153 km"], ["Live dispatch + RL", "riders matched, riders moved"], ["\"Mera parcel kahan hai?\"", "answered from the live order"], ["Savings summary", "PKR 6.8M a month"],
  ];
  const cols = [C.text2, C.accent1, C.accent3, C.accent5, C.accent2, C.accent4, C.accent1, C.accent2];
  m.forEach(([h, sub], i) => {
    const x = 0.6 + (i % 4) * 3.08, y = 1.55 + Math.floor(i / 4) * 2.6;
    card(s, x, y, 2.88, 2.35);
    hexBadge(s, x + 0.25, y + 0.25, 0.7, String(i + 1), cols[i], 16);
    text(s, h, { x: x + 0.25, y: y + 1.05, w: 2.45, h: 0.6, fontSize: 16, bold: true });
    text(s, sub, { x: x + 0.25, y: y + 1.6, w: 2.45, h: 0.6, fontSize: 14, color: C.text2 });
  });
  s.addNotes("These are the eight moments the brief asks for, in the order of the demo video. Moments 1 and 5 use the results portal; the rest run on the live platform.");
}

// ================================================================ 11. Impact
{
  const s = slideOf("Results", "Honest impact: about 3% cheaper per order");
  const hdr = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.text1 }, align: t === "Measure" ? "left" : "right" } });
  const r = (a, b, c, d) => [{ text: a }, { text: b, options: { align: "right" } }, { text: c, options: { align: "right" } }, { text: d, options: { align: "right", bold: true, color: C.accent2 } }];
  s.addTable([
    [hdr("Measure"), hdr("Today"), hdr("Platform"), hdr("Change")],
    r("Cost per delivered order (PKR)", "275.9", "266.9", "−3.3%"),
    r("Rider km per order", "7.19", "6.96", "−3.1%"),
    r("Delivered on time (35 min)", "89.3%", "89.6%", "+0.3 pts"),
    r("Failed COD deliveries", "450", "402", "−10.7%"),
    r("Riders for today's on-time rate", "800", "about 775", "−25"),
    r("ETA error (min)", "3.7", "1.7", "−2.0"),
  ], { x: 0.6, y: 1.55, w: 7.4, colW: [3.5, 1.2, 1.35, 1.35], fontSize: 14, color: C.text1, border: { type: "solid", pt: 0.75, color: "E6E1D8" }, rowH: 0.52, valign: "middle", margin: [0, 0.1, 0, 0.1], objectName: "impact_table" });
  card(s, 8.5, 1.55, 4.2, 3.65, C.text1);
  text(s, "PKR 6.8M", { x: 8.8, y: 1.85, w: 3.6, h: 1.0, fontSize: 50, bold: true, color: C.accent1, fontFace: THEME.headFontFace, valign: "middle" });
  text(s, "a month at 25,000 orders a day\nrange 5.3–8.5M\n169,500 km and 4,200 litres of petrol saved", { x: 8.8, y: 2.95, w: 3.6, h: 2.0, fontSize: 15, color: C.background1 });
  text(s, [
    { text: "Compared with today's dispatchers, not a straw man. ", options: { bold: true } },
    { text: "Same 10 simulated days, same fleet. The gain comes from pairing same-direction orders and the COD check. Against Day 4's 'nearest free rider' rule it looked 40% cheaper; that rule is far worse than today, so the number is not used." },
  ], { x: 0.6, y: 5.45, w: 12.1, h: 1.2, fontSize: 14 });
  s.addNotes("The first evaluation compared against Day 4's greedy rule and showed 40% savings. That was wrong: greedy is much worse than today's dispatchers. Against the validated replay of today's operations, the platform saves about 3% per order, PKR 6.8 million a month. 70% of that is fuel and maintenance, 24% rider time, 6% COD handling. Freed riders are not counted.");
}

// ================================================================ 12. Pairing dial
{
  const s = slideOf("Results", "Pairing is a dial management can turn");
  const labels = ["0.8 km · 1 min", "1.0 km · 2 min", "1.0 km · 4 min", "1.5 km · 2 min", "1.5 km · 4 min"];
  s.addChart(pres.charts.BAR, [{ name: "Cost per order (PKR)", labels, values: [271.17, 269.23, 266.43, 265.78, 261.29] }],
    chartBase({ x: 0.6, y: 1.45, w: 7.6, h: 4.6, barDir: "col", title: "Cost per order, PKR (today 275.9), by pairing rule", chartColors: [HEX.accent6, HEX.accent1, HEX.accent6, HEX.accent6, HEX.accent6], varyColors: true, showLegend: false, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.0", valAxisHidden: true, valGridLine: { style: "none" }, valAxisMinVal: 250, valAxisMaxVal: 276, objectName: "pairing_chart" }));
  text(s, "Bars start at PKR 250 to show the differences.", { x: 0.8, y: 6.1, w: 7.2, h: 0.4, fontSize: 12, color: C.text2 });
  card(s, 8.6, 1.55, 4.1, 5.0);
  text(s, "Rule: give a rider still at the hub a second order whose drop is at most X km away, if the first customer waits at most Y extra minutes.", { x: 8.9, y: 1.8, w: 3.5, h: 1.5, fontSize: 14 });
  const ot = [["1.0 km · 2 min", "89.45% on time", C.accent1], ["1.5 km · 4 min", "88.70% on time", C.accent5]];
  ot.forEach(([a, b, col], i) => {
    const y = 3.5 + i * 1.3;
    hexBadge(s, 8.9, y, 0.6, i ? "!" : "✓", col, 16);
    text(s, [{ text: a, options: { bold: true, breakLine: true } }, { text: b }], { x: 9.7, y, w: 2.8, h: 0.9, fontSize: 14 });
  });
  text(s, "Headline uses 1.0 km · 2 min: the widest rule that costs customers nothing.", { x: 8.9, y: 5.65, w: 3.5, h: 0.8, fontSize: 13, color: C.text2 });
  s.addNotes("Wider pairing saves more km but makes the first customer wait. Up to 1 km and 2 minutes the on-time rate does not move; at 1.5 km and 4 minutes it drops by 0.6 points and roughly doubles the km saving. The A/B test can try two settings.");
}

// ================================================================ 13. A/B test
pres.addSection({ title: "Next" });
{
  const s = slideOf("Next", "Proving it on real orders: a 21-day A/B test");
  const hubs = ["Gulberg", "Johar Town", "DHA 5", "Model Town", "Wapda Town"];
  const slots = ["12–14", "14–16", "16–18", "18–20", "20–22", "22–24"];
  const pattern = [[1, 0, 1, 1, 0, 0], [0, 1, 0, 1, 1, 0], [1, 1, 0, 0, 1, 0], [0, 0, 1, 0, 1, 1], [1, 0, 0, 1, 0, 1]];
  const gx = 2.0, gy = 2.0, cw = 0.78, ch = 0.62;
  text(s, "One day of the schedule", { x: 0.6, y: 1.45, w: 5, h: 0.4, fontSize: 14, bold: true });
  slots.forEach((t, j) => text(s, t, { x: gx + j * cw, y: gy - 0.05, w: cw, h: 0.3, fontSize: 11, color: C.text2, align: "center" }));
  hubs.forEach((h, i) => {
    text(s, h, { x: 0.6, y: gy + 0.35 + i * ch, w: 1.35, h: ch - 0.08, fontSize: 12, valign: "middle" });
    pattern[i].forEach((p, j) => s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: gx + j * cw + 0.04, y: gy + 0.35 + i * ch, w: cw - 0.08, h: ch - 0.08, rectRadius: 0.05, fill: { color: p ? C.accent1 : C.accent6 }, line: { color: p ? C.accent1 : C.accent6 }, objectName: nm("cell") }));
  });
  const ly = gy + 0.5 + hubs.length * ch;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.6, y: ly, w: 0.3, h: 0.25, rectRadius: 0.04, fill: { color: C.accent1 }, line: { color: C.accent1 }, objectName: nm("leg") });
  text(s, "Platform", { x: 1.0, y: ly - 0.02, w: 1.3, h: 0.3, fontSize: 12 });
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 2.3, y: ly, w: 0.3, h: 0.25, rectRadius: 0.04, fill: { color: C.accent6 }, line: { color: C.accent6 }, objectName: nm("leg") });
  text(s, "Current operations", { x: 2.7, y: ly - 0.02, w: 2.0, h: 0.3, fontSize: 12 });
  const pts = [
    ["Why switchback", "Riders are shared, so splitting customers would let the two systems steal each other's riders. Each hub × 2-hour slot runs one system, at random."],
    ["Primary metric", "Cost per delivered order; on time judged against the same 35-minute bar in both arms."],
    ["What it can detect", "About 0.04 km per order: the predicted 0.23 km is about 5 times that. Delivery time is checked not to get worse (within +1 min)."],
    ["Stopping rule", "Stop early only for harm (complaints or cancellations up 20%); never stop early for success."],
  ];
  pts.forEach(([h, b], i) => {
    const y = 1.5 + i * 1.28;
    hexBadge(s, 7.2, y + 0.05, 0.55, String(i + 1), C.text2, 13);
    text(s, [{ text: h, options: { bold: true, breakLine: true } }, { text: b }], { x: 7.95, y, w: 4.75, h: 1.2, fontSize: 14 });
  });
  s.addNotes("About 2,560 hub-slots over 21 days across all 15 hubs. Orders in the first 20 minutes of each slot are left out of the analysis, because riders and orders spill over from the previous slot. The test also measures what the simulator had to assume: how many flagged COD customers confirm, prepay or cancel.");
}

// ================================================================ 14. Limits
{
  const s = slideOf("Next", "What is still missing");
  const cols3 = [
    ["Data", C.accent3, ["All models learned a simulated Lahore; retrain on the first 4–6 weeks of real orders", "The COD stop rate is a guess (30–70%); the A/B test measures it"]],
    ["Product", C.accent1, ["Pairing is measured in the simulator; the live dispatcher still sends one order per rider", "No login yet for riders, customers and ops", "Confirm the pin when the address match is weak"]],
    ["Scale", C.accent2, ["Move the event stream to Kafka at about 10× the fleet", "Redis failover and rebuilding state from events", "Alerts on dispatch time and missing pings"]],
  ];
  cols3.forEach(([h, col, items], i) => {
    const x = 0.6 + i * 4.1;
    card(s, x, 1.5, 3.9, 3.85);
    hexBadge(s, x + 0.3, 1.75, 0.75, String(i + 1), col, 18);
    text(s, h, { x: x + 1.25, y: 1.85, w: 2.4, h: 0.5, fontSize: 20, bold: true, valign: "middle" });
    text(s, items.map((t, k) => ({ text: t, options: { bullet: true, breakLine: k < items.length - 1 } })), { x: x + 0.3, y: 2.8, w: 3.35, h: 2.4, fontSize: 15, paraSpaceAfter: 10 });
  });
  card(s, 0.6, 5.6, 12.1, 1.0, C.text1);
  text(s, [{ text: "First after launch: ", options: { bold: true, color: C.accent1 } }, { text: "retrain on real orders, put pairing in the live dispatcher, then run the 21-day A/B test." }], { x: 0.9, y: 5.7, w: 11.5, h: 0.8, fontSize: 16, color: C.background1, valign: "middle" });
  s.addNotes("The biggest caveat: everything was trained and tested on simulated data. The first job after launch is to retrain on real orders and run the A/B test. Pairing in the live dispatcher is the first engineering item, because that is where the measured saving comes from.");
}

// ================================================================ 15. Close
{
  const s = pres.addSlide({ masterName: "Dark title", sectionTitle: "Next" });
  s.addText("Shukriya", { placeholder: "title" });
  s.addText([
    { text: "Results portal: sairafatima193-raftar-ai-logistics-platform.static.hf.space", options: { breakLine: true, fontSize: 14 } },
    { text: "Code: github.com/SairaF-Dev/Netixsol, folder Week15", options: { breakLine: true, fontSize: 14 } },
    { text: "Docs: architecture, model cards, impact, A/B test, API, user guides", options: { fontSize: 14 } },
  ], { placeholder: "body", fontSize: 14 });
  const cells = [[10.0, 1.6, C.accent1], [11.15, 2.25, C.accent3], [10.0, 2.9, C.accent2], [11.15, 3.55, C.accent1], [10.0, 4.2, C.text2], [11.15, 4.85, C.accent2], [8.85, 2.25, C.text2]];
  for (const [x, y, c] of cells) s.addShape(pres.shapes.HEXAGON, { x, y, w: 1.3, h: 1.14, fill: { color: c }, line: { color: C.text1, width: 2 }, objectName: nm("hexmotif") });
  s.addNotes("Thank you. Everything shown is in the repository, with a document for each part and tests that run in CI.");
}

(async () => {
  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
})();
