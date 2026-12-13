/* Cloth Shop: single page app. Talks only to the shop PC on the local network. */
'use strict';

const S = { user: null, settings: null, meta: null, lang: localStorage.getItem('lang') || 'en', cart: JSON.parse(localStorage.getItem('cart') || '[]'), editing: JSON.parse(localStorage.getItem('editing') || 'null') };
const PURPOSES = ['shirt', 'pant', 'kurta', 'ladies', 'other'];
const MODES = ['cash', 'upi', 'card', 'bank'];
const app = document.getElementById('app');

function t(s) { return (S.lang === 'hi' && window.HI && HI[s]) || s; }
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function money(x) { return '₹' + Number(x || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 }); }
function m(x) { return Number(x || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 }) + ' m'; }
function today() { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); }
function fmtDate(d) { return d ? d.slice(0, 10).split('-').reverse().join('-') : ''; }
function cap(s) { return s ? s[0].toUpperCase() + s.slice(1) : ''; }
function purposeLabel(p) { return t(cap(p || 'other')); }
function modeLabel(x) { return x === 'upi' ? 'UPI' : t(cap(x)); }
function initials(n) { return esc((n || '?').split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase()); }
function saveCart() { localStorage.setItem('cart', JSON.stringify(S.cart)); localStorage.setItem('editing', JSON.stringify(S.editing)); drawCartPill(); }
function toast(msg) { const el = document.getElementById('toast'); el.textContent = msg; el.classList.add('show'); clearTimeout(toast._t); toast._t = setTimeout(() => el.classList.remove('show'), 2600); }
function go(h) { if (location.hash === h) render(); else location.hash = h; }
function $(sel, root) { return (root || document).querySelector(sel); }
function $$(sel, root) { return [...(root || document).querySelectorAll(sel)]; }
function val(id) { const el = document.getElementById(id); return el ? el.value.trim() : ''; }
function num(id) { const v = parseFloat(val(id)); return isNaN(v) ? 0 : v; }
const isOwner = () => S.user && S.user.role === 'owner';

async function api(path, opts = {}) {
  const o = { method: opts.method || 'GET', headers: {} };
  if (opts.raw !== undefined) { o.body = opts.raw; o.headers['Content-Type'] = 'application/octet-stream'; }
  else if (opts.body !== undefined) { o.body = JSON.stringify(opts.body); o.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, o);
  if (r.status === 401 && !path.startsWith('/api/login')) { S.user = null; go('#/login'); throw new Error(t('Please log in')); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : t('Something went wrong'));
  return data;
}

function bundleDesc(b) { return [b.fabric, b.color, b.pattern].filter(Boolean).join(' · ') || purposeLabel(b.purpose); }
const PURPOSE_ICON = { shirt: '👔', pant: '👖', kurta: '🥻', ladies: '👗', other: '🧵' };

// ------------------------------------------------------------------ layout
function setTitle(s, back) {
  document.getElementById('title').textContent = s;
  document.getElementById('backBtn').style.display = back ? '' : 'none';
}
document.getElementById('backBtn').onclick = () => history.back();
document.getElementById('langBtn').onclick = () => { S.lang = S.lang === 'en' ? 'hi' : 'en'; localStorage.setItem('lang', S.lang); render(); };

function drawTabs(active) {
  const nav = document.getElementById('tabs');
  if (!S.user) { nav.innerHTML = ''; drawCartPill(); return; }
  const tab = (h, i, l) => `<a href="${h}" class="${active === h ? 'on' : ''}"><span class="i">${i}</span>${t(l)}</a>`;
  nav.innerHTML = tab('#/', '🏠', 'Home') + tab('#/stock', '📦', 'Stock') +
    `<button class="fab" id="fab"><span class="i">⌗</span>${t('Scan')}</button>` +
    tab('#/customers', '📒', 'Udhaar') + tab('#/more', '☰', 'More');
  $('#fab').onclick = () => scanToSell();
  drawCartPill();
}
function drawCartPill() {
  const p = document.getElementById('cartpill');
  const h = location.hash.replace(/\?.*$/, '');
  if (!S.user || !S.cart.length || h === '#/sell') { p.style.display = 'none'; return; }
  p.style.display = 'block';
  p.textContent = `🧾 ${t('Bill')} · ${S.cart.length} ${t('items')} →`;
}

// ------------------------------------------------------------------ bottom sheet
function sheet(html, onClose) {
  closeSheet();
  const bg = document.createElement('div');
  bg.className = 'sheet-bg';
  bg.id = 'sheet';
  bg.innerHTML = `<div class="sheet"><div class="grab"></div>${html}</div>`;
  bg.onclick = e => { if (e.target === bg) { closeSheet(); onClose && onClose(); } };
  document.body.appendChild(bg);
  return bg.firstChild;
}
function closeSheet() { const s = document.getElementById('sheet'); if (s) s.remove(); }

// ------------------------------------------------------------------ camera scanner
const scanner = {
  stream: null, active: false, busy: false, detector: null,
  async open({ title, onCode }) {
    if (!window.isSecureContext) return secureHelp();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { toast(t('This browser cannot use the camera')); return; }
    const el = document.createElement('div');
    el.id = 'scanner';
    el.innerHTML = `<video playsinline muted></video><div class="frame"><div class="laser"></div></div><div class="hit" id="hit"></div>
      <div class="top"><span>${esc(title || t('Scan sticker'))}</span><button class="icon" id="scClose" style="background:rgba(255,255,255,.2);color:#fff">✕</button></div>
      <div class="bottom"><div class="hint">${t('Point the camera at the QR sticker on the thaan')}</div>
      <div class="row"><input id="scManual" placeholder="${t('Or type code')}" autocapitalize="characters" style="text-transform:uppercase;background:rgba(0,0,0,.6)"><button class="btn" id="scGo" style="flex:0 0 auto">${t('Go')}</button>
      <button class="btn ghost" id="scTorch" style="flex:0 0 auto;display:none">🔦</button></div></div>`;
    document.body.appendChild(el);
    $('#scClose').onclick = () => this.close();
    const manual = () => { const v = val('scManual'); if (v) { $('#scManual').value = ''; this.hit(v, onCode); } };
    $('#scGo').onclick = manual;
    $('#scManual').onkeydown = e => { if (e.key === 'Enter') manual(); };
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
    } catch (e) {
      this.close();
      toast(t('Camera permission was refused. Allow camera for this site in the browser settings.'));
      return;
    }
    const video = $('#scanner video');
    video.srcObject = this.stream;
    await video.play().catch(() => {});
    const track = this.stream.getVideoTracks()[0];
    const caps = track.getCapabilities ? track.getCapabilities() : {};
    if (caps.torch) {
      const tb = $('#scTorch'); tb.style.display = ''; let on = false;
      tb.onclick = () => { on = !on; track.applyConstraints({ advanced: [{ torch: on }] }).catch(() => {}); };
    }
    if ('BarcodeDetector' in window) {
      try {
        const f = await BarcodeDetector.getSupportedFormats();
        const want = ['qr_code', 'code_128'].filter(x => f.includes(x));
        if (want.length) this.detector = new BarcodeDetector({ formats: want });
      } catch (e) { this.detector = null; }
    }
    this.active = true; this.busy = false;
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    const tick = async () => {
      if (!this.active) return;
      if (!this.busy && video.readyState >= 2) {
        let code = null;
        try {
          if (this.detector) {
            const r = await this.detector.detect(video);
            if (r.length) code = r[0].rawValue;
          } else {
            // Look only at the middle square, scaled down: faster and fewer false reads.
            const vw = video.videoWidth, vh = video.videoHeight, side = Math.min(vw, vh) * 0.8;
            const size = 480;
            canvas.width = size; canvas.height = size;
            ctx.drawImage(video, (vw - side) / 2, (vh - side) / 2, side, side, 0, 0, size, size);
            const img = ctx.getImageData(0, 0, size, size);
            const r = jsQR(img.data, size, size, { inversionAttempts: 'attemptBoth' });
            if (r && r.data) code = r.data;
          }
        } catch (e) { /* keep trying */ }
        if (code) this.hit(code, onCode);
      }
      setTimeout(tick, this.detector ? 120 : 200);
    };
    tick();
  },
  async hit(code, onCode) {
    if (this.busy) return;
    this.busy = true;
    try { navigator.vibrate && navigator.vibrate(60); } catch (e) {}
    beep();
    const h = $('#hit'); if (h) { h.textContent = code; h.style.display = 'block'; }
    try { await onCode(code.trim()); }
    finally { setTimeout(() => { const h2 = $('#hit'); if (h2) h2.style.display = 'none'; this.busy = false; }, 600); }
  },
  close() {
    this.active = false;
    if (this.stream) this.stream.getTracks().forEach(tr => tr.stop());
    this.stream = null;
    const el = document.getElementById('scanner'); if (el) el.remove();
  },
};
function beep() {
  try {
    const ac = beep.ac || (beep.ac = new (window.AudioContext || window.webkitAudioContext)());
    const o = ac.createOscillator(), g = ac.createGain();
    o.frequency.value = 1400; g.gain.value = 0.08; o.connect(g); g.connect(ac.destination);
    o.start(); o.stop(ac.currentTime + 0.08);
  } catch (e) {}
}

async function secureHelp() {
  const h = await api('/api/hub-info').catch(() => ({ secure: [] }));
  const url = h.secure && h.secure[0] ? h.secure[0].url + '/' + location.hash : '';
  sheet(`<h2 style="margin:4px 0 8px">${t('Camera needs the secure address')}</h2>
    <p class="muted">${t('Phone browsers only allow the camera on a secure (https) page. Open the app with the secure address once, and save that to your home screen.')}</p>
    ${url ? `<a class="btn full" href="${esc(url)}">🔒 ${t('Open secure address')}</a>` : `<div class="warnbox">${t('The secure address is turned off on the shop PC.')}</div>`}
    <a class="btn ghost full" href="#/hub" onclick="closeSheet()">${t('Phone setup steps')}</a>`);
}

// Scan from anywhere: shows the bundle and lets the seller add meters to the bill.
function scanToSell() {
  scanner.open({
    title: t('Scan to sell'),
    onCode: async code => {
      let b;
      try { b = await api('/api/bundles/by-code/' + encodeURIComponent(code)); }
      catch (e) { toast(e.message); return; }
      scanner.close();
      bundleSheet(b, { afterAdd: () => scanToSell() });
    },
  });
}

function bundleSheet(b, { afterAdd } = {}) {
  const inCart = S.cart.find(c => c.bundle_id === b.id);
  const left = b.remaining_m;
  const el = sheet(`<div class="row" style="align-items:flex-start"><div><span class="code" style="font-size:18px">${esc(b.code)}</span>
      ${b.grade === 'premium' ? `<span class="prem"> ★ ${t('Premium')}</span>` : ''}
      <h2 style="margin:8px 0 2px;font-size:22px">${PURPOSE_ICON[b.purpose] || ''} ${esc(bundleDesc(b))}</h2>
      <div class="muted">${purposeLabel(b.purpose)}${b.width ? ' · ' + esc(b.width) : ''}${b.supplier_name ? ' · ' + esc(b.supplier_name) : ''}</div></div>
      <div style="flex:0 0 auto;text-align:right"><div style="font-size:26px;font-weight:800" class="${left > 0 ? '' : 'owe'}">${m(left)}</div><div class="muted">${t('left')}</div></div></div>
    ${left <= 0 ? `<div class="warnbox" style="margin-top:12px">${t('This bundle is finished')}</div>` : `
    <label>${t('Meters to sell')}</label>
    <input id="bsM" class="bigin" type="number" step="0.05" inputmode="decimal" placeholder="0.00" value="${inCart && !inCart.whole ? inCart.meters : ''}">
    <div class="mchips">${[1, 1.25, 1.5, 2, 2.5, 3, 5].map(x => `<button data-q="${x}">${x}</button>`).join('')}<button data-q="all">${t('Whole')}</button></div>
    <div class="row" style="margin-top:4px"><div><label>${t('Rate')}/m</label><input id="bsR" type="number" step="0.01" inputmode="decimal" value="${inCart ? inCart.rate : b.price_per_m}"></div>
    <div><label>${t('Amount')}</label><div id="bsA" style="font-size:22px;font-weight:800;padding:10px 0">₹0</div></div></div>
    <button class="btn full" id="bsAdd">＋ ${t('Add to bill')}</button>
    <div class="row" style="margin-top:10px"><button class="btn ghost" id="bsMore">⌗ ${t('Add & scan next')}</button><a class="btn ghost" href="#/bundle/${b.id}" onclick="closeSheet()">${t('Details')}</a></div>`}
    <div class="err" id="bsErr"></div>`);
  if (left <= 0) return;
  let whole = !!(inCart && inCart.whole);
  const upd = () => {
    const mtr = whole ? left : (parseFloat(val('bsM')) || 0);
    $('#bsA').textContent = money(mtr * (parseFloat(val('bsR')) || 0));
    $$('[data-q]', el).forEach(x => x.classList.toggle('chip', false));
  };
  $('#bsM').oninput = () => { whole = false; upd(); };
  $('#bsR').oninput = upd;
  $$('[data-q]', el).forEach(btn => btn.onclick = () => {
    if (btn.dataset.q === 'all') { whole = true; $('#bsM').value = left; } else { whole = false; $('#bsM').value = btn.dataset.q; }
    upd();
  });
  if (whole) $('#bsM').value = left;
  upd();
  setTimeout(() => { const i = $('#bsM'); if (i && !i.value) i.focus(); }, 250);
  const add = (next) => {
    const mtr = whole ? left : parseFloat(val('bsM'));
    if (!mtr || mtr <= 0) { $('#bsErr').textContent = t('Enter meters'); return; }
    if (mtr > left + 0.001) { $('#bsErr').textContent = `${t('Only')} ${m(left)} ${t('left')}`; return; }
    const line = { bundle_id: b.id, code: b.code, desc: bundleDesc(b), left, rate: parseFloat(val('bsR')) || 0, meters: whole ? '' : mtr, whole, gst_rate: b.gst_rate };
    const i = S.cart.findIndex(c => c.bundle_id === b.id);
    if (i >= 0) S.cart[i] = line; else S.cart.push(line);
    saveCart(); closeSheet();
    toast(`${b.code} · ${whole ? t('Whole bundle') : m(mtr)} ${t('added')}`);
    if (next && afterAdd) afterAdd(); else go('#/sell');
  };
  $('#bsAdd').onclick = () => add(false);
  $('#bsMore').onclick = () => add(true);
}

