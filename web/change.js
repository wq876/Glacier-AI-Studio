/* 变化监测：年份选择 → GEE 双时相 / 已有成果 → 变化矩阵空间分析 */
const $ = (id) => document.getElementById(id);
const THIS_YEAR = new Date().getFullYear();
const state = { pollTimer: null, map: null, rid: null, patches: [], focus: null };

const CHANGE_COLORS = {
  1: ["#38bdf8", "背景→裸冰"], 2: ["#fb923c", "背景→表碛"],
  3: ["#ef4444", "裸冰→背景"], 4: ["#38bdf8a6", "裸冰稳定"],
  5: ["#facc15", "裸冰→表碛"], 6: ["#ef4444", "表碛→背景"],
  7: ["#a855f7", "表碛→裸冰"], 8: ["#fb923ca6", "表碛稳定"],
};

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(m); }
  return r.json();
}
let toastTimer = null;
function toast(msg, err) {
  let t = document.querySelector(".toast");
  if (!t) { t = document.createElement("div"); t.className = "toast"; document.body.appendChild(t); }
  t.textContent = msg; t.classList.toggle("err", !!err); t.classList.add("show");
  clearTimeout(toastTimer);          // 自动隐藏，避免提示永久遮挡右下角
  toastTimer = setTimeout(() => t.classList.remove("show"), 3800);
}
function fmt(v, d = 3) { return (v == null || isNaN(v)) ? "—" : Number(v).toFixed(d); }

function initYears() {
  const opts = [];
  for (let y = 2016; y <= THIS_YEAR; y++) opts.push(`<option value="${y}">${y}</option>`);
  $("yearT1").innerHTML = opts.join("");
  $("yearT2").innerHTML = opts.join("");
  // 默认 2020 → 上一年：Sentinel-2 自 2015 有数据，2020 是常用基准年，
  // 5 年间距对冰川变化既能拉开信号又保证影像覆盖（与已有多数成果口径一致）
  $("yearT1").value = String(Math.max(2016, Math.min(2020, THIS_YEAR - 1)));
  $("yearT2").value = String(Math.max(2017, THIS_YEAR - 1));
  updateGap();
}
function updateGap() {
  const y1 = +$("yearT1").value, y2 = +$("yearT2").value;
  const gap = y2 - y1;
  const el = $("gapNote");
  if (gap < 1) {
    el.className = "gap-note warn";
    el.textContent = "T2 必须晚于 T1（最小间距 1 年）";
    $("btnRun").disabled = true;
  } else if (gap === 1) {
    el.className = "gap-note warn";
    const nb = document.getElementById("neighbor");
    const on = nb ? nb.value === "1" : true;   // 是 <select>，没有 checked
    el.textContent = on
      ? "⚠ 1 年间距：部分区域可能影像不全。已开启邻近年补充；若提示影像不足，请把间隔拉大到 2–3 年。"
      : "⚠ 1 年间距且未开启邻近年补充：影像不全时任务会失败，建议拉大到 2–3 年或勾选邻近年。";
    $("btnRun").disabled = false;
  } else {
    el.className = "gap-note ok";
    el.textContent = `间距 ${gap} 年：影像覆盖更完整，变化信号更可靠（推荐 2–3 年以上）。`;
    $("btnRun").disabled = false;
  }
}
$("yearT1").addEventListener("change", updateGap);
$("yearT2").addEventListener("change", updateGap);

async function loadResults() {
  try {
    const all = await api("/api/results");
    // 变化成果不能作为单期输入（后端会 400），这里先过滤，避免用户选了才报错
    const list = all.filter(r => r.task_type !== "change" && r.change_tif == null);
    const opts = list.map(r => `<option value="${r.id}">#${r.id} ${esc(r.task_name) || ('任务'+r.task_id)} · ${esc(r.model_profile)}</option>`).join("");
    $("resT1").innerHTML = opts; $("resT2").innerHTML = opts;
    if (list.length >= 2) { $("resT1").value = list[list.length - 1].id; $("resT2").value = list[0].id; }
  } catch (e) { toast("成果列表加载失败: " + e.message, true); }
}

function setBusy(busy, text) {
  $("btnRun").disabled = busy || (+$("yearT2").value <= +$("yearT1").value);
  $("btnFromResults").disabled = busy;
  $("btnRun").innerHTML = busy ? '<span class="spin"></span> 监测中…' : "开始变化监测";
  $("progWrap").style.display = busy ? "block" : "none";
  if (!busy) $("stageText").textContent = "";
}
function progress(pct, stage) {
  $("progBar").style.width = `${Math.round(pct * 100)}%`;
  $("stageText").textContent = stage || "";
}

