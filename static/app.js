/* Stiker Studio Frontend */
let STATE = null;
let lpView = 'sim';
let lpMode = 'rapi';
let lpItems = [];
let lpSel = null; // uid of placed sticker
let lpScale = 1;
let HIST = { sim: { u: [], r: [] }, photo: { u: [], r: [] } };
let calibMode = null; // null | 'lid' | 'excl'
let calibPts = [];
let editingId = null;

const $ = id => document.getElementById(id);

function toast(msg, ms = 3200) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('on');
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove('on'), ms);
}

function closeModal(id) { $(id).classList.remove('on'); }

function switchTab(tab) {
  document.querySelectorAll('nav.main-tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
  document.querySelectorAll('.pane').forEach(p => p.classList.toggle('on', p.id === 'tab-' + tab));
  if (tab === 'laptop') { setTimeout(fitStage, 30); renderPalette(); drawStage(); }
  if (tab === 'sheet') { renderSheetList(); }
}

document.querySelectorAll('nav.main-tabs button').forEach(b => b.onclick = () => switchTab(b.dataset.tab));

async function api(url, opts = {}) {
  const r = await fetch(url, opts);
  const d = await r.json();
  if (!r.ok || d.error) throw new Error(d.error || 'Terjadi kesalahan');
  return d;
}

async function init() {
  STATE = await api('/api/state');
  updateAiBadge();
  populateLaptopPresets();
  renderStickers();
  renderSheetList();
  loadView('sim');
}

function updateAiBadge() {
  const b = $('btn-models');
  const installed = STATE.models.filter(m => m.installed).length;
  if (STATE.ai_available) {
    b.className = 'ai-pill ok';
    b.textContent = `🤖 AI Siap (${installed}/${STATE.models.length} model)`;
  } else {
    b.className = 'ai-pill no';
    b.textContent = '⚠ Mode Tanpa AI (Klik panduan)';
  }
}

/* ==================== TAB 1: STICKERS & ENHANCE ==================== */

const PRESET_MAP = {
  ready: { bg: 'ready', scale: 'none' },
  fast: { bg: 'color', scale: 'sharpen' },
  ai: { bg: 'bg-birefnet-lite', scale: 'up-ultrasharp-x4' },
};

document.querySelectorAll('#up-presets button').forEach(b => {
  b.onclick = () => {
    document.querySelectorAll('#up-presets button').forEach(x => x.classList.remove('on'));
    b.classList.add('on');
    const p = PRESET_MAP[b.dataset.p];
    $('up-bg').value = p.bg;
    $('up-scale').value = p.scale;
  };
});

const dz = $('dropzone'), fi = $('file-input');
dz.onclick = () => fi.click();
dz.ondragover = e => { e.preventDefault(); dz.classList.add('drag'); };
dz.ondragleave = () => dz.classList.remove('drag');
dz.ondrop = e => { e.preventDefault(); dz.classList.remove('drag'); handleFiles(e.dataTransfer.files); };
fi.onchange = () => { handleFiles(fi.files); fi.value = ''; };

function fileToDataUrl(file) {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result);
    r.onerror = rej;
    r.readAsDataURL(file);
  });
}

async function handleFiles(files) {
  const list = [...files].filter(f => f.type.startsWith('image/'));
  if (!list.length) return;
  const bg_mode = $('up-bg').value;
  const upscale_mode = $('up-scale').value;
  const cm = parseFloat($('up-cm').value) || 6.5;
  const outline_mm = parseFloat($('up-outline').value) || 2.2;

  for (let i = 0; i < list.length; i++) {
    const f = list[i];
    toast(`Memproses (${i + 1}/${list.length}): ${f.name}…`, 30000);
    try {
      const image = await fileToDataUrl(f);
      const d = await api('/api/stickers/upload', {
        method: 'POST',
        body: JSON.stringify({ filename: f.name, image, bg_mode, upscale_mode, cm, outline_mm }),
      });
      STATE.stickers.push(d.sticker);
      STATE.models = d.models;
      updateAiBadge();
      renderStickers();
    } catch (err) {
      toast('Gagal: ' + err.message, 5000);
    }
  }
  toast(`Selesai memproses ${list.length} gambar!`);
}