// ------------------------------------------------------------------ router
const routes = [];
function route(pattern, fn, tab) { routes.push({ re: new RegExp('^' + pattern.replace(/:(\w+)/g, '([^/]+)') + '$'), fn, tab }); }
function qs() { return new URLSearchParams((location.hash.split('?')[1]) || ''); }

async function render() {
  closeSheet();
  document.getElementById('langBtn').textContent = S.lang === 'en' ? 'हिंदी' : 'EN';
  document.documentElement.lang = S.lang;
  const h = (location.hash || '#/').replace(/\?.*$/, '');
  if (!S.user && h !== '#/login') {
    try { S.user = await api('/api/me'); } catch (e) { return; }
  }
  if (S.user && !S.settings) S.settings = await api('/api/settings').catch(() => ({}));
  for (const r of routes) {
    const mt = h.match(r.re);
    if (mt) {
      drawTabs(r.tab);
      window.scrollTo(0, 0);
      try { await r.fn(...mt.slice(1)); } catch (e) { app.innerHTML = `<div class="card err">${esc(e.message)}</div>`; }
      drawCartPill();
      return;
    }
  }
  go('#/');
}
window.addEventListener('hashchange', render);

// ------------------------------------------------------------------ login / setup
route('#/login', async () => {
  setTitle(t('Cloth Shop'), false);
  drawTabs('');
  const st = await api('/api/status');
  if (st.setup_needed) {
    app.innerHTML = `<div class="card hero"><div class="lbl">${t('Welcome')}</div><div class="big-n" style="font-size:28px">${t('Set up your shop')}</div>
      <div style="position:relative;z-index:1;opacity:.9">${t('Create the owner login. Staff logins can be added later.')}</div></div>
      <div class="card"><label>${t('Shop name')}</label><input id="shop">
      <label>${t('Owner name')}</label><input id="owner">
      <label>${t('PIN (4 to 8 digits)')}</label><input id="pin" type="password" inputmode="numeric" maxlength="8">
      <label>${t('PIN again')}</label><input id="pin2" type="password" inputmode="numeric" maxlength="8">
      <button class="btn full" id="go">${t('Start')}</button><div class="err" id="err"></div></div>`;
    $('#go').onclick = async () => {
      if (val('pin') !== val('pin2')) { $('#err').textContent = t('PINs do not match'); return; }
      try {
        await api('/api/setup', { method: 'POST', body: { shop_name: val('shop'), owner_name: val('owner'), pin: val('pin') } });
        S.user = await api('/api/me'); S.settings = null; go('#/settings');
      } catch (e) { $('#err').textContent = e.message; }
    };
    return;
  }
  let who = localStorage.getItem('lastUser') || '';
  if (!st.users.includes(who)) who = st.users.length === 1 ? st.users[0] : '';
  let pin = '';
  const draw = () => {
    app.innerHTML = `<div class="center" style="padding:20px 0 6px"><div style="font-size:26px;font-weight:800">${esc(st.shop_name)}</div><p class="muted">${t('Who is using the app?')}</p>
      <div class="chips" style="justify-content:center">${st.users.map(u => `<button class="chip ${u === who ? 'on' : ''}" data-u="${esc(u)}">${esc(u)}</button>`).join('')}</div>
      ${who ? `<p class="muted" style="margin-top:22px">${t('Enter PIN')}</p><div class="pin-dots">${'●'.repeat(pin.length) || '&nbsp;'}</div>
      <div class="pinpad">${[1, 2, 3, 4, 5, 6, 7, 8, 9, '⌫', 0, '✓'].map(k => `<button data-k="${k}" ${k === '✓' ? 'style="background:var(--grad);color:#fff"' : ''}>${k}</button>`).join('')}</div>` : ''}
      <div class="err" id="err"></div></div>`;
    $$('[data-u]').forEach(b => b.onclick = () => { who = b.dataset.u; pin = ''; draw(); });
    $$('[data-k]').forEach(b => b.onclick = () => {
      const k = b.dataset.k;
      if (k === '⌫') pin = pin.slice(0, -1);
      else if (k === '✓') return submit();
      else if (pin.length < 8) pin += k;
      draw();
    });
  };
  const submit = async () => {
    try {
      S.user = await api('/api/login', { method: 'POST', body: { name: who, pin } });
      localStorage.setItem('lastUser', who); S.settings = null; go('#/');
    } catch (e) { pin = ''; draw(); $('#err').textContent = e.message; }
  };
  draw();
}, '');

// ------------------------------------------------------------------ home
route('#/', async () => {
  setTitle(S.settings.shop_name || t('Cloth Shop'), false);
  app.innerHTML = `<div class="muted" style="margin:-4px 0 12px">${t('Hi')} ${esc(S.user.name)} 👋</div>
    <div class="card hero" id="hero"><div class="lbl">${t('Today\'s sales')}</div><div class="big-n">…</div></div>
    <div class="grid4" style="margin-bottom:16px">
      <a class="qa main" href="#/sell"><span class="ic">🧾</span>${t('New Sale')}</a>
      <a class="qa" href="#/stock"><span class="ic">🔍</span>${t('Stock')}</a>
      <a class="qa" href="#/buy"><span class="ic">🚚</span>${t('Purchase')}</a>
      <a class="qa" href="#/expenses"><span class="ic">💸</span>${t('Expense')}</a></div>
    <div id="getting"></div>
    <div class="grid2" id="dues"></div>
    <div class="card" id="stockSum" style="margin-top:14px"></div>`;
  const [d, sum] = await Promise.all([api('/api/reports/daily'), api('/api/stock-summary')]);
  $('#hero').innerHTML = `<div class="lbl">${t('Today\'s sales')} · ${fmtDate(d.date)}</div><div class="big-n">${money(d.sales_total)}</div>
    <div class="row3"><div><b>${d.bills}</b>${t('bills')}</div><div><b>${m(d.meters_sold)}</b>${t('Cloth sold')}</div>
    <div><b>${money(d.cash_net)}</b>${t('Cash in hand (today)')}</div></div>`;
  $('#dues').innerHTML = `<a class="card" href="#/customers" style="margin:0;text-decoration:none;color:inherit"><div class="muted">${t('Customers owe')}</div><div style="font-size:22px;font-weight:800" class="owe">${money(d.customers_owe)}</div><div class="muted">${t('Udhaar given today')} ${money(d.credit_given)}</div></a>
    <a class="card" href="#/suppliers" style="margin:0;text-decoration:none;color:inherit"><div class="muted">${t('We owe suppliers')}</div><div style="font-size:22px;font-weight:800">${money(d.we_owe_suppliers)}</div><div class="muted">${t('Paid today')} ${money(d.paid_to_suppliers)}</div></a>`;
  $('#stockSum').innerHTML = `<h3>${t('Stock in shop')}</h3>` + (sum.length ? `<div class="list">${sum.map(r => `
    <a class="it" href="#/stock?purpose=${encodeURIComponent(r.purpose)}"><div class="av">${PURPOSE_ICON[r.purpose] || '🧵'}</div><div class="mid"><div class="t">${purposeLabel(r.purpose)}</div><div class="s">${r.bundles} ${t('bundles')}</div></div><div class="r">${m(r.meters)}</div></a>`).join('')}</div>`
    : `<p class="muted">${t('No stock yet. Add a purchase, or bring in the bundles already in the shop.')}</p>`);
  if (isOwner() && !localStorage.getItem('hideGetting')) gettingStarted();
}, '#/');

async function gettingStarted() {
  const [stock, custs, sups, users] = await Promise.all([api('/api/bundles?limit=1'), api('/api/parties?kind=customer'), api('/api/parties?kind=supplier'), api('/api/users')]);
  const steps = [
    [!!(S.settings.shop_gstin && S.settings.shop_state_code), 'Fill shop details and GSTIN', '#/settings'],
    [users.length > 1, 'Add staff logins', '#/staff'],
    [stock.length > 0, 'Bring in the stock already in the shop', '#/import'],
    [custs.some(c => c.opening_balance), 'Bring in old customer udhaar', '#/import?k=customers'],
    [sups.some(c => c.opening_balance), 'Bring in old supplier dues', '#/import?k=suppliers'],
    [!!localStorage.getItem('didHub'), 'Connect staff phones', '#/hub'],
    [!!localStorage.getItem('didStickers'), 'Print QR stickers for bundles', '#/stickers'],
  ];
  const done = steps.filter(s => s[0]).length;
  if (done === steps.length) return;
  $('#getting').innerHTML = `<div class="card"><div class="row"><h3 style="margin:0">${t('Getting started')} · ${done}/${steps.length}</h3><button class="btn ghost sm" id="hideG" style="flex:0 0 auto">${t('Hide')}</button></div>
    <div class="steps" style="margin-top:6px">${steps.map(([ok, l, h], i) => `<a class="st" href="${h}"><span class="dot ${ok ? 'done' : ''}">${ok ? '✓' : i + 1}</span><span style="flex:1">${t(l)}</span><span class="muted">›</span></a>`).join('')}</div></div>`;
  $('#hideG').onclick = () => { localStorage.setItem('hideGetting', 1); $('#getting').innerHTML = ''; };
}

// ------------------------------------------------------------------ stock
route('#/stock', async () => {
  setTitle(t('Stock'), false);
  S.meta = await api('/api/meta');
  const p = qs();
  const f = { q: p.get('q') || '', purpose: p.get('purpose') || '', grade: '', color: '', pattern: '', in_stock: 1, small: 0 };
  app.innerHTML = `<div class="row" style="margin-bottom:12px"><input id="q" placeholder="🔍 ${t('Search code, color, cloth…')}" value="${esc(f.q)}">
    <button class="btn" id="scanS" style="flex:0 0 auto">⌗</button></div>
    <div class="chips" style="margin-bottom:8px">${PURPOSES.map(x => `<button class="chip" data-p="${x}">${PURPOSE_ICON[x]} ${purposeLabel(x)}</button>`).join('')}</div>
    <div class="chips" style="margin-bottom:8px">${['premium', 'regular'].map(x => `<button class="chip" data-g="${x}">${x === 'premium' ? '★ ' : ''}${t(cap(x))}</button>`).join('')}
      <button class="chip" id="smallC">✂ ${t('Small pieces')}</button></div>
    <div class="row" style="margin-bottom:12px"><select id="color"><option value="">${t('Any color')}</option>${S.meta.color.map(c => `<option>${esc(c)}</option>`).join('')}</select>
    <select id="pattern"><option value="">${t('Any pattern')}</option>${S.meta.pattern.map(c => `<option>${esc(c)}</option>`).join('')}</select></div>
    <div class="card"><div class="row"><div id="count" class="muted"></div><label style="flex:0 0 auto;margin:0;display:flex;gap:6px;align-items:center"><input type="checkbox" id="all"> ${t('Finished too')}</label></div><div class="list" id="res"></div></div>
    <div class="row"><a class="btn ghost" href="#/bundle-new">＋ ${t('Add one bundle')}</a><a class="btn ghost" href="#/import">⇪ ${t('Import from Excel')}</a></div>`;
  const mark = () => {
    $$('[data-p]').forEach(b => b.classList.toggle('on', b.dataset.p === f.purpose));
    $$('[data-g]').forEach(b => b.classList.toggle('on', b.dataset.g === f.grade));
    $('#smallC').classList.toggle('on', !!f.small);
  };
  let timer;
  const load = async () => {
    mark();
    const rows = await api('/api/bundles?' + new URLSearchParams(f));
    const total = rows.reduce((a, b) => a + b.remaining_m, 0);
    $('#count').textContent = `${rows.length} ${t('bundles')} · ${m(total)}`;
    $('#res').innerHTML = rows.map(b => `<a class="it" href="#/bundle/${b.id}"><div class="av">${PURPOSE_ICON[b.purpose] || '🧵'}</div><div class="mid">
      <div><span class="code">${esc(b.code)}</span> ${b.grade === 'premium' ? `<span class="prem">★</span>` : ''}</div>
      <div class="t" style="margin-top:4px">${esc(bundleDesc(b))}</div><div class="s">${purposeLabel(b.purpose)}${b.width ? ' · ' + esc(b.width) : ''}</div></div>
      <div class="r"><div class="${b.remaining_m > 0 ? '' : 'owe'}">${m(b.remaining_m)}</div><div class="s">${money(b.price_per_m)}/m</div></div></a>`).join('') || `<p class="muted">${t('Nothing found')}</p>`;
  };
  $('#q').oninput = () => { f.q = val('q'); clearTimeout(timer); timer = setTimeout(load, 250); };
  $$('[data-p]').forEach(b => b.onclick = () => { f.purpose = f.purpose === b.dataset.p ? '' : b.dataset.p; load(); });
  $$('[data-g]').forEach(b => b.onclick = () => { f.grade = f.grade === b.dataset.g ? '' : b.dataset.g; load(); });
  $('#smallC').onclick = () => { f.small = f.small ? 0 : 1; load(); };
  $('#color').onchange = () => { f.color = val('color'); load(); };
  $('#pattern').onchange = () => { f.pattern = val('pattern'); load(); };
  $('#all').onchange = () => { f.in_stock = $('#all').checked ? 0 : 1; load(); };
  $('#scanS').onclick = () => scanner.open({
    title: t('Scan to see bundle'),
    onCode: async code => {
      try { const b = await api('/api/bundles/by-code/' + encodeURIComponent(code)); scanner.close(); go('#/bundle/' + b.id); }
      catch (e) { toast(e.message); }
    },
  });
  load();
}, '#/stock');

