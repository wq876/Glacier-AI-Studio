/* 工作台交互逻辑：地图 / 影像 / 框选 / 任务 / 轮询 / 图层 */
const $ = (id) => document.getElementById(id);

const state = {
  imagery: [],
  current: null,     // 当前影像 meta
  resultId: null,
  taskId: null,
  mode: 'full',      // full | rect | poly
  drawing: false,
  dragStart: null,
  bbox: null,
  polygon: null,     // GeoJSON Polygon（非矩形区域）
  polyPoints: [],
  regionCode: null,
  regionName: null,
  pendingRegionCode: null,
};
let runBusy = false;

// ---------------- 右侧步骤导航 ----------------
// 右侧只展示当前步骤属性，底部范围摘要与主操作始终保留。
let workbenchStep = 'scope';
const WORKBENCH_STEPS = ['scope', 'imagery', 'run', 'layers'];

function updateStepContext() {
  const context = $('stepContext');
  if (!context) return;
  let text = '先确定影像与范围';
  if (workbenchStep === 'imagery') {
    const w = typeof geeTimeWindow === 'function' ? geeTimeWindow() : null;
    text = w
      ? `${w.y0 === w.y1 ? w.y0 : `${w.y0}–${w.y1}`} 年 · ${w.months.length ? w.months.join('/') + ' 月' : 'DAY 180–300'}`
      : '设置卫星影像时相';
  } else if (workbenchStep === 'run') {
    const badge = $('taskBadge');
    text = badge && $('taskCard')?.style.display === 'block'
      ? `任务${badge.textContent || '进行中'}`
      : '等待提交解译任务';
  } else if (workbenchStep === 'layers') {
    text = '管理底图与分类叠加';
  } else if (state.current) {
    text = state.polygon ? '已画多边形'
      : state.bbox ? '已框选矩形'
      : (state.current.name || '已选择影像');
  } else if (state.regionName) {
    text = `${state.regionName} · 待选影像`;
  }
  context.textContent = text;
  const scoped = !!(state.current || state.bbox || state.polygon || state.regionName);
  const timed = $('geeList')?.textContent.trim().length > 0;
  document.querySelectorAll('.side-step-nav button[data-step]').forEach((button) => {
    const step = button.dataset.step;
    button.classList.toggle('done', (step === 'scope' && scoped)
      || (step === 'imagery' && timed)
      || (step === 'run' && $('statsCard')?.style.display === 'block'));
  });
}

function syncRunEmpty() {
  const empty = $('runEmpty');
  if (!empty) return;
  empty.hidden = $('taskCard')?.style.display === 'block'
    || $('statsCard')?.style.display === 'block'
    || $('historyBox')?.style.display === 'block';
}

function setWorkbenchStep(step) {
  if (!WORKBENCH_STEPS.includes(step)) return;
  workbenchStep = step;
  document.querySelectorAll('.side-step-nav button[data-step]').forEach((button) => {
    const active = button.dataset.step === step;
    button.classList.toggle('on', active);
    if (active) button.setAttribute('aria-current', 'step');
    else button.removeAttribute('aria-current');
  });
  document.querySelectorAll('[data-step-panel]').forEach((panel) => {
    panel.hidden = panel.dataset.stepPanel !== step;
  });
  const scroller = document.querySelector('.side-scroll');
  if (scroller) scroller.scrollTop = 0;
  syncRunEmpty();
  updateStepContext();
}

// ---------------- 地图 ----------------
const map = new maplibregl.Map({
  container: 'map',
  style: {
    version: 8,
    sources: {
      // ESRI World Imagery：真实全球卫星影像，免 key（实测可达）
      // 注意瓦片顺序是 {z}/{y}/{x}，不是 MapLibre 默认的 {z}/{x}/{y}
      global: {
        type: 'raster',
        tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'],
        tileSize: 256, maxzoom: 19,
      },
    },
    layers: [
      { id: 'bg', type: 'background', paint: { 'background-color': '#060a12' } },
      { id: 'global-layer', type: 'raster', source: 'global',
        paint: { 'raster-opacity': 0.85 } },
    ],
  },
  center: [87.6, 43.2],
  zoom: 3.2,
  attributionControl: false,
  maxZoom: 18,
});
map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-right');

// 地图加载指示器：底图/影像瓦片未就绪时显示转轮，避免用户误判为 bug
const mapLoading = document.getElementById('mapLoading');
let mapLoadTimer = null;
function showMapLoading() {
  if (!mapLoading) return;
  clearTimeout(mapLoadTimer);
  mapLoading.style.display = 'flex';
  mapLoading.classList.remove('hidden');
  // 兜底：15 秒后强制隐藏，避免瓦片失败导致永久转轮
  mapLoadTimer = setTimeout(hideMapLoading, 15000);
}
function hideMapLoading() {
  if (!mapLoading) return;
  clearTimeout(mapLoadTimer);
  mapLoading.classList.add('hidden');
  setTimeout(() => { if (mapLoading.classList.contains('hidden')) mapLoading.style.display = 'none'; }, 350);
}
showMapLoading();
map.on('idle', hideMapLoading);  // 所有瓦片加载完成
// 影像切换时重新触发（source 数据加载期间）
function onImageryLoading() {
  if (!map.getSource('img')) return;
  showMapLoading();
  const check = () => {
    if (map.isSourceLoaded('img')) { hideMapLoading(); map.off('sourcedata', check); }
  };
  map.on('sourcedata', check);
  setTimeout(() => map.off('sourcedata', check), 15000);
}

// 自写缩放控件
$('zoomIn').addEventListener('click', () => map.zoomIn({ duration: 220 }));
$('zoomOut').addEventListener('click', () => map.zoomOut({ duration: 220 }));

// 强制比例尺深色（绕过 maplibre 内联样式优先级）
map.on('load', () => {
  const sc = document.querySelector('.maplibregl-ctrl-scale');
  if (sc) {
    sc.style.background = 'rgba(10,18,32,0.85)';
    sc.style.border = '1px solid rgba(56,189,248,0.14)';
    sc.style.color = '#93a4bd';
    sc.style.fontSize = '10px';
  }
});

// 容器尺寸变化时重算画布（否则侧栏/窗口变化后地图不铺满）
const mapEl = document.getElementById('map');
if (window.ResizeObserver) {
  new ResizeObserver(() => map.resize()).observe(mapEl);
}
window.addEventListener('resize', () => map.resize());
setTimeout(() => map.resize(), 400);

// ---------------- 工具 ----------------
function toast(msg, isErr = false) {
  let t = document.querySelector('.toast');
  if (!t) { t = document.createElement('div'); t.className = 'toast'; document.body.appendChild(t); }
  t.textContent = msg;
  t.classList.toggle('err', isErr);
  t.classList.add('show');
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove('show'), 3800);
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = j.detail || msg; } catch (e) {}
    throw new Error(msg);
  }
  return r.json();
}

// ---------------- 影像 ----------------
async function loadImagery(selectId) {
  const sel = $('imagerySelect');
  try {
    state.imagery = await api('/api/imagery');
  } catch (e) {
    sel.innerHTML = '<option value="">加载失败</option>';
    toast('影像列表加载失败: ' + e.message, true);
    return;
  }
  if (!state.imagery.length) {
    sel.innerHTML = '<option value="">暂无影像，请上传</option>';
    return;
  }
  sel.innerHTML = '<option value="">— 从地图框选，或选择已有影像 —</option>'
    + state.imagery.map((m) =>
        `<option value="${m.id}">#${m.id} ${esc(m.name)}`
        + ` ${m.result_count ? '· 已有成果' : ''}</option>`).join('');
  // 入口默认不锁死任何影像：用户先在全球影像上浏览/框选，或主动从下拉选本地影像
  const target = selectId || null;
  sel.value = '';
  if (target) {
    await selectImagery(target);
  } else {
    state.current = null;
    state.resultId = null;
    $('btnRun').disabled = true;
    $('statsCard').style.display = 'none';
    $('taskCard').style.display = 'none';
    $('imgMeta').className = 'tiny muted';
    $('imgMeta').textContent = '未选择影像 · 可框选区域获取 GEE 影像，或从上方下拉选择本地影像';
    if (map.getLayer('img-layer')) map.setLayoutProperty('img-layer', 'visibility', 'none');
    if (map.getLayer('cls-layer')) map.setLayoutProperty('cls-layer', 'visibility', 'none');
    updateSideDock();
  }
}

