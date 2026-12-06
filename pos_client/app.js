// ===== Configuración (ajustar con Int. 1 e Int. 3 si cambian URLs o contratos) =====
const API = "http://127.0.0.1:8000";
const CHAOS = "http://127.0.0.1:8001";
const TIMEOUT_MS = 10000; // mayor que el deadline gRPC (3.5 s) para ver el 504 del servidor
// Cuerpo de POST /chaos/configurar, según el contrato acordado con Int. 3: {"mode": "..."}
const MODOS = {
  normal:     { mode: "normal" },
  slow:       { mode: "slow", delay_seconds: 5.0 },
  error_503:  { mode: "error_503", fail_503_attempts: 2 },
  always_503: { mode: "always_503" },
  reject_422: { mode: "reject_422" },
};
const CATALOGO = [
  { sku: "PROD-101", descripcion: "Laptop Gamer 15", precio: 1250.0 },
  { sku: "PROD-102", descripcion: "Mouse Inalámbrico", precio: 45.0 },
  { sku: "PROD-103", descripcion: "Teclado Mecánico", precio: 180.0 },
  { sku: "PROD-104", descripcion: "Monitor 24\"", precio: 520.0 },
];
const MOCK = new URLSearchParams(location.search).has("mock"); // ?mock=1 → sin backend

// ===== Utilidades =====
const $ = (id) => document.getElementById(id);
const money = (n) => Number(n || 0).toFixed(2);
const uuid = () => crypto.randomUUID ? crypto.randomUUID()
  : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
      const r = (Math.random() * 16) | 0; return (c === "x" ? r : (r & 3) | 8).toString(16); });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let corrSeq = 0;
const newCorr = () => { const d = new Date().toISOString().slice(0, 10).replace(/-/g, ""); return `CORR-${d}-${String(++corrSeq).padStart(3, "0")}`; };

// ===== Estado =====
let cart = {};           // sku -> cantidad
let ultimo = null;       // { key, body } de la última petición de emisión
let ultimoCaos = "normal";

// ===== Carrito =====
function renderCatalogo() {
  $("catalogo").innerHTML = CATALOGO.map((p) =>
    `<button data-sku="${p.sku}">${esc(p.descripcion)}<small>S/ ${money(p.precio)}</small></button>`).join("");
  $("catalogo").onclick = (e) => { const b = e.target.closest("button"); if (b) { cart[b.dataset.sku] = (cart[b.dataset.sku] || 0) + 1; renderCarrito(); } };
}
function items() {
  return CATALOGO.filter((p) => cart[p.sku] > 0).map((p) =>
    ({ sku: p.sku, descripcion: p.descripcion, cantidad: cart[p.sku], precio_unitario: p.precio }));
}
function renderCarrito() {
  const its = items();
  $("carrito").innerHTML = its.length ? its.map((i) =>
    `<tr><td>${esc(i.descripcion)}</td><td><input type="number" min="1" value="${i.cantidad}" data-sku="${i.sku}"></td>
     <td>${money(i.cantidad * i.precio_unitario)}</td><td class="x"><button class="mini" data-del="${i.sku}" title="Quitar">✕</button></td></tr>`).join("")
    : `<tr><td>Agrega productos del catálogo.</td></tr>`;
  const total = its.reduce((s, i) => s + i.cantidad * i.precio_unitario, 0);
  const sub = Math.round((total / 1.18) * 100) / 100;
  $("tTot").textContent = money(total); $("tSub").textContent = money(sub); $("tIgv").textContent = money(total - sub);
}
$("carrito").onchange = (e) => { if (e.target.dataset.sku) { const v = parseInt(e.target.value, 10); if (v > 0) cart[e.target.dataset.sku] = v; else delete cart[e.target.dataset.sku]; renderCarrito(); } };
$("carrito").onclick = (e) => { const d = e.target.dataset.del; if (d) { delete cart[d]; renderCarrito(); } };