route('#/bundle/:id', async (id) => {
  const b = await api('/api/bundles/' + id);
  setTitle(b.code, true);
  const pct = b.length_m ? Math.max(0, Math.min(100, b.remaining_m / b.length_m * 100)) : 0;
  app.innerHTML = `<div class="card hero"><div class="lbl">${PURPOSE_ICON[b.purpose] || ''} ${purposeLabel(b.purpose)} ${b.grade === 'premium' ? '· ★ ' + t('Premium') : ''}</div>
    <div class="big-n" style="font-size:26px">${esc(bundleDesc(b))}</div>
    <div class="row3"><div><b>${m(b.remaining_m)}</b>${t('left of')} ${m(b.length_m)}</div><div><b>${money(b.price_per_m)}</b>${t('per meter')}</div></div>
    <div style="position:relative;z-index:1;height:6px;border-radius:3px;background:rgba(255,255,255,.25);margin-top:14px"><div style="height:6px;border-radius:3px;background:#fff;width:${pct}%"></div></div></div>
    ${b.remaining_m > 0 ? `<button class="btn full" id="sell" style="margin:0 0 14px">🧾 ${t('Sell from this bundle')}</button>` : ''}
    <div class="card"><div class="kv">
      <div>${t('Code')}</div><div><span class="code">${esc(b.code)}</span></div>
      <div>${t('Width')}</div><div>${esc(b.width) || '-'}</div>
      ${isOwner() ? `<div>${t('Cost rate')}</div><div>${money(b.cost_per_m)}/m</div>` : ''}
      <div>${t('Supplier')}</div><div>${esc(b.supplier_name || '-')}</div>
      <div>HSN · GST</div><div>${esc(b.hsn)} · ${b.gst_rate}%</div>
      <div>${t('Added on')}</div><div>${fmtDate(b.created_at)}</div>
      <div>${t('Sticker')}</div><div>${b.label_printed ? '✓ ' + t('Printed') : t('Not printed yet')}</div>
      ${b.notes ? `<div>${t('Notes')}</div><div>${esc(b.notes)}</div>` : ''}</div>
    <div class="grid2" style="margin-top:14px"><a class="btn ghost" href="#/bundle-edit/${b.id}">✎ ${t('Edit')}</a>
    <a class="btn ghost" href="/labels?ids=${b.id}" target="_blank">🏷 ${t('Print sticker')}</a>
    ${isOwner() ? `<button class="btn ghost" id="adj">⚖ ${t('Correct meters')}</button>` : ''}
    ${b.supplier_id && b.remaining_m > 0 ? `<button class="btn ghost" id="sret">↩ ${t('Return to supplier')}</button>` : ''}</div></div>
    <div class="card"><h3>${t('History')}</h3><div class="list">${b.history.map(h => `<a class="it" ${h.type === 'sale' || h.type === 'return' ? `href="#/sale/${h.ref_id}"` : ''}>
      <div class="mid"><div class="t">${{ sale: t('Sold'), return: t('Customer returned'), supplier_return: t('Returned to supplier'), adjust: t('Corrected') }[h.type]} ${h.who ? '· ' + esc(h.who) : ''}</div>
      <div class="s">${fmtDate(h.d)} ${h.ref ? '· ' + esc(h.ref) : ''}</div></div><div class="r ${h.meters < 0 ? 'owe' : 'ok'}">${h.meters > 0 ? '+' : ''}${m(h.meters)}</div></a>`).join('') || `<p class="muted">${t('No sales yet')}</p>`}</div></div>`;
  const sb = $('#sell'); if (sb) sb.onclick = () => bundleSheet(b);
  const adj = $('#adj');
  if (adj) adj.onclick = () => {
    const el = sheet(`<h2>${t('Correct meters')} · ${esc(b.code)}</h2><p class="muted">${t('Use this when the real cloth left is different, e.g. damaged or measured again.')}</p>
      <label>${t('Meters actually left')}</label><input id="aM" class="bigin" type="number" step="0.05" inputmode="decimal" value="${b.remaining_m}">
      <label>${t('Reason')}</label><input id="aR" placeholder="${t('e.g. 2 m damaged')}">
      <button class="btn full" id="aS">${t('Save')}</button><div class="err" id="aE"></div>`);
    $('#aS').onclick = async () => {
      try { await api(`/api/bundles/${b.id}/adjust`, { method: 'POST', body: { remaining_m: num('aM'), reason: val('aR') } }); toast(t('Saved')); render(); }
      catch (e) { $('#aE').textContent = e.message; }
    };
  };
  const sr = $('#sret');
  if (sr) sr.onclick = () => {
    sheet(`<h2>${t('Return to supplier')}</h2><p class="muted">${esc(b.supplier_name || '')} · ${t('cost')} ${money(b.cost_per_m)}/m + GST ${b.gst_rate}%</p>
      <label>${t('Meters going back')}</label><input id="rM" class="bigin" type="number" step="0.05" inputmode="decimal" value="${b.remaining_m}">
      <label>${t('Note')}</label><input id="rN" placeholder="${t('e.g. colour faded')}">
      <button class="btn full" id="rS">${t('Save return')}</button><div class="err" id="rE"></div>`);
    $('#rS').onclick = async () => {
      try { const r = await api('/api/supplier-returns', { method: 'POST', body: { bundle_id: b.id, meters: num('rM'), note: val('rN') } }); toast(`${t('Supplier balance reduced by')} ${money(r.total)}`); render(); }
      catch (e) { $('#rE').textContent = e.message; }
    };
  };
}, '#/stock');

// ------------------------------------------------------------------ bundle form
function bundleFormHTML(b = {}, opts = {}) {
  const meta = S.meta || { fabric: [], color: [], pattern: [] };
  const dl = (id, arr) => `<datalist id="${id}">${[...new Set(arr)].map(x => `<option value="${esc(x)}">`).join('')}</datalist>`;
  return `${dl('dl-fabric', ['Cotton', 'Linen', 'Polyester', 'Rayon', 'Silk', 'Denim', 'Khadi', 'Terry cotton', 'Georgette', 'Chiffon', 'Crepe', 'Lycra', ...meta.fabric])}
    ${dl('dl-color', ['White', 'Black', 'Blue', 'Navy', 'Sky blue', 'Grey', 'Cream', 'Brown', 'Green', 'Red', 'Maroon', 'Pink', 'Yellow', 'Beige', ...meta.color])}
    ${dl('dl-pattern', ['Plain', 'Check', 'Stripe', 'Print', 'Floral', 'Self design', 'Embroidered', ...meta.pattern])}
    <label>${t('Use')}</label><div class="chips">${PURPOSES.map(x => `<button type="button" class="chip ${(b.purpose || '') === x ? 'on' : ''}" data-bp="${x}">${PURPOSE_ICON[x]} ${purposeLabel(x)}</button>`).join('')}</div>
    <div class="grid2"><div><label>${t('Cloth type')}</label><input id="bf-fabric" list="dl-fabric" value="${esc(b.fabric || '')}"></div>
    <div><label>${t('Color')}</label><input id="bf-color" list="dl-color" value="${esc(b.color || '')}"></div>
    <div><label>${t('Pattern')}</label><input id="bf-pattern" list="dl-pattern" value="${esc(b.pattern || '')}"></div>
    <div><label>${t('Width')}</label><input id="bf-width" placeholder='44" / 58"' value="${esc(b.width || '')}"></div></div>
    <label>${t('Quality')}</label><div class="seg">${['regular', 'premium'].map(x => `<button type="button" data-bg="${x}" class="${(b.grade || 'regular') === x ? 'on' : ''}">${x === 'premium' ? '★ ' : ''}${t(cap(x))}</button>`).join('')}</div>
    <div class="grid2">
    ${opts.edit ? '' : `<div><label>${t('Length (meters)')}</label><input id="bf-length" type="number" step="0.01" inputmode="decimal" value="${b.length_m || ''}"></div>`}
    <div><label>${t('Selling rate per meter')}</label><input id="bf-price" type="number" step="0.01" inputmode="decimal" value="${b.price_per_m || ''}"></div>
    <div><label>${t('Cost rate per meter')}</label><input id="bf-cost" type="number" step="0.01" inputmode="decimal" value="${b.cost_per_m || ''}"></div>
    ${opts.edit ? '' : `<div><label>${t('Code already on bundle')}</label><input id="bf-code" placeholder="${t('Leave empty for new code')}" value="${esc(b.code || '')}" style="text-transform:uppercase"></div>`}
    <div><label>HSN</label><input id="bf-hsn" value="${esc(b.hsn || S.settings.default_hsn || '')}"></div>
    <div><label>GST %</label><input id="bf-gst" type="number" step="0.01" value="${b.gst_rate != null ? b.gst_rate : (S.settings.default_gst_rate || 5)}"></div></div>
    <label>${t('Notes')}</label><input id="bf-notes" value="${esc(b.notes || '')}">`;
}
function bindBundleForm(onPurpose) {
  $$('[data-bp]').forEach(btn => btn.onclick = () => { $$('[data-bp]').forEach(x => x.classList.remove('on')); btn.classList.add('on'); onPurpose && onPurpose(btn.dataset.bp); });
  $$('[data-bg]').forEach(btn => btn.onclick = () => { $$('[data-bg]').forEach(x => x.classList.remove('on')); btn.classList.add('on'); });
}
function readBundleForm() {
  const on = $('[data-bp].on'), g = $('[data-bg].on');
  const out = { purpose: on ? on.dataset.bp : 'other', fabric: val('bf-fabric'), color: val('bf-color'), pattern: val('bf-pattern'), width: val('bf-width'),
    grade: g ? g.dataset.bg : 'regular', price_per_m: num('bf-price'), cost_per_m: num('bf-cost'), hsn: val('bf-hsn'), gst_rate: num('bf-gst'), notes: val('bf-notes') };
  if (document.getElementById('bf-length')) out.length_m = num('bf-length');
  if (document.getElementById('bf-code')) out.code = val('bf-code').toUpperCase() || null;
  return out;
}

route('#/bundle-new', async () => {
  setTitle(t('Add one bundle'), true);
  S.meta = await api('/api/meta');
  app.innerHTML = `<div class="card"><p class="muted" style="margin-top:0">${t('For a bundle already in the shop. For new stock from a supplier use Purchase; for many bundles use Import from Excel.')}</p>
    ${bundleFormHTML()}<button class="btn full" id="save">${t('Save bundle')}</button><div class="err" id="err"></div></div>`;
  bindBundleForm(async p => { if (!val('bf-code')) $('#bf-code').placeholder = t('New code') + ': ' + (await api('/api/next-code?purpose=' + p)).code; });
  $('#save').onclick = async () => {
    try { const r = await api('/api/bundles', { method: 'POST', body: readBundleForm() }); toast(t('Saved. Code:') + ' ' + r.code); go('#/bundle/' + r.id); }
    catch (e) { $('#err').textContent = e.message; }
  };
}, '#/stock');