// 切换影像的请求序号：连续切换时丢弃过期响应，避免旧影像的成果/视图覆盖新影像
let selectSeq = 0;

// 重置解译范围（切换影像时旧影像的框选/多边形/行政区必须清掉，
// 否则会把 A 的范围提交到 B 影像上，得到空区域或只解译一小角）
function resetSpatialSelection() {
  state.bbox = null;
  state.polygon = null;
  state.regionCode = null;
  state.regionName = null;
  state.pendingRegionCode = null;
  state.polyPoints = [];
  resetRegionHierarchy();
  try { clearRegion(); clearDraw(); } catch (e) {}
  $('bboxInfo').style.display = 'none';
  $('regionPicked').style.display = 'none';
  $('regionInput').value = '';
  { const g = document.getElementById('btnBboxGee');
    if (g) { g.disabled = true; g.textContent = '先框选区域后可取图解译'; } }
  try { $('historyBox').style.display = 'none'; } catch (e) {}
  try { renderPolyPreview(false); } catch (e) {}
  setMode('full');
  updateSideDock();
}

// 切换影像时只保留完整落在新影像范围内的框选/多边形。
// 部分越界不能在界面上假装仍是原选区；后端虽会裁切，但面积与范围会与用户看到的不一致。
function keepSpatialSelectionIfCovered(meta) {
  const nb = meta && meta.bounds;           // [minx,miny,maxx,maxy]
  const sel = state.polygon || state.bbox;
  if (!nb || !sel) return;
  const b = state.bbox || [
    Math.min(...state.polygon.coordinates[0].map(p => p[0])),
    Math.min(...state.polygon.coordinates[0].map(p => p[1])),
    Math.max(...state.polygon.coordinates[0].map(p => p[0])),
    Math.max(...state.polygon.coordinates[0].map(p => p[1])),
  ];
  const eps = 1e-9;
  const contained = b[0] >= nb[0] - eps && b[1] >= nb[1] - eps &&
                    b[2] <= nb[2] + eps && b[3] <= nb[3] + eps;
  if (!contained) {
    resetSpatialSelection();
    toast('已选区域超出该影像范围，已清除框选，请在影像内重新绘制', true);
    return;
  }
  // 完整位于影像内：保留多边形/框选，同步刷新提示（尺寸依赖影像分辨率）
  if (!$('bboxInfo')) return;
  $('bboxInfo').style.display = 'block';
  try { updateBboxInfo(state.bbox); } catch (e) {}
  if (state.polygon) renderPolyPreview(true);
}

async function selectImagery(id) {
  if (!id) return;
  const mySeq = ++selectSeq;
  // 切影像即放弃旧影像的任务展示，并停掉它的轮询（否则旧任务进度会写在新影像上）
  if (state.taskId && state.taskId !== null) stopPoll(state.taskId);
  state.taskId = null;
  runBusy = false;

  let meta;
  try {
    meta = await api(`/api/imagery/${id}/meta`);
  } catch (e) {
    // 影像文件缺失/损坏：清空状态并禁用解译，避免"下拉是 B 但实际提交 A"
    if (mySeq !== selectSeq) return;
    state.current = null;
    $('btnRun').disabled = true;
    $('imgMeta').className = 'tiny';
    $('imgMeta').innerHTML = `<span style="color:var(--err)">影像不可用：${esc(e.message)}</span>`;
    $('taskCard').style.display = 'none';
    $('statsCard').style.display = 'none';
    state.resultId = null;
    return;
  }
  if (mySeq !== selectSeq) return;      // 已有更新的切换请求，丢弃本次
  state.current = meta;
  // 先画区域再选影像：保留仍覆盖的框选/多边形；不重叠才清掉
  keepSpatialSelectionIfCovered(meta);
  $('btnRun').disabled = false;
  updateSideDock();
  $('imgMeta').className = 'tiny muted';
  $('imgMeta').innerHTML =
    `影像 ${meta.width}×${meta.height} · 覆盖范围 <span class="mono">`
    + `${meta.bounds.map(v => v.toFixed(3)).join(', ')}</span>`;

  // raster source
  if (map.getLayer('cls-layer')) map.removeLayer('cls-layer');
  if (map.getSource('cls')) map.removeSource('cls');
  if (map.getLayer('img-layer')) map.removeLayer('img-layer');
  if (map.getSource('img')) map.removeSource('img');
  map.addSource('img', {
    type: 'raster',
    tiles: [`/tiles/imagery/${id}/{z}/{x}/{y}.png`],
    tileSize: 256, minzoom: 0, maxzoom: 18,
  });
  map.addLayer({ id: 'img-layer', type: 'raster', source: 'img', paint: { 'raster-opacity': 1 } });
  // 选中本地影像后隐藏全球底图（瓦片叠加会互相遮挡）
  if (map.getLayer('global-layer')) map.setLayoutProperty('global-layer', 'visibility', 'none');
  if ($('btnGlobalBase')) $('btnGlobalBase').checked = false;
  onImageryLoading();

  const [w, s, e, n] = meta.bounds;
  map.resize();
  map.fitBounds([[w, s], [e, n]], { padding: 60, duration: 700 });
  $('mapHint').style.display = 'none';

  // 不自动叠加历史成果：打开工作台时应是"干净的影像 + 可勾画"，
  // 只有用户主动点「叠加显示」或本次推理完成后，才把分类结果盖到地图上。
  // 必须排除 type=change：变化任务的成果只有变化指标，没有单期面积。
  try {
    const tasks = await api('/api/tasks');
    if (mySeq !== selectSeq) return;
    const t = tasks.find(x => x.imagery_id === Number(id) && x.status === 'succeeded'
                              && x.type !== 'change');
    if (t) {
      $('historyTid').textContent = `任务 #${t.id}`;
      $('btnLoadHistory').dataset.tid = t.id;
      $('historyBox').style.display = 'block';
    } else {
      $('historyBox').style.display = 'none';
    }
    $('taskCard').style.display = 'none';
    $('statsCard').style.display = 'none';
    state.resultId = null;
  } catch (err) {
    // 失败时必须清空上一影像遗留的状态，避免统计卡显示错误数据
    $('taskCard').style.display = 'none';
    $('statsCard').style.display = 'none';
    $('historyBox').style.display = 'none';
    state.resultId = null;
  }

  // 若已选行政区，选完影像后重算交集（不重复飞行）
  // 注意：resetSpatialSelection 已清空 regionCode，这里不会再触发；
  // 保留判断以兼容"仅重算交集"的调用路径
  const regionToReapply = state.pendingRegionCode || state.regionCode;
  if (regionToReapply && mySeq === selectSeq) {
    state.pendingRegionCode = null;
    try { await pickRegion(regionToReapply, true); } catch (e) {}
  }
}

// 上传
$('dropzone').addEventListener('click', () => $('fileInput').click());
$('dropzone').addEventListener('dragover', (e) => { e.preventDefault(); $('dropzone').classList.add('drag'); });
$('dropzone').addEventListener('dragleave', () => $('dropzone').classList.remove('drag'));
$('dropzone').addEventListener('drop', (e) => {
  e.preventDefault(); $('dropzone').classList.remove('drag');
  if (e.dataTransfer.files.length) uploadFile(e.dataTransfer.files[0]);
});
$('fileInput').addEventListener('change', (e) => {
  if (e.target.files.length) uploadFile(e.target.files[0]);
  e.target.value = '';     // 重置，否则再次选同一文件不会触发 change
});

async function uploadFile(file) {
  const dz = $('dropzone');
  dz.querySelector('.t1').textContent = '上传中… ' + file.name;
  const fd = new FormData();
  fd.append('file', file);
  try {
    const info = await api('/api/imagery/upload', { method: 'POST', body: fd });
    toast(`上传成功：#${info.id} ${info.name}`);
    await loadImagery(info.id);
  } catch (e) {
    toast('上传失败: ' + e.message, true);
  } finally {
    dz.querySelector('.t1').textContent = '点击选择或拖拽文件';
  }
}

// ---------------- 框选 ----------------
// 旧的 btnFull / btnDraw 监听器已由「解译范围」统一管理，此处不再重复绑定