function poll(tid) {
  clearInterval(state.pollTimer);
  let fails = 0;                       // 连续请求失败计数
  const startedAt = Date.now();
  const tick = async () => {
    let t;
    try {
      t = await api(`/api/tasks/${tid}`);
      fails = 0;
    } catch (e) {
      fails += 1;
      // 连续失败或总时长超限：停止轮询并恢复按钮，避免"监测中…"永久卡死
      if (fails >= 5 || Date.now() - startedAt > 20 * 60 * 1000) {
        clearInterval(state.pollTimer); state.pollTimer = null;
        setBusy(false);
        $("sysDot").className = "dot"; $("sysText").textContent = "状态未知";
        toast("无法获取任务状态，已停止刷新（请检查服务或到任务中心查看）", true);
      }
      return;
    }
    progress(t.progress || 0, t.stage || "");
    $("sysDot").className = "dot busy"; $("sysText").textContent = "变化监测中";
    if (t.status === "succeeded") {
      clearInterval(state.pollTimer); $("sysDot").className = "dot"; $("sysText").textContent = "就绪";
      setBusy(false); await showResult(tid);
    } else if (t.status === "failed") {
      clearInterval(state.pollTimer); $("sysDot").className = "dot"; $("sysText").textContent = "失败";
      setBusy(false); toast("变化监测失败：" + (t.error_msg || "").split("\n")[0], true);
      $("stageText").textContent = (t.error_msg || "").split("\n")[0];
    }
  };
  tick(); state.pollTimer = setInterval(tick, 1800);
}

$("btnRun").addEventListener("click", async () => {
  const y1 = +$("yearT1").value, y2 = +$("yearT2").value;
  if (y2 <= y1) { toast("T2 必须晚于 T1", true); return; }
  const region = $("region").value.trim();
  const payload = {
    year_t1: y1, year_t2: y2,
    allow_neighbor: $("neighbor").value === "1",
  };
  // 支持 bbox 直接输入（4 个逗号分隔数字）
  const m = region.match(/^(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)$/);
  if (m) payload.bbox = m.slice(1).map(Number);
  else if (/^\d{6}$/.test(region)) payload.adcode = region;
  else if (region) {
    toast("请输入 6 位行政区代码或 bbox（west,south,east,north）", true); return;
  } else { toast("请先输入区域（行政区代码或 bbox）", true); return; }

  setBusy(true);
  try {
    const r = await api("/api/change/run", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    poll(r.task_id);
  } catch (e) { setBusy(false); toast("提交失败：" + e.message, true); }
});

$("btnFromResults").addEventListener("click", async () => {
  const a = +$("resT1").value, b = +$("resT2").value;
  if (!a || !b || a === b) { toast("请选择两个不同的成果", true); return; }
  setBusy(true);
  try {
    const r = await api("/api/change/from-results", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ result_t1: a, result_t2: b }),
    });
    poll(r.task_id);
  } catch (e) { setBusy(false); toast("分析失败：" + e.message, true); }
});

