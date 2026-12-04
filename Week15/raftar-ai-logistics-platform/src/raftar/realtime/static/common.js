// Shared helpers for the live dashboards.
const API = '';  // same origin as the API
const WS = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host;

const STATUS = {
  IDLE: { label: 'Free', color: '#9c937f', pill: 'mute' },
  TO_HUB: { label: 'Going to hub', color: '#e08a1e', pill: 'warn' },
  AT_HUB: { label: 'Waiting at hub', color: '#9a520a', pill: 'warn' },
  TO_CUSTOMER: { label: 'Delivering', color: '#1f6b4f', pill: 'pos' },
  REPOSITIONING: { label: 'Moving to busier hub', color: '#2f5d8a', pill: 'info' },
  OFFLINE: { label: 'Offline', color: '#c9bfab', pill: 'mute' },
};
const ORDER_STATUS = {
  PENDING: ['Waiting for a rider', 'mute'], HELD_COD: ['Held: confirm COD', 'neg'], ASSIGNED: ['Rider assigned', 'warn'],
  PICKED_UP: ['On the way', 'pos'], DELIVERED: ['Delivered', 'pos'],
};
const RISK_PILL = { LOW: 'mute', MEDIUM: 'warn', HIGH: 'neg', CRITICAL: 'neg' };

async function getJSON(path, opts) {
  const r = await fetch(API + path, opts);
  if (!r.ok) throw new Error(`${r.status} ${path}`);
  return r.json();
}
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function fmt(n, d = 0) { return n === null || n === undefined || n === '' ? '–' : Number(n).toLocaleString('en-GB', { maximumFractionDigits: d, minimumFractionDigits: d }); }
function simTime(iso) { return iso ? new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : '–'; }
function pill(text, kind) { return `<span class="pill ${kind}">${esc(text)}</span>`; }

function baseMap(el, center = [31.505, 74.33], zoom = 12) {
  const m = L.map(el, { zoomControl: true, preferCanvas: true }).setView(center, zoom);
  // CARTO's light OpenStreetMap map: calm, so riders stand out. (tile.openstreetmap.org blocks requests
  // without a Referer, which browsers drop behind the GitHub Codespaces proxy.)
  L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
    subdomains: 'abcd', maxZoom: 19,
    referrerPolicy: 'strict-origin-when-cross-origin',
  }).addTo(m);
  m.getPane('tilePane').style.filter = 'saturate(0.6) brightness(1.02)';
  return m;
}
function hubIcon() {
  return L.divIcon({ className: '', html: '<div style="width:14px;height:14px;background:#9a520a;border:2px solid #fff;border-radius:3px;box-shadow:0 0 0 1px #9a520a"></div>', iconSize: [14, 14] });
}
function setClock(iso, ok = true) {
  const el = document.getElementById('clock');
  if (el) el.innerHTML = `<span class="live-dot ${ok ? 'ok' : ''}"></span>Lahore time ${simTime(iso)}`;
}
function openSocket(path, onMsg, onState) {
  let ws, closed = false;
  const connect = () => {
    ws = new WebSocket(WS + path);
    ws.onopen = () => onState && onState(true);
    ws.onmessage = e => onMsg(JSON.parse(e.data));
    ws.onclose = () => { onState && onState(false); if (!closed) setTimeout(connect, 2000); };
  };
  connect();
  return { close() { closed = true; ws.close(); }, send(m) { if (ws.readyState === 1) ws.send(m); } };
}