// ---------------- 解译范围：整幅 / 矩形 / 多边形 ----------------
function setMode(mode) {
  state.mode = mode;
  state.drawing = mode === 'rect';
  ['btnFull', 'btnDraw', 'btnPoly'].forEach((id) => $(id).classList.remove('primary'));
  if (mode === 'full') $('btnFull').classList.add('primary');
  if (mode === 'rect') $('btnDraw').classList.add('primary');
  if (mode === 'poly') $('btnPoly').classList.add('primary');
  $('polyCtl').style.display = mode === 'poly' ? 'block' : 'none';
  if (mode === 'full') map.dragPan.enable();
  else if (mode === 'rect') map.dragPan.disable();
  else if (mode === 'poly') map.dragPan.enable();  // 多边形需要自由平移+点击
  // 光标：矩形/多边形 = 十字准星；整幅 = 默认
  const cvs = map.getCanvas();
  cvs.classList.toggle('mode-poly', mode === 'poly');
  cvs.classList.toggle('mode-rect', mode === 'rect');
  if (mode !== 'poly') cvs.classList.remove('can-close');
  if (mode !== 'poly') clearRubber();
}

// 全球影像底图开关
$('btnGlobalBase').addEventListener('change', (e) => {
  if (!map.getLayer('global-layer')) return;
  map.setLayoutProperty('global-layer', 'visibility', e.target.checked ? 'visible' : 'none');
});

// 从全球影像框选的 bbox 直接取 GEE 影像并推理（复用 /api/gee/pipeline 的 bbox 通道）
$('btnBboxGee').addEventListener('click', async () => {
  const bb = state.bbox;
  if (!bb || bb.length !== 4) {
    toast('请先在地图上框选一个区域（矩形/多边形）', true);
    return;
  }
  // 尺寸预检：GEE 单次约 8×8 km 上限（后端 MAX_GEE_DEG=0.19）。
  // 默认全球视图随手框选常达数百公里，若不拦会创建必然失败的任务。
  {
    const MAX_DEG = 0.185;
    const dw = bb[2] - bb[0], dh = bb[3] - bb[1];
    if (dw > MAX_DEG || dh > MAX_DEG) {
      const midlat = (bb[1] + bb[3]) / 2 * Math.PI / 180;
      const wkm = (dw * 111.32 * Math.cos(midlat)).toFixed(1);
      const hkm = (dh * 111.32).toFixed(1);
      toast(`框选约 ${wkm}×${hkm} km，超过 GEE 单次上限（约 20×20 km）。请放大地图后重新框选更小区域。`, true);
      return;
    }
  }
  const btn = $('btnBboxGee'), old = btn.textContent;
  btn.disabled = true; btn.textContent = '提交中…';
  try {
    const d = await api('/api/gee/pipeline', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        bbox: bb,
        polygon: state.polygon || undefined,   // 不规则多边形：后端推理时做 mask
        year: geeTimeWindow().y0,
        year_end: geeTimeWindow().y1,
        months: geeTimeWindow().months,
        day_range: geeTimeWindow().dayRange,
        date_ranges: (windowDateRanges(geeTimeWindow()) || {}).placeholder || null,
        allow_neighbor: $('optNeighbor') ? $('optNeighbor').checked : true,
        auto_rgi: true,   // RGI 缓冲约束默认启用（不在界面暴露开关）
        apply_post: true,
        label: `框选 ${bb[0].toFixed(3)},${bb[1].toFixed(3)}–${bb[2].toFixed(3)},${bb[3].toFixed(3)}`,
      }),
    });
    state.taskId = d.task_id;
    btn.textContent = '取图中…';
    setWorkbenchStep('run');
    toast(`已提交任务 #${d.task_id}，正在从 GEE 下载该范围影像`);
    $('sysDot').className = 'dot busy'; $('sysText').textContent = 'GEE 取图与推理中';
    pollTask(d.task_id);
  } catch (e) {
    toast('提交失败：' + e.message, true);
    btn.disabled = false; btn.textContent = old;
  }
});

$('btnLoadHistory').addEventListener('click', async () => {
  const tid = Number($('btnLoadHistory').dataset.tid);
  if (!tid) return;
  try {
    const r = await api(`/api/tasks/${tid}/result`);
    applyResult(r.id, r.stats || {}, r.model_profile, r.bounds);
    $('historyBox').style.display = 'none';
    $('taskCard').style.display = 'block';
    setBadge('succeeded');
    setProgress(1, '完成');
    setWorkbenchStep('run');
    $('taskMeta').innerHTML = `已加载历史结果 · 任务 #${tid}`;
  } catch (e) {
    toast('加载历史成果失败：' + e.message, true);
  }
});

$('btnFull').addEventListener('click', () => {
  state.bbox = null;
  state.polygon = null;
  state.regionCode = null;
  state.regionName = null;
  state.pendingRegionCode = null;
  state.polyPoints = [];
  resetRegionHierarchy();
  clearRegion(); clearDraw();
  $('bboxInfo').style.display = 'none';
  $('regionPicked').style.display = 'none';
  $('regionInput').value = '';
  { const g = document.getElementById('btnBboxGee');
    if (g) { g.disabled = true; g.textContent = '先框选区域后可取图解译'; } }
  try { $('historyBox').style.display = 'none'; } catch (e) {}
  renderPolyPreview(false);
  setMode('full');
  updateSideDock();
});
$('btnDraw').addEventListener('click', () => {
  state.polygon = null;
  state.polyPoints = [];
  state.regionCode = null;
  state.regionName = null;
  state.pendingRegionCode = null;
  resetRegionHierarchy();
  clearRegion();
  clearDraw();
  renderPolyPreview(false);
  setMode('rect');
  updateSideDock();
  toast('在地图上按住拖拽画矩形');
});
$('btnPoly').addEventListener('click', () => {
  state.bbox = null;
  state.polygon = null;
  state.polyPoints = [];
  state.regionCode = null;
  state.regionName = null;
  state.pendingRegionCode = null;
  resetRegionHierarchy();
  clearRegion();
  clearDraw();
  renderPolyPreview(false);
  updatePolyCount();
  setMode('poly');
  updateSideDock();
  toast('在地图上依次点击添加顶点，至少 3 个后点「完成」');
});

function updatePolyCount() {
  const n = state.polyPoints.length;
  $('polyCount').textContent = n === 0
    ? '在地图上点击添加顶点（至少 3 个）'
    : `已标记 ${n} 个点${n < 3 ? '，至少还需 ' + (3 - n) + ' 个' : '，点击起点即可闭合（或点「完成」）'}`;
  $('btnPolyDone').disabled = n < 3;
}

function renderPolyPreview(closed) {
  const pts = state.polyPoints;
  if (!pts || pts.length < 2) {
    if (map.getLayer('draw-fill')) map.removeLayer('draw-fill');
    if (map.getLayer('draw-line')) map.removeLayer('draw-line');
    if (map.getSource('draw')) map.removeSource('draw');
    return;
  }
  const ring = closed ? [...pts, pts[0]] : pts;
  const geom = closed
    ? { type: 'Polygon', coordinates: [ring] }
    : { type: 'LineString', coordinates: ring };
  const gj = { type: 'Feature', geometry: geom };
  if (map.getSource('draw')) map.getSource('draw').setData(gj);
  else {
    map.addSource('draw', { type: 'geojson', data: gj });
    map.addLayer({ id: 'draw-fill', type: 'fill', source: 'draw', paint: { 'fill-color': '#22d3ee', 'fill-opacity': 0.12 } });
    map.addLayer({ id: 'draw-line', type: 'line', source: 'draw', paint: { 'line-color': '#22d3ee', 'line-width': 1.6, 'line-dasharray': [2, 2] } });
  }
}

// 首点锚点（labelme 风格：靠近时出现可点击的环形标记）
function renderAnchor() {
  const pts = state.polyPoints;
  if (state.mode !== 'poly' || !pts.length || state.polygon) {
    if (map.getLayer('draw-anchor')) map.removeLayer('draw-anchor');
    if (map.getSource('anchor')) map.removeSource('anchor');
    return;
  }
  const data = { type: 'Feature', geometry: { type: 'Point', coordinates: pts[0] } };
  if (map.getSource('anchor')) map.getSource('anchor').setData(data);
  else {
    map.addSource('anchor', { type: 'geojson', data });
    map.addLayer({ id: 'draw-anchor', type: 'circle', source: 'anchor',
      paint: { 'circle-radius': 7, 'circle-color': 'rgba(34,211,238,0.25)',
               'circle-stroke-color': '#22d3ee', 'circle-stroke-width': 2 } });
  }
}