route('#/bundle-edit/:id', async (id) => {
  S.meta = await api('/api/meta');
  const b = await api('/api/bundles/' + id);
  setTitle(t('Edit') + ' ' + b.code, true);
  app.innerHTML = `<div class="card">${bundleFormHTML(b, { edit: true })}<button class="btn full" id="save">${t('Save')}</button><div class="err" id="err"></div></div>`;
  bindBundleForm();
  $('#save').onclick = async () => {
    try { await api('/api/bundles/' + id, { method: 'PATCH', body: readBundleForm() }); toast(t('Saved')); history.back(); }
    catch (e) { $('#err').textContent = e.message; }
  };
}, '#/stock');

// ------------------------------------------------------------------ party picker and form
async function pickParty(kind, onPick) {
  const el = sheet(`<h2 style="margin:4px 0 12px">${t(kind === 'customer' ? 'Pick customer' : 'Pick supplier')}</h2>
    <input id="pp-q" placeholder="🔍 ${t('Search name or phone')}"><div class="list" id="pp-res" style="min-height:200px"></div>
    <button class="btn ghost full" id="pp-new">＋ ${t(kind === 'customer' ? 'New customer' : 'New supplier')}</button>`);
  const load = async () => {
    const rows = await api(`/api/parties?kind=${kind}&q=${encodeURIComponent(val('pp-q'))}`);
    $('#pp-res').innerHTML = rows.slice(0, 40).map(p => `<a class="it" data-id="${p.id}"><div class="av">${initials(p.name)}</div><div class="mid"><div class="t">${esc(p.name)}</div><div class="s">${esc(p.phone)} ${p.gstin ? '· GST' : ''}</div></div><div class="r ${p.balance > 0 ? 'owe' : ''}">${p.balance ? money(p.balance) : ''}</div></a>`).join('') || `<p class="muted">${t('Nobody here')}</p>`;
    $$('[data-id]', el).forEach(a => a.onclick = () => { closeSheet(); onPick(rows.find(r => r.id == a.dataset.id)); });
  };
  $('#pp-q').oninput = load;
  $('#pp-new').onclick = () => { closeSheet(); partySheet(kind, onPick); };
  load();
}

function partySheet(kind, onDone, p = {}) {
  const states = S.settings.states || {};
  sheet(`<h2 style="margin:4px 0">${t(p.id ? 'Edit details' : (kind === 'customer' ? 'New customer' : 'New supplier'))}</h2>
    <label>${t('Name')}</label><input id="pf-name" value="${esc(p.name || '')}">
    <label>${t('Phone')}</label><input id="pf-phone" inputmode="tel" value="${esc(p.phone || '')}">
    <label>GSTIN (${t('optional')})</label><input id="pf-gstin" style="text-transform:uppercase" maxlength="15" value="${esc(p.gstin || '')}">
    <label>${t('State')}</label><select id="pf-state"><option value="">${t('Same as shop')}</option>${Object.entries(states).map(([c, n]) => `<option value="${c}" ${p.state_code === c ? 'selected' : ''}>${c} ${esc(n)}</option>`).join('')}</select>
    <label>${t('Address')}</label><input id="pf-addr" value="${esc(p.address || '')}">
    <label>${t(kind === 'customer' ? 'Old udhaar (already owed to us)' : 'Old balance (we already owe)')}</label><input id="pf-open" type="number" inputmode="decimal" value="${p.opening_balance || ''}" ${p.id && !isOwner() ? 'disabled' : ''}>
    <button class="btn full" id="pf-save">${t('Save')}</button><div class="err" id="pf-err"></div>`);
  $('#pf-save').onclick = async () => {
    const body = { kind, name: val('pf-name'), phone: val('pf-phone'), gstin: val('pf-gstin'), state_code: val('pf-state'), address: val('pf-addr'), opening_balance: num('pf-open') };
    try {
      if (p.id) { await api('/api/parties/' + p.id, { method: 'PUT', body }); closeSheet(); onDone({ ...p, ...body }); }
      else { const r = await api('/api/parties', { method: 'POST', body }); closeSheet(); onDone({ id: r.id, ...body, balance: body.opening_balance }); }
    } catch (e) { $('#pf-err').textContent = e.message; }
  };
}

// ------------------------------------------------------------------ sell
const SALE = { customer: null, walkName: '', walkPhone: '', walkGstin: '', discount: 0, mode: 'cash', credit: false, paid: null };
function resetSale() { Object.assign(SALE, { customer: null, walkName: '', walkPhone: '', walkGstin: '', discount: 0, mode: 'cash', credit: false, paid: null }); }

route('#/sell', async () => {
  setTitle(S.editing ? t('Edit bill') : t('New Sale'), !!S.editing);
  app.innerHTML = `${S.editing ? `<div class="banner">✎ ${t('Editing bill')} ${esc(S.editing.invoice_no)}. ${t('Saving makes a new bill and cancels the old one.')} <a href="#" id="stopEdit">${t('Stop editing')}</a></div>` : ''}
    <button class="card hero" id="scanBig" style="width:100%;text-align:left;cursor:pointer"><div class="lbl">${t('Step 1')}</div>
      <div class="big-n" style="font-size:26px">⌗ ${t('Scan thaan sticker')}</div><div style="position:relative;z-index:1;opacity:.85">${t('Cloth details fill in by themselves. You only enter meters.')}</div></button>
    <div class="row" style="margin-bottom:14px"><input id="code" placeholder="${t('or type code, e.g. K-0123')}" autocapitalize="characters" style="text-transform:uppercase"><button class="btn ghost" id="add" style="flex:0 0 auto">${t('Add')}</button></div>
    <div class="err" id="cerr" style="margin-top:-6px"></div>
    <div class="card"><h3>${t('Bill items')}</h3><div id="lines"></div></div>
    <div class="card" id="cust"></div>
    <div class="card" id="pay"></div>`;
  if (S.editing) $('#stopEdit').onclick = e => { e.preventDefault(); S.editing = null; S.cart = []; resetSale(); saveCart(); go('#/'); };
  $('#scanBig').onclick = () => scanToSell();
  const codeIn = $('#code');
  const add = async () => {
    $('#cerr').textContent = '';
    if (!val('code')) return;
    try { const b = await api('/api/bundles/by-code/' + encodeURIComponent(val('code'))); codeIn.value = ''; bundleSheet(b); }
    catch (e) { $('#cerr').textContent = e.message; }
  };
  $('#add').onclick = add;
  codeIn.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); add(); } };

  function drawLines() {
    $('#lines').innerHTML = S.cart.map((c, i) => `<div class="line"><div style="flex:1;min-width:0"><span class="code">${esc(c.code)}</span>
      <div class="t" style="margin-top:4px">${esc(c.desc)}</div><div class="muted">${c.whole ? t('Whole bundle') : ''} ${t('left')} ${m(c.left)}</div></div>
      <div style="flex:0 0 86px"><input data-m="${i}" type="number" step="0.05" inputmode="decimal" value="${c.whole ? c.left : c.meters}" ${c.whole ? 'disabled' : ''} style="padding:10px;text-align:right"><div class="muted" style="text-align:right">${t('meters')}</div></div>
      <div style="flex:0 0 86px"><input data-r="${i}" type="number" step="0.01" inputmode="decimal" value="${c.rate}" style="padding:10px;text-align:right"><div class="muted" style="text-align:right">₹/m</div></div>
      <button class="x" data-x="${i}">✕</button></div>`).join('') || `<p class="muted">${t('No items yet. Scan a sticker to start.')}</p>`;
    $$('[data-m]').forEach(el => el.oninput = () => { S.cart[el.dataset.m].meters = el.value; saveCart(); preview(); });
    $$('[data-r]').forEach(el => el.oninput = () => { S.cart[el.dataset.r].rate = parseFloat(el.value) || 0; saveCart(); preview(); });
    $$('[data-x]').forEach(el => el.onclick = () => { S.cart.splice(+el.dataset.x, 1); saveCart(); drawLines(); preview(); });
  }

  function drawCust() {
    const c = SALE.customer;
    $('#cust').innerHTML = `<h3>${t('Customer')}</h3>` + (c
      ? `<div class="it" style="display:flex;gap:12px;align-items:center"><div class="av">${initials(c.name)}</div><div class="mid"><div class="t">${esc(c.name)}</div><div class="s">${esc(c.phone || '')} ${c.gstin ? '· GST ' + esc(c.gstin) : ''} ${c.balance > 0 ? `· <span class="owe">${t('owes')} ${money(c.balance)}</span>` : ''}</div></div>
         <button class="btn ghost sm" id="clr" style="flex:0 0 auto">${t('Change')}</button></div>`
      : `<div class="grid2"><input id="wname" placeholder="${t('Name (optional)')}" value="${esc(SALE.walkName)}"><input id="wphone" inputmode="tel" placeholder="${t('Phone (optional)')}" value="${esc(SALE.walkPhone)}"></div>
         <input id="wgst" style="margin-top:10px;text-transform:uppercase" maxlength="15" placeholder="GSTIN (${t('for business customers')})" value="${esc(SALE.walkGstin)}">
         <button class="btn ghost full" id="pick">📒 ${t('Saved customer / udhaar')}</button>`);
    if (c) $('#clr').onclick = () => { SALE.customer = null; drawCust(); preview(); };
    else {
      $('#wname').oninput = () => SALE.walkName = val('wname');
      $('#wphone').oninput = () => SALE.walkPhone = val('wphone');
      $('#wgst').oninput = () => { SALE.walkGstin = val('wgst').toUpperCase(); };
      $('#wgst').onchange = preview;
      $('#pick').onclick = () => pickParty('customer', p => { SALE.customer = p; drawCust(); preview(); });
    }
  }

  let pv = null;
  const cartItems = () => S.cart.length ? S.cart.map(c => ({ bundle_id: c.bundle_id, whole: c.whole, meters: c.whole ? null : parseFloat(c.meters) || 0, rate: parseFloat(c.rate) || 0 })) : null;
  const saleBody = items => ({ items, customer_id: SALE.customer ? SALE.customer.id : null, customer_name: SALE.walkName, customer_phone: SALE.walkPhone,
    customer_gstin: SALE.walkGstin, discount: SALE.discount, payment_mode: SALE.credit ? 'udhaar' : SALE.mode, paid: SALE.credit ? (SALE.paid || 0) : null,
    replaces_sale_id: S.editing ? S.editing.id : null });
  let pvTimer;
  function preview() { clearTimeout(pvTimer); pvTimer = setTimeout(doPreview, 200); }
  async function doPreview() {
    const items = cartItems();
    if (!items) { pv = null; drawPay(); return; }
    try { pv = await api('/api/sales/preview', { method: 'POST', body: saleBody(items) }); } catch (e) { pv = { error: e.message }; }
    drawPay();
  }

  function drawPay() {
    const el = $('#pay');
    if (!pv) { el.style.display = 'none'; return; }
    el.style.display = '';
    if (pv.error) { el.innerHTML = `<div class="err" style="margin:0">${esc(pv.error)}</div>`; return; }
    const tax = pv.interstate ? `<tr><td>IGST</td><td class="n">${money(pv.igst)}</td></tr>` : `<tr><td>CGST + SGST</td><td class="n">${money(pv.cgst + pv.sgst)}</td></tr>`;
    el.innerHTML = `<h3>${t('Payment')}</h3><table class="t"><tr><td>${t('Taxable value')}</td><td class="n">${money(pv.taxable)}</td></tr>${tax}
      <tr><td>${t('Round off')}</td><td class="n">${money(pv.round_off)}</td></tr></table>
      <div class="total-bar"><span>${t('Total')}</span><span>${money(pv.total)}</span></div>
      <label>${t('Discount (₹)')}</label><input id="disc" type="number" inputmode="decimal" value="${SALE.discount || ''}">
      <label>${t('Paid by')}</label><div class="seg">${MODES.map(x => `<button data-mode="${x}" class="${!SALE.credit && SALE.mode === x ? 'on' : ''}">${modeLabel(x)}</button>`).join('')}
      <button data-mode="credit" class="${SALE.credit ? 'on' : ''}">${t('Udhaar')}</button></div>
      ${SALE.credit ? `<label>${t('Paid now (rest goes to udhaar)')}</label><input id="paidnow" type="number" inputmode="decimal" value="${SALE.paid || ''}">` : ''}
      <button class="btn full green" id="save">✓ ${t('Save bill')} · ${money(pv.total)}</button><div class="err" id="serr"></div>`;
    $('#disc').onchange = () => { SALE.discount = num('disc'); preview(); };
    $$('[data-mode]').forEach(b => b.onclick = () => {
      if (b.dataset.mode === 'credit') {
        SALE.credit = true;
        if (!SALE.customer) { toast(t('Pick the customer for udhaar')); pickParty('customer', p => { SALE.customer = p; drawCust(); preview(); }); }
      } else { SALE.credit = false; SALE.mode = b.dataset.mode; }
      drawPay();
    });
    if ($('#paidnow')) $('#paidnow').oninput = () => SALE.paid = num('paidnow');
    $('#save').onclick = async () => {
      $('#save').disabled = true;
      try {
        const r = await api('/api/sales', { method: 'POST', body: saleBody(cartItems()) });
        S.cart = []; S.editing = null; saveCart(); resetSale();
        go('#/sale/' + r.id);
      } catch (e) { $('#serr').textContent = e.message; $('#save').disabled = false; }
    };
  }

  drawLines(); drawCust(); doPreview();
}, '#/');