// ===== HTTP con medición, correlación y log =====
async function http(method, url, { headers = {}, body } = {}) {
  const corr = headers["X-Correlation-ID"] || newCorr();
  const h = { "X-Correlation-ID": corr, ...headers };
  if (body) h["Content-Type"] = "application/json";
  const t0 = performance.now();
  let status = 0, data = null, err = null;
  const ctl = new AbortController(); const to = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const r = MOCK ? await mockFetch(method, url, body, h) : await fetch(url, { method, headers: h, body: body ? JSON.stringify(body) : undefined, signal: ctl.signal });
    status = r.status; const txt = await r.text(); try { data = txt ? JSON.parse(txt) : null; } catch { data = txt; }
  } catch (e) { err = e.name === "AbortError" ? `Sin respuesta en ${TIMEOUT_MS / 1000}s` : "No se pudo conectar (¿servicio apagado o sin CORS?)"; }
  clearTimeout(to);
  const ms = Math.round(performance.now() - t0);
  log(method, url.replace(API, "").replace(CHAOS, ":8001"), status, ms, corr, h["Idempotency-Key"], data ?? err);
  return { status, data, err, ms, corr };
}
function log(method, path, status, ms, corr, key, payload) {
  const cls = status >= 200 && status < 300 ? "s2" : status >= 400 && status < 500 ? "s4" : status >= 500 ? "s5" : "s0";
  const el = document.createElement("details");
  el.innerHTML = `<summary class="${cls}">${new Date().toLocaleTimeString()} ${esc(method)} ${esc(path)} → ${status || "ERR"} · ${ms} ms · ${esc(corr)}</summary>
    <pre>${key ? "Idempotency-Key: " + esc(key) + "\n" : ""}${esc(typeof payload === "string" ? payload : JSON.stringify(payload, null, 2))}</pre>`;
  $("log").prepend(el);
}
$("btnLimpiar").onclick = () => ($("log").innerHTML = "");

// ===== Emisión e idempotencia =====
function leerBody() {
  const its = items();
  if (!its.length) { alert("Agrega al menos un producto."); return null; }
  return { cliente_tipo_doc: $("tipoDoc").value, cliente_num_doc: $("numDoc").value.trim(),
           cliente_nombre: $("nombre").value.trim(), moneda: $("moneda").value, items: its };
}
async function enviar(key, body) {
  $("keyActual").textContent = key;
  const r = await http("POST", `${API}/api/v1/boletas`, { headers: { "Idempotency-Key": key }, body });
  const raw = r.data || {};
  const d = (raw.detail && typeof raw.detail === "object" && !Array.isArray(raw.detail)) ? raw.detail : raw;
  const dup = d.duplicado_evitado ? " · duplicado evitado" : "";
  $("ultima").innerHTML = r.err ? `<span class="s0">${esc(r.err)}</span>` :
    `HTTP <b>${r.status}</b> · ${r.ms} ms · ${esc(d.numero_comprobante || d.error || "")}
     ${d.estado ? `<span class="badge ${esc(d.estado)}">${esc(d.estado)}</span>` : ""}${dup}<br><small>${esc(d.detalle || "")} ${esc(r.corr)}</small>`;
  cargarTabla();
}
$("btnNueva").onclick = () => { const body = leerBody(); if (!body) return; ultimo = { key: uuid(), body }; enviar(ultimo.key, ultimo.body); };
$("btnRetry").onclick = () => { if (!ultimo) return alert("Primero emite una boleta."); enviar(ultimo.key, ultimo.body); };
$("btnTamper").onclick = () => {
  if (!ultimo) return alert("Primero emite una boleta.");
  const b = structuredClone(ultimo.body); b.items[0].cantidad += 1; // monto distinto, misma key
  enviar(ultimo.key, b);
};