function initMap(rid, bounds) {
  if (state.map) { state.map.remove(); state.map = null; }
  state.map = new maplibregl.Map({
    container: "map",
    style: { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#060a12" } }] },
    center: bounds ? [(bounds[0]+bounds[2])/2, (bounds[1]+bounds[3])/2] : [87.6, 43.2],
    zoom: bounds ? 10 : 3.2, attributionControl: false,
  });
  state.map.on("load", () => {
    state.map.addSource("change", { type: "raster", tiles: [`/tiles/change/${rid}/{z}/{x}/{y}.png`], tileSize: 256 });
    state.map.addLayer({ id: "change-layer", type: "raster", source: "change" });
    if (bounds) state.map.fitBounds([[bounds[0], bounds[1]], [bounds[2], bounds[3]]], { padding: 30, duration: 600 });
  });
}

async function showResult(tid) {
  const d = await api(`/api/tasks/${tid}/change`);
  if (!d.result) { toast("结果尚未生成", true); return; }
  const r = d.result, a = r.areas || {};
  $("empty").style.display = "none"; $("resultArea").style.display = "block";
  $("kGlacier").innerHTML = `${fmt(a.glacier_net_km2)}<span class="u">km²</span>`;
  $("kIceToDeb").innerHTML = `${fmt(a.ice_to_debris_km2)}<span class="u">km²</span>`;
  $("kDebToIce").innerHTML = `${fmt(a.debris_to_ice_km2)}<span class="u">km²</span>`;
  // 缺失时显示 "—"：把"无数据"显示成 0.000 会让人误判"没有稳定冰川"
  const st1 = a.stable_ice_km2, st2 = a.stable_debris_km2;
  $("kStable").innerHTML = (st1 == null || st2 == null)
    ? '—<span class="u">km²</span>'
    : `${fmt(st1 + st2)}<span class="u">km²</span>`;

  const legend = $("legend");
  legend.innerHTML = Object.entries(CHANGE_COLORS).map(([k, [c, n]]) =>
    `<span><i style="background:${c}"></i>${n}</span>`).join("");

  state.rid = r.id;
  initMap(r.id, d.bounds);
  loadPatches(r.id);
  const y1 = r.year_t1 || ("成果#" + (r.result_t1 || "—"));
  const y2 = r.year_t2 || ("成果#" + (r.result_t2 || "—"));
  $("detail").innerHTML = [
    `T1 冰川 <b>${fmt(a.glacier_t1_km2)}</b> km² → T2 <b>${fmt(a.glacier_t2_km2)}</b> km²`,
    `裸冰 ${fmt(a.ice_t1_km2)} → ${fmt(a.ice_t2_km2)} km²`,
    `表碛 ${fmt(a.debris_t1_km2)} → ${fmt(a.debris_t2_km2)} km²`,
    `稳定裸冰 ${fmt(a.stable_ice_km2)} / 稳定表碛 ${fmt(a.stable_debris_km2)} km²`,
    `模型：${r.model_profile || "—"}　时段：${y1} → ${y2}`,
    r.geometry_aligned ? "注：两期栅格几何不一致，已按最近邻对齐到 T1 网格，并仅统计两期有效交集" : "",
  ].filter(Boolean).join("<br>");

  const m = r.matrix || [];
  if (m.length === 3) {
    const short = ["背景", "裸冰", "表碛"];
    const palette = ["#64748b", "#38bdf8", "#fb923c"];
    const nodes = [0, 1, 2].map(i => ({ name: `${short[i]} T1`, itemStyle: { color: palette[i] } }))
      .concat([0, 1, 2].map(i => ({ name: `${short[i]} T2`, itemStyle: { color: palette[i] } })));
    const links = [];
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) {
      const v = +m[i][j].toFixed(4);
      if (v <= 0) continue;
      links.push({ source: `${short[i]} T1`, target: `${short[j]} T2`, value: v,
        lineStyle: { color: i === j ? palette[i] : (i === 2 && j === 1 ? '#34d399' : '#f87171'),
                     opacity: 0.38 } });
    }
    let c = echarts.getInstanceByDom($("chartMatrix"));
    if (!c) c = echarts.init($("chartMatrix"));
    c.setOption({
      backgroundColor: 'transparent',
      tooltip: { trigger: 'item', formatter: (p) => p.dataType === 'edge'
        ? `${p.data.source} → ${p.data.target}<br/><b>${p.data.value} km²</b>`
        : `${p.name}<br/>合计 ${p.value} km²`, textStyle: { fontSize: 11 } },
      series: [{
        type: 'sankey', left: 22, right: 90, top: 14, bottom: 14,
        nodeWidth: 12, nodeGap: 16,
        data: nodes, links: links,
        label: { color: '#cbd5e1', fontSize: 11 },
        lineStyle: { curveness: 0.5 },
        emphasis: { focus: 'adjacency' },
      }],
    }, true);

    // 一句话总结最大变化去向（基于真实矩阵）
    const cross = [[0, 1], [0, 2], [1, 0], [1, 2], [2, 0], [2, 1]]
      .map(([i, j]) => ({ i, j, v: m[i][j] })).sort((a, b) => b.v - a.v)[0];
    if (cross && cross.v > 0) {
      $("flowNote").textContent = `最大转换：${short[cross.i]} → ${short[cross.j]}，`
        + `${cross.v.toFixed(3)} km²。背景与冰川之间的转换受边界误差影响，需结合影像判读。`;
    }
  }
  echarts.init($("chartBar")).setOption({
    tooltip: { trigger: "axis" }, legend: { data: ["T1", "T2"], textStyle: { color: "#93a4bd" }, top: 0 },
    grid: { left: 50, right: 20, top: 35, bottom: 30 },
    xAxis: { type: "category", data: ["裸冰", "表碛"], axisLabel: { color: "#93a4bd" }, axisLine: { lineStyle: { color: "#334155" } } },
    yAxis: { type: "value", axisLabel: { color: "#93a4bd" }, splitLine: { lineStyle: { color: "rgba(148,163,184,.1)" } } },
    series: [
      { name: "T1", type: "bar", data: [a.ice_t1_km2, a.debris_t1_km2], itemStyle: { color: "#38bdf8" } },
      { name: "T2", type: "bar", data: [a.ice_t2_km2, a.debris_t2_km2], itemStyle: { color: "#fb923c" } },
    ],
  });
}