route('#/sale/:id', async (id) => {
  const s = await api('/api/sales/' + id);
  setTitle(s.invoice_no, true);
  const due = s.total - s.paid - s.returned;
  const text = `${S.settings.shop_name}\n${t('Bill')} ${s.invoice_no} · ${fmtDate(s.sale_date)}\n` +
    s.items.map(i => `${i.description} (${i.code}) ${i.meters} m × ₹${i.rate}`).join('\n') +
    `\n${t('Total')}: ${money(s.total)}` + (due > 0.009 ? `\n${t('Balance due')}: ${money(due)}` : '');
  const phone = (s.customer_phone || '').replace(/\D/g, '').slice(-10);
  const canChange = isOwner() || (s.created_by === S.user.id && s.sale_date === today());
  app.innerHTML = `<div class="card ${s.cancelled ? '' : 'hero'}"><div class="lbl">${s.cancelled ? `<span class="owe">${t('CANCELLED')}</span> · ${esc(s.cancel_reason || '')}` : '✓ ' + t('Bill saved')}</div>
    <div class="big-n">${money(s.total)}</div><div class="row3"><div><b>${esc(s.customer_name)}</b>${fmtDate(s.sale_date)}</div><div><b>${esc(s.staff || '')}</b>${t('made by')}</div>
    ${due > 0.009 ? `<div><b>${money(due)}</b>${t('Udhaar')}</div>` : ''}</div></div>
    ${s.replaced_by ? `<a class="banner" style="display:block" href="#/sale/${s.replaced_by}">${t('This bill was edited. Open the new bill')} →</a>` : ''}
    <div class="card"><div class="list">${s.items.map(i => `<div class="it"><div class="mid"><span class="code">${esc(i.code)}</span><div class="t" style="margin-top:4px">${esc(i.description)}</div>
      <div class="s">${i.meters} m × ${money(i.rate)} ${i.returned_m ? `· <span class="owe">${t('returned')} ${m(i.returned_m)}</span>` : ''}</div></div><div class="r">${money(i.taxable + i.tax)}</div></div>`).join('')}</div>
    ${s.returns.length ? `<h3 style="margin-top:12px">${t('Returns')}</h3>${s.returns.map(r => `<a class="it" href="/credit-note/${r.id}" target="_blank" style="display:flex"><div class="mid"><div class="t">${esc(r.note_no)}</div><div class="s">${fmtDate(r.return_date)} · ${t('refunded')} ${money(r.refunded)}</div></div><div class="r owe">-${money(r.total)}</div></a>`).join('')}` : ''}</div>
    <div class="grid2"><a class="btn" href="/invoice/${s.id}?size=a4" target="_blank">🖨 ${t('A4 bill / PDF')}</a><a class="btn ghost" href="/invoice/${s.id}?size=80" target="_blank">🧾 ${t('Small receipt')}</a>
    <a class="btn ghost" href="whatsapp://send?${phone ? 'phone=91' + phone + '&' : ''}text=${encodeURIComponent(text)}">💬 WhatsApp</a>
    ${!s.cancelled ? `<a class="btn ghost" href="#/return/${s.id}">↩ ${t('Return items')}</a>` : ''}
    ${!s.cancelled && canChange && !s.returns.length ? `<button class="btn ghost" id="edit">✎ ${t('Edit bill')}</button><button class="btn red" id="cancel">✕ ${t('Cancel bill')}</button>` : ''}</div>
    <a class="btn full" href="#/sell">＋ ${t('Next sale')}</a>`;
  const ed = $('#edit');
  if (ed) ed.onclick = async () => {
    const lines = [];
    for (const i of s.items) {
      const b = await api('/api/bundles/' + i.bundle_id);
      lines.push({ bundle_id: b.id, code: b.code, desc: bundleDesc(b), left: r2(b.remaining_m + i.meters), rate: i.rate, meters: i.meters, whole: false, gst_rate: b.gst_rate });
    }
    S.cart = lines; S.editing = { id: s.id, invoice_no: s.invoice_no };
    resetSale();
    if (s.customer_id) SALE.customer = await api('/api/parties/' + s.customer_id);
    else { SALE.walkName = s.customer_name === 'Cash' ? '' : s.customer_name; SALE.walkPhone = s.customer_phone || ''; SALE.walkGstin = s.customer_gstin || ''; }
    SALE.discount = s.discount;
    if (s.payment_mode === 'udhaar') { SALE.credit = true; SALE.paid = s.paid; } else SALE.mode = s.payment_mode;
    saveCart(); go('#/sell');
  };
  const c = $('#cancel');
  if (c) c.onclick = () => {
    sheet(`<h2>${t('Cancel bill')} ${esc(s.invoice_no)}?</h2><p class="muted">${t('The cloth goes back to stock. The bill stays in records as cancelled.')}</p>
      <label>${t('Reason')}</label><input id="cR" placeholder="${t('e.g. wrong item, customer left')}">
      <button class="btn red full" id="cGo">${t('Cancel bill')}</button><div class="err" id="cE"></div>`);
    $('#cGo').onclick = async () => {
      try { await api(`/api/sales/${id}/cancel`, { method: 'POST', body: { reason: val('cR') } }); toast(t('Bill cancelled, stock returned')); render(); }
      catch (e) { $('#cE').textContent = e.message; }
    };
  };
}, '#/');
function r2(x) { return Math.round(x * 100) / 100; }

route('#/return/:id', async (id) => {
  const s = await api('/api/sales/' + id);
  setTitle(t('Return') + ' · ' + s.invoice_no, true);
  app.innerHTML = `<div class="card"><p class="muted" style="margin-top:0">${t('Enter how many meters the customer is giving back. The cloth goes back into the same bundle and a credit note is made.')}</p>
    ${s.items.map(i => { const can = r2(i.meters - i.returned_m); return `<div class="line"><div style="flex:1"><span class="code">${esc(i.code)}</span><div class="t" style="margin-top:4px">${esc(i.description)}</div>
      <div class="muted">${t('sold')} ${m(i.meters)} ${i.returned_m ? '· ' + t('already returned') + ' ' + m(i.returned_m) : ''}</div></div>
      <div style="flex:0 0 100px"><input data-ri="${i.id}" type="number" step="0.05" inputmode="decimal" max="${can}" placeholder="0" ${can <= 0 ? 'disabled' : ''} style="text-align:right"><div class="muted" style="text-align:right">${t('max')} ${m(can)}</div></div></div>`; }).join('')}
    <label>${t('Reason')}</label><input id="rr" placeholder="${t('e.g. colour mismatch')}">
    ${s.customer_id ? `<label>${t('Money back to customer now (₹)')}</label><input id="rf" type="number" inputmode="decimal" placeholder="${t('Leave empty: first reduce udhaar, refund the rest')}">` : `<p class="muted">${t('Walk-in customer: the full amount is refunded.')}</p>`}
    <label>${t('Refund by')}</label><select id="rmode">${MODES.map(x => `<option value="${x}">${modeLabel(x)}</option>`).join('')}</select>
    <button class="btn full" id="go">↩ ${t('Save return')}</button><div class="err" id="err"></div></div>`;
  $('#go').onclick = async () => {
    const items = $$('[data-ri]').map(el => ({ sale_item_id: +el.dataset.ri, meters: parseFloat(el.value) || 0 })).filter(x => x.meters > 0);
    const body = { items, reason: val('rr'), refund_mode: val('rmode') };
    if ($('#rf') && val('rf') !== '') body.refund = num('rf');
    try {
      const r = await api(`/api/sales/${id}/return`, { method: 'POST', body });
      toast(`${r.note_no} · ${t('refund')} ${money(r.refunded)}`);
      window.open('/credit-note/' + r.id, '_blank');
      go('#/sale/' + id);
    } catch (e) { $('#err').textContent = e.message; }
  };
}, '#/');

// ------------------------------------------------------------------ purchase
const BUY = { supplier: null, bundles: [] };
route('#/buy', async () => {
  setTitle(t('New Purchase'), true);
  S.meta = await api('/api/meta');
  app.innerHTML = `<div class="card" id="sup"></div>
    <div class="card"><div class="grid2"><div><label style="margin-top:0">${t('Supplier bill no.')}</label><input id="billno"></div>
    <div><label style="margin-top:0">${t('Bill date')}</label><input id="billdate" type="date" value="${today()}"></div></div></div>
    <div class="card"><h3>${t('Bundles in this purchase')}</h3><div id="blist"></div><div id="bform" style="display:none"></div>
    <button class="btn ghost full" id="addb">＋ ${t('Add bundle')}</button></div>
    <div class="card" id="btot"></div>`;
  const drawSup = () => {
    const s = BUY.supplier;
    $('#sup').innerHTML = `<h3>${t('Supplier')}</h3>` + (s ? `<div class="row"><div class="t" style="font-weight:800;font-size:18px">${esc(s.name)}</div><button class="btn ghost sm" id="chg" style="flex:0 0 auto">${t('Change')}</button></div>`
      : `<button class="btn ghost full" id="pickS" style="margin:0">🏭 ${t('Pick supplier')}</button>`);
    if (s) $('#chg').onclick = () => pickParty('supplier', p => { BUY.supplier = p; drawSup(); });
    else $('#pickS').onclick = () => pickParty('supplier', p => { BUY.supplier = p; drawSup(); });
  };
  const drawList = () => {
    $('#blist').innerHTML = BUY.bundles.map((b, i) => `<div class="line"><div style="flex:1"><span class="code">${esc(b.code || t('New code'))}</span> ${purposeLabel(b.purpose)}
      <div class="muted">${esc(bundleDesc(b))} · ${m(b.length_m)} × ${money(b.cost_per_m)}</div></div><div class="r" style="font-weight:700">${money(b.length_m * b.cost_per_m)}</div><button class="x" data-x="${i}">✕</button></div>`).join('') || `<p class="muted">${t('No bundles yet')}</p>`;
    $$('[data-x]').forEach(el => el.onclick = () => { BUY.bundles.splice(+el.dataset.x, 1); drawList(); });
    const taxable = BUY.bundles.reduce((a, b) => a + b.length_m * b.cost_per_m, 0);
    const gst = BUY.bundles.reduce((a, b) => a + b.length_m * b.cost_per_m * b.gst_rate / 100, 0);
    $('#btot').innerHTML = `<table class="t"><tr><td>${t('Cloth value')}</td><td class="n">${money(taxable)}</td></tr></table>
      <label>${t('GST on supplier bill (₹)')}</label><input id="tax" type="number" inputmode="decimal" value="${gst.toFixed(2)}">
      <div class="grid2"><div><label>${t('Paid now (₹)')}</label><input id="paid" type="number" inputmode="decimal" value="0"></div>
      <div><label>${t('Paid by')}</label><select id="pmode">${MODES.map(x => `<option value="${x}">${modeLabel(x)}</option>`).join('')}</select></div></div>
      <button class="btn full green" id="save">✓ ${t('Save purchase')}</button><div class="err" id="err"></div>`;
    $('#save').onclick = save;
  };
  $('#addb').onclick = () => {
    const f = $('#bform');
    const last = BUY.bundles[BUY.bundles.length - 1] || {};
    f.style.display = 'block';
    f.innerHTML = bundleFormHTML({ ...last, code: '', length_m: '' }) + `<div class="row" style="margin-top:12px"><button class="btn" id="bok">${t('Add to purchase')}</button><button class="btn ghost" id="bcancel">${t('Close')}</button></div><div class="err" id="berr"></div>`;
    $('#addb').style.display = 'none';
    bindBundleForm();
    $('#bcancel').onclick = () => { f.style.display = 'none'; $('#addb').style.display = ''; };
    $('#bok').onclick = () => {
      const b = readBundleForm();
      if (!$('[data-bp].on')) { $('#berr').textContent = t('Pick what the cloth is for'); return; }
      if (!b.length_m) { $('#berr').textContent = t('Enter length in meters'); return; }
      BUY.bundles.push(b); drawList();
      $('#bf-length').value = ''; $('#bf-code').value = ''; $('#bf-color').value = ''; $('#bf-color').focus();
      toast(t('Added. Enter the next bundle or close.'));
    };
  };
  const save = async () => {
    if (!BUY.supplier) { $('#err').textContent = t('Pick a supplier'); return; }
    try {
      const r = await api('/api/purchases', { method: 'POST', body: { supplier_id: BUY.supplier.id, bill_no: val('billno'), bill_date: val('billdate'), tax: num('tax'), paid: num('paid'), payment_mode: val('pmode'), bundles: BUY.bundles } });
      BUY.supplier = null; BUY.bundles = [];
      go('#/purchase/' + r.id);
    } catch (e) { $('#err').textContent = e.message; }
  };
  drawSup(); drawList();
}, '#/');