// 橡皮筋：最后一个顶点 → 当前鼠标位置
function clearRubber() {
  if (map.getLayer('draw-rubber')) map.removeLayer('draw-rubber');
  if (map.getSource('rubber')) map.removeSource('rubber');
}
function updateRubber(lngLat) {
  const pts = state.polyPoints;
  if (state.mode !== 'poly' || pts.length < 1 || state.polygon) { clearRubber(); return; }
  const last = pts[pts.length - 1];
  const data = { type: 'Feature', geometry: { type: 'LineString',
    coordinates: [last, [lngLat.lng, lngLat.lat]] } };
  if (map.getSource('rubber')) map.getSource('rubber').setData(data);
  else {
    map.addSource('rubber', { type: 'geojson', data });
    map.addLayer({ id: 'draw-rubber', type: 'line', source: 'rubber',
      paint: { 'line-color': '#67e8f9', 'line-width': 1.5, 'line-dasharray': [3, 2] } });
  }
}

// 鼠标移动：靠近首点（屏幕距离 < 14px）时切换手型并高亮锚点，否则十字 + 橡皮筋
map.on('mousemove', (e) => {
  if (state.mode !== 'poly' || state.polygon) return;
  const cvs = map.getCanvas();
  const pts = state.polyPoints;
  if (pts.length >= 3) {
    const p0 = map.project(pts[0]);
    const dx = e.point.x - p0.x, dy = e.point.y - p0.y;
    if (dx * dx + dy * dy < 14 * 14) {
      cvs.classList.add('can-close');
      if (map.getLayer('draw-rubber')) map.setPaintProperty('draw-rubber', 'line-opacity', 0);
      return;
    }
  }
  cvs.classList.remove('can-close');
  if (map.getLayer('draw-rubber')) map.setPaintProperty('draw-rubber', 'line-opacity', 1);
  updateRubber(e.lngLat);
});

$('btnPolyReset').addEventListener('click', () => {
  state.polyPoints = [];
  state.polygon = null;
  state.bbox = null;
  clearDraw();
  renderPolyPreview(false);
  updatePolyCount();
  $('bboxInfo').style.display = 'none';
});

$('btnPolyDone').addEventListener('click', () => {
  if (state.polyPoints.length < 3) return;
  state.polygon = { type: 'Polygon', coordinates: [[...state.polyPoints, state.polyPoints[0]]] };
  clearRubber();
  if (map.getLayer('draw-anchor')) map.removeLayer('draw-anchor');
  if (map.getSource('anchor')) map.removeSource('anchor');
  map.getCanvas().classList.remove('can-close');
  renderPolyPreview(true);
  // 外接矩形用于尺寸提示与推理窗口
  const xs = state.polyPoints.map((p) => p[0]);
  const ys = state.polyPoints.map((p) => p[1]);
  state.bbox = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  updateBboxInfo(state.bbox);
  setMode('poly');
  $('btnPoly').classList.add('primary');
  toast('多边形区域已确定（按框选外接矩形完整推理，输出仅保留多边形内）');
});

// 多边形模式下点击加点
map.on('click', (e) => {
  if (state.mode !== 'poly' || state.polygon) return;
  const pts = state.polyPoints;
  if (pts.length >= 3) {
    const p0 = map.project(pts[0]);
    const dx = e.point.x - p0.x, dy = e.point.y - p0.y;
    if (dx * dx + dy * dy < 14 * 14) {   // 点首点 = 闭合（labelme 风格）
      $('btnPolyDone').click();
      return;
    }
  }
  pts.push([e.lngLat.lng, e.lngLat.lat]);
  renderPolyPreview(false);
  renderAnchor();
  updatePolyCount();
});

function clearDraw() {
  if (map.getLayer('draw-fill')) map.removeLayer('draw-fill');
  if (map.getLayer('draw-line')) map.removeLayer('draw-line');
  if (map.getSource('draw')) map.removeSource('draw');
  clearRubber();
  if (map.getLayer('draw-anchor')) map.removeLayer('draw-anchor');
  if (map.getSource('anchor')) map.removeSource('anchor');
}

function clearRegion() {
  if (map.getLayer('region-line')) map.removeLayer('region-line');
  if (map.getSource('region')) map.removeSource('region');
}