// ===== Tabla de boletas =====
const REINTENTABLES = ["ERROR_TEMPORAL", "PENDIENTE"];
async function cargarTabla() {
  const r = await fetchSilencioso(`${API}/api/v1/boletas`);
  const lista = Array.isArray(r) ? r : r?.boletas || [];
  $("salud").className = "chip " + (r ? "ok" : "bad"); $("salud").textContent = r ? "API :8000 activa" : "API :8000 sin respuesta";
  $("tabla").querySelector("tbody").innerHTML = lista.map((b) =>
    `<tr><td>${esc(b.numero_comprobante)}</td><td><span class="badge ${esc(b.estado)}">${esc(b.estado)}</span></td>
     <td>${money(b.total)}</td><td>${esc(b.intentos_envio)}</td><td>${esc(b.cdr_codigo || "—")}</td>
     <td>${REINTENTABLES.includes(b.estado) ? `<button class="mini" data-re="${esc(b.numero_comprobante)}">Reintentar envío</button>` : ""}</td></tr>`).join("")
    || `<tr><td colspan="6">Sin boletas todavía.</td></tr>`;
}
async function fetchSilencioso(url) { // el sondeo periódico no ensucia la consola
  try { if (MOCK) return (await (await mockFetch("GET", url)).json()); const r = await fetch(url); return r.ok ? await r.json() : null; } catch { return null; }
}
$("tabla").onclick = async (e) => { const n = e.target.dataset.re; if (n) { await http("POST", `${API}/api/v1/boletas/${n}/reintentar`); cargarTabla(); } };

// ===== Control de caos =====
const CLS = { normal: "ok", slow: "warn", error_503: "warn", always_503: "bad", reject_422: "bad" };
function pintarCaos(modo) {
  ultimoCaos = modo || ultimoCaos;
  $("caosEstado").className = "chip " + (CLS[ultimoCaos] || ""); $("caosEstado").textContent = "Estado: " + ultimoCaos;
  document.querySelectorAll("#caos [data-modo]").forEach((b) => b.classList.toggle("activo", b.dataset.modo === ultimoCaos));
}
document.querySelectorAll("#caos [data-modo]").forEach((b) => (b.onclick = async () => {
  const r = await http("POST", `${CHAOS}/chaos/configurar`, { body: MODOS[b.dataset.modo] });
  if (r.status >= 200 && r.status < 300) pintarCaos(b.dataset.modo); else $("caosEstado").textContent = "Error al configurar el caos";
}));
async function leerCaos() {
  const r = await fetchSilencioso(`${CHAOS}/chaos/estado`); if (r) pintarCaos(r.mode || r.modo || r.estado);
  else { $("caosEstado").className = "chip bad"; $("caosEstado").textContent = "SUNAT mock :8001 sin respuesta"; }
}

// ===== Mock local (?mock=1) para desarrollar sin backend =====
const mockDB = []; const mockKeys = {};
async function mockFetch(method, url, body, h = {}) {
  await new Promise((r) => setTimeout(r, 150));
  const res = (s, o) => new Response(JSON.stringify(o), { status: s });
  if (url.endsWith("/chaos/configurar") || url.endsWith("/chaos/estado")) return res(200, { mode: body?.mode || ultimoCaos });
  if (method === "POST" && url.endsWith("/api/v1/boletas")) {
    const k = h["Idempotency-Key"], hash = JSON.stringify(body), prev = mockKeys[k];
    if (prev) return prev.hash !== hash ? res(409, { error: "Conflicto", detalle: "Misma key con payload distinto", correlation_id: h["X-Correlation-ID"] }) : res(200, { ...prev.resp, duplicado_evitado: true });
    const total = body.items.reduce((s, i) => s + i.cantidad * i.precio_unitario, 0), sub = Math.round(total / 1.18 * 100) / 100;
    const n = "B001-" + String(mockDB.length + 1).padStart(6, "0");
    const resp = { numero_comprobante: n, estado: "ACEPTADA", duplicado_evitado: false, subtotal: sub, igv: total - sub, total, cdr_codigo: "CDR-MOCK-" + (mockDB.length + 1), intentos_envio: 1, correlation_id: h["X-Correlation-ID"] };
    mockDB.push(resp); mockKeys[k] = { hash, resp }; return res(201, resp);
  }
  if (method === "GET") return res(200, mockDB);
  return res(200, {});
}

// ===== Inicio =====
renderCatalogo(); renderCarrito(); cargarTabla(); leerCaos(); pintarCaos("normal");
setInterval(cargarTabla, 4000);