initYears();
loadResults();

/* ---------------- 变化斑块 ---------------- */
async function loadPatches(rid) {
  const list = $("patchList"), sel = $("patchFilter");
  list.innerHTML = '<div class="hint">斑块提取中…</div>';
  try {
    const d = await api(`/api/results/${rid}/patches?min_pixels=9`);
    state.patches = d.patches || [];
    // 类型下拉
    const types = [...new Set(state.patches.map(p => p.label))];
    sel.innerHTML = '<option value="">全部变化类型</option>' +
      types.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join('');
    const total = state.patches.reduce((s, p) => s + p.area_km2, 0);
    $("patchStat").textContent =
      `${state.patches.length} 个斑块 · 合计 ${total.toFixed(3)} km²` +
      (d.excluded_pixels ? ` · ${d.excluded_pixels} 像元小于最小制图单元已剔除` : "");
    renderPatches();
  } catch (e) {
    list.innerHTML = `<div class="hint">斑块提取失败：${esc(e.message)}</div>`;
  }
}

function renderPatches() {
  const list = $("patchList");
  const f = $("patchFilter").value;
  let rows = state.patches;
  if (f) rows = rows.filter(p => p.label === f);
  if (!rows.length) { list.innerHTML = '<div class="hint">没有符合条件的斑块</div>'; return; }
  list.innerHTML = `<table style="width:100%;border-collapse:collapse">
    <tr><th style="text-align:left;padding:4px 6px;color:var(--text-3);font-weight:400">#</th>
        <th style="text-align:left;padding:4px 6px;color:var(--text-3);font-weight:400">类型</th>
        <th style="text-align:right;padding:4px 6px;color:var(--text-3);font-weight:400">面积 km²</th>
        <th style="text-align:right;padding:4px 6px;color:var(--text-3);font-weight:400">像元</th>
        <th style="text-align:right;padding:4px 6px;color:var(--text-3);font-weight:400">位置</th></tr>
    ${rows.slice(0, 60).map(p => `
      <tr data-idx="${p.idx}" style="cursor:pointer;border-top:1px solid var(--line)">
        <td style="padding:4px 6px;color:var(--text-3)">${p.idx + 1}</td>
        <td style="padding:4px 6px">${esc(p.label)}</td>
        <td style="padding:4px 6px;text-align:right;font-family:var(--font-mono)">${p.area_km2.toFixed(4)}</td>
        <td style="padding:4px 6px;text-align:right;color:var(--text-3)">${p.pixel_count}</td>
        <td style="padding:4px 6px;text-align:right;color:var(--text-3);font-family:var(--font-mono);font-size:11px">
          ${p.centroid[0].toFixed(4)}, ${p.centroid[1].toFixed(4)}</td>
      </tr>`).join("")}
  </table>${rows.length > 60 ? '<div class="hint">仅显示面积最大的 60 个，完整清单请导出 GeoJSON</div>' : ""}`;
  list.querySelectorAll("tr[data-idx]").forEach(tr => {
    tr.onclick = () => focusPatch(Number(tr.dataset.idx));
  });
}

function focusPatch(idx) {
  const p = state.patches.find(x => x.idx === idx);
  if (!p || !state.map) return;
  const [lon, lat] = p.centroid;
  state.map.flyTo({ center: [lon, lat], zoom: 14, duration: 800 });
  // 高亮圈：清掉旧的再画
  if (state.map.getLayer("patch-focus")) state.map.removeLayer("patch-focus");
  if (state.map.getSource("patch-focus")) state.map.removeSource("patch-focus");
  state.map.addSource("patch-focus", { type: "geojson", data: {
    type: "Feature", properties: {},
    geometry: { type: "Point", coordinates: [lon, lat] } } });
  state.map.addLayer({ id: "patch-focus", type: "circle", source: "patch-focus",
    paint: { "circle-radius": 9, "circle-color": "#22d3ee", "circle-opacity": 0.35,
             "circle-stroke-color": "#22d3ee", "circle-stroke-width": 2 } });
}