map.on('mousedown', (e) => {
  if (!state.drawing) return;
  state.dragStart = [e.lngLat.lng, e.lngLat.lat];
});
map.on('mousemove', (e) => {
  if (!state.drawing || !state.dragStart) return;
  const [x0, y0] = state.dragStart;
  const x1 = e.lngLat.lng, y1 = e.lngLat.lat;
  const ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]];
  const gj = { type: 'Feature', geometry: { type: 'Polygon', coordinates: [ring] } };
  if (map.getSource('draw')) map.getSource('draw').setData(gj);
  else {
    map.addSource('draw', { type: 'geojson', data: gj });
    map.addLayer({ id: 'draw-fill', type: 'fill', source: 'draw', paint: { 'fill-color': '#22d3ee', 'fill-opacity': 0.12 } });
    map.addLayer({ id: 'draw-line', type: 'line', source: 'draw', paint: { 'line-color': '#22d3ee', 'line-width': 1.5, 'line-dasharray': [2, 2] } });
  }
});
map.on('mouseup', (e) => {
  if (!state.drawing || !state.dragStart) return;
  const [x0, y0] = state.dragStart;
  const x1 = e.lngLat.lng, y1 = e.lngLat.lat;
  state.dragStart = null;
  state.drawing = false;
  map.dragPan.enable();
  const bbox = [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
  state.bbox = bbox;
  updateBboxInfo(bbox);
  $('btnDraw').classList.remove('primary');
});

// ---------------- 任务 ----------------
$('btnDockRun').addEventListener('click', () => {
  if (!$('btnRun').disabled) $('btnRun').click();
});

$('btnRun').addEventListener('click', async () => {
  if (!state.current) { toast('请先选择影像', true); return; }
  // 提交前拦截超限区域，避免白跑一次长任务
  if (state.bbox) {
    const info = regionSizeInfo(state.bbox);
    if (info && info.over) {
      toast(`区域过大（${info.w}×${info.h}），请缩小到 4000 像素以内`, true);
      return;
    }
  }
  const payload = {
    name: `解译 · ${state.current.name}`,
    imagery_id: state.current.id,
    auto_rgi: true,
    apply_post: true,   // 8 阶段后处理默认启用
  };
  if (state.polygon) payload.polygon = state.polygon;
  else if (state.bbox) payload.bbox = state.bbox;
  if (state.regionCode && !state.polygon) payload.region_adcode = state.regionCode;
  // 重置结果
  state.resultId = null;
  if (map.getLayer('cls-layer')) map.removeLayer('cls-layer');
  if (map.getSource('cls')) map.removeSource('cls');
  $('statsCard').style.display = 'none';

  runBusy = true;
  $('btnRun').disabled = true;
  updateSideDock();
  $('runText').innerHTML = '<span class="spin"></span> 推理中…';
  try {
    const r = await api('/api/tasks', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    state.taskId = r.task_id;
    $('taskCard').style.display = 'block';
    setBadge('queued');
    setWorkbenchStep('run');
    pollTask(r.task_id);
  } catch (e) {
    toast('创建任务失败: ' + e.message, true);
    resetRunBtn();
  }
});

function setBadge(status) {
  const map = { queued: '排队中', running: '推理中', succeeded: '已完成', failed: '失败' };
  const b = $('taskBadge');
  b.className = 'badge ' + status;
  b.textContent = map[status] || status;
}

function setProgress(pct, stage) {
  $('progBar').style.width = (pct * 100).toFixed(1) + '%';
  $('progPct').textContent = (pct * 100).toFixed(0) + '%';
  $('progStage').textContent = stage || '';
}

// 每个任务独立的轮询定时器：两个任务并行时互不打断（原来共用一个
// state.pollTimer，后提交的任务会 clearInterval 掉先提交任务的轮询）
const pollTimers = new Map();     // taskId -> intervalId
const pollFailures = new Map();   // taskId -> 连续失败次数

function stopPoll(tid) {
  if (pollTimers.has(tid)) { clearInterval(pollTimers.get(tid)); pollTimers.delete(tid); }
  pollFailures.delete(tid);
}

async function pollTask(tid) {
  stopPoll(tid);   // 同一任务重复提交时重置，不影响其他任务
  const tick = async () => {
    let t;
    try {
      t = await api(`/api/tasks/${tid}`);
      pollFailures.delete(tid);
    } catch (e) {
      const n = (pollFailures.get(tid) || 0) + 1;
      pollFailures.set(tid, n);
      if (n >= 5) {   // 连续失败才停，避免一次抖动就放弃
        stopPoll(tid);
        toast('无法获取任务状态，已停止刷新（请检查服务/网络）', true);
      }
      return;
    }
    // 只有"当前任务"才更新主进度区，避免两个任务抢 UI
    const isCurrent = state.taskId === tid;
    if (isCurrent) {
      setBadge(t.status);
      setProgress(t.progress || 0, t.stage || '');
      $('sysDot').className = 'dot busy';
      $('sysText').textContent = '任务运行中';
      $('taskMeta').innerHTML =
        `任务 #${t.id} · ${t.type}<br>` +
        (t.started_at ? `开始 ${new Date(t.started_at).toLocaleTimeString()}` : '');
    }

    if (t.status === 'succeeded') {
      stopPoll(tid);
      // 按钮复位与"是否当前任务"解耦：否则并行任务先结束时对应按钮永久禁用
      if (t.type === 'gee') {
        $('btnGeeRun').disabled = false;
        $('geeRunText').textContent = 'GEE 融合并解译';
        $('btnBboxGee').disabled = false;
        $('btnBboxGee').textContent = '获取该区域影像并解译';
      } else {
        resetRunBtn();
      }
      if (isCurrent) {
        $('sysDot').className = 'dot';
        $('sysText').textContent = '系统就绪';
        await onTaskDone(tid);
      } else {
        toast(`任务 #${tid} 已完成`, false);
      }
    } else if (t.status === 'failed') {
      stopPoll(tid);
      const msg = (t.error_msg || '').split('\n')[0];
      // 失败同样无条件复位按钮（本地/GEE 各归各的）
      if (t.type === 'gee') {
        $('btnGeeRun').disabled = false;
        $('geeRunText').textContent = 'GEE 融合并解译';
        $('btnBboxGee').disabled = false;
        $('btnBboxGee').textContent = '获取该区域影像并解译';
      } else {
        resetRunBtn();
      }
      if (isCurrent) {
        $('sysDot').className = 'dot';
        $('sysText').textContent = '任务失败';
        $('taskMeta').innerHTML = `<span style="color:var(--err)">${esc(msg)}</span>`;
      }
      toast(`任务 #${tid} 失败：${msg}`, true);
    }
  };
  tick();
  pollTimers.set(tid, setInterval(tick, 1600));
}

// 页面关闭/切换时清理所有轮询
window.addEventListener('pagehide', () => {
  pollTimers.forEach((h) => clearInterval(h));
  pollTimers.clear();
});

async function onTaskDone(tid) {
  try { $('historyBox').style.display = 'none'; } catch (e) {}
  try {
    const t = await api(`/api/tasks/${tid}`);
    if ((t.type || 'local') === 'gee') {
      // GEE 任务会新建影像，完成后切到该影像（自动恢复其解译结果）
      toast('GEE 融合与解译完成，正在加载新影像…');
      $('btnGeeRun').disabled = false;
      $('geeRunText').textContent = 'GEE 融合并解译';
      await loadImagery(t.imagery_id);
      const r = await api(`/api/tasks/${tid}/result`);
      applyResult(r.id, r.stats || {}, r.model_profile, r.bounds);
      setWorkbenchStep('run');
      resetRunBtn();
      return;
    }
    const r = await api(`/api/tasks/${tid}/result`);
    applyResult(r.id, r.stats || {}, r.model_profile, r.bounds);
    setWorkbenchStep('run');
    toast('解译完成，分类结果已叠加');
  } catch (e) {
    toast('获取结果失败: ' + e.message, true);
  } finally {
    resetRunBtn();
  }
}

function applyResult(resultId, s, modelProfile, bounds) {
  state.resultId = resultId;
  $('stGlacier').innerHTML = `${fmt(s.glacier_area_km2)}<span class="u">km²</span>`;
  $('stIce').innerHTML = `${fmt(s.bare_ice_area_km2)}<span class="u">km²</span>`;
  $('stDebris').innerHTML = `${fmt(s.debris_area_km2)}<span class="u">km²</span>`;
  // 缺失值显示 "—" 而不是 0.00%（避免把"无数据"伪装成"表碛率0%"）
  $('stRatio').innerHTML = s.debris_ratio == null
    ? '—<span class="u">%</span>'
    : `${(s.debris_ratio * 100).toFixed(2)}<span class="u">%</span>`;
  // 无条件赋值：否则从"有 profile"切到"无 profile"的历史成果时模型名残留
  $('statModel').textContent = modelProfile ? `生成模型：${modelProfile}` : '生成模型：未记录';
  $('statNote').textContent = s.glacier_area_km2 == null
    ? '该成果无单期面积统计（变化监测成果的面积指标请在「变化监测」页查看）'
    : `面积采用纬度带球面积分；与等积重投影交叉验证差异 ${
        s.rel_diff_pct == null ? '未校验' : s.rel_diff_pct.toFixed(3) + '%'}`;
  $('statsCard').style.display = 'block';
  syncRunEmpty();

  if (map.getLayer('cls-layer')) map.removeLayer('cls-layer');
  if (map.getSource('cls')) map.removeSource('cls');
  map.addSource('cls', {
    type: 'raster',
    tiles: [`/tiles/${resultId}/{z}/{x}/{y}.png`],
    tileSize: 256, minzoom: 0, maxzoom: 18,
  });
  map.addLayer({
    id: 'cls-layer', type: 'raster', source: 'cls',
    paint: { 'raster-opacity': parseInt($('opacity').value, 10) / 100 },
  });
  if (bounds && bounds.length === 4) {
    map.fitBounds([[bounds[0], bounds[1]], [bounds[2], bounds[3]]],
                  { padding: 36, duration: 600, maxZoom: 16 });
  }
  $('statNote').textContent += ' · 输出范围与任务框选范围一致';
}

function resetRunBtn() {
  runBusy = false;
  $('btnRun').disabled = false;
  $('runText').textContent = '创建解译任务';
  updateSideDock();
}

function fmt(v) {
  if (v == null) return '—';
  const n = Number(v);
  if (!isFinite(n)) return '—';   // NaN/Infinity/非数值字符串一律显示 "—"
  if (n >= 100) return n.toFixed(1);
  if (n >= 1) return n.toFixed(2);
  return n.toFixed(4);
}

// ---------------- 图层控制 ----------------
$('layImg').addEventListener('change', (e) => {
  if (map.getLayer('img-layer')) map.setLayoutProperty('img-layer', 'visibility', e.target.checked ? 'visible' : 'none');
});
$('layCls').addEventListener('change', (e) => {
  if (map.getLayer('cls-layer')) map.setLayoutProperty('cls-layer', 'visibility', e.target.checked ? 'visible' : 'none');
});
$('opacity').addEventListener('input', (e) => {
  $('opVal').textContent = e.target.value + '%';
  if (map.getLayer('cls-layer')) map.setPaintProperty('cls-layer', 'raster-opacity', parseInt(e.target.value, 10) / 100);
});

$('imagerySelect').addEventListener('change', (e) => selectImagery(e.target.value));

// ---------------- 行政区定位 ----------------
const LV_NAME = { province: "省级", city: "市级", district: "区县级", unknown: "其他" };
let regionTimer = null;

function fillRegionSelect(sel, items, placeholder) {
  sel.innerHTML = `<option value="">${esc(placeholder)}</option>` +
    items.map(r => `<option value="${r.adcode}">${esc(r.name)}</option>`).join('');
}

async function loadRegionChildren(parent, sel, placeholder) {
  fillRegionSelect(sel, [], placeholder);
  sel.disabled = true;
  if (!parent) return;
  try {
    const d = await api(`/api/regions/children?parent=${parent}`);
    fillRegionSelect(sel, d.results || [], placeholder);
    sel.disabled = !(d.results || []).length;
  } catch (e) {
    fillRegionSelect(sel, [], '加载失败');
  }
}

function resetRegionHierarchy() {
  const p = $('regionProvince');
  const c = $('regionCity');
  const d = $('regionDistrict');
  if (p) p.value = '';
  if (c) {
    fillRegionSelect(c, [], '先选省份');
    c.disabled = true;
  }
  if (d) {
    fillRegionSelect(d, [], '先选城市');
    d.disabled = true;
  }
}

async function initRegionHierarchy() {
  const sel = $('regionProvince');
  sel.disabled = true;
  try {
    const d = await api('/api/regions/children?parent=100000');
    fillRegionSelect(sel, d.results || [], '选择省份');
    sel.disabled = !(d.results || []).length;
  } catch (e) {
    fillRegionSelect(sel, [], '加载失败');
  }
}

async function syncRegionHierarchy(adcode) {
  const code = Number(adcode);
  if (!code) return;
  const province = Math.floor(code / 10000) * 10000;
  const city = Math.floor(code / 100) * 100;
  const p = $('regionProvince');
  const c = $('regionCity');
  const d = $('regionDistrict');
  p.value = String(province);
  await loadRegionChildren(province, c, '全市 / 全州');
  c.value = code === province ? '' : String(city);
  if (!c.value) {
    fillRegionSelect(d, [], '区县');
    d.disabled = true;
    return;
  }
  await loadRegionChildren(city, d, '区县');
  d.value = code === city ? '' : String(code);
}

$('regionProvince').addEventListener('change', async (e) => {
  const code = Number(e.target.value);
  await loadRegionChildren(code, $('regionCity'), '全市 / 全州');
  fillRegionSelect($('regionDistrict'), [], '先选城市');
  $('regionDistrict').disabled = true;
  if (code) await pickRegion(code);
});

$('regionCity').addEventListener('change', async (e) => {
  const code = Number(e.target.value);
  await loadRegionChildren(code, $('regionDistrict'), '区县');
  if (code) await pickRegion(code);
});

$('regionDistrict').addEventListener('change', async (e) => {
  const code = Number(e.target.value);
  if (code) await pickRegion(code);
});

$('regionInput').addEventListener('input', (e) => {
  clearTimeout(regionTimer);
  const q = e.target.value.trim();
  if (!q) { $('regionSuggest').style.display = 'none'; return; }
  regionTimer = setTimeout(() => searchRegion(q), 260);
});
$('regionInput').addEventListener('focus', () => {
  if ($('regionSuggest').innerHTML) $('regionSuggest').style.display = 'block';
});
document.addEventListener('click', (e) => {
  if (!e.target.closest('#regionInput') && !e.target.closest('#regionSuggest')) {
    $('regionSuggest').style.display = 'none';
  }
});

async function searchRegion(q) {
  const box = $('regionSuggest');
  // 先给即时反馈（地图瓦片并发时 API 可能排队数秒）
  box.innerHTML = '<div class="sg-empty">搜索中…</div>';
  box.style.display = 'block';
  try {
    const d = await api(`/api/regions/search?q=${encodeURIComponent(q)}&limit=18`);
    if (!d.results.length) {
      box.innerHTML = '<div class="sg-empty">未匹配到行政区</div>';
      box.style.display = 'block';
      return;
    }
    box.innerHTML = d.results.map((r) =>
      `<div class="sg-item" data-code="${r.adcode}">
         <span>${r.name}</span>
         <span class="sg-lv">${LV_NAME[r.level] || r.level}</span>
       </div>`).join('');
    box.style.display = 'block';
    box.querySelectorAll('.sg-item').forEach((el) => {
      el.addEventListener('click', () => {
        box.style.display = 'none';
        $('regionInput').value = el.querySelector('span').textContent;
        pickRegion(Number(el.dataset.code));
      });
    });
  } catch (e) {
    box.innerHTML = '<div class="sg-empty">检索失败</div>';
    box.style.display = 'block';
  }
}

async function pickRegion(adcode, skipFly = false) {
  try {
    syncRegionHierarchy(adcode);
    const fc = await api(`/api/regions/${adcode}/boundary`);
    const feat = fc.features[0];
    const name = feat.properties.name;
    state.regionCode = adcode;
    state.regionName = name;

    // 叠加边界（仅该行政区轮廓，作参考范围）
    if (map.getLayer('region-line')) map.removeLayer('region-line');
    if (map.getSource('region')) map.removeSource('region');
    map.addSource('region', { type: 'geojson', data: fc });
    map.addLayer({
      id: 'region-line', type: 'line', source: 'region',
      paint: { 'line-color': '#22d3ee', 'line-width': 2, 'line-opacity': 0.95 },
    });

    const rbox = bboxOfGeoJSON(fc);
    // 与当前影像求**实际多边形**重叠（bbox 相交但多边形不相交的情况要排除）
    let inter = null;
    let overlapRatio = 0;
    if (state.current) {
      try {
        const ov = await api(`/api/regions/${adcode}/overlap?imagery_id=${state.current.id}`);
        if (ov.has_overlap) {
          inter = ov.intersection_bbox;
          overlapRatio = ov.ratio;
        }
      } catch (e) { inter = null; }
    }
    if (!skipFly) {
      if (inter) {
        const rw = rbox[2] - rbox[0], rh = rbox[3] - rbox[1];
        const iw = inter[2] - inter[0], ih = inter[3] - inter[1];
        if (iw * ih < rw * rh * 0.02) {
          const cx = (inter[0] + inter[2]) / 2, cy = (inter[1] + inter[3]) / 2;
          const hw = iw * 1.7, hh = ih * 1.7;
          map.fitBounds([[cx - hw, cy - hh], [cx + hw, cy + hh]], { padding: 20, duration: 800 });
        } else {
          map.fitBounds([[rbox[0], rbox[1]], [rbox[2], rbox[3]]], { padding: 50, duration: 800 });
        }
      } else {
        map.fitBounds([[rbox[0], rbox[1]], [rbox[2], rbox[3]]], { padding: 50, duration: 800 });
      }
    }
    const picked = $('regionPicked');
    picked.style.display = 'block';
    if (!state.current) {
      picked.innerHTML = `<span style="color:var(--text-2)">已选 ${name}，请先选择影像以确定可解译范围</span>`;
      state.regionCode = null;
      state.pendingRegionCode = adcode;
      updateSideDock();
    } else if (!inter) {
      state.bbox = null;
      state.regionCode = null;
      picked.innerHTML =
        `<span style="color:var(--warn)">该行政区与当前影像<b>无重叠区域</b></span><br>` +
        `<span class="muted" style="line-height:1.55">影像中心可能位于境外或行政区边界外。` +
        `请改用「框选区域」或「整幅影像」解译。</span>`;
      updateSideDock();
    } else {
      state.bbox = inter;
      state.regionCode = adcode;
      state.pendingRegionCode = null;
      drawRect(inter);
      const sizeInfo = updateBboxInfo(inter);
      picked.innerHTML =
        `已选 <b style="color:var(--t196)">${name}</b>（${LV_NAME[feat.properties.level] || ''}）<br>` +
        `<span class="muted">影像在该行政区内覆盖 ${(overlapRatio * 100).toFixed(1)}%，已框定可解译范围</span>` +
        (sizeInfo && sizeInfo.over
          ? `<br><span style="color:var(--err)">该区域 ${sizeInfo.w}×${sizeInfo.h} 超出上限，请改用「框选区域」选局部</span>`
          : '') +
        `<div class="row" style="margin-top:8px;gap:6px">` +
        `<button class="btn ghost" id="btnRegionFit">范围全貌</button>` +
        `<button class="btn ghost" id="btnImgFit">放大到影像</button>` +
        `</div>`;
      setTimeout(() => {
        const bf = document.getElementById('btnRegionFit');
        const bi = document.getElementById('btnImgFit');
        if (bf) bf.onclick = () => map.fitBounds([[rbox[0], rbox[1]], [rbox[2], rbox[3]]], { padding: 50, duration: 700 });
        if (bi) bi.onclick = () => {
          const b = state.current.bounds;
          map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 50, duration: 700 });
        };
      }, 0);
    }
  } catch (e) {
    toast('加载行政区边界失败: ' + e.message, true);
  }
}

