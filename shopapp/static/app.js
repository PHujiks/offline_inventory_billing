/* Cloth Shop: single page app. Talks only to the shop PC on the local network. */
'use strict';

const S = { user: null, settings: null, meta: null, lang: localStorage.getItem('lang') || 'en', cart: JSON.parse(localStorage.getItem('cart') || '[]') };
const PURPOSES = ['shirt', 'pant', 'kurta', 'ladies', 'other'];
const MODES = ['cash', 'upi', 'card', 'bank'];
const app = document.getElementById('app');

function t(s) { return (S.lang === 'hi' && window.HI && HI[s]) || s; }
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function money(x) { return '₹' + Number(x || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 }); }
function m(x) { return Number(x || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 }) + ' m'; }
function today() { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); }
function fmtDate(d) { return d ? d.split('-').reverse().join('-') : ''; }
function cap(s) { return s ? s[0].toUpperCase() + s.slice(1) : ''; }
function purposeLabel(p) { return t(cap(p || 'other')); }
function saveCart() { localStorage.setItem('cart', JSON.stringify(S.cart)); }
function toast(msg) { const el = document.getElementById('toast'); el.textContent = msg; el.classList.add('show'); clearTimeout(toast._t); toast._t = setTimeout(() => el.classList.remove('show'), 2500); }
function go(h) { location.hash = h; }
function $(sel, root) { return (root || app).querySelector(sel); }
function $$(sel, root) { return [...(root || app).querySelectorAll(sel)]; }
function val(id) { const el = document.getElementById(id); return el ? el.value.trim() : ''; }
function num(id) { const v = parseFloat(val(id)); return isNaN(v) ? 0 : v; }

async function api(path, opts = {}) {
  const o = { method: opts.method || 'GET', headers: {} };
  if (opts.body !== undefined) { o.body = JSON.stringify(opts.body); o.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, o);
  if (r.status === 401 && !path.startsWith('/api/login')) { S.user = null; go('#/login'); throw new Error(t('Please log in')); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : t('Something went wrong'));
  return data;
}

function bundleDesc(b) { return [b.fabric, b.color, b.pattern].filter(Boolean).join(' · ') || purposeLabel(b.purpose); }

// ------------------------------------------------------------------ layout
function setTitle(s, back) {
  document.getElementById('title').textContent = s;
  document.getElementById('backBtn').style.visibility = back ? 'visible' : 'hidden';
}
document.getElementById('backBtn').onclick = () => history.back();
document.getElementById('langBtn').onclick = () => {
  S.lang = S.lang === 'en' ? 'hi' : 'en';
  localStorage.setItem('lang', S.lang);
  render();
};

function drawTabs(active) {
  const nav = document.getElementById('tabs');
  if (!S.user) { nav.innerHTML = ''; return; }
  const tabs = [['#/', '🏠', 'Home'], ['#/sell', '🧾', 'Sell'], ['#/stock', '📦', 'Stock'], ['#/customers', '📒', 'Udhaar'], ['#/more', '☰', 'More']];
  nav.innerHTML = tabs.map(([h, i, l]) => `<a href="${h}" class="${active === h ? 'on' : ''}"><span class="i">${i}</span>${t(l)}${h === '#/sell' && S.cart.length ? ` (${S.cart.length})` : ''}</a>`).join('');
}

// ------------------------------------------------------------------ router
const routes = [];
function route(pattern, fn, tab) { routes.push({ re: new RegExp('^' + pattern.replace(/:(\w+)/g, '([^/]+)') + '$'), fn, tab }); }

async function render() {
  document.getElementById('langBtn').textContent = S.lang === 'en' ? 'हिंदी' : 'English';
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
      return;
    }
  }
  go('#/');
}
window.addEventListener('hashchange', render);
function qs() { return new URLSearchParams((location.hash.split('?')[1]) || ''); }