route('#/purchase/:id', async (id) => {
  const p = await api('/api/purchases/' + id);
  setTitle(t('Purchase') + ' ' + (p.bill_no || '#' + p.id), true);
  app.innerHTML = `<div class="card ${p.cancelled ? '' : 'hero'}"><div class="lbl">${p.cancelled ? `<span class="owe">${t('CANCELLED')}</span>` : esc(p.supplier_name)} · ${fmtDate(p.bill_date)}</div>
    <div class="big-n">${money(p.total)}</div><div class="row3"><div><b>${p.bundles.length}</b>${t('bundles')}</div><div><b>${money(p.tax)}</b>GST</div></div></div>
    <div class="card"><h3>${t('Stick these codes on the bundles')}</h3><div class="list">${p.bundles.map(b => `<a class="it" href="#/bundle/${b.id}"><div class="mid"><span class="code" style="font-size:17px">${esc(b.code)}</span>
      <div class="s" style="margin-top:4px">${purposeLabel(b.purpose)} · ${esc(bundleDesc(b))}</div></div><div class="r">${m(b.length_m)}</div></a>`).join('')}</div>
    <a class="btn full" href="/labels?purchase_id=${p.id}" target="_blank">🏷 ${t('Print QR stickers')}</a></div>
    ${isOwner() && !p.cancelled ? `<button class="btn red full" id="pc">✕ ${t('Cancel this purchase')}</button>` : ''}`;
  const pc = $('#pc');
  if (pc) pc.onclick = () => {
    sheet(`<h2>${t('Cancel this purchase')}?</h2><p class="muted">${t('Only for a purchase entered by mistake, before any of its cloth is sold. To send cloth back, use Return to supplier on the bundle.')}</p>
      <label>${t('Reason')}</label><input id="pR"><button class="btn red full" id="pGo">${t('Cancel this purchase')}</button><div class="err" id="pE"></div>`);
    $('#pGo').onclick = async () => {
      try { await api(`/api/purchases/${id}/cancel`, { method: 'POST', body: { reason: val('pR') } }); toast(t('Saved')); render(); }
      catch (e) { $('#pE').textContent = e.message; }
    };
  };
}, '#/more');

route('#/purchases', async () => {
  setTitle(t('Purchases'), true);
  const rows = await api('/api/purchases');
  app.innerHTML = `<a class="btn full" href="#/buy" style="margin:0 0 14px">＋ ${t('New Purchase')}</a><div class="card"><div class="list">${rows.map(p => `<a class="it" href="#/purchase/${p.id}"><div class="av">🚚</div><div class="mid"><div class="t">${esc(p.supplier_name)}</div><div class="s">${fmtDate(p.bill_date)} · ${esc(p.bill_no)} · ${p.bundle_count} ${t('bundles')}${p.cancelled ? ' · <span class="owe">' + t('CANCELLED') + '</span>' : ''}</div></div><div class="r">${money(p.total)}</div></a>`).join('') || `<p class="muted">${t('No purchases yet')}</p>`}</div></div>`;
}, '#/more');

// ------------------------------------------------------------------ parties / udhaar
function partyList(kind) {
  return async () => {
    const isC = kind === 'customer';
    setTitle(t(isC ? 'Udhaar' : 'Suppliers'), !isC);
    app.innerHTML = `<div class="card hero"><div class="lbl">${t(isC ? 'Customers owe us' : 'We owe suppliers')}</div><div class="big-n" id="tot">…</div><div class="row3"><div id="cnt"></div></div></div>
      <div class="row" style="margin-bottom:12px"><input id="q" placeholder="🔍 ${t('Search name or phone')}"><button class="btn" id="new" style="flex:0 0 auto">＋</button></div>
      <div class="chips" style="margin-bottom:12px"><button class="chip on" id="due">${t(isC ? 'Who owe money' : 'Who we owe')}</button><button class="chip" id="allp">${t('Everyone')}</button></div>
      <div class="card"><div class="list" id="res"></div></div>`;
    let onlyDue = true;
    const load = async () => {
      const all = await api(`/api/parties?kind=${kind}&q=${encodeURIComponent(val('q'))}`);
      const owing = all.filter(r => r.balance > 0.009);
      $('#tot').textContent = money(owing.reduce((a, r) => a + r.balance, 0));
      $('#cnt').innerHTML = `<b>${owing.length}</b>${t(isC ? 'customers' : 'suppliers')}`;
      const rows = (onlyDue ? owing : all).sort((a, b) => b.balance - a.balance);
      $('#res').innerHTML = rows.map(p => `<a class="it" href="#/party/${p.id}"><div class="av">${initials(p.name)}</div><div class="mid"><div class="t">${esc(p.name)}</div><div class="s">${esc(p.phone)}</div></div><div class="r ${p.balance > 0.009 ? 'owe' : 'ok'}">${money(p.balance)}</div></a>`).join('') || `<p class="muted">${t('Nobody here')}</p>`;
    };
    $('#q').oninput = load;
    $('#due').onclick = () => { onlyDue = true; $('#due').classList.add('on'); $('#allp').classList.remove('on'); load(); };
    $('#allp').onclick = () => { onlyDue = false; $('#allp').classList.add('on'); $('#due').classList.remove('on'); load(); };
    $('#new').onclick = () => partySheet(kind, p => go('#/party/' + p.id));
    load();
  };
}
route('#/customers', partyList('customer'), '#/customers');
route('#/suppliers', partyList('supplier'), '#/more');

route('#/party/:id', async (id) => {
  const p = await api('/api/parties/' + id);
  const isC = p.kind === 'customer';
  setTitle(p.name, true);
  const remind = `${t('Namaste')} ${p.name}, ${S.settings.shop_name}: ${t('your pending balance is')} ${money(p.balance)}.`;
  const label = e => ({ sale: t('Bill'), return: t('Return'), purchase: t('Purchase'), supplier_return: t('Returned to supplier'),
    payment_in: isC ? t('Payment received') : t('Refund from supplier'), payment_out: isC ? t('Refund to customer') : t('Payment made') }[e.type]);
  app.innerHTML = `<div class="card hero"><div class="lbl">${t(isC ? 'Owes us' : 'We owe')}</div><div class="big-n">${money(p.balance)}</div>
    <div class="row3"><div><b>${esc(p.phone || '-')}</b>${t('Phone')}</div>${p.gstin ? `<div><b>${esc(p.gstin)}</b>GSTIN</div>` : ''}</div></div>
    ${isC && p.phone && p.balance > 0 ? `<a class="btn ghost full" style="margin:0 0 14px" href="whatsapp://send?phone=91${esc(p.phone.replace(/\D/g, '').slice(-10))}&text=${encodeURIComponent(remind)}">💬 ${t('WhatsApp reminder')}</a>` : ''}
    <div class="card"><h3>${t(isC ? 'Receive payment' : 'Pay supplier')}</h3>
    <input id="amt" class="bigin" type="number" inputmode="decimal" placeholder="₹ 0">
    <div class="seg" style="margin-top:10px" id="pm">${MODES.map((x, i) => `<button data-pm="${x}" class="${i ? '' : 'on'}">${modeLabel(x)}</button>`).join('')}</div>
    <input id="note" placeholder="${t('Note (optional)')}" style="margin-top:10px">
    <button class="btn full green" id="pay">✓ ${t('Save payment')}</button><div class="err" id="err"></div></div>
    <div class="card"><h3>${t('Account')}</h3><div class="list">
    ${p.opening_balance ? `<div class="it"><div class="mid"><div class="t">${t('Old balance')}</div></div><div class="r">${money(p.opening_balance)}</div></div>` : ''}
    ${p.entries.slice().reverse().map(e => `<div class="it"><div class="mid"><div class="t">${label(e)} ${e.type === 'sale' ? `<a href="#/sale/${e.ref_id}">${esc(e.ref)}</a>` : e.type === 'purchase' ? `<a href="#/purchase/${e.ref_id}">${esc(e.ref || '')}</a>` : e.type === 'return' ? `<a href="#/sale/${e.ref_id}">${esc(e.ref)}</a>` : ''}</div>
      <div class="s">${fmtDate(e.d)} ${e.type.startsWith('payment') ? '· ' + esc(e.ref) : ''} · ${t('balance')} ${money(e.balance)}</div></div>
      <div class="r ${e.credit ? 'ok' : ''}">${e.debit ? '+' + money(e.debit) : '−' + money(e.credit)}</div>
      ${isOwner() && e.type.startsWith('payment') && !/Bill |Refund CN/.test(e.ref) ? `<button class="x" data-del="${e.ref_id}" title="${t('Delete')}">🗑</button>` : ''}</div>`).join('')}</div></div>
    <div class="grid2">${isC ? `<a class="btn ghost" href="#/bills?customer=${p.id}">🧾 ${t('All bills')}</a>` : ''}<button class="btn ghost" id="edit">✎ ${t('Edit details')}</button></div>`;
  let mode = 'cash';
  $$('[data-pm]').forEach(b => b.onclick = () => { mode = b.dataset.pm; $$('[data-pm]').forEach(x => x.classList.toggle('on', x === b)); });
  $('#pay').onclick = async () => {
    try { await api('/api/payments', { method: 'POST', body: { party_id: p.id, amount: num('amt'), mode, note: val('note') } }); toast(t('Payment saved')); render(); }
    catch (e) { $('#err').textContent = e.message; }
  };
  $$('[data-del]').forEach(b => b.onclick = async () => {
    if (b.dataset.sure) { await api('/api/payments/' + b.dataset.del, { method: 'DELETE' }).catch(e => toast(e.message)); render(); }
    else { b.dataset.sure = 1; b.textContent = '?'; toast(t('Tap again to delete this payment')); }
  });
  $('#edit').onclick = () => partySheet(p.kind, () => render(), p);
}, '#/customers');

// ------------------------------------------------------------------ expenses
route('#/expenses', async () => {
  setTitle(t('Shop expenses'), true);
  const cats = S.settings.expense_categories || ['other'];
  const d = qs().get('d') || today();
  app.innerHTML = `<div class="card"><h3>${t('Add expense')}</h3>
    <input id="eA" class="bigin" type="number" inputmode="decimal" placeholder="₹ 0">
    <div class="chips" style="margin-top:10px">${cats.map((c, i) => `<button class="chip ${i === cats.length - 1 ? 'on' : ''}" data-c="${c}">${t(cap(c))}</button>`).join('')}</div>
    <div class="seg" style="margin-top:10px">${MODES.map((x, i) => `<button data-em="${x}" class="${i ? '' : 'on'}">${modeLabel(x)}</button>`).join('')}</div>
    <input id="eN" placeholder="${t('Note (optional)')}" style="margin-top:10px">
    <button class="btn full" id="eS">✓ ${t('Save expense')}</button><div class="err" id="eE"></div></div>
    <input type="date" id="eD" value="${d}" style="margin-bottom:12px"><div class="card"><div class="list" id="eL"></div></div>`;
  let cat = cats[cats.length - 1], mode = 'cash';
  $$('[data-c]').forEach(b => b.onclick = () => { cat = b.dataset.c; $$('[data-c]').forEach(x => x.classList.toggle('on', x === b)); });
  $$('[data-em]').forEach(b => b.onclick = () => { mode = b.dataset.em; $$('[data-em]').forEach(x => x.classList.toggle('on', x === b)); });
  const load = async () => {
    const rows = await api(`/api/expenses?frm=${val('eD')}&to=${val('eD')}`);
    $('#eL').innerHTML = rows.map(e => `<div class="it"><div class="av">💸</div><div class="mid"><div class="t">${t(cap(e.category))}</div><div class="s">${esc(e.note)} · ${modeLabel(e.mode)} · ${esc(e.staff || '')}</div></div><div class="r">${money(e.amount)}</div>
      ${isOwner() ? `<button class="x" data-del="${e.id}">🗑</button>` : ''}</div>`).join('') || `<p class="muted">${t('No expenses on this day')}</p>`;
    $$('[data-del]').forEach(b => b.onclick = async () => {
      if (b.dataset.sure) { await api('/api/expenses/' + b.dataset.del, { method: 'DELETE' }); load(); } else { b.dataset.sure = 1; b.textContent = '?'; }
    });
  };
  $('#eD').onchange = load;
  $('#eS').onclick = async () => {
    try { await api('/api/expenses', { method: 'POST', body: { amount: num('eA'), category: cat, mode, note: val('eN'), exp_date: val('eD') } }); $('#eA').value = ''; $('#eN').value = ''; toast(t('Saved')); load(); }
    catch (e) { $('#eE').textContent = e.message; }
  };
  load();
}, '#/');