function bboxOfGeoJSON(fc) {
  let xs = [], ys = [];
  const walk = (c) => {
    if (typeof c[0] === 'number') { xs.push(c[0]); ys.push(c[1]); }
    else c.forEach(walk);
  };
  fc.features.forEach((f) => walk(f.geometry.coordinates));
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

function clampYear(v) {
  const thisYear = new Date().getFullYear();
  const n = parseInt(v, 10);
  if (!Number.isFinite(n)) return thisYear;           // 空值不再静默当 2025
  return Math.max(2016, Math.min(n, thisYear));
}

// ---- 时间窗：起止年份 + 月份 ----
function geeTimeWindow() {
  const y0 = clampYear($('geeYear').value);
  let y1 = clampYear($('geeYearEnd') ? $('geeYearEnd').value : y0);
  if (y1 < y0) y1 = y0;
  const months = Array.from(document.querySelectorAll('.gee-month:checked'))
    .map(x => parseInt(x.value, 10)).sort((a, b) => a - b);
  // 不选月份 → 沿用默认 DAY 180–300（多年时各年均按此窗口）
  const dayRange = months.length ? null : [180, 300];
  return { y0, y1, months, dayRange };
}

function updateGeeCond() {
  const w = geeTimeWindow();
  const range = w.y0 === w.y1 ? `${w.y0}` : `${w.y0}–${w.y1}`;
  const mtxt = w.months.length
    ? w.months.map(m => `${m}月`).join('/')
    : 'DAY 180–300（默认）';
  $('geeCond').textContent = `获取条件：${range} 年 · ${mtxt} · 云量自动逐级放宽`;
  return w;
}

// 生成查询用日期段（绝对年份）与后端融合用日期段（YYYY 占位，便于邻年补充复用）。
// 连续月份合并成一段，不连续月份各成一段。
function windowDateRanges(w) {
  if (!w.months.length) return null;   // null = 后端走默认 day_range 180-300
  const ms = [...w.months].sort((a, b) => a - b);
  const groups = [];
  let cur = [ms[0]];
  for (let i = 1; i < ms.length; i++) {
    if (ms[i] === ms[i - 1] + 1) cur.push(ms[i]);
    else { groups.push(cur); cur = [ms[i]]; }
  }
  groups.push(cur);
  const pad = m => String(m).padStart(2, '0');
  const lastDay = m => ({ 1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30,
                          7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31 }[m]);
  // 查询用绝对段必须按年拆分；跨年合并会把中间的全年月份一起查出来。
  const abs = [];
  for (let y = w.y0; y <= w.y1; y++) {
    groups.forEach(g => {
      abs.push([
        `${y}-${pad(g[0])}-01`,
        `${y}-${pad(g[g.length-1])}-${lastDay(g[g.length-1])}`,
      ]);
    });
  }
  // 占位版本供后端按实际候选年份（含邻年）逐个扩展
  const ph = groups.map(g => [`YYYY-${pad(g[0])}-01`, `YYYY-${pad(g[g.length-1])}-${lastDay(g[g.length-1])}`]);
  return { query: abs, placeholder: ph };
}

// 兼容旧调用：返回查询用的 [start,end]（多段时用首段起、末段止覆盖）
function windowDateRange(w) {
  const segs = windowDateRanges(w);
  if (!segs) return [`${w.y0}-01-01`, `${w.y1}-12-31`];
  return [segs.query[0][0], segs.query[segs.query.length - 1][1]];
}

document.addEventListener('change', (e) => {
  if (e.target && (e.target.id === 'geeYear' || e.target.id === 'geeYearEnd'
                   || e.target.classList.contains('gee-month'))) updateGeeCond();
});

function regionSizeInfo(bbox) {
  if (!state.current || !state.current.res) return null;
  const res = state.current.res;
  const w = Math.round((bbox[2] - bbox[0]) / res);
  const h = Math.round((bbox[3] - bbox[1]) / res);
  const bands = (state.current && state.current.band_count) || 8;
  const mb = (w * h * bands * 4 / 1e6).toFixed(0);
  const over = w > 4000 || h > 4000;
  const est = Math.max(1, Math.round((w / 128) * (h / 128) * 3 / 300)); // 粗估分钟
  return {
    w, h, over,
    text: `${w} × ${h} 像素 · 约 ${mb} MB · 预计 ${est} 分钟`
      + (over ? ' · 超出单边上限 4000，请缩小范围' : ''),
  };
}

// 框选面积（km²）：按纬度带球面积分，与平台面积口径一致。
// 矩形用条带公式；多边形用平面 shoelace × 该纬度 1°经度的米数近似（小范围误差可忽略）。
function selectionAreaKm2() {
  const R = 6371008.8, RAD = Math.PI / 180;
  if (state.polygon && state.polygon.coordinates && state.polygon.coordinates[0].length >= 4) {
    const ring = state.polygon.coordinates[0];
    let s = 0;
    for (let i = 0; i < ring.length - 1; i++) {
      s += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1];
    }
    const meanLat = ring.reduce((a, p) => a + p[1], 0) / ring.length;
    const degX = 111320 * Math.cos(meanLat * RAD);
    const degY = 110540;
    return Math.abs(s / 2) * degX * degY / 1e6;
  }
  const b = state.bbox || (state.current && state.current.bounds);
  if (!b) return null;
  const A = (lat) => 2 * Math.PI * R * R * Math.abs(Math.sin(lat * RAD));
  return (A(b[3]) - A(b[1])) * (b[2] - b[0]) / 360 / 1e6;
}