// ------------------------------------------------------------------ login / setup
route('#/login', async () => {
  setTitle(t('Cloth Shop'), false);
  drawTabs('');
  const st = await api('/api/status');
  if (st.setup_needed) {
    app.innerHTML = `<div class="card"><h3>${t('First time setup')}</h3>
      <p class="muted">${t('Create the owner login. Staff logins can be added later.')}</p>
      <label>${t('Shop name')}</label><input id="shop">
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
  let pin = '';
  const draw = () => {
    app.innerHTML = `<div class="card center"><h3>${esc(st.shop_name)}</h3><p class="muted">${t('Who is using the app?')}</p>
      <div>${st.users.map(u => `<button class="chip ${u === who ? 'on' : ''}" data-u="${esc(u)}">${esc(u)}</button>`).join('')}</div>
      ${who ? `<p>${t('Enter PIN')}</p><div class="pin-dots">${'●'.repeat(pin.length) || '&nbsp;'}</div>
      <div class="pinpad">${[1, 2, 3, 4, 5, 6, 7, 8, 9, '⌫', 0, '✓'].map(k => `<button data-k="${k}">${k}</button>`).join('')}</div>` : ''}
      <div class="err" id="err"></div></div>`;
    $$('[data-u]').forEach(b => b.onclick = () => { who = b.dataset.u; pin = ''; draw(); });
    $$('[data-k]').forEach(b => b.onclick = async () => {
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
  app.innerHTML = `<div class="grid2">
    <a class="big" href="#/sell"><span class="i">🧾</span>${t('New Sale')}</a>
    <a class="big" href="#/stock"><span class="i">🔍</span>${t('Check Stock')}</a>
    <a class="big alt" href="#/buy"><span class="i">🚚</span>${t('New Purchase')}</a>
    <a class="big alt" href="#/customers"><span class="i">💰</span>${t('Udhaar / Payment')}</a></div>
    <div class="card" style="margin-top:12px" id="today"><span class="muted">${t('Loading…')}</span></div>
    <div class="card" id="stockSum"></div>`;
  const [d, sum] = await Promise.all([api('/api/reports/daily'), api('/api/stock-summary')]);
  $('#today').innerHTML = `<h3>${t('Today')} · ${fmtDate(d.date)}</h3><div class="grid3">
    <div class="stat"><div class="v">${money(d.sales_total)}</div><div class="l">${t('Sales')} (${d.bills} ${t('bills')})</div></div>
    <div class="stat"><div class="v">${m(d.meters_sold)}</div><div class="l">${t('Cloth sold')}</div></div>
    <div class="stat"><div class="v">${money(d.received_at_sale + d.udhaar_collected)}</div><div class="l">${t('Money received')}</div></div>
    <div class="stat"><div class="v owe">${money(d.credit_given)}</div><div class="l">${t('Udhaar given today')}</div></div>
    <div class="stat"><div class="v owe">${money(d.customers_owe)}</div><div class="l">${t('Customers owe')}</div></div>
    <div class="stat"><div class="v">${money(d.we_owe_suppliers)}</div><div class="l">${t('We owe suppliers')}</div></div></div>`;
  $('#stockSum').innerHTML = `<h3>${t('Stock in shop')}</h3>` + (sum.length ? `<div class="list">${sum.map(r => `
    <a class="it" href="#/stock?purpose=${encodeURIComponent(r.purpose)}"><div><div class="t">${purposeLabel(r.purpose)}</div><div class="s">${r.bundles} ${t('bundles')}</div></div><div class="r">${m(r.meters)}</div></a>`).join('')}</div>`
    : `<p class="muted">${t('No stock yet. Add a purchase, or add the bundles already in the shop.')}</p><a class="btn" href="#/bundle-new">${t('Add existing bundle')}</a>`);
}, '#/');

// ------------------------------------------------------------------ stock
route('#/stock', async () => {
  setTitle(t('Stock'), false);
  S.meta = await api('/api/meta');
  const p = qs();
  const f = { q: p.get('q') || '', purpose: p.get('purpose') || '', grade: '', color: '', pattern: '', in_stock: 1 };
  app.innerHTML = `<div class="card">
    <div class="row"><input id="q" placeholder="${t('Search code, color, cloth…')}" value="${esc(f.q)}"></div>
    <div style="margin-top:8px">${PURPOSES.map(x => `<button class="chip" data-p="${x}">${purposeLabel(x)}</button>`).join('')}</div>
    <div>${['premium', 'regular'].map(x => `<button class="chip" data-g="${x}">${t(cap(x))}</button>`).join('')}</div>
    <div class="row" style="margin-top:6px"><select id="color"><option value="">${t('Any color')}</option>${S.meta.color.map(c => `<option>${esc(c)}</option>`).join('')}</select>
    <select id="pattern"><option value="">${t('Any pattern')}</option>${S.meta.pattern.map(c => `<option>${esc(c)}</option>`).join('')}</select></div>
    <label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="all" style="width:auto"> ${t('Show finished bundles too')}</label>
    </div>
    <div class="row" style="margin-bottom:10px"><a class="btn ghost" href="#/bundle-new">+ ${t('Add existing bundle')}</a></div>
    <div class="card"><div id="count" class="muted"></div><div class="list" id="res"></div></div>`;
  const mark = () => {
    $$('[data-p]').forEach(b => b.classList.toggle('on', b.dataset.p === f.purpose));
    $$('[data-g]').forEach(b => b.classList.toggle('on', b.dataset.g === f.grade));
  };
  let timer;
  const load = async () => {
    mark();
    const u = new URLSearchParams(f);
    const rows = await api('/api/bundles?' + u);
    const total = rows.reduce((a, b) => a + b.remaining_m, 0);
    $('#count').textContent = `${rows.length} ${t('bundles')} · ${m(total)}`;
    $('#res').innerHTML = rows.map(b => `<a class="it" href="#/bundle/${b.id}"><div><span class="code">${esc(b.code)}</span> ${b.grade === 'premium' ? `<span class="prem">★</span>` : ''}
      <div class="t">${esc(bundleDesc(b))}</div><div class="s">${purposeLabel(b.purpose)}${b.width ? ' · ' + esc(b.width) : ''}${b.supplier_name ? ' · ' + esc(b.supplier_name) : ''}</div></div>
      <div class="r"><div class="t ${b.remaining_m > 0 ? '' : 'owe'}">${m(b.remaining_m)}</div><div class="s">${money(b.price_per_m)}/m</div></div></a>`).join('') || `<p class="muted">${t('Nothing found')}</p>`;
  };
  $('#q').oninput = () => { f.q = val('q'); clearTimeout(timer); timer = setTimeout(load, 250); };
  $$('[data-p]').forEach(b => b.onclick = () => { f.purpose = f.purpose === b.dataset.p ? '' : b.dataset.p; load(); });
  $$('[data-g]').forEach(b => b.onclick = () => { f.grade = f.grade === b.dataset.g ? '' : b.dataset.g; load(); });
  $('#color').onchange = () => { f.color = val('color'); load(); };
  $('#pattern').onchange = () => { f.pattern = val('pattern'); load(); };
  $('#all').onchange = () => { f.in_stock = $('#all').checked ? 0 : 1; load(); };
  load();
}, '#/stock');

route('#/bundle/:id', async (id) => {
  const b = await api('/api/bundles/' + id);
  setTitle(b.code, true);
  const isOwner = S.user.role === 'owner';
  app.innerHTML = `<div class="card"><div class="row"><div><span class="code" style="font-size:22px">${esc(b.code)}</span> ${b.grade === 'premium' ? `<span class="prem">★ ${t('Premium')}</span>` : ''}</div></div>
    <h3 style="margin-top:8px">${esc(bundleDesc(b))}</h3>
    <table class="t">
    <tr><td>${t('Use')}</td><td>${purposeLabel(b.purpose)}</td></tr>
    <tr><td>${t('Left in bundle')}</td><td><b>${m(b.remaining_m)}</b> ${t('of')} ${m(b.length_m)}</td></tr>
    <tr><td>${t('Selling rate')}</td><td>${money(b.price_per_m)}/m</td></tr>
    ${isOwner ? `<tr><td>${t('Cost rate')}</td><td>${money(b.cost_per_m)}/m</td></tr>` : ''}
    <tr><td>${t('Width')}</td><td>${esc(b.width)}</td></tr>
    <tr><td>${t('Supplier')}</td><td>${esc(b.supplier_name || '')}</td></tr>
    <tr><td>HSN · GST</td><td>${esc(b.hsn)} · ${b.gst_rate}%</td></tr>
    <tr><td>${t('Added on')}</td><td>${fmtDate(b.created_at.slice(0, 10))}</td></tr>
    ${b.notes ? `<tr><td>${t('Notes')}</td><td>${esc(b.notes)}</td></tr>` : ''}</table>
    ${b.remaining_m > 0 ? `<button class="btn full" id="sell">🧾 ${t('Sell from this bundle')}</button>` : ''}
    <div class="row" style="margin-top:8px"><a class="btn ghost" href="#/bundle-edit/${b.id}">${t('Edit')}</a>
    <a class="btn ghost" href="/labels?ids=${b.id}" target="_blank">${t('Print label')}</a></div></div>
    <div class="card"><h3>${t('Sold from this bundle')}</h3><div class="list">${b.sales.map(s => `<a class="it" href="#/sale/${s.id}"><div><div class="t">${esc(s.customer_name)}</div><div class="s">${esc(s.invoice_no)} · ${fmtDate(s.sale_date)}</div></div><div class="r">${m(s.meters)}</div></a>`).join('') || `<p class="muted">${t('No sales yet')}</p>`}</div></div>`;
  const sb = $('#sell');
  if (sb) sb.onclick = () => { addToCart(b); go('#/sell'); };
}, '#/stock');

function addToCart(b) {
  if (S.cart.some(c => c.bundle_id === b.id)) { toast(t('Already in bill')); return; }
  S.cart.push({ bundle_id: b.id, code: b.code, desc: bundleDesc(b), left: b.remaining_m, rate: b.price_per_m, meters: '', whole: false, gst_rate: b.gst_rate });
  saveCart();
}

// ------------------------------------------------------------------ bundle form (existing stock, edit, and purchase lines)
function bundleFormHTML(b = {}, opts = {}) {
  const meta = S.meta || { fabric: [], color: [], pattern: [] };
  const dl = (id, arr) => `<datalist id="${id}">${arr.map(x => `<option value="${esc(x)}">`).join('')}</datalist>`;
  return `${dl('dl-fabric', [...new Set(['Cotton', 'Linen', 'Polyester', 'Rayon', 'Silk', 'Denim', 'Khadi', 'Terry cotton', 'Georgette', 'Chiffon', 'Crepe', ...meta.fabric])])}
    ${dl('dl-color', [...new Set(['White', 'Black', 'Blue', 'Navy', 'Sky blue', 'Grey', 'Cream', 'Brown', 'Green', 'Red', 'Maroon', 'Pink', 'Yellow', 'Beige', ...meta.color])])}
    ${dl('dl-pattern', [...new Set(['Plain', 'Check', 'Stripe', 'Print', 'Floral', 'Self design', 'Embroidered', ...meta.pattern])])}
    <label>${t('Use')}</label><div id="bf-purpose">${PURPOSES.map(x => `<button type="button" class="chip ${(b.purpose || '') === x ? 'on' : ''}" data-bp="${x}">${purposeLabel(x)}</button>`).join('')}</div>
    <div class="grid2"><div><label>${t('Cloth type')}</label><input id="bf-fabric" list="dl-fabric" value="${esc(b.fabric || '')}"></div>
    <div><label>${t('Color')}</label><input id="bf-color" list="dl-color" value="${esc(b.color || '')}"></div>
    <div><label>${t('Pattern')}</label><input id="bf-pattern" list="dl-pattern" value="${esc(b.pattern || '')}"></div>
    <div><label>${t('Width')}</label><input id="bf-width" placeholder='44" / 58"' value="${esc(b.width || '')}"></div></div>
    <label>${t('Quality')}</label><div class="seg" id="bf-grade">${['regular', 'premium'].map(x => `<button type="button" data-bg="${x}" class="${(b.grade || 'regular') === x ? 'on' : ''}">${t(cap(x))}</button>`).join('')}</div>
    <div class="grid2">
    ${opts.edit ? (S.user.role === 'owner' ? `<div><label>${t('Meters left')}</label><input id="bf-remaining" type="number" step="0.01" inputmode="decimal" value="${b.remaining_m}"></div>` : '')
      : `<div><label>${t('Length (meters)')}</label><input id="bf-length" type="number" step="0.01" inputmode="decimal" value="${b.length_m || ''}"></div>`}
    <div><label>${t('Selling rate per meter')}</label><input id="bf-price" type="number" step="0.01" inputmode="decimal" value="${b.price_per_m || ''}"></div>
    <div><label>${t('Cost rate per meter')}</label><input id="bf-cost" type="number" step="0.01" inputmode="decimal" value="${b.cost_per_m || ''}"></div>
    ${opts.edit ? '' : `<div><label>${t('Code on bundle')}</label><input id="bf-code" placeholder="${t('Auto')}" value="${esc(b.code || '')}" style="text-transform:uppercase"></div>`}
    <div><label>HSN</label><input id="bf-hsn" value="${esc(b.hsn || S.settings.default_hsn || '')}"></div>
    <div><label>GST %</label><input id="bf-gst" type="number" step="0.01" value="${b.gst_rate != null ? b.gst_rate : (S.settings.default_gst_rate || 5)}"></div></div>
    <label>${t('Notes')}</label><input id="bf-notes" value="${esc(b.notes || '')}">`;
}

function bindBundleForm(onPurpose) {
  $$('[data-bp]').forEach(btn => btn.onclick = () => { $$('[data-bp]').forEach(x => x.classList.remove('on')); btn.classList.add('on'); onPurpose && onPurpose(btn.dataset.bp); });
  $$('[data-bg]').forEach(btn => btn.onclick = () => { $$('[data-bg]').forEach(x => x.classList.remove('on')); btn.classList.add('on'); });
}

function readBundleForm() {
  const on = $('[data-bp].on');
  const g = $('[data-bg].on');
  const out = {
    purpose: on ? on.dataset.bp : 'other', fabric: val('bf-fabric'), color: val('bf-color'), pattern: val('bf-pattern'),
    width: val('bf-width'), grade: g ? g.dataset.bg : 'regular', price_per_m: num('bf-price'), cost_per_m: num('bf-cost'),
    hsn: val('bf-hsn'), gst_rate: num('bf-gst'), notes: val('bf-notes'),
  };
  if (document.getElementById('bf-length')) out.length_m = num('bf-length');
  if (document.getElementById('bf-code')) out.code = val('bf-code').toUpperCase() || null;
  if (document.getElementById('bf-remaining')) out.remaining_m = num('bf-remaining');
  return out;
}

route('#/bundle-new', async () => {
  setTitle(t('Add existing bundle'), true);
  S.meta = await api('/api/meta');
  app.innerHTML = `<div class="card"><p class="muted">${t('Use this for bundles already in the shop. For new stock from a supplier, use New Purchase.')}</p>
    ${bundleFormHTML()}<button class="btn full" id="save">${t('Save bundle')}</button><div class="err" id="err"></div></div>`;
  bindBundleForm(async p => { if (!val('bf-code')) $('#bf-code').placeholder = (await api('/api/next-code?purpose=' + p)).code; });
  $('#save').onclick = async () => {
    try {
      const r = await api('/api/bundles', { method: 'POST', body: readBundleForm() });
      toast(t('Saved. Write this code on the bundle:') + ' ' + r.code);
      go('#/bundle/' + r.id);
    } catch (e) { $('#err').textContent = e.message; }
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

// ------------------------------------------------------------------ customer picker (used in sale)
async function pickParty(kind, onPick) {
  const holder = document.createElement('div');
  holder.className = 'card';
  holder.innerHTML = `<input id="pp-q" placeholder="${t('Search name or phone')}"><div class="list" id="pp-res"></div>
    <button class="btn ghost full" id="pp-new">+ ${t(kind === 'customer' ? 'New customer' : 'New supplier')}</button>`;
  const load = async () => {
    const rows = await api(`/api/parties?kind=${kind}&q=${encodeURIComponent(val('pp-q'))}`);
    holder.querySelector('#pp-res').innerHTML = rows.slice(0, 30).map(p => `<a class="it" data-id="${p.id}"><div><div class="t">${esc(p.name)}</div><div class="s">${esc(p.phone)} ${p.gstin ? '· GST ' + esc(p.gstin) : ''}</div></div><div class="r ${p.balance > 0 ? 'owe' : ''}">${p.balance ? money(p.balance) : ''}</div></a>`).join('');
    holder.querySelectorAll('[data-id]').forEach(a => a.onclick = () => onPick(rows.find(r => r.id == a.dataset.id)));
  };
  holder.querySelector('#pp-q').oninput = load;
  holder.querySelector('#pp-new').onclick = () => partyForm(kind, holder, onPick);
  load();
  return holder;
}

function partyForm(kind, holder, onDone, p = {}) {
  const states = S.settings.states || {};
  holder.innerHTML = `<h3>${t(p.id ? 'Edit' : (kind === 'customer' ? 'New customer' : 'New supplier'))}</h3>
    <label>${t('Name')}</label><input id="pf-name" value="${esc(p.name || '')}">
    <label>${t('Phone')}</label><input id="pf-phone" inputmode="tel" value="${esc(p.phone || '')}">
    <label>GSTIN (${t('optional')})</label><input id="pf-gstin" style="text-transform:uppercase" value="${esc(p.gstin || '')}">
    <label>${t('State')}</label><select id="pf-state"><option value="">${t('Same as shop')}</option>${Object.entries(states).map(([c, n]) => `<option value="${c}" ${p.state_code === c ? 'selected' : ''}>${c} ${esc(n)}</option>`).join('')}</select>
    <label>${t('Address')}</label><input id="pf-addr" value="${esc(p.address || '')}">
    <label>${t(kind === 'customer' ? 'Old udhaar (already owed to us)' : 'Old balance (we already owe)')}</label><input id="pf-open" type="number" inputmode="decimal" value="${p.opening_balance || ''}">
    <button class="btn full" id="pf-save">${t('Save')}</button><div class="err" id="pf-err"></div>`;
  holder.querySelector('#pf-save').onclick = async () => {
    const body = { kind, name: val('pf-name'), phone: val('pf-phone'), gstin: val('pf-gstin'), state_code: val('pf-state'), address: val('pf-addr'), opening_balance: num('pf-open') };
    try {
      if (p.id) { await api('/api/parties/' + p.id, { method: 'PUT', body }); onDone({ ...p, ...body }); }
      else { const r = await api('/api/parties', { method: 'POST', body }); onDone({ id: r.id, ...body, balance: body.opening_balance }); }
    } catch (e) { holder.querySelector('#pf-err').textContent = e.message; }
  };
}

// ------------------------------------------------------------------ sell
const SALE = { customer: null, walkName: '', walkGstin: '', discount: 0, mode: 'cash', credit: false, paid: null };

route('#/sell', async () => {
  setTitle(t('New Sale'), false);
  app.innerHTML = `<div class="card"><label>${t('Bundle code')}</label>
    <div class="row"><input id="code" placeholder="K-0123" autocapitalize="characters" style="text-transform:uppercase"><button class="btn" id="add" style="flex:0 0 auto">${t('Add')}</button></div>
    <div class="muted" style="margin-top:4px">${t('Type the code written on the bundle, or')} <a href="#/stock">${t('search stock')}</a></div><div class="err" id="cerr"></div></div>
    <div class="card"><h3>${t('Bill items')}</h3><div id="lines"></div></div>
    <div class="card" id="cust"></div>
    <div class="card" id="pay"></div>`;
  const codeIn = $('#code');
  const add = async () => {
    $('#cerr').textContent = '';
    if (!val('code')) return;
    try {
      const b = await api('/api/bundles/by-code/' + encodeURIComponent(val('code')));
      if (b.remaining_m <= 0) throw new Error(t('This bundle is finished'));
      addToCart(b); codeIn.value = ''; drawLines(); preview();
    } catch (e) { $('#cerr').textContent = e.message; }
    codeIn.focus();
  };
  $('#add').onclick = add;
  codeIn.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); add(); } };

  function drawLines() {
    drawTabs('#/sell');
    $('#lines').innerHTML = S.cart.map((c, i) => `<div class="cart-line"><div style="flex:2"><span class="code">${esc(c.code)}</span><div class="s muted">${esc(c.desc)} · ${t('left')} ${m(c.left)}</div>
      <label style="display:flex;gap:6px;align-items:center;margin:4px 0 0"><input type="checkbox" data-w="${i}" ${c.whole ? 'checked' : ''} style="width:auto"> ${t('Whole bundle')}</label></div>
      <div style="flex:1"><label>${t('Meters')}</label><input data-m="${i}" type="number" step="0.01" inputmode="decimal" value="${c.whole ? c.left : c.meters}" ${c.whole ? 'disabled' : ''}></div>
      <div style="flex:1"><label>${t('Rate')}/m</label><input data-r="${i}" type="number" step="0.01" inputmode="decimal" value="${c.rate}"></div>
      <button class="x" data-x="${i}">✕</button></div>`).join('') || `<p class="muted">${t('No items yet')}</p>`;
    $$('[data-m]').forEach(el => el.oninput = () => { S.cart[el.dataset.m].meters = el.value; saveCart(); preview(); });
    $$('[data-r]').forEach(el => el.oninput = () => { S.cart[el.dataset.r].rate = parseFloat(el.value) || 0; saveCart(); preview(); });
    $$('[data-w]').forEach(el => el.onchange = () => { S.cart[el.dataset.w].whole = el.checked; saveCart(); drawLines(); preview(); });
    $$('[data-x]').forEach(el => el.onclick = () => { S.cart.splice(+el.dataset.x, 1); saveCart(); drawLines(); preview(); });
  }

  function drawCust() {
    const c = SALE.customer;
    $('#cust').innerHTML = `<h3>${t('Customer')}</h3>` + (c
      ? `<div class="row"><div><div class="t">${esc(c.name)}</div><div class="muted">${esc(c.phone || '')} ${c.gstin ? '· GST ' + esc(c.gstin) : ''} ${c.balance > 0 ? `· <span class="owe">${t('owes')} ${money(c.balance)}</span>` : ''}</div></div>
         <button class="btn ghost sm" id="clr" style="flex:0 0 auto">${t('Change')}</button></div>`
      : `<div class="row"><input id="wname" placeholder="${t('Walk-in customer name (optional)')}" value="${esc(SALE.walkName)}"></div>
         <input id="wgst" style="margin-top:6px;text-transform:uppercase" placeholder="GSTIN (${t('optional')})" value="${esc(SALE.walkGstin)}">
         <button class="btn ghost full" id="pick">📒 ${t('Pick saved customer (needed for udhaar)')}</button>`);
    if (c) $('#clr').onclick = () => { SALE.customer = null; drawCust(); preview(); };
    else {
      $('#wname').oninput = () => SALE.walkName = val('wname');
      $('#wgst').oninput = () => { SALE.walkGstin = val('wgst').toUpperCase(); };
      $('#wgst').onchange = preview;
      $('#pick').onclick = async () => {
        const box = await pickParty('customer', p => { SALE.customer = p; drawCust(); preview(); });
        $('#cust').innerHTML = ''; $('#cust').appendChild(box);
      };
    }
  }

  let pv = null;
  async function preview() {
    const items = cartItems();
    if (!items) { pv = null; drawPay(); return; }
    try {
      pv = await api('/api/sales/preview', { method: 'POST', body: saleBody(items) });
    } catch (e) { pv = { error: e.message }; }
    drawPay();
  }

  function cartItems() {
    if (!S.cart.length) return null;
    return S.cart.map(c => ({ bundle_id: c.bundle_id, whole: c.whole, meters: c.whole ? null : parseFloat(c.meters) || 0, rate: parseFloat(c.rate) || 0 }));
  }

  function saleBody(items) {
    return {
      items, customer_id: SALE.customer ? SALE.customer.id : null, customer_name: SALE.walkName, customer_gstin: SALE.walkGstin,
      discount: SALE.discount, payment_mode: SALE.credit ? 'udhaar' : SALE.mode,
      paid: SALE.credit ? (SALE.paid || 0) : null,
    };
  }

  function drawPay() {
    const el = $('#pay');
    if (!pv) { el.innerHTML = ''; return; }
    if (pv.error) { el.innerHTML = `<div class="err">${esc(pv.error)}</div>`; return; }
    const tax = pv.interstate ? `<tr><td>IGST</td><td class="n">${money(pv.igst)}</td></tr>` : `<tr><td>CGST + SGST</td><td class="n">${money(pv.cgst + pv.sgst)}</td></tr>`;
    el.innerHTML = `<table class="t"><tr><td>${t('Taxable value')}</td><td class="n">${money(pv.taxable)}</td></tr>${tax}
      <tr><td>${t('Round off')}</td><td class="n">${money(pv.round_off)}</td></tr></table>
      <div class="total-bar"><span>${t('Total')}</span><span>${money(pv.total)}</span></div>
      <label>${t('Discount (₹)')}</label><input id="disc" type="number" inputmode="decimal" value="${SALE.discount || ''}">
      <label>${t('Payment')}</label><div class="seg">${MODES.map(x => `<button data-mode="${x}" class="${!SALE.credit && SALE.mode === x ? 'on' : ''}">${t(x.toUpperCase() === 'UPI' ? 'UPI' : cap(x))}</button>`).join('')}
      <button data-mode="credit" class="${SALE.credit ? 'on' : ''}">${t('Udhaar')}</button></div>
      ${SALE.credit ? `<label>${t('Paid now (rest goes to udhaar)')}</label><input id="paidnow" type="number" inputmode="decimal" value="${SALE.paid || ''}">` : ''}
      <button class="btn full green" id="save">✓ ${t('Save bill')} · ${money(pv.total)}</button><div class="err" id="serr"></div>`;
    $('#disc').onchange = () => { SALE.discount = num('disc'); preview(); };
    $$('[data-mode]').forEach(b => b.onclick = () => {
      if (b.dataset.mode === 'credit') SALE.credit = true; else { SALE.credit = false; SALE.mode = b.dataset.mode; }
      drawPay();
    });
    if ($('#paidnow')) $('#paidnow').oninput = () => SALE.paid = num('paidnow');
    $('#save').onclick = async () => {
      $('#save').disabled = true;
      try {
        const r = await api('/api/sales', { method: 'POST', body: saleBody(cartItems()) });
        S.cart = []; saveCart();
        Object.assign(SALE, { customer: null, walkName: '', walkGstin: '', discount: 0, mode: 'cash', credit: false, paid: null });
        go('#/sale/' + r.id);
      } catch (e) { $('#serr').textContent = e.message; $('#save').disabled = false; }
    };
  }

  drawLines(); drawCust(); preview();
  codeIn.focus();
}, '#/sell');

route('#/sale/:id', async (id) => {
  const s = await api('/api/sales/' + id);
  setTitle(s.invoice_no, true);
  const due = s.total - s.paid;
  const text = `${S.settings.shop_name}\n${t('Bill')} ${s.invoice_no} · ${fmtDate(s.sale_date)}\n` +
    s.items.map(i => `${i.description} (${i.code}) ${i.meters} m × ₹${i.rate}`).join('\n') +
    `\n${t('Total')}: ${money(s.total)}` + (due > 0.009 ? `\n${t('Balance due')}: ${money(due)}` : '');
  app.innerHTML = `<div class="card center">${s.cancelled ? `<h3 class="owe">${t('CANCELLED')}</h3>` : `<div style="font-size:40px">✅</div>`}
    <h3>${money(s.total)}</h3><div class="muted">${esc(s.customer_name)} · ${fmtDate(s.sale_date)} · ${t('by')} ${esc(s.staff || '')}</div>
    ${due > 0.009 ? `<p class="owe">${t('Udhaar')}: ${money(due)}</p>` : ''}</div>
    <div class="card"><table class="t">${s.items.map(i => `<tr><td><span class="code">${esc(i.code)}</span> ${esc(i.description)}</td><td class="n">${i.meters} m</td><td class="n">${money(i.taxable + i.tax)}</td></tr>`).join('')}</table></div>
    <div class="grid2"><a class="btn" href="/invoice/${s.id}" target="_blank">🖨 ${t('Print / PDF')}</a>
    <a class="btn ghost" href="whatsapp://send?text=${encodeURIComponent(text)}">WhatsApp</a></div>
    <a class="btn full" href="#/sell">+ ${t('Next sale')}</a>
    ${S.user.role === 'owner' && !s.cancelled ? `<button class="btn red full" id="cancel">${t('Cancel this bill')}</button>` : ''}`;
  const c = $('#cancel');
  if (c) c.onclick = async () => {
    if (c.dataset.sure) { await api(`/api/sales/${id}/cancel`, { method: 'POST' }); toast(t('Bill cancelled, stock returned')); render(); }
    else { c.dataset.sure = 1; c.textContent = t('Tap again to confirm cancel'); }
  };
}, '#/sell');

// ------------------------------------------------------------------ purchase
const BUY = { supplier: null, bundles: [] };

route('#/buy', async () => {
  setTitle(t('New Purchase'), true);
  S.meta = await api('/api/meta');
  app.innerHTML = `<div class="card" id="sup"></div>
    <div class="card"><div class="grid2"><div><label>${t('Supplier bill no.')}</label><input id="billno"></div>
    <div><label>${t('Bill date')}</label><input id="billdate" type="date" value="${today()}"></div></div></div>
    <div class="card"><h3>${t('Bundles in this purchase')}</h3><div id="blist"></div>
    <div id="bform" style="display:none"></div>
    <button class="btn ghost full" id="addb">+ ${t('Add bundle')}</button></div>
    <div class="card" id="btot"></div>`;
  const drawSup = () => {
    const s = BUY.supplier;
    $('#sup').innerHTML = `<h3>${t('Supplier')}</h3>` + (s ? `<div class="row"><div class="t">${esc(s.name)}</div><button class="btn ghost sm" id="chg" style="flex:0 0 auto">${t('Change')}</button></div>` : '');
    if (s) $('#chg').onclick = () => { BUY.supplier = null; drawSup(); };
    else pickParty('supplier', p => { BUY.supplier = p; drawSup(); }).then(box => { $('#sup').appendChild(box); box.className = ''; });
  };
  const drawList = () => {
    $('#blist').innerHTML = BUY.bundles.map((b, i) => `<div class="cart-line"><div style="flex:3"><span class="code">${esc(b.code || t('Auto'))}</span> ${purposeLabel(b.purpose)}
      <div class="muted">${esc(bundleDesc(b))} · ${m(b.length_m)} × ${money(b.cost_per_m)}</div></div>
      <div class="r">${money(b.length_m * b.cost_per_m)}</div><button class="x" data-x="${i}">✕</button></div>`).join('') || `<p class="muted">${t('No bundles yet')}</p>`;
    $$('[data-x]').forEach(el => el.onclick = () => { BUY.bundles.splice(+el.dataset.x, 1); drawList(); });
    const taxable = BUY.bundles.reduce((a, b) => a + b.length_m * b.cost_per_m, 0);
    const gst = BUY.bundles.reduce((a, b) => a + b.length_m * b.cost_per_m * b.gst_rate / 100, 0);
    $('#btot').innerHTML = `<table class="t"><tr><td>${t('Cloth value')}</td><td class="n">${money(taxable)}</td></tr></table>
      <label>${t('GST on supplier bill (₹)')}</label><input id="tax" type="number" inputmode="decimal" value="${gst.toFixed(2)}">
      <label>${t('Paid now (₹)')}</label><input id="paid" type="number" inputmode="decimal" value="0">
      <label>${t('Paid by')}</label><select id="pmode">${MODES.map(x => `<option value="${x}">${t(x === 'upi' ? 'UPI' : cap(x))}</option>`).join('')}</select>
      <button class="btn full green" id="save">✓ ${t('Save purchase')}</button><div class="err" id="err"></div>`;
    $('#save').onclick = save;
  };
  $('#addb').onclick = () => {
    const f = $('#bform');
    const last = BUY.bundles[BUY.bundles.length - 1] || {};
    f.style.display = 'block';
    f.innerHTML = bundleFormHTML({ ...last, code: '', length_m: '', color: last.color }) + `<div class="row" style="margin-top:10px"><button class="btn" id="bok">${t('Add to purchase')}</button><button class="btn ghost" id="bcancel">${t('Close')}</button></div><div class="err" id="berr"></div>`;
    $('#addb').style.display = 'none';
    bindBundleForm();
    $('#bcancel').onclick = () => { f.style.display = 'none'; $('#addb').style.display = ''; };
    $('#bok').onclick = () => {
      const b = readBundleForm();
      if (!b.length_m) { $('#berr').textContent = t('Enter length in meters'); return; }
      if (!$('[data-bp].on')) { $('#berr').textContent = t('Pick what the cloth is for'); return; }
      BUY.bundles.push(b); drawList();
      $('#bf-length').value = ''; $('#bf-code').value = ''; $('#bf-color').value = ''; $('#bf-color').focus();
      toast(t('Added. Enter the next bundle or close.'));
    };
  };
  const save = async () => {
    if (!BUY.supplier) { $('#err').textContent = t('Pick a supplier'); return; }
    try {
      const r = await api('/api/purchases', { method: 'POST', body: {
        supplier_id: BUY.supplier.id, bill_no: val('billno'), bill_date: val('billdate'), tax: num('tax'),
        paid: num('paid'), payment_mode: val('pmode'), bundles: BUY.bundles } });
      BUY.supplier = null; BUY.bundles = [];
      go('#/purchase/' + r.id);
    } catch (e) { $('#err').textContent = e.message; }
  };
  drawSup(); drawList();
}, '#/');

route('#/purchase/:id', async (id) => {
  const p = await api('/api/purchases/' + id);
  setTitle(t('Purchase') + ' ' + (p.bill_no || '#' + p.id), true);
  app.innerHTML = `<div class="card"><h3>${esc(p.supplier_name)} · ${fmtDate(p.bill_date)}</h3>
    <div>${t('Total')}: <b>${money(p.total)}</b> (${t('GST')} ${money(p.tax)})</div></div>
    <div class="card"><h3>${t('Write these codes on the bundle covers')}</h3><div class="list">${p.bundles.map(b => `<a class="it" href="#/bundle/${b.id}"><div><span class="code" style="font-size:18px">${esc(b.code)}</span>
      <div class="s">${purposeLabel(b.purpose)} · ${esc(bundleDesc(b))}</div></div><div class="r">${m(b.length_m)}</div></a>`).join('')}</div>
    <a class="btn ghost full" href="/labels?purchase_id=${p.id}" target="_blank">🏷 ${t('Print barcode labels')}</a></div>`;
}, '#/more');

route('#/purchases', async () => {
  setTitle(t('Purchases'), true);
  const rows = await api('/api/purchases');
  app.innerHTML = `<a class="btn full" href="#/buy" style="margin:0 0 12px">+ ${t('New Purchase')}</a><div class="card"><div class="list">${rows.map(p => `<a class="it" href="#/purchase/${p.id}"><div><div class="t">${esc(p.supplier_name)}</div><div class="s">${fmtDate(p.bill_date)} · ${esc(p.bill_no)} · ${p.bundle_count} ${t('bundles')}</div></div><div class="r">${money(p.total)}</div></a>`).join('') || `<p class="muted">${t('No purchases yet')}</p>`}</div></div>`;
}, '#/more');

// ------------------------------------------------------------------ parties / udhaar
function partyList(kind) {
  return async () => {
    const isC = kind === 'customer';
    setTitle(t(isC ? 'Customers & Udhaar' : 'Suppliers'), !isC);
    app.innerHTML = `<div class="card"><input id="q" placeholder="${t('Search name or phone')}">
      <label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="due" style="width:auto" ${isC ? 'checked' : ''}> ${t(isC ? 'Only who owe money' : 'Only who we owe')}</label></div>
      <div class="card"><div id="sum" class="muted"></div><div class="list" id="res"></div></div>
      <button class="btn ghost full" id="new">+ ${t(isC ? 'New customer' : 'New supplier')}</button><div id="form"></div>`;
    const load = async () => {
      let rows = await api(`/api/parties?kind=${kind}&q=${encodeURIComponent(val('q'))}`);
      if ($('#due').checked) rows = rows.filter(r => r.balance > 0.009);
      rows.sort((a, b) => b.balance - a.balance);
      $('#sum').textContent = `${rows.length} · ${t('Total')} ${money(rows.reduce((a, r) => a + Math.max(0, r.balance), 0))}`;
      $('#res').innerHTML = rows.map(p => `<a class="it" href="#/party/${p.id}"><div><div class="t">${esc(p.name)}</div><div class="s">${esc(p.phone)}</div></div><div class="r ${p.balance > 0.009 ? 'owe' : 'ok'}">${money(p.balance)}</div></a>`).join('') || `<p class="muted">${t('Nobody here')}</p>`;
    };
    $('#q').oninput = load; $('#due').onchange = load;
    $('#new').onclick = () => { const f = $('#form'); f.className = 'card'; partyForm(kind, f, p => go('#/party/' + p.id)); };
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
  app.innerHTML = `<div class="card center"><div class="muted">${t(isC ? 'Owes us' : 'We owe')}</div>
    <div style="font-size:30px;font-weight:700" class="${p.balance > 0.009 ? 'owe' : 'ok'}">${money(p.balance)}</div>
    <div class="muted">${esc(p.phone)} ${p.gstin ? '· GST ' + esc(p.gstin) : ''}</div>
    ${isC && p.phone && p.balance > 0 ? `<a class="btn ghost sm" style="margin-top:8px" href="whatsapp://send?phone=91${esc(p.phone.replace(/\D/g, '').slice(-10))}&text=${encodeURIComponent(remind)}">WhatsApp ${t('reminder')}</a>` : ''}</div>
    <div class="card"><h3>${t(isC ? 'Receive payment' : 'Pay supplier')}</h3>
    <div class="row"><input id="amt" type="number" inputmode="decimal" placeholder="₹"><select id="mode">${MODES.map(x => `<option value="${x}">${t(x === 'upi' ? 'UPI' : cap(x))}</option>`).join('')}</select></div>
    <input id="note" placeholder="${t('Note (optional)')}" style="margin-top:6px">
    <button class="btn full green" id="pay">✓ ${t('Save payment')}</button><div class="err" id="err"></div></div>
    <div class="card"><h3>${t('Account')}</h3><table class="t"><tr><th>${t('Date')}</th><th>${t('Detail')}</th><th class="n">${t(isC ? 'Bill' : 'Purchase')}</th><th class="n">${t('Paid')}</th><th class="n">${t('Balance')}</th></tr>
    ${p.opening_balance ? `<tr><td></td><td>${t('Old balance')}</td><td class="n">${money(p.opening_balance)}</td><td></td><td class="n">${money(p.opening_balance)}</td></tr>` : ''}
    ${p.entries.map(e => `<tr><td>${fmtDate(e.d)}</td><td>${e.type === 'sale' ? `<a href="#/sale/${e.ref_id}">${esc(e.ref)}</a>` : e.type === 'purchase' ? `<a href="#/purchase/${e.ref_id}">${esc(e.ref || t('Purchase'))}</a>` : esc(t(cap(e.ref)))}</td>
      <td class="n">${e.debit ? money(e.debit) : ''}</td><td class="n">${e.credit ? money(e.credit) : ''}</td><td class="n">${money(e.balance)}</td></tr>`).join('')}</table></div>
    <button class="btn ghost full" id="edit">${t('Edit details')}</button><div id="form"></div>`;
  $('#pay').onclick = async () => {
    try { await api('/api/payments', { method: 'POST', body: { party_id: p.id, amount: num('amt'), mode: val('mode'), note: val('note') } }); toast(t('Payment saved')); render(); }
    catch (e) { $('#err').textContent = e.message; }
  };
  $('#edit').onclick = () => { const f = $('#form'); f.className = 'card'; partyForm(p.kind, f, () => render(), p); };
}, '#/customers');

// ------------------------------------------------------------------ more / reports / settings
route('#/more', async () => {
  setTitle(t('More'), false);
  const own = S.user.role === 'owner';
  const items = [['#/purchases', '🚚', 'Purchases'], ['#/suppliers', '🏭', 'Suppliers'], ['#/reports', '📊', 'Reports & GST'], ['#/sales', '🧾', 'All bills'],
    ['#/hub', '📱', 'Connect phones'], own && ['#/settings', '⚙️', 'Shop settings'], own && ['#/staff', '👥', 'Staff logins'], ['#/backup', '💾', 'Backup']].filter(Boolean);
  app.innerHTML = `<div class="card"><div class="list">${items.map(([h, i, l]) => `<a class="it" href="${h}"><div class="t">${i} ${t(l)}</div><div>›</div></a>`).join('')}</div></div>
    <div class="card"><div class="muted">${t('Logged in as')} <b>${esc(S.user.name)}</b> (${t(cap(S.user.role))})</div><button class="btn ghost full" id="out">${t('Log out')}</button></div>`;
  $('#out').onclick = async () => { await api('/api/logout', { method: 'POST' }); S.user = null; S.settings = null; go('#/login'); };
}, '#/more');

route('#/sales', async () => {
  setTitle(t('All bills'), true);
  const d = qs().get('d') || today();
  app.innerHTML = `<div class="card"><input type="date" id="d" value="${d}"></div><div class="card"><div class="list" id="res"></div></div>`;
  const load = async () => {
    const rows = await api(`/api/sales?frm=${val('d')}&to=${val('d')}`);
    $('#res').innerHTML = rows.map(s => `<a class="it" href="#/sale/${s.id}"><div><div class="t">${esc(s.customer_name)}</div><div class="s">${esc(s.invoice_no)} · ${esc(s.staff || '')}${s.cancelled ? ' · <span class="owe">' + t('CANCELLED') + '</span>' : ''}</div></div>
      <div class="r"><div>${money(s.total)}</div>${s.total - s.paid > 0.009 ? `<div class="s owe">${t('Udhaar')} ${money(s.total - s.paid)}</div>` : ''}</div></a>`).join('') || `<p class="muted">${t('No bills on this day')}</p>`;
  };
  $('#d').onchange = load; load();
}, '#/more');

route('#/reports', async () => {
  setTitle(t('Reports & GST'), true);
  const now = today();
  app.innerHTML = `<div class="card"><h3>${t('Day summary')}</h3><input type="date" id="d" value="${now}"><div id="day" style="margin-top:8px"></div></div>
    <div class="card"><h3>${t('GST report')}</h3><div class="grid2"><div><label>${t('From')}</label><input type="date" id="f" value="${now.slice(0, 8)}01"></div><div><label>${t('To')}</label><input type="date" id="to" value="${now}"></div></div>
    <div id="gst" style="margin-top:8px"></div></div>`;
  const day = async () => {
    const d = await api('/api/reports/daily?d=' + val('d'));
    $('#day').innerHTML = `<table class="t">
      <tr><td>${t('Bills')}</td><td class="n">${d.bills}</td></tr><tr><td>${t('Sales')}</td><td class="n">${money(d.sales_total)}</td></tr>
      <tr><td>${t('Cloth sold')}</td><td class="n">${m(d.meters_sold)}</td></tr>
      ${d.by_mode.map(x => `<tr><td>&nbsp;&nbsp;${t(x.mode === 'upi' ? 'UPI' : cap(x.mode))}</td><td class="n">${money(x.amount)}</td></tr>`).join('')}
      <tr><td>${t('Udhaar given')}</td><td class="n owe">${money(d.credit_given)}</td></tr><tr><td>${t('Old udhaar collected')}</td><td class="n">${money(d.udhaar_collected)}</td></tr>
      <tr><td>${t('Purchases')}</td><td class="n">${money(d.purchases)}</td></tr><tr><td>${t('Paid to suppliers')}</td><td class="n">${money(d.paid_to_suppliers)}</td></tr>
      <tr><td>GST</td><td class="n">${money(d.gst)}</td></tr></table><a class="btn ghost sm" href="#/sales?d=${d.date}">${t('See bills')}</a>`;
  };
  const gst = async () => {
    const q = `frm=${val('f')}&to=${val('to')}`;
    const g = await api('/api/reports/gst?' + q);
    const row = (l, x) => `<tr><td>${l}</td><td class="n">${x.count}</td><td class="n">${money(x.taxable)}</td><td class="n">${money(x.cgst + x.sgst)}</td><td class="n">${money(x.igst)}</td></tr>`;
    $('#gst').innerHTML = `<table class="t"><tr><th></th><th class="n">${t('Bills')}</th><th class="n">${t('Taxable')}</th><th class="n">CGST+SGST</th><th class="n">IGST</th></tr>
      ${row(t('B2B (with GSTIN)'), g.b2b)}${row(t('B2C'), g.b2c)}${row('<b>' + t('Total') + '</b>', g.all)}</table>
      <p class="muted">${t('Purchases')}: ${g.purchases.count} · ${money(g.purchases.taxable)} + GST ${money(g.purchases.tax)}</p>
      <div class="grid3"><a class="btn ghost sm" href="/api/reports/gst.csv?${q}&kind=sales">${t('Sales CSV')}</a><a class="btn ghost sm" href="/api/reports/gst.csv?${q}&kind=hsn">${t('HSN CSV')}</a><a class="btn ghost sm" href="/api/reports/gst.csv?${q}&kind=purchases">${t('Purchases CSV')}</a></div>
      <p class="muted">${t('Give these files to your CA or use them for GSTR-1.')}</p>`;
  };
  $('#d').onchange = day; $('#f').onchange = gst; $('#to').onchange = gst;
  day(); gst();
}, '#/more');

route('#/hub', async () => {
  setTitle(t('Connect phones'), true);
  const h = await api('/api/hub-info');
  app.innerHTML = `<div class="card center"><p>${t('Connect the phone to the shop Wi-Fi, then scan this code with the phone camera, or type the address in the browser.')}</p>
    ${h.urls.map((u, i) => `<div class="qr">${h.qr[i]}</div><h3>${esc(u)}</h3>`).join('')}
    <p class="muted">${t('Tip: in the browser menu choose "Add to Home screen" so it opens like an app.')}</p></div>`;
}, '#/more');

route('#/backup', async () => {
  setTitle(t('Backup'), true);
  app.innerHTML = `<div class="card"><p>${t('A backup copy is saved automatically every day on the shop PC. You can also make one now.')}</p>
    <button class="btn full" id="b">💾 ${t('Backup now')}</button><div id="res" class="muted" style="margin-top:8px"></div>
    ${S.user.role === 'owner' ? `<a class="btn ghost full" href="/api/backup/download">${t('Download backup file')}</a>` : ''}</div>`;
  $('#b').onclick = async () => { try { const r = await api('/api/backup', { method: 'POST' }); $('#res').textContent = t('Saved to') + ' ' + r.path; } catch (e) { $('#res').textContent = e.message; } };
}, '#/more');

route('#/settings', async () => {
  setTitle(t('Shop settings'), true);
  const s = await api('/api/settings');
  const prefixes = JSON.parse(s.code_prefixes || '{}');
  app.innerHTML = `<div class="card">
    <label>${t('Shop name')}</label><input id="shop_name" value="${esc(s.shop_name)}">
    <label>${t('Address')}</label><textarea id="shop_address" rows="2">${esc(s.shop_address)}</textarea>
    <label>${t('Phone')}</label><input id="shop_phone" value="${esc(s.shop_phone)}">
    <label>GSTIN</label><input id="shop_gstin" style="text-transform:uppercase" value="${esc(s.shop_gstin)}">
    <label>${t('State')}</label><select id="shop_state_code"><option value=""></option>${Object.entries(s.states).map(([c, n]) => `<option value="${c}" ${s.shop_state_code === c ? 'selected' : ''}>${c} ${esc(n)}</option>`).join('')}</select>
    <div class="grid2"><div><label>${t('Bill number prefix')}</label><input id="invoice_prefix" value="${esc(s.invoice_prefix)}"></div>
    <div><label>${t('Default GST %')}</label><input id="default_gst_rate" type="number" value="${esc(s.default_gst_rate)}"></div>
    <div><label>${t('Default HSN')}</label><input id="default_hsn" value="${esc(s.default_hsn)}"></div>
    <div><label>${t('Rates include GST?')}</label><select id="prices_include_gst"><option value="0" ${s.prices_include_gst !== '1' ? 'selected' : ''}>${t('No, add GST on top')}</option><option value="1" ${s.prices_include_gst === '1' ? 'selected' : ''}>${t('Yes, GST included')}</option></select></div></div>
    <label>${t('Backup folder (e.g. a pen drive like E:\\ShopBackup)')}</label><input id="backup_dir" value="${esc(s.backup_dir)}">
    <label>${t('Code letters for each use')}</label><div class="grid3">${PURPOSES.map(p => `<div><span class="muted">${purposeLabel(p)}</span><input data-pref="${p}" value="${esc(prefixes[p] || '')}" maxlength="3" style="text-transform:uppercase"></div>`).join('')}</div>
    <button class="btn full" id="save">${t('Save')}</button><div class="err" id="err"></div></div>`;
  $('#save').onclick = async () => {
    const body = {};
    ['shop_name', 'shop_address', 'shop_phone', 'shop_gstin', 'shop_state_code', 'invoice_prefix', 'default_gst_rate', 'default_hsn', 'prices_include_gst', 'backup_dir'].forEach(k => body[k] = val(k));
    body.shop_gstin = body.shop_gstin.toUpperCase();
    if (!body.shop_state_code && /^\d\d/.test(body.shop_gstin)) body.shop_state_code = body.shop_gstin.slice(0, 2);
    const pf = {}; $$('[data-pref]').forEach(el => pf[el.dataset.pref] = el.value.trim().toUpperCase() || 'X'); body.code_prefixes = JSON.stringify(pf);
    try { await api('/api/settings', { method: 'PUT', body }); S.settings = null; toast(t('Saved')); go('#/'); } catch (e) { $('#err').textContent = e.message; }
  };
}, '#/more');

route('#/staff', async () => {
  setTitle(t('Staff logins'), true);
  const users = await api('/api/users');
  app.innerHTML = `<div class="card"><div class="list">${users.map(u => `<div class="it"><div><div class="t">${esc(u.name)}</div><div class="s">${t(cap(u.role))}${u.active ? '' : ' · ' + t('Blocked')}</div></div>
    <button class="btn ghost sm" data-e="${u.id}" style="flex:0 0 auto">${t('Edit')}</button></div>`).join('')}</div></div>
    <div class="card" id="form"><h3>${t('Add staff')}</h3>
    <label>${t('Name')}</label><input id="un"><label>${t('PIN (4 to 8 digits)')}</label><input id="up" inputmode="numeric" maxlength="8">
    <label>${t('Role')}</label><select id="ur"><option value="staff">${t('Staff')}</option><option value="owner">${t('Owner')}</option></select>
    <button class="btn full" id="add">${t('Add')}</button><div class="err" id="err"></div></div>`;
  $('#add').onclick = async () => {
    try { await api('/api/users', { method: 'POST', body: { name: val('un'), pin: val('up'), role: val('ur') } }); toast(t('Saved')); render(); } catch (e) { $('#err').textContent = e.message; }
  };
  $$('[data-e]').forEach(b => b.onclick = () => {
    const u = users.find(x => x.id == b.dataset.e);
    $('#form').innerHTML = `<h3>${t('Edit')} ${esc(u.name)}</h3><label>${t('Name')}</label><input id="un" value="${esc(u.name)}">
      <label>${t('New PIN (leave empty to keep)')}</label><input id="up" inputmode="numeric" maxlength="8">
      <label>${t('Role')}</label><select id="ur"><option value="staff" ${u.role === 'staff' ? 'selected' : ''}>${t('Staff')}</option><option value="owner" ${u.role === 'owner' ? 'selected' : ''}>${t('Owner')}</option></select>
      <label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="ua" style="width:auto" ${u.active ? 'checked' : ''}> ${t('Can log in')}</label>
      <button class="btn full" id="sv">${t('Save')}</button><div class="err" id="err"></div>`;
    $('#sv').onclick = async () => {
      try { await api('/api/users/' + u.id, { method: 'PUT', body: { name: val('un'), pin: val('up') || null, role: val('ur'), active: $('#ua').checked } }); toast(t('Saved')); render(); } catch (e) { $('#err').textContent = e.message; }
    };
  });
}, '#/more');

render();