function renderStickers() {
  $('st-count').textContent = STATE.stickers.length;
  const grid = $('sticker-grid');
  if (!STATE.stickers.length) {
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1">
      <h3>Belum ada stiker</h3>
      <p>Upload gambar stiker kamu di panel kiri — bisa gambar <b>siap pakai (PNG transparan)</b> atau gambar biasa yang mau <b>dihapus background &amp; diperbagus dengan AI</b>.</p>
    </div>`;
    return;
  }
  grid.innerHTML = '';
  for (const s of STATE.stickers) {
    const c = document.createElement('div');
    c.className = 'st-card';
    c.innerHTML = `
      <div class="st-thumb"><img src="/media/sticker/${s.id}.png?t=${s.updated}" loading="lazy"></div>
      <div class="st-name" title="${s.label}">${s.label}</div>
      <div class="st-meta"><span>${s.w}×${s.h} px</span><span>${s.cm} cm</span></div>
      <div class="st-actions">
        <button class="sm" data-act="edit">✨ Perbagus</button>
        <button class="sm danger" data-act="del">🗑</button>
      </div>`;
    c.querySelector('[data-act=edit]').onclick = () => openEditModal(s);
    c.querySelector('[data-act=del]').onclick = () => deleteSticker(s.id);
    grid.appendChild(c);
  }
}

async function deleteSticker(id) {
  await api('/api/stickers/' + id, { method: 'DELETE' });
  STATE.stickers = STATE.stickers.filter(s => s.id !== id);
  STATE.layouts.sim = STATE.layouts.sim.filter(i => i.id !== id);
  STATE.layouts.photo = STATE.layouts.photo.filter(i => i.id !== id);
  lpItems = lpItems.filter(i => i.id !== id);
  renderStickers();
  toast('Stiker dihapus');
}

function openEditModal(s) {
  editingId = s.id;
  $('ed-orig').src = `/media/original/${s.id}.png?t=${s.updated}`;
  $('ed-orig-sz').textContent = `Asli (${s.orig_w}×${s.orig_h} px)`;
  $('ed-proc').src = `/media/sticker/${s.id}.png?t=${s.updated}`;
  $('ed-proc-sz').textContent = `Hasil (${s.w}×${s.h} px)`;
  $('ed-label').value = s.label;
  $('ed-bg').value = s.bg_mode || 'auto';
  $('ed-scale').value = s.upscale_mode || 'none';
  $('ed-cm').value = s.cm || 6.5;
  $('ed-outline').value = s.outline_mm ?? 2.2;
  $('modal-edit').classList.add('on');
}

$('ed-run').onclick = async () => {
  if (!editingId) return;
  const b = $('ed-run');
  b.disabled = true; b.textContent = 'Memproses…';
  try {
    const d = await api(`/api/stickers/${editingId}/reprocess`, {
      method: 'POST',
      body: JSON.stringify({
        label: $('ed-label').value,
        bg_mode: $('ed-bg').value,
        upscale_mode: $('ed-scale').value,
        cm: parseFloat($('ed-cm').value) || 6.5,
        outline_mm: parseFloat($('ed-outline').value) || 2.2,
      }),
    });
    const idx = STATE.stickers.findIndex(x => x.id === editingId);
    if (idx >= 0) STATE.stickers[idx] = d.sticker;
    STATE.models = d.models;
    updateAiBadge();
    renderStickers();
    openEditModal(d.sticker);
    toast('Stiker berhasil diperbarui!');
  } catch (err) {
    toast('Gagal: ' + err.message, 5000);
  } finally {
    b.disabled = false; b.textContent = '✨ Proses & Perbarui';
  }
};

/* ==================== MODELS MODAL ==================== */

$('btn-models').onclick = () => {
  renderModelsModal();
  $('modal-models').classList.add('on');
};

function renderModelsModal() {
  $('ai-status-text').innerHTML = STATE.ai_available
    ? 'ONNX Runtime terdeteksi! Model akan diunduh otomatis saat pertama digunakan, atau kamu bisa unduh di sini terlebih dahulu.'
    : '<b>onnxruntime belum terpasang.</b> Kamu tetap bisa pakai mode <b>Siap Pakai</b> &amp; <b>Cepat (OpenCV)</b>. Untuk mengaktifkan AI Upscale &amp; Hapus Background, jalankan: <code>pip install onnxruntime</code> (atau <code>onnxruntime-directml</code> di Windows GPU) lalu restart server.';
  const box = $('models-list');
  box.innerHTML = '';
  for (const m of STATE.models) {
    const row = document.createElement('div');
    row.className = 'model-row';
    row.innerHTML = `
      <div>
        <b>${m.name}</b> <small>${m.description} (${m.size_mb} MB · ${m.license})</small>
      </div>
      <div>
        ${m.installed
          ? '<span style="color:#7ee2ab;font-size:12.5px;font-weight:600">✓ Terpasang</span>'
          : `<button class="sm pri" ${!STATE.ai_available ? 'disabled' : ''}>⬇ Unduh</button>`}
      </div>`;
    const btn = row.querySelector('button');
    if (btn) {
      btn.onclick = async () => {
        btn.disabled = true; btn.textContent = 'Mengunduh…';
        try {
          const d = await api('/api/models/download', { method: 'POST', body: JSON.stringify({ model_id: m.id }) });
          STATE.models = d.models;
          updateAiBadge();
          renderModelsModal();
          toast(`Model ${m.name} siap dipakai!`);
        } catch (err) {
          toast('Gagal unduh: ' + err.message, 5000);
          btn.disabled = false; btn.textContent = '⬇ Unduh';
        }
      };
    }
    box.appendChild(row);
  }
}

/* ==================== TAB 2: LAPTOP PREVIEW ==================== */

function populateLaptopPresets() {
  const sel = $('sim-preset');
  sel.innerHTML = '';
  for (const [k, v] of Object.entries(STATE.laptop_presets)) {
    const o = document.createElement('option');
    o.value = k; o.textContent = `${v.name} (${v.width_cm}×${v.height_cm} cm)`;
    sel.appendChild(o);
  }
  syncSimInputs();
}

function syncSimInputs() {
  const c = STATE.sim_config;
  $('sim-preset').value = c.preset || 'hp14s';
  $('sim-w').value = c.width_cm;
  $('sim-h').value = c.height_cm;
  $('sim-color').value = c.color || '#c8ccd2';
  $('sim-finish').value = c.finish || 'brushed';
  $('sim-logo-style').value = c.logo_style || 'circle';
  $('sim-logo-text').value = c.logo_text || '';
}

$('sim-preset').onchange = async () => {
  const d = await api('/api/laptop/sim', {
    method: 'POST',
    body: JSON.stringify({ preset: $('sim-preset').value, apply_preset: true }),
  });
  STATE.sim_config = d.sim_config;
  STATE.sim_meta = d.sim_meta;
  syncSimInputs();
  loadView('sim');
};

$('sim-apply').onclick = async () => {
  const d = await api('/api/laptop/sim', {
    method: 'POST',
    body: JSON.stringify({
      preset: $('sim-preset').value,
      width_cm: parseFloat($('sim-w').value) || 32.4,
      height_cm: parseFloat($('sim-h').value) || 22.5,
      color: $('sim-color').value,
      finish: $('sim-finish').value,
      logo_style: $('sim-logo-style').value,
      logo_text: $('sim-logo-text').value,
    }),
  });
  STATE.sim_config = d.sim_config;
  STATE.sim_meta = d.sim_meta;
  loadView('sim');
  toast('Simulasi laptop diperbarui!');
};

// Photo laptop upload & calibration
$('photo-upload-btn').onclick = () => $('photo-input').click();
$('photo-input').onchange = async () => {
  const f = $('photo-input').files[0];
  if (!f) return;
  $('photo-input').value = '';
  toast('Mengupload foto laptop…');
  const image = await fileToDataUrl(f);
  const d = await api('/api/laptop/photo', {
    method: 'POST',
    body: JSON.stringify({ image, rotate: 0, lid_width_cm: parseFloat($('photo-wcm').value) || 32.4 }),
  });
  STATE.photo_meta = d.photo_meta;
  STATE.has_photo = true;
  loadView('photo');
  toast('Foto laptop siap! Tandai 4 sudut tutup laptop agar skala cm akurat.');
};

async function rotatePhoto(delta) {
  if (!STATE.has_photo) return toast('Upload foto laptop terlebih dahulu.');
  const rot = (((STATE.photo_meta?.rotate || 0) + delta) % 360 + 360) % 360;
  const d = await api('/api/laptop/photo', {
    method: 'POST',
    body: JSON.stringify({ rotate: rot, lid_width_cm: parseFloat($('photo-wcm').value) || 32.4 }),
  });
  STATE.photo_meta = d.photo_meta;
  loadView('photo');
}
$('photo-rot-l').onclick = () => rotatePhoto(-90);
$('photo-rot-r').onclick = () => rotatePhoto(90);

$('calib-lid-btn').onclick = () => {
  if (!STATE.has_photo) return toast('Upload foto laptop dulu.');
  calibMode = 'lid'; calibPts = [];
  $('calib-hint').textContent = 'Klik 4 sudut tutup laptop di foto (Kiri-Atas → Kanan-Atas → Kanan-Bawah → Kiri-Bawah).';
  drawCalibOverlay();
};
$('calib-excl-btn').onclick = () => {
  if (!STATE.has_photo) return toast('Upload foto laptop dulu.');
  calibMode = 'excl'; calibPts = [];
  $('calib-hint').textContent = 'Klik tengah logo / stiker lama di foto untuk menandai area larangan (radius 2.2 cm).';
  drawCalibOverlay();
};
$('calib-clear-excl').onclick = () => {
  if (!STATE.photo_meta) return;
  STATE.photo_meta.exclusions = [];
  drawCalibOverlay();
  toast('Area larangan dibersihkan (klik Simpan Kalibrasi).');
};
$('photo-apply').onclick = async () => {
  if (!STATE.photo_meta) return;
  calibMode = null;
  const d = await api('/api/laptop/photo/calibrate', {
    method: 'POST',
    body: JSON.stringify({
      lid_poly: STATE.photo_meta.lid_poly,
      lid_width_cm: parseFloat($('photo-wcm').value) || 32.4,
      exclusions: STATE.photo_meta.exclusions || [],
      brightness: parseFloat($('photo-bright').value) || 0.88,
    }),
  });
  STATE.photo_meta = d.photo_meta;
  drawCalibOverlay();
  drawStage();
  toast('Kalibrasi foto tersimpan!');
};

function currentMeta() {
  return lpView === 'sim' ? STATE.sim_meta : STATE.photo_meta;
}

function loadView(v) {
  if (STATE && lpItems) STATE.layouts[lpView] = lpItems;
  lpView = v;
  lpSel = null;
  calibMode = null;
  document.querySelectorAll('#lp-view-seg button').forEach(b => b.classList.toggle('on', b.dataset.v === v));
  $('cfg-sim').style.display = v === 'sim' ? 'block' : 'none';
  $('cfg-photo').style.display = v === 'photo' ? 'block' : 'none';

  lpItems = (STATE.layouts[v] || []).map(x => ({ ...x, uid: x.uid || (x.id + '_' + Math.random().toString(36).slice(2, 7)) }));
  const meta = currentMeta();
  const bg = $('lp-bg');
  if (v === 'photo' && !STATE.has_photo) {
    bg.removeAttribute('src');
    $('stage').style.width = '800px'; $('stage').style.height = '500px';
    lpMsg('Belum ada foto laptop. Klik <b>📷 Upload Foto Laptop</b> di panel kiri untuk memasukkan foto laptop aslimu!');
    renderPalette(); drawStage(); return;
  }
  lpMsg('');
  if (v === 'photo' && meta) {
    $('photo-wcm').value = meta.lid_width_cm || 32.4;
    $('photo-bright').value = meta.brightness || 0.88;
  }
  bg.src = `/media/laptop/bg_${v}.jpg?t=${Date.now()}`;
  $('stage').style.width = meta.W + 'px';
  $('stage').style.height = meta.H + 'px';
  fitStage();
  renderPalette();
  drawStage();
  drawCalibOverlay();
}

document.querySelectorAll('#lp-view-seg button').forEach(b => b.onclick = () => loadView(b.dataset.v));
document.querySelectorAll('#lp-mode-seg button').forEach(b => b.onclick = () => {
  lpMode = b.dataset.m;
  document.querySelectorAll('#lp-mode-seg button').forEach(x => x.classList.toggle('on', x === b));
});

function fitStage() {
  const meta = currentMeta();
  if (!meta) return;
  const box = $('stageBox'), st = $('stage');
  lpScale = Math.min((box.clientWidth - 20) / meta.W, (box.clientHeight - 20) / meta.H);
  if (lpScale <= 0) lpScale = 0.5;
  st.style.transform = `scale(${lpScale})`;
  st.style.left = (box.clientWidth - meta.W * lpScale) / 2 + 'px';
  st.style.top = (box.clientHeight - meta.H * lpScale) / 2 + 'px';
}
window.onresize = fitStage;

function lpMsg(html, warn = false) {
  const el = $('lp-msg');
  el.innerHTML = html;
  el.className = warn ? 'warn' : '';
  el.style.display = html ? 'block' : 'none';
}

function renderPalette() {
  const g = $('lp-palette-grid');
  if (!STATE.stickers.length) {
    g.innerHTML = '<div style="grid-column:1/-1;color:var(--muted);font-size:12.5px">Upload stiker dulu di Tab 1.</div>';
    return;
  }
  const used = new Set(lpItems.map(i => i.id));
  g.innerHTML = '';
  for (const s of STATE.stickers) {
    const d = document.createElement('div');
    d.className = 'pal-item' + (used.has(s.id) ? ' used' : '');
    d.innerHTML = `<img src="/media/sticker/${s.id}.png?t=${s.updated}" loading="lazy"><span>${s.label} (${s.cm}cm)</span>`;
    d.onclick = () => addStickerToLaptop(s);
    g.appendChild(d);
  }
}

function snapHist() {
  const h = HIST[lpView];
  h.u.push(JSON.stringify(lpItems));
  if (h.u.length > 40) h.u.shift();
  h.r = [];
}

let saveTimer = null;
function scheduleLayoutSave() {
  STATE.layouts[lpView] = lpItems;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    api('/api/laptop/layout', { method: 'POST', body: JSON.stringify({ view: lpView, items: lpItems }) }).catch(() => {});
  }, 600);
}

function drawStage() {
  const st = $('stage');
  st.querySelectorAll('img.st').forEach(e => e.remove());
  const meta = currentMeta();
  if (!meta) return;
  const pxcm = meta.px_per_cm;
  const byId = Object.fromEntries(STATE.stickers.map(s => [s.id, s]));

  for (const it of lpItems) {
    const s = byId[it.id];
    if (!s) continue;
    const im = document.createElement('img');
    im.className = 'st' + (it.uid === lpSel ? ' sel' : '');
    im.src = `/media/sticker/${s.id}.png?t=${s.updated}`;
    const target = it.cm * pxcm;
    const k = target / Math.max(s.w, s.h);
    const w = s.w * k, h = s.h * k;
    im.style.width = w + 'px';
    im.style.height = h + 'px';
    im.style.left = (it.cx - w / 2) + 'px';
    im.style.top = (it.cy - h / 2) + 'px';
    im.style.transform = `rotate(${it.rot}deg)`;
    st.appendChild(im);
  }

  const selItem = lpItems.find(i => i.uid === lpSel);
  for (const id of ['lp-rl', 'lp-rr', 'lp-sminus', 'lp-splus', 'lp-up', 'lp-down', 'lp-del']) $(id).disabled = !selItem;
  $('lp-undo').disabled = !HIST[lpView].u.length;
  $('lp-redo').disabled = !HIST[lpView].r.length;
  $('lp-status').textContent = selItem
    ? `${byId[selItem.id]?.label} · ${selItem.cm.toFixed(1)} cm · putar ${Math.round(selItem.rot)}°`
    : `${lpItems.length} stiker di laptop · seret untuk geser, scroll untuk putar`;
}

function drawCalibOverlay() {
  const svg = $('calibSvg');
  svg.innerHTML = '';
  if (lpView !== 'photo' || !STATE.photo_meta) return;
  const m = STATE.photo_meta;
  if (!calibMode && !calibPts.length) return;
  svg.setAttribute('viewBox', `0 0 ${m.W} ${m.H}`);
  const poly = calibMode === 'lid' && calibPts.length ? calibPts : m.lid_poly;
  if (poly && poly.length >= 2) {
    const pts = poly.map(p => p.join(',')).join(' ');
    svg.innerHTML += `<polygon points="${pts}" fill="rgba(79,124,255,0.12)" stroke="#4f7cff" stroke-width="4" stroke-dasharray="12,8"/>`;
    for (const [x, y] of poly) {
      svg.innerHTML += `<circle cx="${x}" cy="${y}" r="10" fill="#4f7cff" stroke="#fff" stroke-width="3"/>`;
    }
  }
  for (const ex of (m.exclusions || [])) {
    if (ex.type === 'circle') {
      svg.innerHTML += `<circle cx="${ex.cx}" cy="${ex.cy}" r="${ex.r}" fill="rgba(217,75,75,0.22)" stroke="#ff6b6b" stroke-width="4"/>`;
    }
  }
}

async function addStickerToLaptop(s) {
  const meta = currentMeta();
  if (!meta) return toast('Siapkan tampilan laptop terlebih dahulu.');
  const rot = Math.round(Math.random() * 16 - 8);
  const uid = s.id + '_' + Math.random().toString(36).slice(2, 7);
  try {
    const req = [...lpItems.map(i => ({ ...i, fixed: true })), { id: s.id, uid, cm: s.cm, rot }];
    const d = await api('/api/laptop/arrange', { method: 'POST', body: JSON.stringify({ view: lpView, mode: lpMode, items: req }) });
    const placed = d.items.find(i => i.uid === uid);
    snapHist();
    if (placed && !placed.fail) {
      lpItems.push({ id: s.id, uid, cm: s.cm, rot: placed.rot, cx: placed.cx, cy: placed.cy });
    } else {
      lpItems.push({ id: s.id, uid, cm: s.cm, rot, cx: meta.W / 2, cy: meta.H / 2 });
      toast('Area penuh — stiker ditaruh di tengah, silakan geser manual.');
    }
    lpSel = uid;
    scheduleLayoutSave(); renderPalette(); drawStage();
  } catch (err) {
    toast('Gagal: ' + err.message);
  }
}

$('lp-auto').onclick = async () => {
  if (!lpItems.length) return;
  toast('Menyusun stiker otomatis…');
  const d = await api('/api/laptop/arrange', {
    method: 'POST',
    body: JSON.stringify({ view: lpView, mode: lpMode, items: lpItems.map(i => ({ ...i, fixed: false })) }),
  });
  snapHist();
  lpItems = d.items.filter(i => !i.fail);
  const failed = d.items.length - lpItems.length;
  scheduleLayoutSave(); renderPalette(); drawStage();
  toast(failed ? `Disusun! (${failed} stiker tidak muat)` : 'Semua stiker berhasil disusun!');
};

$('lp-rand').onclick = async () => {
  if (!STATE.stickers.length) return toast('Upload stiker dulu di Tab 1.');
  const shuffled = [...STATE.stickers].sort(() => Math.random() - .5).slice(0, 14);
  const req = shuffled.map(s => ({
    id: s.id, uid: s.id + '_' + Math.random().toString(36).slice(2, 7),
    cm: s.cm, rot: Math.round(Math.random() * 20 - 10),
  }));
  toast('Mengisi laptop secara acak…');
  const d = await api('/api/laptop/arrange', { method: 'POST', body: JSON.stringify({ view: lpView, mode: lpMode, items: req }) });
  snapHist();
  lpItems = d.items.filter(i => !i.fail);
  scheduleLayoutSave(); renderPalette(); drawStage();
  toast(`Diisi ${lpItems.length} stiker!`);
};

$('lp-clear').onclick = () => {
  if (!lpItems.length) return;
  snapHist(); lpItems = []; lpSel = null; scheduleLayoutSave(); renderPalette(); drawStage();
};

$('lp-undo').onclick = () => {
  const h = HIST[lpView]; if (!h.u.length) return;
  h.r.push(JSON.stringify(lpItems)); lpItems = JSON.parse(h.u.pop());
  lpSel = null; scheduleLayoutSave(); renderPalette(); drawStage();
};
$('lp-redo').onclick = () => {
  const h = HIST[lpView]; if (!h.r.length) return;
  h.u.push(JSON.stringify(lpItems)); lpItems = JSON.parse(h.r.pop());
  lpSel = null; scheduleLayoutSave(); renderPalette(); drawStage();
};

function modSel(fn) {
  const it = lpItems.find(i => i.uid === lpSel); if (!it) return;
  snapHist(); fn(it); scheduleLayoutSave(); drawStage();
}
$('lp-rl').onclick = () => modSel(it => it.rot = (it.rot - 15) % 360);
$('lp-rr').onclick = () => modSel(it => it.rot = (it.rot + 15) % 360);
$('lp-sminus').onclick = () => modSel(it => it.cm = Math.max(1.5, +(it.cm - 0.5).toFixed(1)));
$('lp-splus').onclick = () => modSel(it => it.cm = Math.min(25, +(it.cm + 0.5).toFixed(1)));
$('lp-up').onclick = () => {
  const j = lpItems.findIndex(i => i.uid === lpSel);
  if (j < 0 || j === lpItems.length - 1) return;
  snapHist(); const [x] = lpItems.splice(j, 1); lpItems.splice(j + 1, 0, x); scheduleLayoutSave(); drawStage();
};
$('lp-down').onclick = () => {
  const j = lpItems.findIndex(i => i.uid === lpSel);
  if (j <= 0) return;
  snapHist(); const [x] = lpItems.splice(j, 1); lpItems.splice(j - 1, 0, x); scheduleLayoutSave(); drawStage();
};
$('lp-del').onclick = () => {
  if (!lpSel) return;
  snapHist(); lpItems = lpItems.filter(i => i.uid !== lpSel); lpSel = null; scheduleLayoutSave(); renderPalette(); drawStage();
};

$('lp-save').onclick = async () => {
  const b = $('lp-save'); b.disabled = true; b.textContent = 'Merender…';
  try {
    const d = await api('/api/laptop/save', { method: 'POST', body: JSON.stringify({ view: lpView, items: lpItems }) });
    lpMsg(`Preview tersimpan! <a href="${d.url}" target="_blank" style="color:#8eb0ff;font-weight:600">Buka gambar</a> · <a href="${d.url}" download="${d.file}" style="color:#7ee2ab;font-weight:600">⬇ Unduh JPG</a>`);
    toast('Preview laptop siap diunduh!');
  } catch (err) {
    toast('Gagal simpan: ' + err.message);
  } finally {
    b.disabled = false; b.textContent = '💾 Simpan & Unduh Preview';
  }
};

// Pointer drag & calibration on stage
function stagePt(e) {
  const r = $('stage').getBoundingClientRect();
  return [(e.clientX - r.left) / lpScale, (e.clientY - r.top) / lpScale];
}

function hitSticker(x, y) {
  const meta = currentMeta(); if (!meta) return -1;
  const byId = Object.fromEntries(STATE.stickers.map(s => [s.id, s]));
  for (let j = lpItems.length - 1; j >= 0; j--) {
    const it = lpItems[j], s = byId[it.id]; if (!s) continue;
    const k = (it.cm * meta.px_per_cm) / Math.max(s.w, s.h);
    const hw = s.w * k / 2, hh = s.h * k / 2;
    const a = -it.rot * Math.PI / 180;
    const dx = x - it.cx, dy = y - it.cy;
    const lx = dx * Math.cos(a) - dy * Math.sin(a);
    const ly = dx * Math.sin(a) + dy * Math.cos(a);
    if (Math.abs(lx) <= hw && Math.abs(ly) <= hh) return j;
  }
  return -1;
}

let dragState = null;
$('stage').addEventListener('pointerdown', e => {
  const [x, y] = stagePt(e);
  if (calibMode === 'lid') {
    calibPts.push([Math.round(x), Math.round(y)]);
    if (calibPts.length === 4) {
      STATE.photo_meta.lid_poly = calibPts;
      calibMode = null; calibPts = [];
      $('calib-hint').textContent = '4 sudut tutup sudah ditandai! Klik "Simpan Kalibrasi Foto" untuk mengunci.';
    }
    drawCalibOverlay();
    return;
  }
  if (calibMode === 'excl') {
    const r = Math.round(2.2 * (STATE.photo_meta.px_per_cm || 40));
    STATE.photo_meta.exclusions = STATE.photo_meta.exclusions || [];
    STATE.photo_meta.exclusions.push({ type: 'circle', cx: Math.round(x), cy: Math.round(y), r });
    drawCalibOverlay();
    return;
  }
  const j = hitSticker(x, y);
  if (j < 0) { lpSel = null; drawStage(); return; }
  const it = lpItems[j];
  lpSel = it.uid;
  dragState = { it, ox: x - it.cx, oy: y - it.cy, moved: false };
  $('stage').setPointerCapture(e.pointerId);
  drawStage();
});

$('stage').addEventListener('pointermove', e => {
  if (!dragState) return;
  const [x, y] = stagePt(e);
  if (!dragState.moved) { snapHist(); dragState.moved = true; }
  dragState.it.cx = x - dragState.ox;
  dragState.it.cy = y - dragState.oy;
  drawStage();
});

$('stage').addEventListener('pointerup', () => {
  if (dragState && dragState.moved) scheduleLayoutSave();
  dragState = null;
});

$('stage').addEventListener('wheel', e => {
  if (!lpSel) return;
  e.preventDefault();
  const d = (e.deltaY > 0 ? 1 : -1) * (e.shiftKey ? 1 : 5);
  modSel(it => it.rot = (it.rot + d) % 360);
}, { passive: false });

document.addEventListener('keydown', e => {
  if (!$('tab-laptop').classList.contains('on')) return;
  if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
  if ((e.ctrlKey || e.metaKey) && e.code === 'KeyZ') { e.preventDefault(); $('lp-undo').click(); }
  if ((e.ctrlKey || e.metaKey) && e.code === 'KeyY') { e.preventDefault(); $('lp-redo').click(); }
  if (!lpSel) return;
  if (e.key === 'Delete' || e.key === 'Backspace') $('lp-del').click();
  if (e.code === 'KeyR') modSel(it => it.rot += e.shiftKey ? 1 : 15);
  if (e.code === 'KeyE') modSel(it => it.rot -= e.shiftKey ? 1 : 15);
});

/* ==================== TAB 3: PRINT SHEET ==================== */

$('sh-preset').onchange = () => {
  const p = STATE.sheet_presets[$('sh-preset').value];
  if (p) { $('sh-w').value = p[0]; $('sh-h').value = p[1]; }
};

function renderSheetList() {
  const box = $('sheet-list');
  if (!STATE.stickers.length) {
    box.innerHTML = '<div style="color:var(--muted);font-size:12.5px">Upload stiker dulu di Tab 1.</div>';
    return;
  }
  box.innerHTML = '';
  for (const s of STATE.stickers) {
    const row = document.createElement('div');
    row.className = 'sh-row';
    row.innerHTML = `
      <img src="/media/sticker/${s.id}.png?t=${s.updated}">
      <div class="info"><b>${s.label}</b><small style="color:var(--muted)">${s.w}×${s.h} px</small></div>
      <label style="font-size:11px;color:var(--muted)">cm<input type="number" data-f="cm" value="${s.cm}" min="1.5" max="25" step="0.5"></label>
      <label style="font-size:11px;color:var(--muted)">qty<input type="number" data-f="qty" value="${s.qty ?? 1}" min="0" max="50" step="1"></label>`;
    row.querySelector('[data-f=cm]').onchange = e => s.cm = parseFloat(e.target.value) || 6;
    row.querySelector('[data-f=qty]').onchange = e => s.qty = parseInt(e.target.value) || 0;
    box.appendChild(row);
  }
}

$('sh-build').onclick = async () => {
  const items = STATE.stickers.filter(s => (s.qty ?? 1) > 0).map(s => ({ id: s.id, cm: s.cm, qty: s.qty ?? 1 }));
  if (!items.length) return toast('Pilih minimal 1 stiker (qty > 0).');
  const b = $('sh-build'); b.disabled = true; b.textContent = 'Menyusun lembar 300 DPI…';
  try {
    const d = await api('/api/sheet/build', {
      method: 'POST',
      body: JSON.stringify({
        items,
        sheet_w_mm: parseFloat($('sh-w').value) || 329,
        sheet_h_mm: parseFloat($('sh-h').value) || 483,
        margin_mm: parseFloat($('sh-margin').value) || 15,
        gap_mm: parseFloat($('sh-gap').value) || 3,
        outline_mm: parseFloat($('sh-outline').value) || 2.2,
      }),
    });
    const t = Date.now();
    let html = `<div style="background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:12px 14px;margin-bottom:12px">
      Masuk lembar: <b>${d.placed}</b> dari ${d.total} stiker.
      ${d.failed.length ? `<div style="color:#ff8f8f;margin-top:4px">⚠ Tidak muat: ${d.failed.join(', ')}</div>` : ''}
      ${d.lowres.length ? `<div style="color:#f5c76b;margin-top:4px">⚠ Resolusi agak rendah: ${d.lowres.map(x => x[0] + ' (' + x[1] + ' dpi)').join(', ')} — coba pakai Upscale AI di Tab 1.</div>` : ''}
    </div>
    <div class="dl-bar">
      <a class="btn pri" href="/media/output/${d.files.pdf}?t=${t}" download>⬇ PDF + CutContour (Siap Cetak)</a>
      <a class="btn" href="/media/output/${d.files.png}?t=${t}" download>⬇ PNG 300 DPI</a>
      <a class="btn" href="/media/output/${d.files.jpg}?t=${t}" download>⬇ JPG 300 DPI</a>
      <a class="btn" href="/media/output/${d.files.svg}?t=${t}" download>⬇ SVG Garis Potong</a>
    </div>
    <img class="sheet-pv" src="/media/output/${d.files.preview}?t=${t}" alt="Preview Lembar Cetak">`;
    $('sheet-result').innerHTML = html;
    toast('Lembar cetak 300 DPI berhasil dibuat!');
  } catch (err) {
    toast('Gagal: ' + err.message, 5000);
  } finally {
    b.disabled = false; b.textContent = '🖨️ Buat Lembar Cetak 300 DPI';
  }
};

init();