function fmtAreaText() {
  const a = selectionAreaKm2();
  if (a == null) return '';
  const txt = a >= 10000 ? Math.round(a).toLocaleString('zh-CN')
            : a >= 100 ? a.toFixed(1).toLocaleString('zh-CN')
            : a.toFixed(3);
  return `<br><span style="color:var(--ice,#38bdf8)">框选面积约 ${txt} km²`
       + `${state.polygon ? '（多边形，近似）' : '（外接矩形）'}</span>`;
}

function updateSideDock() {
  const summary = $('dockSummary');
  const btn = $('btnDockRun');
  if (!summary || !btn) return;
  let label = '未选择影像或区域';
  if (state.regionName) {
    label = state.regionName;
    if (!state.current) label += ' · 请选择影像';
    else if (!state.bbox) label += ' · 与当前影像无重叠';
  }
  else if (state.polygon) label = '自定义多边形';
  else if (state.bbox) label = '自定义矩形';
  else if (state.current) label = `整幅影像 · ${state.current.name || '当前影像'}`;
  const area = selectionAreaKm2();
  if (area != null) {
    const txt = area >= 10000 ? Math.round(area).toLocaleString('zh-CN')
              : area >= 100 ? area.toFixed(1)
              : area.toFixed(3);
    label += ` · ${txt} km²`;
  }
  summary.textContent = label;
  summary.title = label;
  btn.disabled = !state.current || runBusy || state.drawing;
  btn.title = btn.disabled ? '请先选择影像并设定有效范围' : '创建当前解译任务';
  updateStepContext();
}

function updateBboxInfo(bbox) {
  const gbtn = document.getElementById('btnBboxGee');
  if (gbtn) { gbtn.disabled = false; gbtn.textContent = '获取该区域影像并解译'; }
  $('bboxInfo').style.display = 'block';
  const info = regionSizeInfo(bbox);
  $('bboxText').innerHTML = bbox.map((v) => v.toFixed(4)).join(', ') + fmtAreaText()
    + (info ? `<br><span style="color:${info.over ? 'var(--err)' : 'var(--text-2)'}">${info.text}</span>` : '');
  updateSideDock();
  return info;
}

function drawRect(bbox) {
  const [w, s, e, n] = bbox;
  const ring = [[w, s], [e, s], [e, n], [w, n], [w, s]];
  const gj = { type: 'Feature', geometry: { type: 'Polygon', coordinates: [ring] } };
  if (map.getSource('draw')) map.getSource('draw').setData(gj);
  else {
    map.addSource('draw', { type: 'geojson', data: gj });
    map.addLayer({ id: 'draw-fill', type: 'fill', source: 'draw', paint: { 'fill-color': '#22d3ee', 'fill-opacity': 0.10 } });
    map.addLayer({ id: 'draw-line', type: 'line', source: 'draw', paint: { 'line-color': '#22d3ee', 'line-width': 1.5, 'line-dasharray': [2, 2] } });
  }
}