$("patchFilter").addEventListener("change", renderPatches);
$("btnPatchGeo").addEventListener("click", () => {
  if (!state.rid) return;
  window.open(`/api/results/${state.rid}/patches.geojson?min_pixels=9`, "_blank");
});

/* ---------------- 两期影像卷帘对比 ---------------- */
const swipe = { t1: null, t2: null, maps: [] };

function destroySwipe() {
  swipe.maps.forEach(m => m.remove());
  swipe.maps = [];
  swipe.t1 = swipe.t2 = null;
}

function initSwipe(im1, im2, bounds, y1, y2) {
  destroySwipe();
  if (!im1 || !im2 || !bounds) {
    $("swipeCard").style.display = "none";
    return;
  }
  $("swipeCard").style.display = "block";
  $("swipeLabelT1").textContent = `T1 · ${y1 || ""}`;
  $("swipeLabelT2").textContent = `T2 · ${y2 || ""}`;

  const mkStyle = (url) => ({ version: 8, sources: { im: { type: "raster",
      tiles: [url], tileSize: 256, maxzoom: 18 } },
    layers: [{ id: "im", type: "raster", source: "im" }] });

  const opt = { attributionControl: false, zoom: 11,
    center: [(bounds[0]+bounds[2])/2, (bounds[1]+bounds[3])/2] };

  // T2 在底层全幅；T1 在上层，通过裁剪宽度只显示左半
  swipe.t2 = new maplibregl.Map({ ...opt, container: "swipeT2", style: mkStyle(`/tiles/imagery/${im2}/{z}/{x}/{y}.png`) });
  swipe.t1 = new maplibregl.Map({ ...opt, container: "swipeT1", style: mkStyle(`/tiles/imagery/${im1}/{z}/{x}/{y}.png`) });
  swipe.maps = [swipe.t1, swipe.t2];
  const fit = (m) => m.fitBounds([[bounds[0], bounds[1]], [bounds[2], bounds[3]]], { padding: 0, duration: 0 });
  swipe.t2.on("load", () => fit(swipe.t2));
  swipe.t1.on("load", () => fit(swipe.t1));
  // 视图同步：任一地图移动，另一个跟随
  swipe.t1.on("move", () => { if (swipe.t2) { swipe.t2.jumpTo({ center: swipe.t1.getCenter(), zoom: swipe.t1.getZoom() }); } });
  swipe.t2.on("move", () => { if (swipe.t1) { swipe.t1.jumpTo({ center: swipe.t2.getCenter(), zoom: swipe.t2.getZoom() }); } });

  // 分割线：拖动改 T1 裁剪宽度
  const wrap = $("swipeWrap"), h = $("swipeHandle"), t1 = $("swipeT1");
  const setPos = (x) => {
    const r = wrap.getBoundingClientRect();
    const pct = Math.min(100, Math.max(0, (x - r.left) / r.width * 100));
    t1.style.clipPath = `inset(0 ${100 - pct}% 0 0)`;
    h.style.left = `${pct}%`;
  };
  const rect = () => wrap.getBoundingClientRect();
  setPos(rect().left + rect().width / 2);   // 初始 50%
  h.onmousedown = (e) => {
    e.preventDefault();
    const move = (ev) => setPos(ev.clientX);
    const up = () => { document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  };
  // 触屏
  h.ontouchstart = (e) => {
    const move = (ev) => setPos(ev.touches[0].clientX);
    const up = () => { document.removeEventListener("touchmove", move); document.removeEventListener("touchend", up); };
    document.addEventListener("touchmove", move, { passive: true });
    document.addEventListener("touchend", up);
  };
}

// 在 showResult 里挂接：initMap 之后
const _origShow = showResult;
showResult = async function(tid) {
  await _origShow(tid);
  try {
    const d = await api(`/api/tasks/${tid}/change`);
    if (d && d.result) {
      initSwipe(d.imagery_t1, d.imagery_t2, d.bounds, d.year_t1, d.year_t2);
    }
  } catch (e) { /* 卷帘失败不影响主展示 */ }
};