// ------------------------------------------------------------------ more
route('#/more', async () => {
  setTitle(t('More'), false);
  const own = isOwner();
  const groups = [
    [t('Daily work'), [['#/bills', '🧾', 'All bills'], ['#/purchases', '🚚', 'Purchases'], ['#/suppliers', '🏭', 'Suppliers'], ['#/expenses', '💸', 'Shop expenses'], ['#/reports', '📊', 'Reports & GST']]],
    [t('Setup'), [['#/stickers', '🏷', 'Print QR stickers'], ['#/hub', '📱', 'Connect phones'], own && ['#/import', '⇪', 'Import from Excel'], own && ['#/settings', '⚙️', 'Shop settings'], own && ['#/staff', '👥', 'Staff logins']]],
    [t('Safety'), [['#/backup', '💾', 'Backup & restore'], own && ['#/activity', '🕑', 'Activity log']]],
  ];
  app.innerHTML = groups.map(([g, items]) => `<div class="card"><h3>${g}</h3><div class="list">${items.filter(Boolean).map(([h, i, l]) => `<a class="it" href="${h}"><div class="av">${i}</div><div class="mid"><div class="t">${t(l)}</div></div><div class="muted">›</div></a>`).join('')}</div></div>`).join('') +
    `<div class="card"><div class="it" style="display:flex;gap:12px;align-items:center"><div class="av">${initials(S.user.name)}</div><div class="mid"><div class="t">${esc(S.user.name)}</div><div class="s">${t(cap(S.user.role))}</div></div>
    <button class="btn ghost sm" id="out" style="flex:0 0 auto">${t('Log out')}</button></div></div>`;
  $('#out').onclick = async () => { await api('/api/logout', { method: 'POST' }); S.user = null; S.settings = null; go('#/login'); };
}, '#/more');

route('#/bills', async () => {
  setTitle(t('All bills'), true);
  const cust = qs().get('customer');
  const d = qs().get('d') || today();
  app.innerHTML = `<div class="row" style="margin-bottom:12px">${cust ? '' : `<input type="date" id="d" value="${d}">`}<input id="q" placeholder="🔍 ${t('Bill no, name, phone')}"></div><div class="card"><div class="list" id="res"></div></div>`;
  const load = async () => {
    const q = val('q');
    const url = cust ? `/api/sales?customer_id=${cust}` : q ? `/api/sales?q=${encodeURIComponent(q)}` : `/api/sales?frm=${val('d')}&to=${val('d')}`;
    const rows = await api(url + (cust && q ? `&q=${encodeURIComponent(q)}` : ''));
    $('#res').innerHTML = rows.map(s => `<a class="it" href="#/sale/${s.id}"><div class="av">${initials(s.customer_name)}</div><div class="mid"><div class="t">${esc(s.customer_name)}</div><div class="s">${esc(s.invoice_no)} · ${fmtDate(s.sale_date)} · ${esc(s.staff || '')}${s.cancelled ? ' · <span class="owe">' + t('CANCELLED') + '</span>' : ''}</div></div>
      <div class="r"><div>${money(s.total)}</div>${s.total - s.paid > 0.009 && !s.cancelled ? `<div class="s owe">${t('Udhaar')} ${money(s.total - s.paid)}</div>` : ''}</div></a>`).join('') || `<p class="muted">${t('No bills found')}</p>`;
  };
  if ($('#d')) $('#d').onchange = load;
  let tm; $('#q').oninput = () => { clearTimeout(tm); tm = setTimeout(load, 250); };
  load();
}, '#/more');

route('#/reports', async () => {
  setTitle(t('Reports & GST'), true);
  const now = today();
  app.innerHTML = `<div class="card"><h3>${t('Day summary')}</h3><input type="date" id="d" value="${now}"><div id="day" style="margin-top:8px"></div></div>
    <div class="card"><h3>${t('GST report')}</h3><div class="grid2"><div><label>${t('From')}</label><input type="date" id="f" value="${now.slice(0, 8)}01"></div><div><label>${t('To')}</label><input type="date" id="to" value="${now}"></div></div>
    <div id="gst" style="margin-top:8px"></div></div>
    <div class="card"><h3>${t('Download lists')}</h3><div class="grid3"><a class="btn ghost sm" href="/api/export/stock.csv">${t('Stock')}</a><a class="btn ghost sm" href="/api/export/customers.csv">${t('Customers')}</a><a class="btn ghost sm" href="/api/export/suppliers.csv">${t('Suppliers')}</a></div>
    <p class="muted">${t('These open in Excel.')}</p></div>`;
  const day = async () => {
    const d = await api('/api/reports/daily?d=' + val('d'));
    const row = (l, v, cls = '') => `<tr><td>${l}</td><td class="n ${cls}">${v}</td></tr>`;
    $('#day').innerHTML = `<table class="t">${row(t('Bills'), d.bills)}${row(t('Sales'), money(d.sales_total))}${row(t('Cloth sold'), m(d.meters_sold))}
      ${d.by_mode.map(x => row('&nbsp;&nbsp;' + modeLabel(x.mode), money(x.amount))).join('')}
      ${row(t('Udhaar given'), money(d.credit_given), 'owe')}${row(t('Old udhaar collected'), money(d.udhaar_collected), 'ok')}
      ${row(t('Returns'), money(d.returns_total))}${row(t('Refunds paid'), money(d.refunds))}
      ${row(t('Purchases'), money(d.purchases))}${row(t('Paid to suppliers'), money(d.paid_to_suppliers))}
      ${row(t('Shop expenses'), money(d.expenses))}${row('GST', money(d.gst))}</table>
      <div class="grid3" style="margin-top:12px"><div class="stat"><div class="v ok">${money(d.cash_in)}</div><div class="l">${t('Cash in')}</div></div>
      <div class="stat"><div class="v owe">${money(d.cash_out)}</div><div class="l">${t('Cash out')}</div></div>
      <div class="stat"><div class="v">${money(d.cash_net)}</div><div class="l">${t('Cash in hand (today)')}</div></div></div>
      <p class="muted">${t('Count the cash drawer at closing and match it with Cash in hand.')}</p><a class="btn ghost sm" href="#/bills?d=${d.date}">${t('See bills')}</a>`;
  };
  const gst = async () => {
    const q = `frm=${val('f')}&to=${val('to')}`;
    const g = await api('/api/reports/gst?' + q);
    const row = (l, x) => `<tr><td>${l}</td><td class="n">${x.count ?? ''}</td><td class="n">${money(x.taxable)}</td><td class="n">${money(x.cgst + x.sgst)}</td><td class="n">${money(x.igst)}</td></tr>`;
    $('#gst').innerHTML = `<table class="t"><tr><th></th><th class="n">${t('Bills')}</th><th class="n">${t('Taxable')}</th><th class="n">CGST+SGST</th><th class="n">IGST</th></tr>
      ${row(t('B2B (with GSTIN)'), g.b2b)}${row(t('B2C'), g.b2c)}${row(t('Credit notes'), g.credit_notes)}${row('<b>' + t('Net') + '</b>', g.net)}</table>
      <p class="muted">${t('Cancelled bills')}: ${g.cancelled_bills} · ${t('Purchases')}: ${g.purchases.count} · ${t('Input GST')} ${money(g.input_tax)}</p>
      <div class="grid2"><a class="btn ghost sm" href="/api/reports/gst.csv?${q}&kind=sales">${t('Sales register')}</a><a class="btn ghost sm" href="/api/reports/gst.csv?${q}&kind=credit_notes">${t('Credit notes')}</a>
      <a class="btn ghost sm" href="/api/reports/gst.csv?${q}&kind=hsn">${t('HSN summary')}</a><a class="btn ghost sm" href="/api/reports/gst.csv?${q}&kind=purchases">${t('Purchase register')}</a></div>
      <p class="muted">${t('Give these files to your CA or use them for GSTR-1.')}</p>`;
  };
  $('#d').onchange = day; $('#f').onchange = gst; $('#to').onchange = gst;
  day(); gst();
}, '#/more');

// ------------------------------------------------------------------ phones / certificate
route('#/hub', async () => {
  setTitle(t('Connect phones'), true);
  localStorage.setItem('didHub', 1);
  const h = await api('/api/hub-info');
  const qrs = list => list.map(x => `<div class="center"><div class="qr">${x.qr}</div><div style="font-weight:700;word-break:break-all">${esc(x.url)}</div></div>`).join('');
  app.innerHTML = h.secure.length ? `
    <div class="card"><h3>${t('Step 1 · Wi-Fi')}</h3><p style="margin:0">${t('Connect the phone to the shop Wi-Fi.')}</p></div>
    <div class="card"><h3>${t('Step 2 · Trust the shop certificate (one time)')}</h3>
      <p style="margin-top:0">${t('Scan this with the phone camera and download the file. It lets the phone open the app securely, so the camera scanner works. It only works inside this shop.')}</p>${qrs(h.ca)}
      <details style="margin-top:12px"><summary>Android</summary><ol class="muted"><li>${t('Open the downloaded file. If it does not open: Settings → Security → More security settings → Encryption & credentials → Install a certificate → CA certificate.')}</li><li>${t('Tap Install anyway, then pick ClothShop-certificate.crt from Downloads.')}</li></ol></details>
      <details style="margin-top:8px"><summary>iPhone</summary><ol class="muted"><li>${t('Open the link in Safari and tap Allow. A profile is downloaded.')}</li><li>${t('Settings → Profile Downloaded → Install.')}</li><li>${t('Settings → General → About → Certificate Trust Settings → turn on Cloth Shop Local CA.')}</li></ol></details></div>
    <div class="card"><h3>${t('Step 3 · Open the app')}</h3>${qrs(h.secure)}
      <p class="muted">${t('Then use "Add to Home screen" in the browser menu so it opens like an app.')}</p>
      <div class="warnbox">${t('Skipped step 2? The browser shows a warning; tap Advanced → Proceed. The camera still works, but the warning comes back sometimes.')}</div></div>
    <details class="card"><summary>${t('Address without camera (old phones)')}</summary>${qrs(h.plain)}</details>`
    : `<div class="card"><p>${t('Connect the phone to the shop Wi-Fi, then scan this code with the phone camera.')}</p>${qrs(h.plain)}<div class="warnbox">${t('The secure address is turned off, so phone cameras cannot scan.')}</div></div>`;
}, '#/more');

// ------------------------------------------------------------------ stickers
route('#/stickers', async () => {
  setTitle(t('Print QR stickers'), true);
  localStorage.setItem('didStickers', 1);
  const unp = await api('/api/bundles?unprinted=1&limit=5000');
  app.innerHTML = `<div class="card hero"><div class="lbl">${t('Bundles without a printed sticker')}</div><div class="big-n">${unp.length}</div>
    <div style="position:relative;z-index:1;opacity:.9">${t('Each sticker has a QR code and the same code that is written by hand, so switching from handwritten codes needs no re-entry.')}</div></div>
    <div class="grid2"><a class="btn" href="/labels?unprinted=1&layout=a4" target="_blank">📄 ${t('A4 sticker sheet')}</a><a class="btn ghost" href="/labels?unprinted=1&layout=roll" target="_blank">🏷 ${t('Label printer roll')}</a></div>
    <div class="card" style="margin-top:14px"><h3>${t('How to switch')}</h3><ol class="muted" style="padding-left:18px;margin:0;line-height:1.6">
      <li>${t('Print the stickers. They come out sorted by code.')}</li><li>${t('Stick each one on the bundle whose handwritten code matches.')}</li>
      <li>${t('On the sticker page tap "Mark these as stuck on".')}</li><li>${t('New purchases: print stickers right after saving the purchase.')}</li></ol>
      <p class="muted">${t('A4 sheets: 63.5 × 38.1 mm labels, 21 per page (common in stationery shops). Label printers: 50 × 30 mm.')}</p></div>
    <div class="card"><h3>${t('Not printed yet')}</h3><div class="list">${unp.slice(0, 60).map(b => `<a class="it" href="#/bundle/${b.id}"><div class="mid"><span class="code">${esc(b.code)}</span> <span class="s">${esc(bundleDesc(b))}</span></div><div class="r">${m(b.remaining_m)}</div></a>`).join('') || `<p class="muted">${t('All done 🎉')}</p>`}</div></div>`;
}, '#/more');