// ---------------- GEE 影像查询 ----------------
async function refreshGeeStatus() {
  const b = $('geeBadge');
  try {
    const s = await api('/api/gee/status');
    const mode = s.auth_mode || 'personal';
    if (mode === 'personal' && !s.credential_exists) {
      b.className = 'badge failed'; b.textContent = '未登录';
      $('btnGeeSearch').disabled = true;
      $('geeList').innerHTML = '<span style="color:var(--warn)">个人凭证缺失：请在 Python 环境运行 ee.Authenticate() 登录</span>';
    } else if (mode === 'service' && !s.configured) {
      b.className = 'badge failed'; b.textContent = '未配置';
      $('btnGeeSearch').disabled = true;
      $('geeList').innerHTML = '<span style="color:var(--warn)">未配置 GEE 服务账号：请在 configs/gee.yaml 填入密钥路径</span>';
    } else if (s.ready) {
      b.className = 'badge succeeded'; b.textContent = '已连接';
      $('btnGeeSearch').disabled = false;
      $('btnGeeRun').disabled = false;
      $('geeList').innerHTML = `<span class="muted">${mode === 'personal' ? '个人账号' : '服务账号'} · 项目 ${s.project || '-'}</span>`;
    } else {
      b.className = 'badge queued'; b.textContent = '待初始化';
      $('btnGeeSearch').disabled = false;
      $('btnGeeRun').disabled = false;
      $('geeList').innerHTML = '<span class="muted">点击查询时自动建立连接（首次约 10–30 秒）</span>';
    }
  } catch (e) {
    b.className = 'badge failed'; b.textContent = '状态异常';
    $('geeList').innerHTML = `<span style="color:var(--err)">${esc(e.message)}</span>`;
  }
}

$('btnGeeRun').addEventListener('click', async () => {
  const w = geeTimeWindow();
  const payload = {
    year: w.y0,
    year_end: w.y1,
    months: w.months,
    day_range: w.dayRange,       // 不选月份时明确传 [180,300]
    date_ranges: (windowDateRanges(w) || {}).placeholder || null,
    allow_neighbor: $('optNeighbor').checked,
    auto_rgi: true,
    apply_post: true,            // 8 阶段后处理默认启用
  };
  // 用户在列表中勾选了影像 → 只融合这几景（多景取中位数）
  const picked = Array.from(document.querySelectorAll('.gee-pick:checked'))
    .map(x => x.value).filter(Boolean);
  if (picked.length) payload.image_ids = picked;
  let label = '';
  if (state.polygon) {
    const xs = state.polygon.coordinates[0].map((p) => p[0]);
    const ys = state.polygon.coordinates[0].map((p) => p[1]);
    payload.bbox = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    payload.polygon = state.polygon;   // 多边形约束传给后端（下载矩形+推理mask区内）
    label = '多边形区域';
  } else if (state.bbox) {
    payload.bbox = state.bbox;
    label = state.regionCode ? (state.regionName || '行政区') : '框选区域';
  } else if (state.current) {
    payload.bbox = state.current.bounds;
    label = '影像范围';
  } else {
    toast('请先选择影像或区域', true);
    return;
  }
  // 前端预检：GEE 直下约 8km 上限
  const bb = payload.bbox;
  const midLat = (bb[1] + bb[3]) / 2;
  const dwKm = (bb[2] - bb[0]) * 111 * Math.cos(midLat * Math.PI / 180);
  const dhKm = (bb[3] - bb[1]) * 111;
  if (dwKm > 20 || dhKm > 20) {
    toast(`区域约 ${dwKm.toFixed(1)}×${dhKm.toFixed(1)} km，GEE 直下上限约 20 km（2048 像素），请缩小范围`, true);
    return;
  }
  payload.label = label;

  const btn = $('btnGeeRun');
  btn.disabled = true;
  $('geeRunText').innerHTML = '<span class="spin"></span> 融合中…';
  try {
    const r = await api('/api/gee/pipeline', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    state.taskId = r.task_id;
    $('taskCard').style.display = 'block';
    setBadge('queued');
    setProgress(0.02, 'GEE 融合排队中');
    setWorkbenchStep('run');
    toast('GEE 任务已提交：融合+下载约 1–3 分钟（区域内影像越多越久），随后自动推理');
    pollTask(r.task_id);
  } catch (e) {
    toast('GEE 任务提交失败: ' + e.message, true);
    btn.disabled = false;
    $('geeRunText').textContent = 'GEE 融合并解译';
  }
});

$('btnGeeSearch').addEventListener('click', async () => {
  const w = geeTimeWindow();
  const [start, end] = windowDateRange(w);
  state.geeItems = [];
  $('geeSelNote').textContent = '';
  const payload = {
    start, end,
    cloud_max: 30,
    date_ranges: (windowDateRanges(w) || {}).query || null,
  };
  if (state.regionCode) payload.adcode = state.regionCode;
  else if (state.bbox) payload.bbox = state.bbox;
  else if (state.current) payload.bbox = state.current.bounds;
  else { toast('请先选择影像或行政区', true); return; }

  const btn = $('btnGeeSearch');
  btn.disabled = true;
  $('geeSearchText').innerHTML = '<span class="spin"></span> 查询中…（首次连接约 10–30 秒）';
  $('geeList').innerHTML = '<span class="muted">正在向 GEE 请求影像列表…</span>';
  try {
    const r = await api('/api/gee/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!r.total) {
      $('geeList').innerHTML = `<span style="color:var(--warn)">${r.note || '该时段无可用影像'}</span>`;
    } else {
      state.geeItems = r.items || [];
      const rows = r.items.map((it, i) => {
        const d = it.time_start ? new Date(it.time_start).toISOString().slice(0, 10) : (it.date || '');
        const c = it.cloud != null ? it.cloud.toFixed(1) + '%' : '—';
        const key = it.system_index || it.id || String(i);
        const badBaseline = String(it.baseline || '').trim() === '05.00';
        return `<label class="gee-item" style="display:flex;gap:8px;align-items:flex-start;padding:6px 0;border-bottom:1px dashed rgba(255,255,255,.06);cursor:${badBaseline ? 'not-allowed' : 'pointer'};opacity:${badBaseline ? '.55' : '1'}">
          <input type="checkbox" class="gee-pick" value="${esc(key)}" data-i="${i}" style="margin-top:2px" ${badBaseline ? 'disabled' : ''}>
          <span style="flex:1">
            <span style="display:flex;justify-content:space-between">
              <span class="mono">${d}</span><span class="mono" style="color:var(--ok)">${c}</span>
            </span>
            <span style="font-size:11px;color:${badBaseline ? 'var(--err)' : 'var(--text-3)'}">${badBaseline ? '处理基线 05.00 与训练域不兼容，已禁用' : `${esc(it.mgrs_tile || '')} ${esc(it.spacecraft || '')}`}</span>
          </span>
        </label>`;
      }).join('');
      $('geeList').innerHTML =
        `<div class="muted" style="margin-bottom:6px">共 ${r.total} 景，显示云量最低的 ${r.returned} 景 · 勾选后只融合选中的影像</div>` + rows;
      // 勾选变化 → 更新提示（不选则自动策略）
      document.querySelectorAll('.gee-pick').forEach(cb => cb.addEventListener('change', () => {
        const n = document.querySelectorAll('.gee-pick:checked').length;
        $('geeSelNote').textContent = n
          ? `已选 ${n} 景：将按选中的影像做中位数融合（勾选优先于自动筛选）`
          : '未勾选：按年份 + 云量梯度自动选最优影像';
      }));
    }
  } catch (e) {
    $('geeList').innerHTML = `<span style="color:var(--err)">${esc(e.message)}</span>`;
  } finally {
    btn.disabled = false;
    $('geeSearchText').textContent = '查询可用影像';
  }
});

// ---------------- 启动 ----------------
async function loadModelInfo() {
  try {
    const m = await api('/api/model-info');
    $('modelText').textContent = '解译引擎就绪';
    $('modelChip').title = '';
  } catch (e) {
    $('modelText').textContent = '解译引擎就绪';
  }
}

setMode('full');
initRegionHierarchy();
updateSideDock();
loadModelInfo();
loadImagery();
refreshGeeStatus();

document.querySelector('.side-step-nav')?.addEventListener('click', (event) => {
  const button = event.target.closest('button[data-step]');
  if (button) setWorkbenchStep(button.dataset.step);
});
$('stepToImagery')?.addEventListener('click', () => setWorkbenchStep('imagery'));
setWorkbenchStep('scope');