// ------------------------------------------------------------------ import
route('#/import', async () => {
  setTitle(t('Import from Excel'), true);
  let kind = qs().get('k') || 'bundles';
  const names = { bundles: 'Stock (bundles)', customers: 'Customers & udhaar', suppliers: 'Suppliers & dues' };
  const draw = () => {
    app.innerHTML = `<div class="seg" style="margin-bottom:14px">${Object.keys(names).map(k => `<button data-k="${k}" class="${k === kind ? 'on' : ''}">${t(names[k])}</button>`).join('')}</div>
      <div class="card"><h3>${t('How it works')}</h3><ol class="muted" style="padding-left:18px;margin:0;line-height:1.7">
        <li>${t('Download the template and open it in Excel.')}</li><li>${t('Fill one row per')} ${t(kind === 'bundles' ? 'bundle' : kind === 'customers' ? 'customer' : 'supplier')}. ${kind === 'bundles' ? t('Put the handwritten code in the code column; leave it empty to get a new code.') : ''}</li>
        <li>${t('Save as CSV (File → Save As → CSV UTF-8).')}</li><li>${t('Choose the file below. Nothing is saved until you check and press Save.')}</li></ol>
        <a class="btn ghost full" href="/api/import/template/${kind}.csv">⬇ ${t('Download template')}</a></div>
      <div class="card"><input type="file" id="file" accept=".csv,text/csv"><div id="prev"></div></div>`;
    $$('[data-k]').forEach(b => b.onclick = () => { kind = b.dataset.k; draw(); });
    let text = '';
    $('#file').onchange = async () => {
      const f = $('#file').files[0]; if (!f) return;
      text = await f.text();
      const r = await api('/api/import/' + kind, { method: 'POST', body: { csv: text } }).catch(e => ({ errors: [e.message], rows: [], count: 0 }));
      const cols = kind === 'bundles' ? ['code', 'purpose', 'fabric', 'color', 'length_m', 'price_per_m'] : ['name', 'phone', 'gstin', 'opening_balance'];
      $('#prev').innerHTML = `<div style="margin-top:12px;font-weight:800;font-size:18px">${r.count} ${t('rows')} ${kind === 'bundles' ? '· ' + m(r.meters) : '· ' + money(r.balance)}</div>
        ${r.errors.length ? `<div class="warnbox" style="margin-top:10px"><b>${t('Fix these in the file and choose it again')}:</b><br>${r.errors.map(esc).join('<br>')}</div>` : ''}
        <div style="overflow:auto"><table class="t"><tr>${cols.map(c => `<th>${c}</th>`).join('')}</tr>${r.rows.map(x => `<tr>${cols.map(c => `<td>${esc(x[c] ?? '') || (c === 'code' ? '<span class="muted">' + t('new') + '</span>' : '')}</td>`).join('')}</tr>`).join('')}</table></div>
        ${r.count > r.rows.length ? `<p class="muted">${t('Showing first')} ${r.rows.length}</p>` : ''}
        ${!r.errors.length && r.count ? `<button class="btn full green" id="commit">✓ ${t('Save all')} ${r.count}</button>` : ''}<div class="err" id="ierr"></div>`;
      const cb = $('#commit');
      if (cb) cb.onclick = async () => {
        cb.disabled = true;
        try {
          const res = await api('/api/import/' + kind, { method: 'POST', body: { csv: text, commit: true } });
          if (res.saved) { toast(`${res.count} ${t('saved')}`); go(kind === 'bundles' ? '#/stickers' : kind === 'customers' ? '#/customers' : '#/suppliers'); }
          else $('#ierr').textContent = res.errors.join(' ');
        } catch (e) { $('#ierr').textContent = e.message; cb.disabled = false; }
      };
    };
  };
  draw();
}, '#/more');

// ------------------------------------------------------------------ backup / activity / settings / staff
route('#/backup', async () => {
  setTitle(t('Backup & restore'), true);
  app.innerHTML = `<div class="card"><p style="margin-top:0">${t('A backup copy is saved automatically every day on the shop PC, and every time the program starts. Set a pen drive folder in Shop settings for a second copy.')}</p>
    <button class="btn full" id="b">💾 ${t('Backup now')}</button><div id="res" class="muted" style="margin-top:8px"></div>
    ${isOwner() ? `<a class="btn ghost full" href="/api/backup/download">⬇ ${t('Download backup file')}</a>` : ''}</div>
    ${isOwner() ? `<div class="card"><h3>${t('Restore')}</h3><div class="warnbox">${t('Restoring replaces ALL current data with the backup. A safety copy of today\'s data is made first.')}</div>
      <label>${t('From a backup file')}</label><input type="file" id="rf" accept=".db"><div class="list" id="bl" style="margin-top:10px"></div><div class="err" id="rerr"></div></div>` : ''}`;
  $('#b').onclick = async () => { try { const r = await api('/api/backup', { method: 'POST' }); $('#res').textContent = t('Saved to') + ' ' + r.paths.join(', ') + (r.failed.length ? ' · ' + r.failed.join(', ') : ''); } catch (e) { $('#res').textContent = e.message; } };
  if (!isOwner()) return;
  const confirmRestore = (label, run) => {
    sheet(`<h2>${t('Restore this backup?')}</h2><p>${esc(label)}</p><p class="muted">${t('Everything entered after this backup will be replaced.')}</p>
      <button class="btn red full" id="rgo">${t('Yes, restore')}</button><div class="err" id="rE"></div>`);
    $('#rgo').onclick = async () => { try { await run(); closeSheet(); S.user = null; S.settings = null; toast(t('Restored. Please log in again.')); go('#/login'); } catch (e) { $('#rE').textContent = e.message; } };
  };
  $('#rf').onchange = () => { const f = $('#rf').files[0]; if (f) confirmRestore(f.name, async () => api('/api/restore', { method: 'POST', raw: await f.arrayBuffer() })); };
  const list = await api('/api/backups');
  $('#bl').innerHTML = list.slice(0, 15).map((b, i) => `<div class="it"><div class="mid"><div class="t">${esc(b.name.replace('shop-backup-', '').replace('.db', ''))}</div><div class="s">${esc(b.path)}</div></div><button class="btn ghost sm" data-r="${i}" style="flex:0 0 auto">${t('Restore')}</button></div>`).join('');
  $$('[data-r]').forEach(b => b.onclick = () => { const x = list[+b.dataset.r]; confirmRestore(x.name, () => api('/api/restore?path=' + encodeURIComponent(x.path), { method: 'POST' })); });
}, '#/more');

route('#/activity', async () => {
  setTitle(t('Activity log'), true);
  const rows = await api('/api/audit?limit=300');
  const icon = { create: '＋', edit: '✎', cancel: '✕', delete: '🗑', adjust: '⚖', login: '→', import: '⇪', restore: '↺', setup: '★' };
  const summary = d => !d ? '' : typeof d !== 'object' ? esc(d) : Object.entries(d).slice(0, 6).map(([k, v]) => `${esc(k)}: ${esc(typeof v === 'object' && v && 'from' in v ? `${v.from} → ${v.to}` : Array.isArray(v) ? v.join(', ') : v)}`).join(' · ');
  app.innerHTML = `<div class="card log"><p class="muted" style="margin-top:0">${t('Every change by anyone is kept here and cannot be deleted.')}</p><div class="list">${rows.map(r => `<div class="it"><div class="av">${icon[r.action] || '•'}</div><div class="mid">
    <div class="t">${esc(r.user_name)} · ${t(cap(r.action))} ${t(r.entity)} ${r.entity_id ? '#' + r.entity_id : ''}</div><div class="s">${esc(r.at)}<br>${summary(r.detail)}</div></div></div>`).join('')}</div></div>`;
}, '#/more');

route('#/settings', async () => {
  setTitle(t('Shop settings'), true);
  const s = await api('/api/settings');
  const prefixes = JSON.parse(s.code_prefixes || '{}');
  const auto = await api('/api/autostart').catch(() => ({ supported: false }));
  app.innerHTML = `<div class="card"><h3>${t('Shop')}</h3>
    <label>${t('Shop name')}</label><input id="shop_name" value="${esc(s.shop_name)}">
    <label>${t('Address')}</label><textarea id="shop_address" rows="2">${esc(s.shop_address)}</textarea>
    <label>${t('Phone')}</label><input id="shop_phone" value="${esc(s.shop_phone)}">
    <label>GSTIN</label><input id="shop_gstin" maxlength="15" style="text-transform:uppercase" value="${esc(s.shop_gstin)}">
    <label>${t('State')}</label><select id="shop_state_code"><option value=""></option>${Object.entries(s.states).map(([c, n]) => `<option value="${c}" ${s.shop_state_code === c ? 'selected' : ''}>${c} ${esc(n)}</option>`).join('')}</select></div>
    <div class="card"><h3>${t('Bills')}</h3><div class="grid2"><div><label>${t('Bill number prefix')}</label><input id="invoice_prefix" value="${esc(s.invoice_prefix)}"></div>
    <div><label>${t('Printer')}</label><select id="bill_size"><option value="a4" ${s.bill_size !== '80' ? 'selected' : ''}>A4 / A5</option><option value="80" ${s.bill_size === '80' ? 'selected' : ''}>${t('Receipt printer 80 mm')}</option></select></div>
    <div><label>${t('Default GST %')}</label><input id="default_gst_rate" type="number" value="${esc(s.default_gst_rate)}"></div>
    <div><label>${t('Default HSN')}</label><input id="default_hsn" value="${esc(s.default_hsn)}"></div></div>
    <label>${t('Rates include GST?')}</label><select id="prices_include_gst"><option value="0" ${s.prices_include_gst !== '1' ? 'selected' : ''}>${t('No, add GST on top')}</option><option value="1" ${s.prices_include_gst === '1' ? 'selected' : ''}>${t('Yes, GST included')}</option></select></div>
    <div class="card"><h3>${t('Bundle codes')}</h3><div class="grid3">${PURPOSES.map(p => `<div><label>${PURPOSE_ICON[p]} ${purposeLabel(p)}</label><input data-pref="${p}" value="${esc(prefixes[p] || '')}" maxlength="3" style="text-transform:uppercase"></div>`).join('')}</div></div>
    <div class="card"><h3>${t('Shop PC')}</h3><label>${t('Second backup folder (e.g. pen drive E:\\ShopBackup)')}</label><input id="backup_dir" value="${esc(s.backup_dir)}">
    ${auto.supported ? `<label style="display:flex;gap:10px;align-items:center;margin-top:14px"><input type="checkbox" id="auto" ${auto.enabled ? 'checked' : ''}> ${t('Start Cloth Shop when the PC is switched on')}</label>` : ''}</div>
    <button class="btn full" id="save">${t('Save')}</button><div class="err" id="err"></div>`;
  $('#save').onclick = async () => {
    const body = {};
    ['shop_name', 'shop_address', 'shop_phone', 'shop_gstin', 'shop_state_code', 'invoice_prefix', 'default_gst_rate', 'default_hsn', 'prices_include_gst', 'backup_dir', 'bill_size'].forEach(k => body[k] = val(k));
    body.shop_gstin = body.shop_gstin.toUpperCase();
    if (!body.shop_state_code && /^\d\d/.test(body.shop_gstin)) body.shop_state_code = body.shop_gstin.slice(0, 2);
    const pf = {}; $$('[data-pref]').forEach(el => pf[el.dataset.pref] = el.value.trim().toUpperCase() || 'X'); body.code_prefixes = JSON.stringify(pf);
    try {
      await api('/api/settings', { method: 'PUT', body });
      if ($('#auto')) await api('/api/autostart', { method: 'POST', body: { enabled: $('#auto').checked } });
      S.settings = null; toast(t('Saved')); go('#/');
    } catch (e) { $('#err').textContent = e.message; }
  };
}, '#/more');

route('#/staff', async () => {
  setTitle(t('Staff logins'), true);
  const users = await api('/api/users');
  app.innerHTML = `<div class="card"><div class="list">${users.map(u => `<div class="it"><div class="av">${initials(u.name)}</div><div class="mid"><div class="t">${esc(u.name)}</div><div class="s">${t(cap(u.role))}${u.active ? '' : ' · ' + t('Blocked')}</div></div>
    <button class="btn ghost sm" data-e="${u.id}" style="flex:0 0 auto">${t('Edit')}</button></div>`).join('')}</div></div>
    <div class="card"><h3>${t('Add staff')}</h3>
    <label>${t('Name')}</label><input id="un"><label>${t('PIN (4 to 8 digits)')}</label><input id="up" inputmode="numeric" maxlength="8">
    <label>${t('Role')}</label><div class="seg"><button data-role="staff" class="on">${t('Staff')}</button><button data-role="owner">${t('Owner')}</button></div>
    <p class="muted">${t('Staff can sell, buy, take payments and fix their own bills from today. Owner can also change settings, correct stock and see the activity log.')}</p>
    <button class="btn full" id="add">${t('Add')}</button><div class="err" id="err"></div></div>`;
  let role = 'staff';
  $$('[data-role]').forEach(b => b.onclick = () => { role = b.dataset.role; $$('[data-role]').forEach(x => x.classList.toggle('on', x === b)); });
  $('#add').onclick = async () => {
    try { await api('/api/users', { method: 'POST', body: { name: val('un'), pin: val('up'), role } }); toast(t('Saved')); render(); } catch (e) { $('#err').textContent = e.message; }
  };
  $$('[data-e]').forEach(b => b.onclick = () => {
    const u = users.find(x => x.id == b.dataset.e);
    sheet(`<h2>${t('Edit')} ${esc(u.name)}</h2><label>${t('Name')}</label><input id="en" value="${esc(u.name)}">
      <label>${t('New PIN (leave empty to keep)')}</label><input id="ep" inputmode="numeric" maxlength="8">
      <label>${t('Role')}</label><select id="er"><option value="staff" ${u.role === 'staff' ? 'selected' : ''}>${t('Staff')}</option><option value="owner" ${u.role === 'owner' ? 'selected' : ''}>${t('Owner')}</option></select>
      <label style="display:flex;gap:10px;align-items:center;margin-top:14px"><input type="checkbox" id="ea" ${u.active ? 'checked' : ''}> ${t('Can log in')}</label>
      <button class="btn full" id="es">${t('Save')}</button><div class="err" id="eerr"></div>`);
    $('#es').onclick = async () => {
      try { await api('/api/users/' + u.id, { method: 'PUT', body: { name: val('en'), pin: val('ep') || null, role: val('er'), active: $('#ea').checked } }); toast(t('Saved')); render(); } catch (e) { $('#eerr').textContent = e.message; }
    };
  });
}, '#/more');

render();
