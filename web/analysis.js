/* 专题分析图版：地图、地形联动、不确定性、多期与质量追溯 */
const $ = (id) => document.getElementById(id);
const VISUAL = {
  ice: "#58c9ed",
  debris: "#f4a65d",
  background: "#687b92",
  accent: "#67dceb",
  text: "#a8b8cc",
  textStrong: "#edf5fc",
  grid: "rgba(148,163,184,.12)",
  tooltipBg: "rgba(7,20,36,.96)",
};
const PAPER = {
  ice: "#218eaf",
  debris: "#d47835",
  accent: "#0e7e93",
  text: "#596b7b",
  textStrong: "#172733",
  grid: "rgba(41,62,78,.12)",
  tooltipBg: "rgba(17,30,41,.97)",
};
const EMPTY_PIXEL = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==";
const AXIS = {
  axisLine: { lineStyle: { color: "rgba(148,163,184,.30)" } },
  axisTick: { show: false },
  axisLabel: { color: VISUAL.text, fontSize: 13 },
  splitLine: { lineStyle: { color: VISUAL.grid } },
};
const PAPER_AXIS = {
  axisLine: { lineStyle: { color: "rgba(52,73,89,.28)" } },
  axisTick: { show: false },
  axisLabel: { color: PAPER.text, fontSize: 13 },
  splitLine: { lineStyle: { color: PAPER.grid } },
};
const charts = {};
const state = {
  seq: 0,
  rid: null,
  results: [],
  current: null,
  map: null,
  bounds: null,
  resultBounds: null,
  imageryId: null,
  metric: "elevation",
  zones: { elevation: [], slope: [] },
  slopeFine: [],
  activeZone: null,
  filterObjectUrl: null,
  terrainContext: null,
  series: [],
  baseMode: "image",
};

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (e) {}
    throw new Error(msg);
  }
  return r.json();
}

function num(v, digits = 3) {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
  return Number(v).toFixed(digits);
}

function nearestIndex(values, target) {
  if (!values.length || target === null || target === undefined) return 0;
  let best = 0;
  let distance = Infinity;
  values.forEach((value, index) => {
    const d = Math.abs(Number(value) - Number(target));
    if (d < distance) {
      distance = d;
      best = index;
    }
  });
  return best;
}

function initChart(id) {
  if (charts[id]) charts[id].dispose();
  charts[id] = echarts.init($(id), null, { renderer: "canvas" });
  return charts[id];
}

function resizeCharts() {
  Object.values(charts).forEach((chart) => chart && chart.resize());
  if (state.map) state.map.resize();
}

function showAtlasTab(name) {
  activateChapter(name);
}

function setMapStatus(text) {
  $("mapStatus").textContent = text || "";
}

function syncReportLink(rid) {
  $("btnReport").href = rid ? `/api/results/${rid}/report.pdf` : "#";
}

async function loadResult(rid) {
  const seq = ++state.seq;
  state.rid = Number(rid);
  state.current = state.results.find((item) => Number(item.id) === state.rid) || null;
  if (!state.current) return;
  state.resultBounds = null;
  showAtlasTab("overview");
  syncReportLink(state.rid);
  $("sysDot").className = "dot busy";
  $("sysText").textContent = "分析加载中";
  $("summaryHeadline").textContent = "正在生成摘要…";
  $("summaryFacts").innerHTML = "";
  $("summaryCaveat").textContent = "";

  try {
    const [stats, summary, elevation, slope, slopeFine, elevationDist, slopeDist, task, taskResult] = await Promise.all([
      api(`/api/results/${state.rid}/stats`),
      api(`/api/results/${state.rid}/analysis-summary`),
      api(`/api/results/${state.rid}/zonal?kind=elevation&step=100`),
      api(`/api/results/${state.rid}/zonal?kind=slope`),
      api(`/api/results/${state.rid}/zonal?kind=slope&step=5`),
      api(`/api/results/${state.rid}/distribution?kind=elevation&bins=24`),
      api(`/api/results/${state.rid}/distribution?kind=slope&bins=24`),
      api(`/api/tasks/${state.current.task_id}`),
      api(`/api/tasks/${state.current.task_id}/result`).catch(() => null),
    ]);
    if (seq !== state.seq) return;

    renderComposition(stats);
    renderMaterialSummary(stats);
    renderSummary(summary);
    state.zones.elevation = elevation.zones || [];
    state.zones.slope = slope.zones || [];
    state.slopeFine = slopeFine.zones || [];
    renderZoneChart();
    renderHypso(elevation, seq);
    renderBandComposition(elevation, seq);
    renderTerrainProfile(elevationDist, slopeDist);
    renderSlopeAtlas(state.slopeFine);
    renderScaleNote(stats);
    renderAtlasLead(stats);
    renderTrace(stats);

    state.imageryId = task.imagery_id;
    if (task.imagery_id) {
      const imagery = await api(`/api/imagery/${task.imagery_id}/meta`);
      if (seq !== state.seq) return;
      state.bounds = imagery.bounds;
      state.resultBounds = taskResult?.bounds || null;
      initMap(state.rid, task.imagery_id, state.resultBounds || imagery.bounds);
    } else {
      initMap(state.rid, null, null);
    }

    loadUncertainty(state.rid, seq);
    loadTerrainContext(state.rid, seq);
    loadSeries(state.rid, seq);
    $("sysDot").className = "dot";
    $("sysText").textContent = "就绪";
  } catch (e) {
    if (seq !== state.seq) return;
    $("sysDot").className = "dot";
    $("sysText").textContent = "分析失败";
    $("summaryHeadline").textContent = "分析加载失败";
    $("summaryCaveat").textContent = e.message;
  }
}

function renderComposition(stats) {
  const ice = Number(stats.bare_ice_area_km2) || 0;
  const debris = Number(stats.debris_area_km2) || 0;
  const glacier = Number(stats.glacier_area_km2) || (ice + debris);
  const background = Number(stats.area_km2_background) || 0;
  const total = glacier + background;
  const ratio = stats.debris_ratio == null ? null : Number(stats.debris_ratio) * 100;
  const items = [
    { name: "裸冰", value: ice, color: VISUAL.ice },
    { name: "表碛", value: debris, color: VISUAL.debris },
    { name: "背景", value: background, color: VISUAL.background },
  ];

  const chart = initChart("chartComposition");
  chart.setOption({
    animationDuration: 560,
    animationEasing: "cubicOut",
    tooltip: {
      trigger: "item",
      backgroundColor: VISUAL.tooltipBg,
      borderColor: "rgba(126,206,233,.22)",
      textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
      formatter: (item) => {
        const pct = total > 0 ? item.value / total * 100 : 0;
        return `${item.marker}${item.name}<br/>` +
          `${num(item.value, 3)} km² · ${pct.toFixed(2)}%`;
      },
    },
    title: {
      text: ratio == null ? "—" : `${ratio.toFixed(2)}%`,
      subtext: "表碛率",
      left: "center",
      top: "38%",
      textStyle: {
        color: VISUAL.textStrong, fontSize: 25, fontWeight: 680,
        fontFamily: '"SF Mono", "JetBrains Mono", Consolas, monospace',
      },
      subtextStyle: { color: VISUAL.text, fontSize: 12, lineHeight: 22 },
      itemGap: 4,
    },
    series: [{
      type: "pie",
      radius: ["58%", "79%"],
      center: ["50%", "51%"],
      startAngle: 92,
      clockwise: true,
      itemStyle: {
        borderColor: "rgba(9,24,41,.96)",
        borderWidth: 4,
        borderRadius: 3,
      },
      label: { show: false },
      emphasis: {
        scaleSize: 4,
        itemStyle: { shadowBlur: 18, shadowColor: "rgba(0,0,0,.32)" },
      },
      data: items.filter((item) => item.value > 0).map((item) => ({
        name: item.name,
        value: +item.value.toFixed(6),
        itemStyle: { color: item.color },
      })),
    }],
  }, true);

  $("compositionTotal").textContent = `${num(glacier, 3)} km²`;
  $("compositionLegend").innerHTML = items.map((item) => {
    const pct = total > 0 ? item.value / total * 100 : 0;
    return `
      <div class="composition-item">
        <i style="background:${item.color}"></i>
        <span class="name">${item.name}</span>
        <span class="value">${num(item.value, 3)} km² · ${pct.toFixed(1)}%</span>
      </div>`;
  }).join("");
}

function renderMaterialSummary(stats) {
  const ice = Number(stats.bare_ice_area_km2) || 0;
  const debris = Number(stats.debris_area_km2) || 0;
  const glacier = Number(stats.glacier_area_km2) || (ice + debris);
  const background = Number(stats.area_km2_background) || 0;
  const total = glacier + background;
  const ratio = stats.debris_ratio == null ? null : Number(stats.debris_ratio) * 100;
  const backgroundPct = total > 0 ? background / total * 100 : null;
  $("materialSummary").innerHTML = `
    <div class="material-stat">
      <span>冰川总面积</span>
      <b>${num(glacier, 3)} <small>km²</small></b>
      <small>裸冰 ${num(ice, 3)} · 表碛 ${num(debris, 3)} km²</small>
    </div>
    <div class="material-stat">
      <span>表碛覆盖率</span>
      <b>${ratio == null ? "—" : ratio.toFixed(2)}${ratio == null ? "" : " <small>%</small>"}</b>
      <small>按冰川面积计算，不含非冰川背景</small>
    </div>
    <div class="material-stat">
      <span>背景面积</span>
      <b>${num(background, 3)} <small>km²</small></b>
      <small>占分析区 ${backgroundPct == null ? "—" : backgroundPct.toFixed(1) + "%"}</small>
    </div>`;
}

function renderBandComposition(data, seq) {
  if (seq !== state.seq) return;
  const chart = initChart("chartBandComposition");
  const zones = (data.zones || []).filter((zone) =>
    Number(zone.pixel_count) > 0 || Number(zone.glacier_km2) > 0);
  if (!zones.length) {
    chart.setOption({
      title: {
        text: "本成果无可用高程分带",
        left: "center", top: "middle",
        textStyle: { color: PAPER.text, fontSize: 13, fontWeight: 500 },
      },
    }, true);
    $("bandCompositionNote").textContent = "缺少高程分带统计，分类构成仍可查看。";
    return;
  }
  const labels = zones.map((zone) => `${zone.lower}–${zone.upper}`);
  const ice = zones.map((zone) => +(Number(zone.bare_ice_km2) || 0).toFixed(3));
  const debris = zones.map((zone) => +(Number(zone.debris_km2) || 0).toFixed(3));
  chart.setOption({
    backgroundColor: "transparent",
    animationDuration: 480,
    animationEasing: "cubicOut",
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      backgroundColor: PAPER.tooltipBg,
      borderColor: "rgba(126,206,233,.22)",
      textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
      formatter: (items) => {
        const i = items[0].dataIndex;
        const zone = zones[i];
        return `${zone.lower}–${zone.upper} m<br/>` +
          `裸冰 ${num(zone.bare_ice_km2, 3)} km²<br/>` +
          `表碛 ${num(zone.debris_km2, 3)} km²<br/>` +
          `表碛率 ${zone.debris_ratio == null ? "—" : num(zone.debris_ratio * 100, 1) + "%"}`;
      },
    },
    legend: {
      top: 2, right: 6, data: ["裸冰", "表碛"],
      textStyle: { color: PAPER.text, fontSize: 13 },
      itemWidth: 12, itemHeight: 9,
    },
    grid: { left: 68, right: 22, top: 48, bottom: 52 },
    xAxis: {
      type: "category", data: labels,
      ...PAPER_AXIS,
      axisLabel: {
        color: PAPER.text, fontSize: 12.5, interval: 0,
        rotate: zones.length > 10 ? 35 : 0,
      },
    },
    yAxis: {
      type: "value", name: "面积 km²",
      nameTextStyle: { color: PAPER.text, fontSize: 12.5 },
      ...PAPER_AXIS,
    },
    series: [
      {
        name: "裸冰", type: "bar", stack: "material", data: ice,
        barMaxWidth: 34,
        itemStyle: { color: PAPER.ice, borderRadius: [0, 0, 3, 3] },
      },
      {
        name: "表碛", type: "bar", stack: "material", data: debris,
        barMaxWidth: 34,
        itemStyle: { color: PAPER.debris, borderRadius: [3, 3, 0, 0] },
      },
    ],
  }, true);
  const peak = zones.reduce((best, zone) =>
    (!best || Number(zone.glacier_km2) > Number(best.glacier_km2)) ? zone : best, null);
  const debrisZones = zones.filter((zone) => Number(zone.debris_km2) > 0);
  $("bandCompositionNote").textContent = peak
    ? `冰川面积最大的高程带为 ${peak.lower}–${peak.upper} m（${num(peak.glacier_km2, 3)} km²）；` +
      (debrisZones.length
        ? `表碛出现在 ${debrisZones.length} 个高程带。`
        : "本成果未检出表碛，仅显示裸冰面积。")
    : "";
}

function renderSummary(summary) {
  $("summaryHeadline").textContent = summary.headline || "当前成果已完成分析";
  $("summaryFacts").innerHTML = (summary.facts || [])
    .map((fact) => `<span>${esc(fact)}</span>`).join("");
  $("summaryCaveat").textContent = summary.caveat || "";
}

function renderAtlasLead(stats) {
  const glacier = Number(stats.glacier_area_km2) || 0;
  const ratio = stats.debris_ratio == null ? null : Number(stats.debris_ratio) * 100;
  const debrisZones = (state.zones.elevation || [])
    .filter((zone) => Number(zone.debris_km2) > 0);
  const topDebris = debrisZones.reduce((best, zone) =>
    (!best || Number(zone.debris_km2) > Number(best.debris_km2))
      ? zone : best, null);
  const slopeStats = slopeRosetteStats(state.slopeFine);
  const debrisText = ratio == null
    ? "表碛率未记录"
    : topDebris
      ? `表碛率 ${ratio.toFixed(2)}%，主要集中在 ${topDebris.lower}–${topDebris.upper} m`
      : `表碛率 ${ratio.toFixed(2)}%，本区未检出表碛`;
  $("atlasLead").innerHTML =
    `<b>本区冰川 ${num(glacier, 3)} km²</b>，${debrisText}；` +
    `坡度面积加权中位数为 ${num(slopeStats.median, 1)}°。` +
    ` 点击图表中的分带可回到主图查看对应像元。`;
}

function rosettePoint(cx, cy, radius, degrees) {
  const radians = degrees * Math.PI / 180;
  return [
    cx + radius * Math.cos(radians),
    cy - radius * Math.sin(radians),
  ];
}

function rosetteArcPath(cx, cy, radius, start, end) {
  const [x0, y0] = rosettePoint(cx, cy, radius, start);
  const [x1, y1] = rosettePoint(cx, cy, radius, end);
  // 屏幕坐标中逆时针扫过，恰好对应 0° 向右、90° 向上。
  return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${radius.toFixed(2)} ` +
    `${radius.toFixed(2)} 0 0 0 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
}

function slopeRosetteLayout(width, height, compact) {
  const showSummary = !compact && width >= 560;
  const radius = Math.max(
    86, Math.min(height * 0.75, showSummary ? width * 0.40 : width * 0.76));
  return {
    showSummary,
    radius,
    cx: showSummary ? Math.max(58, width * 0.10) : Math.max(48, width * 0.12),
    cy: height - (compact ? 48 : 60),
  };
}

function slopeZoneAtPoint(chart, x, y, zones, compact) {
  if (!chart || !Number.isFinite(x) || !Number.isFinite(y)) return null;
  const layout = slopeRosetteLayout(
    chart.getWidth(), chart.getHeight(), compact);
  const dx = Number(x) - layout.cx;
  const dy = layout.cy - Number(y);
  if (dx < 0 || dy < 0) return null;
  const distance = Math.hypot(dx, dy);
  if (distance > layout.radius + 3) return null;
  const angle = Math.atan2(dy, dx) * 180 / Math.PI;
  return zones.find((zone) =>
    angle >= Number(zone.lower) && angle < Number(zone.upper)) || null;
}

function slopeRosetteStats(zones) {
  const valid = (zones || []).filter((zone) => Number(zone.glacier_km2) > 0);
  const iceTotal = valid.reduce(
    (sum, zone) => sum + (Number(zone.bare_ice_km2) || 0), 0);
  const debrisTotal = valid.reduce(
    (sum, zone) => sum + (Number(zone.debris_km2) || 0), 0);
  const glacierTotal = iceTotal + debrisTotal;
  const peak = valid.reduce((best, zone) =>
    (!best || Number(zone.glacier_km2) > Number(best.glacier_km2))
      ? zone : best, null);
  let weighted = 0;
  valid.forEach((zone) => {
    const center = (Number(zone.lower) + Number(zone.upper)) / 2;
    weighted += center * (Number(zone.glacier_km2) || 0);
  });
  return {
    zones: valid,
    iceTotal,
    debrisTotal,
    glacierTotal,
    peak,
    median: glacierTotal > 0 ? weighted / glacierTotal : null,
  };
}

function buildSlopeRosetteOption(zones, compact, chart, paper = false) {
  const stats = slopeRosetteStats(zones);
  const theme = paper ? PAPER : VISUAL;
  if (!stats.zones.length) {
    return {
      title: {
        text: "本成果无可用坡度分带数据", left: "center", top: "middle",
        textStyle: { color: "#93a4bd", fontSize: 12, fontWeight: 400 },
      },
    };
  }
  const maxArea = Math.max(
    ...stats.zones.map((zone) => Number(zone.glacier_km2) || 0), 0.000001);

  const guideSeries = {
    name: "坡度扇区",
    type: "custom",
    coordinateSystem: "none",
    clip: false,
    data: [{}],
    renderItem: (params, api) => {
      const width = api.getWidth();
      const height = api.getHeight();
      const { showSummary, radius, cx, cy } =
        slopeRosetteLayout(width, height, compact);
      const children = [];

      stats.zones.forEach((zone) => {
        const gap = Math.min(
          0.55, (Number(zone.upper) - Number(zone.lower)) * 0.08);
        const start = Math.max(0, Number(zone.lower) + gap);
        const end = Math.min(90, Number(zone.upper) - gap);
        const ice = Number(zone.bare_ice_km2) || 0;
        const debris = Number(zone.debris_km2) || 0;
        const total = ice + debris;
        if (end <= start || total <= 0) return;
        const iceRadius = radius * Math.min(1, ice / maxArea);
        const totalRadius = radius * Math.min(1, total / maxArea);
        if (ice > 0) {
          children.push({
            type: "sector",
            shape: {
              cx,
              cy,
              r0: 0,
              r: iceRadius,
              startAngle: -end * Math.PI / 180,
              endAngle: -start * Math.PI / 180,
              clockwise: true,
            },
            style: {
              fill: paper ? "rgba(33,142,175,.82)" : "rgba(70,190,229,.78)",
              stroke: paper ? "rgba(247,251,252,.92)" : "rgba(212,248,255,.64)",
              lineWidth: 0.65,
            },
          });
        }
        if (debris > 0) {
          children.push({
            type: "sector",
            shape: {
              cx,
              cy,
              r0: iceRadius,
              r: totalRadius,
              startAngle: -end * Math.PI / 180,
              endAngle: -start * Math.PI / 180,
              clockwise: true,
            },
            style: {
              fill: paper ? "rgba(212,120,53,.94)" : "rgba(244,166,93,.94)",
              stroke: paper ? "rgba(255,249,243,.94)" : "rgba(255,238,219,.72)",
              lineWidth: 0.65,
            },
          });
        }
      });

      const contour = stats.zones.map((zone, index) => {
        const total = Number(zone.glacier_km2) || 0;
        const r = radius * Math.min(1, total / maxArea);
        const angle = (Number(zone.lower) + Number(zone.upper)) / 2;
        const [x, y] = rosettePoint(cx, cy, r, angle);
        return `${index ? "L" : "M"} ${x.toFixed(2)} ${y.toFixed(2)}`;
      }).join(" ");
      if (contour) {
        children.push({
          type: "path",
          shape: { path: contour },
          style: { fill: "none", stroke: theme.accent, lineWidth: 7, opacity: .08 },
        });
        children.push({
          type: "path",
          shape: { path: contour },
          style: { fill: "none", stroke: theme.accent, lineWidth: 1.8, opacity: .90 },
        });
      }

      const gridColor = paper ? "rgba(52,73,89,.13)" : "rgba(157,184,210,.22)";
      const majorColor = paper ? "rgba(52,73,89,.24)" : "rgba(170,204,226,.34)";

      for (let angle = 0; angle <= 90; angle += 15) {
        const major = angle % 15 === 0;
        const [x, y] = rosettePoint(cx, cy, radius, angle);
        children.push({
          type: "line",
          shape: { x1: cx, y1: cy, x2: x, y2: y },
          style: {
            stroke: major ? majorColor : gridColor,
            lineWidth: major ? 1 : 0.65,
            opacity: major ? 0.92 : 0.58,
          },
        });
      }
      [0.25, 0.5, 0.75, 1].forEach((ratio, index) => {
        children.push({
          type: "path",
          shape: { path: rosetteArcPath(cx, cy, radius * ratio, 0, 90) },
          style: {
            stroke: index === 3 ? "rgba(196,225,241,.56)" : gridColor,
            lineWidth: index === 3 ? 1.2 : 0.8,
            fill: "none",
          },
        });
      });
      for (let angle = 0; angle <= 90; angle += 15) {
        const [x, y] = rosettePoint(cx, cy, radius + (compact ? 18 : 22), angle);
        const align = angle === 0 ? "left" : angle === 90 ? "center" : "center";
        children.push({
          type: "text",
          x,
          y,
          style: {
            text: `${angle}°`,
            fill: angle % 30 === 0 ? theme.textStrong : theme.text,
            font: `${compact ? 12 : 13}px "Segoe UI", sans-serif`,
            align,
            verticalAlign: angle === 90 ? "bottom" : "middle",
          },
        });
      }
      const [maxX, maxY] = rosettePoint(cx, cy, radius * 0.54, 42);
      children.push({
        type: "text",
        x: maxX + 6,
        y: maxY,
        style: {
          text: `${maxArea.toFixed(2)} km²`,
          fill: theme.text,
          font: `${compact ? 11.5 : 12.5}px "Segoe UI", sans-serif`,
          align: "left",
          verticalAlign: "middle",
        },
      });
      children.push({
        type: "circle",
        shape: { cx, cy, r: 2.2 },
        style: { fill: theme.textStrong, opacity: 0.95 },
      });

      if (showSummary) {
        const x = cx + radius + 58;
        const top = Math.max(76, cy - radius * 0.68);
        const peakLabel = stats.peak
          ? `${stats.peak.lower}–${stats.peak.upper}°`
          : "—";
        const peakShare = stats.peak && stats.glacierTotal > 0
          ? Number(stats.peak.glacier_km2) / stats.glacierTotal * 100 : 0;
        children.push({
          type: "line",
          shape: { x1: x - 22, y1: top - 8, x2: x - 22, y2: top + 144 },
          style: { stroke: "rgba(126,191,218,.18)", lineWidth: 1 },
        });
        [
          ["主峰坡度", peakLabel, theme.textStrong, 20],
          ["占冰川面积", `${peakShare.toFixed(1)}%`, theme.text, 14],
          ["面积加权中位坡度", `${num(stats.median, 1)}°`, theme.text, 14],
          ["裸冰面积", `${num(stats.iceTotal, 3)} km²`, theme.ice, 15],
          ["表碛面积", stats.debrisTotal > 0
            ? `${num(stats.debrisTotal, 3)} km²`
            : "0.000 km² · 未检出", stats.debrisTotal > 0
            ? theme.debris : theme.text, 15],
        ].forEach(([label, value, color, size], index) => {
          const y = top + index * 34;
          children.push({
            type: "text",
            x,
            y,
            style: {
              text: label,
              fill: theme.text,
              font: '12.5px "Segoe UI", sans-serif',
              verticalAlign: "top",
            },
          });
          children.push({
            type: "text",
            x,
            y: y + 16,
            style: {
              text: value,
              fill: color,
              font: `600 ${size}px "Segoe UI", sans-serif`,
              verticalAlign: "top",
            },
          });
        });
      }
      return { type: "group", children };
    },
  };

  return {
    backgroundColor: "transparent",
    animationDuration: 480,
    animationEasing: "cubicOut",
    tooltip: {
      trigger: "item",
      backgroundColor: PAPER.tooltipBg,
      borderColor: "rgba(126,206,233,.22)",
      textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
      formatter: (params) => {
        const event = params.event || {};
        const zone = slopeZoneAtPoint(
          chart,
          event.offsetX == null ? event.zrX : event.offsetX,
          event.offsetY == null ? event.zrY : event.offsetY,
          stats.zones,
          compact,
        );
        if (!zone) return "";
        const ratio = Number(zone.debris_ratio) * 100;
        return `坡度 ${zone.lower}–${zone.upper}°<br/>` +
          `裸冰 ${num(zone.bare_ice_km2, 3)} km²<br/>` +
          `表碛 ${num(zone.debris_km2, 3)} km²<br/>` +
          `表碛率 ${num(ratio, 1)}%<br/>` +
          `<span style="color:${VISUAL.text}">${zone.pixel_count} 有效像元</span>`;
      },
    },
    series: [guideSeries],
  };
}

function renderZoneChart() {
  const kind = state.metric;
  const chart = initChart("chartZone");
  if (kind === "slope") {
    const zones = (state.slopeFine.length
      ? state.slopeFine : state.zones.slope).filter(
      (zone) => Number(zone.pixel_count) > 0 || Number(zone.glacier_km2) > 0);
    const stats = slopeRosetteStats(zones);
    chart.setOption(buildSlopeRosetteOption(zones, true, chart), true);
    chart.off("click");
    chart.on("click", (params) => {
      const event = params.event || {};
      const zone = slopeZoneAtPoint(
        chart,
        event.offsetX == null ? event.zrX : event.offsetX,
        event.offsetY == null ? event.zrY : event.offsetY,
        zones,
        true,
      );
      if (zone) applyTerrainZone("slope", zone);
    });
    chart.getZr().setCursorStyle("pointer");
    $("zoneNote").textContent = stats.debrisTotal > 0
      ? `当前为坡度 5° 扇区。角度为坡度，径长为面积；点击扇区可在主图查看对应范围。`
      : `当前为坡度 5° 扇区。本区未检出表碛，仅以蓝色扇区显示裸冰面积；点击仍可联动主图。`;
    return;
  }
  const zones = (state.zones[kind] || []).filter(
    (zone) => Number(zone.pixel_count) > 0 || Number(zone.glacier_km2) > 0);
  if (!zones.length) {
    chart.setOption({
      title: { text: "本成果无可用分带数据", left: "center", top: "middle",
        textStyle: { color: "#93a4bd", fontSize: 12, fontWeight: 400 } },
    });
    return;
  }
  const unit = kind === "elevation" ? " m" : "°";
  const labels = zones.map((z) => `${z.lower}–${z.upper}${unit}`);
  const ice = zones.map((z) => +(Number(z.bare_ice_km2) || 0).toFixed(3));
  const debris = zones.map((z) => +(Number(z.debris_km2) || 0).toFixed(3));
  const ratio = zones.map((z) => +((Number(z.debris_ratio) || 0) * 100).toFixed(2));
  const tooltip = {
    trigger: "axis",
    axisPointer: { type: "shadow" },
    backgroundColor: VISUAL.tooltipBg,
    borderColor: "rgba(126,206,233,.22)",
    textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
    formatter: (items) => {
      const i = items[0].dataIndex;
      return `${labels[i]}<br/>裸冰 ${ice[i]} km²<br/>表碛 ${debris[i]} km²<br/>` +
        `表碛率 ${ratio[i]}%<br/><span style="color:${VISUAL.text}">${zones[i].pixel_count} 有效像元</span>`;
    },
  };
  const legend = {
    top: 2, right: 2, data: ["裸冰", "表碛", "表碛率"],
    textStyle: { color: VISUAL.text, fontSize: 12 }, itemWidth: 12, itemHeight: 9,
  };
  let option;
  if (kind === "elevation") {
    option = {
      animationDuration: 450,
      backgroundColor: "transparent",
      tooltip,
      legend,
      grid: { left: 102, right: 50, top: 62, bottom: 34 },
      xAxis: [
        {
          type: "value", name: "km²", nameTextStyle: { color: VISUAL.text, fontSize: 12.5 },
          ...AXIS, axisLabel: { color: VISUAL.text, fontSize: 12.5 },
        },
        {
          type: "value", name: "表碛率 %", max: 100, position: "top",
          ...AXIS, axisLabel: { color: VISUAL.accent, fontSize: 12.5 },
          splitLine: { show: false },
        },
      ],
      yAxis: {
        type: "category", data: labels, ...AXIS,
        axisLabel: { color: "#c9d8e8", fontSize: 12, margin: 10 },
      },
      series: [
        { name: "裸冰", type: "bar", stack: "area", data: ice,
          itemStyle: { color: VISUAL.ice, borderRadius: [3, 0, 0, 3] }, barMaxWidth: 32 },
        { name: "表碛", type: "bar", stack: "area", data: debris,
          itemStyle: { color: VISUAL.debris, borderRadius: [0, 3, 3, 0] }, barMaxWidth: 32 },
        { name: "表碛率", type: "line", xAxisIndex: 1, data: ratio,
          symbolSize: 7, lineStyle: { width: 2.2, color: VISUAL.accent },
          itemStyle: { color: VISUAL.accent } },
      ],
    };
  } else {
    option = {
      animationDuration: 450,
      backgroundColor: "transparent",
      tooltip,
      legend,
      grid: { left: 50, right: 50, top: 46, bottom: 58 },
      xAxis: {
        type: "category", data: labels, ...AXIS,
        axisLabel: {
          color: VISUAL.text, fontSize: 12.5, interval: 0,
          rotate: labels.length > 5 ? 34 : 0,
        },
      },
      yAxis: [
        { type: "value", name: "km²", nameTextStyle: { color: VISUAL.text, fontSize: 12.5 }, ...AXIS },
        {
          type: "value", name: "表碛率 %", max: 100, ...AXIS,
          axisLabel: { color: VISUAL.accent, fontSize: 12.5 },
          splitLine: { show: false },
        },
      ],
      series: [
        { name: "裸冰", type: "bar", stack: "area", data: ice,
          itemStyle: { color: VISUAL.ice, borderRadius: [3, 3, 0, 0] }, barMaxWidth: 34 },
        { name: "表碛", type: "bar", stack: "area", data: debris,
          itemStyle: { color: VISUAL.debris, borderRadius: [3, 3, 0, 0] }, barMaxWidth: 34 },
        { name: "表碛率", type: "line", yAxisIndex: 1, data: ratio,
          symbolSize: 7, lineStyle: { width: 2.2, color: VISUAL.accent },
          itemStyle: { color: VISUAL.accent } },
      ],
    };
  }
  chart.setOption({
    ...option,
  }, true);
  chart.off("click");
  chart.on("click", (params) => {
    if (params.dataIndex == null) return;
    applyTerrainZone(kind, zones[params.dataIndex]);
  });
  $("zoneNote").textContent =
    `当前为${kind === "elevation" ? "高程 100m" : "坡度 5°"}分带。` +
    `点击条形可在主图查看该范围；条长为分类面积，折线为表碛率。`;
}

function renderHypso(data, seq) {
  if (seq !== state.seq) return;
  const chart = initChart("chartHypso");
  const zones = data.zones || [];
  if (!zones.length) return;
  const labels = zones.map((z) => `${z.lower}–${z.upper}`);
  const ice = zones.map((z) => +(Number(z.bare_ice_km2) || 0).toFixed(3));
  const debris = zones.map((z) => +(Number(z.debris_km2) || 0).toFixed(3));
  const total = zones.reduce((sum, z) => sum + (Number(z.glacier_km2) || 0), 0);
  let cumulative = 0;
  const cum = zones.map((z) => {
    cumulative += Number(z.glacier_km2) || 0;
    return +(total > 0 ? cumulative / total * 100 : 0).toFixed(2);
  });
  chart.setOption({
    backgroundColor: "transparent",
    animationDuration: 520,
    animationEasing: "cubicOut",
    tooltip: {
      trigger: "axis",
      backgroundColor: PAPER.tooltipBg,
      borderColor: "rgba(126,206,233,.22)",
      textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
      formatter: (items) => {
        const i = items[0].dataIndex;
        return `${labels[i]} m<br/>裸冰 ${ice[i]} km²<br/>表碛 ${debris[i]} km²<br/>` +
          `累积占比 ${cum[i]}%`;
      },
    },
    legend: {
      top: 2, right: 4, data: ["裸冰", "表碛", "累积占比"],
      textStyle: { color: PAPER.text, fontSize: 13 }, itemWidth: 12, itemHeight: 9,
    },
    grid: { left: 110, right: 56, top: 54, bottom: 38 },
    xAxis: [
      {
        type: "value", name: "km²",
        nameTextStyle: { color: PAPER.text, fontSize: 12.5 },
        ...PAPER_AXIS,
      },
      {
        type: "value", name: "累积 %", max: 100, ...PAPER_AXIS,
        position: "top",
        axisLabel: { color: PAPER.accent, fontSize: 12.5 },
        splitLine: { show: false },
      },
    ],
    yAxis: {
      type: "category", data: labels, ...PAPER_AXIS,
      axisLabel: { color: PAPER.textStrong, fontSize: 12.5, margin: 10 },
    },
    series: [
      {
        name: "裸冰", type: "bar", stack: "h", data: ice,
        itemStyle: { color: PAPER.ice, borderRadius: [3, 0, 0, 3] },
        barMaxWidth: 22,
      },
      {
        name: "表碛", type: "bar", stack: "h", data: debris,
        itemStyle: { color: PAPER.debris, borderRadius: [0, 3, 3, 0] },
        barMaxWidth: 22,
      },
      {
        name: "累积占比", type: "line", xAxisIndex: 1, data: cum,
        symbolSize: 5, smooth: true,
        lineStyle: { width: 2.1, color: PAPER.accent },
        itemStyle: { color: PAPER.accent },
      },
    ],
  }, true);
  const span = zones.length ? zones[zones.length - 1].upper - zones[0].lower : 0;
  $("hypsoNote").textContent =
    `高程跨度 ${span} m，每 100 m 一档，共 ${zones.length} 档。` +
    `折线表示面积在高程上的分配，不表示冰川升降趋势。`;
}

function weightedMedianFromDensity(centers, densities) {
  const total = densities.reduce((sum, value) => sum + Number(value || 0), 0);
  if (!total) return null;
  let acc = 0;
  for (let i = 0; i < centers.length; i += 1) {
    acc += Number(densities[i] || 0);
    if (acc >= total / 2) return Number(centers[i]);
  }
  return Number(centers[centers.length - 1]);
}

function renderTerrainProfile(elevationData, slopeData) {
  const chart = initChart("chartTerrainProfile");
  const elevCenters = (elevationData.centers || []).map((v) => Math.round(v));
  const slopeCenters = (slopeData.centers || []).map((v) => Number(v).toFixed(1));
  const iceElev = (elevationData.bare_ice || []).map((x) => x.density || 0);
  const debElev = (elevationData.debris || []).map((x) => x.density || 0);
  const iceSlope = (slopeData.bare_ice || []).map((x) => x.density || 0);
  const debSlope = (slopeData.debris || []).map((x) => x.density || 0);
  const iceElevMed = weightedMedianFromDensity(elevCenters, iceElev);
  const debElevMed = weightedMedianFromDensity(elevCenters, debElev);
  const iceSlopeMed = weightedMedianFromDensity(slopeCenters, iceSlope);
  const debSlopeMed = weightedMedianFromDensity(slopeCenters, debSlope);
  const commonAxis = (data, name) => ({
    type: "category", data, ...PAPER_AXIS,
    name, nameLocation: "middle", nameGap: 28,
    nameTextStyle: { color: PAPER.text, fontSize: 12.5 },
    axisLabel: {
      color: PAPER.text, fontSize: 12.5,
      interval: Math.max(0, Math.floor(data.length / 7)),
    },
  });
  const commonY = {
    type: "value", ...PAPER_AXIS,
    axisLabel: { show: false }, splitLine: { show: false },
    axisLine: { show: false }, axisTick: { show: false },
  };
  const gradient = (color) => ({
    type: "linear", x: 0, y: 0, x2: 0, y2: 1,
    colorStops: [
      { offset: 0, color: `${color}55` },
      { offset: 1, color: `${color}05` },
    ],
  });
  const series = (name, xAxisIndex, data, color, median) => ({
    name, type: "line", xAxisIndex, yAxisIndex: xAxisIndex,
    data, smooth: 0.35, symbol: "none",
    lineStyle: { width: 2.4, color },
    areaStyle: { color: gradient(color) },
    emphasis: { focus: "series" },
    markLine: median == null ? undefined : {
      silent: true, symbol: "none",
      lineStyle: { color, width: 1, type: "dashed", opacity: .8 },
      label: { color, fontSize: 11, formatter: `${Math.round(median)}` },
      data: [{ xAxis: nearestIndex(
        xAxisIndex === 0 ? elevCenters : slopeCenters, median) }],
    },
  });
  chart.setOption({
    backgroundColor: "transparent",
    animationDuration: 500,
    title: [
      { text: "(a) 高程分布", left: "24%", top: 4,
        textStyle: { color: PAPER.textStrong, fontSize: 14, fontWeight: 650 } },
      { text: "(b) 坡度分布", left: "74%", top: 4,
        textStyle: { color: PAPER.textStrong, fontSize: 14, fontWeight: 650 } },
    ],
    tooltip: {
      trigger: "axis",
      backgroundColor: PAPER.tooltipBg,
      borderColor: "rgba(126,206,233,.22)",
      textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
      formatter: (items) => {
        if (!items.length) return "";
        const idx = items[0].dataIndex;
        return `${items.map((item) => `${item.marker}${item.seriesName}：${Number(item.value).toFixed(6)}`).join("<br/>")}`;
      },
    },
    legend: {
      top: 2, right: 2, data: ["裸冰", "表碛"],
      textStyle: { color: PAPER.text, fontSize: 13 },
      itemWidth: 12, itemHeight: 9,
    },
    grid: [
      { left: "7%", right: "55%", top: 54, bottom: 58 },
      { left: "57%", right: "5%", top: 54, bottom: 58 },
    ],
    xAxis: [
      { ...commonAxis(elevCenters, "高程 m"), gridIndex: 0 },
      { ...commonAxis(slopeCenters, "坡度 °"), gridIndex: 1 },
    ],
    yAxis: [
      { ...commonY, gridIndex: 0 },
      { ...commonY, gridIndex: 1 },
    ],
    series: [
      series("裸冰", 0, iceElev, PAPER.ice, iceElevMed),
      series("表碛", 0, debElev, PAPER.debris, debElevMed),
      series("裸冰", 1, iceSlope, PAPER.ice, iceSlopeMed),
      series("表碛", 1, debSlope, PAPER.debris, debSlopeMed),
    ],
  }, true);
  $("profileNote").textContent =
    `面积加权中位位置：裸冰高程 ${num(iceElevMed, 0)} m、坡度 ${num(iceSlopeMed, 1)}°；` +
    `表碛高程 ${num(debElevMed, 0)} m、坡度 ${num(debSlopeMed, 1)}°。` +
    `曲线为面积加权密度，虚线为中位位置。`;
}

function renderSlopeInsights(stats, zones) {
  const box = $("slopeInsights");
  if (!box) return;
  const valid = (zones || []).filter((zone) =>
    Number(zone.pixel_count) > 0 || Number(zone.glacier_km2) > 0);
  const ice = Number(stats.iceTotal) || 0;
  const debris = Number(stats.debrisTotal) || 0;
  const glacier = Number(stats.glacierTotal) || (ice + debris);
  const debrisPct = glacier > 0 ? debris / glacier * 100 : null;
  const peak = stats.peak;
  box.innerHTML = `
    <div class="slope-insight-kicker">SLOPE READING</div>
    <div class="slope-insight-title">坡度结构解读</div>
    <div class="slope-metrics">
      <div class="slope-metric">
        <span>面积加权中位坡度</span>
        <b>${stats.median == null ? "—" : num(stats.median, 1) + "°"}</b>
      </div>
      <div class="slope-metric">
        <span>面积最大坡度带</span>
        <b>${peak ? `${num(peak.lower, 0)}–${num(peak.upper, 0)}°` : "—"}</b>
      </div>
      <div class="slope-metric">
        <span>裸冰面积</span>
        <b>${num(ice, 3)} km²</b>
      </div>
      <div class="slope-metric">
        <span>表碛面积</span>
        <b>${num(debris, 3)} km²</b>
      </div>
      <div class="slope-metric">
        <span>坡度带内表碛占比</span>
        <b>${debrisPct == null ? "—" : debrisPct.toFixed(1) + "%"}</b>
      </div>
    </div>
    <div class="slope-insight-note">
      ${debris > 0
        ? `共 ${valid.length} 个有效坡度分带，橙色部分表示叠加在裸冰外侧的表碛面积。`
        : `共 ${valid.length} 个有效坡度分带；本区未检出表碛，因此只显示裸冰扇区。`}
      图中每个分带宽度为 5°，角度表示坡度，半径表示面积。
    </div>`;
}

function renderSlopeAtlas(zones) {
  const chart = initChart("chartSlopeAtlas");
  if (!zones.length) {
    chart.setOption({
      title: { text: "本成果无坡度数据", left: "center", top: "middle",
        textStyle: { color: PAPER.text, fontSize: 12, fontWeight: 400 } },
    });
    return;
  }
  const visible = zones.filter((zone) =>
    Number(zone.pixel_count) > 0 || Number(zone.glacier_km2) > 0);
  const stats = slopeRosetteStats(visible);
  chart.setOption(buildSlopeRosetteOption(visible, false, chart, true), true);
  chart.off("click");
  chart.on("click", (params) => {
    const event = params.event || {};
    const zone = slopeZoneAtPoint(
      chart,
      event.offsetX == null ? event.zrX : event.offsetX,
      event.offsetY == null ? event.zrY : event.offsetY,
      visible,
      false,
    );
    if (zone) applyTerrainZone("slope", zone);
  });
  chart.getZr().setCursorStyle("pointer");

  const status = $("slopeNoDebris");
  const chartDom = $("chartSlopeAtlas");
  chartDom.dataset.slopeNoDebris = String(stats.debrisTotal <= 0);
  if (status) {
    status.hidden = false;
    const noDebris = stats.debrisTotal <= 0;
    status.classList.toggle("is-empty", noDebris);
    status.textContent = noDebris
      ? "本区未检出表碛 · 仅显示裸冰"
      : `表碛 ${num(stats.debrisTotal, 3)} km²`;
  }
  renderSlopeInsights(stats, visible);
  $("slopeAtlasNote").textContent = stats.debrisTotal > 0
    ? `共 ${stats.zones.length} 个 5° 分带，角度为坡度、径长为面积；橙色段叠加在裸冰外侧。` +
      ` 面积加权中位坡度为 ${num(stats.median, 1)}°。`
    : `共 ${stats.zones.length} 个 5° 分带，角度为坡度、径长为面积。` +
      ` 本区未检出表碛，因此只显示裸冰扇区，不生成无意义的橙色空段；` +
      ` 面积加权中位坡度为 ${num(stats.median, 1)}°。`;
}

function renderAspect(context) {
  state.terrainContext = context;
  const figure = $("aspectFigure");
  if (!context.aspect_enabled) {
    figure.hidden = true;
    return;
  }
  figure.hidden = false;
  const zones = context.aspect_zones || [];
  const chart = initChart("chartAspect");
  chart.setOption({
    backgroundColor: "transparent",
    animationDuration: 520,
    animationEasing: "cubicOut",
    tooltip: {
      trigger: "axis", axisPointer: { type: "shadow" },
      backgroundColor: PAPER.tooltipBg,
      borderColor: "rgba(126,206,233,.22)",
      textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
    },
    legend: {
      top: 2, right: 4, data: ["裸冰", "表碛"],
      textStyle: { color: PAPER.text, fontSize: 13 }, itemWidth: 12, itemHeight: 9,
    },
    grid: { left: 54, right: 32, top: 48, bottom: 42 },
    xAxis: { type: "category", data: zones.map((z) => z.sector), ...PAPER_AXIS },
    yAxis: { type: "value", name: "km²", nameTextStyle: { color: PAPER.text, fontSize: 12.5 }, ...PAPER_AXIS },
    series: [
      { name: "裸冰", type: "bar", stack: "aspect",
        data: zones.map((z) => z.bare_ice_km2),
        itemStyle: { color: PAPER.ice, borderRadius: [3, 3, 0, 0] } },
      { name: "表碛", type: "bar", stack: "aspect",
        data: zones.map((z) => z.debris_km2),
        itemStyle: { color: PAPER.debris, borderRadius: [3, 3, 0, 0] } },
    ],
  }, true);
  $("aspectNote").textContent =
    `研究区 ${num(context.area_km2, 1)} km²，高程起伏 ${num(context.relief_m, 0)} m。` +
    "坡向由 DEM 派生的区域统计，用于大范围地形背景解释。";
}

async function loadTerrainContext(rid, seq) {
  try {
    const context = await api(`/api/results/${rid}/terrain-context`);
    if (seq !== state.seq) return;
    renderAspect(context);
  } catch (e) {
    if (seq !== state.seq) return;
    $("aspectFigure").hidden = true;
  }
}

async function loadSeries(rid, seq) {
  const tab = $("tabSeries");
  tab.hidden = true;
  state.series = [];
  try {
    const data = await api(`/api/analysis/series?result_id=${rid}&max_points=5`);
    if (seq !== state.seq) return;
    showSeries(data);
  } catch (e) {
    tab.hidden = true;
  }
}

function showSeries(data) {
  state.series = data.series || [];
  if (state.series.length < 2) {
    $("tabSeries").hidden = true;
    updateChapterNav();
    return;
  }
  $("tabSeries").hidden = false;
  $("seriesContent").innerHTML = `
    <div class="series-body">
      <div class="series-grid">
        <div class="figure chart-figure">
          <div class="figure-head"><h3>多期面积与表碛率</h3><span class="hint">共同有效交集口径</span></div>
          <div id="chartSeries" class="chart tall"></div>
        </div>
        <div class="figure chart-figure">
          <div class="figure-head"><h3>相邻时期间变化</h3><span class="hint">柱为阶段净变化，标签为年化变化</span></div>
          <div id="chartSeriesDelta" class="chart tall"></div>
        </div>
      </div>
      <div class="series-note" id="seriesNote"></div>
    </div>`;
  renderSeriesCharts(data);
  updateChapterNav();
}

function renderSeriesCharts(data) {
  const points = data.series || [];
  const labels = points.map((p) => p.label);
  const area = points.map((p) => Number(p.glacier_area_km2));
  const ratio = points.map((p) => Number(p.debris_ratio) * 100);
  const line = initChart("chartSeries");
  line.setOption({
    backgroundColor: "transparent",
    animationDuration: 560,
    animationEasing: "cubicOut",
    tooltip: {
      trigger: "axis",
      backgroundColor: PAPER.tooltipBg,
      borderColor: "rgba(126,206,233,.22)",
      textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
    },
    legend: {
      top: 2, right: 4, data: ["冰川面积", "表碛率"],
      textStyle: { color: PAPER.text, fontSize: 13 }, itemWidth: 12, itemHeight: 9,
    },
    grid: { left: 56, right: 56, top: 48, bottom: 60 },
    xAxis: { type: "category", data: labels, ...PAPER_AXIS,
      axisLabel: { color: PAPER.text, fontSize: 12.5, rotate: 24, interval: 0 } },
    yAxis: [
      { type: "value", name: "km²", nameTextStyle: { color: PAPER.text, fontSize: 12.5 }, ...PAPER_AXIS },
      { type: "value", name: "表碛率 %", max: 100, ...PAPER_AXIS,
        axisLabel: { color: PAPER.accent, fontSize: 12.5 }, splitLine: { show: false } },
    ],
    series: [
      { name: "冰川面积", type: "line", data: area, symbolSize: 7,
        lineStyle: { color: PAPER.ice, width: 3 }, itemStyle: { color: PAPER.ice },
        areaStyle: { color: "rgba(33,142,175,.10)" } },
      { name: "表碛率", type: "line", yAxisIndex: 1, data: ratio, symbolSize: 6,
        lineStyle: { color: PAPER.debris, width: 2.2 }, itemStyle: { color: PAPER.debris } },
    ],
  }, true);

  const deltaLabels = labels.slice(1).map((label, i) => `${labels[i]} → ${label}`);
  const deltas = points.slice(1).map((p, i) =>
    +(Number(p.glacier_area_km2) - Number(points[i].glacier_area_km2)).toFixed(4));
  const annual = points.slice(1).map((p, i) => {
    const t0 = Date.parse(points[i].timestamp);
    const t1 = Date.parse(p.timestamp);
    const years = (t1 - t0) / (365.25 * 24 * 3600 * 1000);
    return years > 0
      ? +((Number(p.glacier_area_km2) - Number(points[i].glacier_area_km2)) / years).toFixed(4)
      : null;
  });
  const deltaChart = initChart("chartSeriesDelta");
  deltaChart.setOption({
    backgroundColor: "transparent",
    tooltip: {
      trigger: "axis",
      backgroundColor: PAPER.tooltipBg,
      borderColor: "rgba(126,206,233,.22)",
      textStyle: { color: VISUAL.textStrong, fontSize: 12.5 },
      formatter: (items) => {
        const i = items[0].dataIndex;
        return `${deltaLabels[i]}<br/>阶段变化 ${deltas[i]} km²<br/>` +
          `年化 ${annual[i] == null ? "—" : annual[i] + " km²/年"}`;
      },
    },
    grid: { left: 60, right: 26, top: 38, bottom: 60 },
    xAxis: { type: "category", data: deltaLabels, ...PAPER_AXIS,
      axisLabel: { color: PAPER.text, fontSize: 12.5, rotate: 24, interval: 0 } },
    yAxis: { type: "value", name: "km²", nameTextStyle: { color: PAPER.text, fontSize: 12.5 }, ...PAPER_AXIS },
    series: [{
      type: "bar", data: deltas.map((value) => ({
        value,
        itemStyle: { color: value >= 0 ? "#55c9a5" : "#e78484", borderRadius: [3, 3, 0, 0] },
      })),
      label: {
        show: true, position: "top", color: PAPER.textStrong, fontSize: 11,
        formatter: (p) => annual[p.dataIndex] == null ? "" : `${annual[p.dataIndex]}/年`,
      },
    }],
  }, true);
  $("seriesNote").textContent =
    `共 ${points.length} 期，仅统计所有时相共同有效像元，交集面积 ` +
    `${num(data.common_area_km2, 3)} km²。不同范围、不同模型或重叠不足的成果不会进入本序列。`;
}

function renderScaleNote(stats) {
  const background = Number(stats.area_km2_background) || 0;
  const glacier = Number(stats.glacier_area_km2) || 0;
  const total = background + glacier;
  const note = $("slopeAtlasNote");
  if (!total) {
    if (note && !note.textContent) note.textContent = "";
    return;
  }
  const side = Math.sqrt(total).toFixed(1);
  const scale = total < 100
    ? `研究区约 ${total.toFixed(1)} km²（约 ${side}×${side} km）。小区域地形分带仅作局部参考，坡向统计未启用。`
    : `研究区约 ${total.toFixed(1)} km²（约 ${side}×${side} km），地形分带具备区域尺度参考价值。`;
  if (note) note.textContent = `${note.textContent} ${scale}`.trim();
}

function zoomForBounds(bounds, container) {
  const width = Math.max(120, container.clientWidth - 60);
  const height = Math.max(120, container.clientHeight - 94);
  const [west, south, east, north] = bounds.map(Number);
  const lonFraction = Math.max((east - west) / 360, 1e-9);
  const mercatorY = (lat) => {
    const rad = Math.max(-85, Math.min(85, lat)) * Math.PI / 180;
    return Math.log(Math.tan(Math.PI / 4 + rad / 2));
  };
  const latFraction = Math.max(
    Math.abs(mercatorY(north) - mercatorY(south)) / (2 * Math.PI), 1e-9);
  const zoomX = Math.log2(width / (512 * lonFraction));
  const zoomY = Math.log2(height / (512 * latFraction));
  return Math.max(2, Math.min(18, zoomX, zoomY));
}

function initMap(rid, imageryId, bounds) {
  if (state.map) {
    state.map.remove();
    state.map = null;
  }
  $("mapLoading").classList.remove("hidden");
  $("mapLoading").querySelector(".ml-text").textContent = "加载卫星影像与分类…";
  setMapStatus("正在加载");
  const center = bounds
    ? [(bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2]
    : [88, 36];
  const container = $("analysisMap");
  const boundsZoom = bounds ? zoomForBounds(bounds, container) : 3;
  const map = new maplibregl.Map({
    container: "analysisMap",
    style: {
      version: 8,
      sources: {
        context: {
          type: "raster",
          tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
          tileSize: 256,
          maxzoom: 19,
          attribution: "Esri World Imagery",
        },
      },
      layers: [
        { id: "bg", type: "background", paint: { "background-color": "#060b13" } },
        { id: "context-layer", type: "raster", source: "context",
          paint: { "raster-opacity": .78, "raster-saturation": -.10 } },
      ],
    },
    center,
    zoom: boundsZoom,
    attributionControl: false,
    preserveDrawingBuffer: true,
  });
  state.map = map;
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  map.on("load", () => {
    if (imageryId) {
      map.addSource("imagery", {
        type: "raster", tiles: [`/tiles/imagery/${imageryId}/{z}/{x}/{y}.png`],
        tileSize: 256, maxzoom: 19,
      });
      map.addLayer({
        id: "imagery-layer", type: "raster", source: "imagery",
        paint: { "raster-opacity": 1, "raster-fade-duration": 120 },
      });
    }
    map.addSource("classification", {
      type: "raster", tiles: [`/tiles/${rid}/{z}/{x}/{y}.png`],
      tileSize: 256, maxzoom: 19,
    });
    map.addLayer({
      id: "classification-layer", type: "raster", source: "classification",
      paint: { "raster-opacity": .76, "raster-fade-duration": 80 },
    });
    if (bounds) {
      map.addSource("result-extent", {
        type: "geojson",
        data: {
          type: "Feature",
          geometry: {
            type: "Polygon",
            coordinates: [[
              [bounds[0], bounds[1]],
              [bounds[2], bounds[1]],
              [bounds[2], bounds[3]],
              [bounds[0], bounds[3]],
              [bounds[0], bounds[1]],
            ]],
          },
          properties: {},
        },
      });
      map.addLayer({
        id: "result-extent-halo", type: "line", source: "result-extent",
        paint: {
          "line-color": "#bdefff", "line-width": 6, "line-opacity": .12,
          "line-blur": 2,
        },
      });
      map.addLayer({
        id: "result-extent-line", type: "line", source: "result-extent",
        paint: {
          "line-color": "#dcf8ff", "line-width": 1.35, "line-opacity": .88,
        },
      });
    }
    let revealed = false;
    const reveal = () => {
      if (revealed) return;
      revealed = true;
      $("mapLoading").classList.add("hidden");
      if (!state.activeZone) setMapStatus("影像 + 分类");
    };
    map.on("sourcedata", (event) => {
      if (event.sourceId === "classification" &&
          map.isSourceLoaded("classification")) {
        reveal();
      }
    });
    // 外网上下文瓦片可能长期未 idle，最多等待 12 秒后允许用户继续操作。
    setTimeout(reveal, 12000);
    if (bounds) {
      // 等栅格布局完成后再定位；小范围成果依赖正确的容器宽高计算缩放级别。
      setTimeout(() => {
        map.resize();
        map.jumpTo({
          center,
          zoom: zoomForBounds(bounds, container),
        });
      }, 240);
    }
  });
  map.on("error", () => {
    if (!$("mapLoading").classList.contains("hidden")) {
      setMapStatus("部分图层加载失败");
    }
  });
}

function setBaseMode(mode) {
  state.baseMode = mode;
  $("btnMapImage").classList.toggle("on", mode === "image");
  $("btnMapClass").classList.toggle("on", mode === "class");
  if (!state.map || !state.map.getLayer("classification-layer")) return;
  if (state.activeZone) {
    state.map.setPaintProperty("classification-layer", "raster-opacity", .12);
    if (state.map.getLayer("imagery-layer")) {
      state.map.setPaintProperty("imagery-layer", "raster-opacity", .75);
    }
  } else if (mode === "class") {
    state.map.setPaintProperty("classification-layer", "raster-opacity", 1);
    if (state.map.getLayer("imagery-layer")) {
      state.map.setPaintProperty("imagery-layer", "raster-opacity", .28);
    }
  } else {
    state.map.setPaintProperty("classification-layer", "raster-opacity", .76);
    if (state.map.getLayer("imagery-layer")) {
      state.map.setPaintProperty("imagery-layer", "raster-opacity", 1);
    }
    setMapStatus("影像 + 分类");
  }
}

async function applyTerrainZone(kind, zone) {
  if (!state.map || !zone) return;
  state.activeZone = { kind, zone };
  $("filterChip").hidden = false;
  $("filterText").textContent =
    `${kind === "elevation" ? "高程" : "坡度"} ${zone.lower}–${zone.upper}`;
  setMapStatus("筛选图生成中");
  try {
    const response = await fetch(
      `/api/results/${state.rid}/terrain-overlay.png?kind=${kind}` +
      `&lower=${encodeURIComponent(zone.lower)}&upper=${encodeURIComponent(zone.upper)}`
    );
    if (!response.ok) {
      let message = response.statusText;
      try { message = (await response.json()).detail || message; } catch (e) {}
      throw new Error(message);
    }
    const bounds = (response.headers.get("X-Image-Bounds") || "")
      .split(",").map(Number);
    if (bounds.length !== 4 || bounds.some((v) => !Number.isFinite(v))) {
      throw new Error("筛选图缺少有效地理范围");
    }
    const blob = await response.blob();
    if (state.filterObjectUrl) URL.revokeObjectURL(state.filterObjectUrl);
    state.filterObjectUrl = URL.createObjectURL(blob);
    removeFilterLayer();
    state.map.addSource("terrain-filter", {
      type: "image",
      url: state.filterObjectUrl,
      coordinates: [
        [bounds[0], bounds[3]], [bounds[2], bounds[3]],
        [bounds[2], bounds[1]], [bounds[0], bounds[1]],
      ],
    });
    state.map.addLayer({
      id: "terrain-filter-layer", type: "raster", source: "terrain-filter",
      paint: { "raster-opacity": 1, "raster-fade-duration": 80 },
    });
    if (state.map.getLayer("classification-layer")) {
      state.map.setPaintProperty("classification-layer", "raster-opacity", .12);
    }
    setMapStatus("地形筛选");
  } catch (e) {
    state.activeZone = null;
    $("filterChip").hidden = true;
    setMapStatus("筛选失败");
    $("zoneNote").textContent = `筛选图生成失败：${e.message}`;
  }
}

function removeFilterLayer() {
  if (!state.map) return;
  if (state.map.getLayer("terrain-filter-layer")) state.map.removeLayer("terrain-filter-layer");
  if (state.map.getSource("terrain-filter")) state.map.removeSource("terrain-filter");
}

function clearTerrainFilter() {
  removeFilterLayer();
  state.activeZone = null;
  $("filterChip").hidden = true;
  setMapStatus("影像 + 分类");
  setBaseMode(state.baseMode);
}

async function loadUncertainty(rid, seq) {
  try {
    const info = await api(`/api/results/${rid}/uncertainty`);
    if (seq !== state.seq) return;
    $("uVisual").hidden = false;
    $("uImg").hidden = false;
    $("uImg").src = `/api/results/${rid}/uncertainty.png`;
    $("uMean").textContent = num(info.mean_entropy, 3);
    $("uP95").textContent = num(info.p95_entropy, 3);
    $("uHigh").textContent =
      `${(Number(info.high_ratio) * 100).toFixed(2)}%（${Math.round(info.high_ratio * info.pixels)} 像元）`;
    $("uClass").innerHTML = Object.entries(info.by_class || {}).map(([name, value]) => `
      <div class="stat-row"><span>${esc(name)}平均熵</span><b>${num(value.mean_entropy, 3)}</b></div>
    `).join("");
  } catch (e) {
    if (seq !== state.seq) return;
    $("uImg").src = EMPTY_PIXEL;
    $("uImg").hidden = true;
    $("uVisual").hidden = true;
    $("uBox").innerHTML =
      `<div class="hint">该成果没有概率栅格。重跑该任务后可生成不确定性图，分类面积不会变化。</div>`;
  }
}

function renderTrace(stats) {
  $("metaNote").innerHTML =
    `面积采用纬度带球面积分；与等积重投影交叉验证差异 ` +
    (stats.rel_diff_pct == null ? "未校验" : `${Number(stats.rel_diff_pct).toFixed(3)}%`) +
    `。地形分带由分类栅格与 DEM/坡度逐像元叠加。`;
  const meta = stats.meta || null;
  if (!meta) {
    $("traceBox").innerHTML = "<div>该成果为历史版本，未记录完整追溯元数据。</div>";
    return;
  }
  const model = meta.model || {};
  const params = meta.params || {};
  const quality = meta.quality || {};
  const checks = quality.checks || [];
  const verdict = quality.verdict || "—";
  const paramText = Object.entries(params)
    .filter(([, value]) => value !== null && value !== undefined && value !== false)
    .map(([key, value]) => `${esc(key)}=${esc(typeof value === "object" ? JSON.stringify(value) : value)}`)
    .join(" · ") || "默认";
  $("traceBox").innerHTML = `
    <div><span>模型</span> <b>${esc(model.name || "—")} · ${esc(model.profile || "—")}</b></div>
    <div><span>权重 SHA256</span> <b class="mono">${esc((model.weight_sha256 || "—").slice(0, 20))}${model.weight_sha256 ? "…" : ""}</b></div>
    <div><span>质量结论</span> <b class="st-${esc(String(verdict).toLowerCase())}">${esc(verdict)}</b></div>
    <div><span>面积方法</span> <b>${esc(meta.area_method || "—")}</b></div>
    <div style="grid-column:1/-1"><span>推理参数</span> <b class="mono" style="font-weight:400">${paramText}</b></div>
    ${checks.length ? `<div style="grid-column:1/-1"><span>质量检查明细</span><div style="margin-top:5px">${checks.map((check) =>
      `<div class="trace-check"><span class="st-${esc(String(check.status).toLowerCase())}">${esc(check.status)}</span> ${esc(check.item)}：${esc(check.detail)}</div>`).join("")}</div></div>` : ""}
  `;
}

function visibleChapterButtons() {
  return Array.from(document.querySelectorAll("#atlasTabs button[data-tab]"))
    .filter((button) => !button.hidden);
}

function updateChapterNav() {
  const buttons = visibleChapterButtons();
  const active = document.querySelector("#atlasTabs button.on");
  const index = Math.max(0, buttons.indexOf(active));
  $("chapterPosition").textContent =
    `${String(index + 1).padStart(2, "0")} / ${String(buttons.length).padStart(2, "0")}`;
  $("chapterPrev").disabled = index <= 0;
  $("chapterNext").disabled = index >= buttons.length - 1;
}

function activateChapter(name, options = {}) {
  const button = document.querySelector(
    `#atlasTabs button[data-tab="${name}"]`);
  if (!button || button.hidden) return false;
  Object.values(charts).forEach((chart) => {
    if (chart) chart.dispatchAction({ type: "hideTip" });
  });
  document.querySelectorAll("#atlasTabs button[data-tab]").forEach((item) => {
    const active = item === button;
    item.classList.toggle("on", active);
    item.setAttribute("aria-selected", active ? "true" : "false");
  });
  document.querySelectorAll(".chapter-panel").forEach((panel) => {
    panel.hidden = panel.id !== `panel-${name}`;
  });
  updateChapterNav();
  if (options.scroll) {
    const shell = document.querySelector(".chapter-shell");
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    shell?.scrollIntoView({
      block: "start", behavior: reduced ? "auto" : "smooth",
    });
  }
  requestAnimationFrame(() => {
    resizeCharts();
    requestAnimationFrame(resizeCharts);
  });
  return true;
}

function stepChapter(delta) {
  const buttons = visibleChapterButtons();
  const current = buttons.indexOf(document.querySelector("#atlasTabs button.on"));
  const next = buttons[current + delta];
  if (next) activateChapter(next.dataset.tab, { scroll: true });
}

function bindInteractions() {
  $("resultSel").addEventListener("change", (event) => loadResult(event.target.value));
  $("metricSeg").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-kind]");
    if (!button) return;
    state.metric = button.dataset.kind;
    document.querySelectorAll("#metricSeg button").forEach((item) => {
      item.classList.toggle("on", item === button);
    });
    renderZoneChart();
  });
  $("btnMapImage").addEventListener("click", () => setBaseMode("image"));
  $("btnMapClass").addEventListener("click", () => setBaseMode("class"));
  $("btnClearFilter").addEventListener("click", clearTerrainFilter);
  $("atlasTabs").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-tab]");
    if (!button || button.hidden) return;
    activateChapter(button.dataset.tab, { scroll: true });
  });
  $("chapterPrev").addEventListener("click", () => stepChapter(-1));
  $("chapterNext").addEventListener("click", () => stepChapter(1));
  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    const tag = String(event.target?.tagName || "").toUpperCase();
    if (["INPUT", "SELECT", "TEXTAREA"].includes(tag) || event.target?.isContentEditable) return;
    const buttons = visibleChapterButtons();
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      stepChapter(-1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      stepChapter(1);
    } else if (event.key === "Home") {
      event.preventDefault();
      if (buttons[0]) activateChapter(buttons[0].dataset.tab, { scroll: true });
    } else if (event.key === "End") {
      event.preventDefault();
      if (buttons.length) {
        activateChapter(buttons[buttons.length - 1].dataset.tab, { scroll: true });
      }
    }
  });
  window.addEventListener("resize", resizeCharts);
}

async function boot() {
  bindInteractions();
  try {
    const all = await api("/api/results?limit=100");
    state.results = (all || []).filter(
      (item) => item.task_type !== "change" && item.change_tif == null);
    if (!state.results.length) {
      $("empty").style.display = "block";
      $("empty").textContent = "暂无单期解译成果（变化成果请在「变化监测」页查看）";
      return;
    }
    $("empty").style.display = "none";
    $("content").style.display = "block";
    $("resultSel").innerHTML = state.results.map((item) => {
      const date = String(item.created_at || "").slice(0, 16).replace("T", " ");
      return `<option value="${item.id}">#${item.id} · ${esc(item.task_name || "任务" + item.task_id)} · ${date}</option>`;
    }).join("");
    const wanted = new URLSearchParams(location.search).get("rid");
    const chosen = wanted && state.results.some((item) => String(item.id) === wanted)
      ? wanted : String(state.results[0].id);
    $("resultSel").value = chosen;
    await loadResult(chosen);
  } catch (e) {
    $("empty").style.display = "block";
    $("empty").textContent = `加载失败：${e.message}`;
  }
}

window.AnalysisApp = {
  load: loadResult,
  applyZone: (kind, index) => {
    const zone = (state.zones[kind] || [])[Number(index)];
    return zone ? applyTerrainZone(kind, zone) : Promise.resolve(false);
  },
  clearFilter: clearTerrainFilter,
  renderSeriesPreview: showSeries,
  renderAspectPreview: renderAspect,
  showTab: showAtlasTab,
  reviewState: () => ({
    rid: state.rid,
    metric: state.metric,
    zones: { elevation: state.zones.elevation.length, slope: state.zones.slope.length },
    elevationStep: state.zones.elevation.length
      ? Math.round(state.zones.elevation[0].upper - state.zones.elevation[0].lower)
      : null,
    slopeGranularity: state.slopeFine.length ? 5 : null,
    slopeBands: state.slopeFine.length,
    slopeDebrisTotal: state.slopeFine.reduce(
      (sum, zone) => sum + (Number(zone.debris_km2) || 0), 0),
    activeZone: state.activeZone,
    activeZoneKind: state.activeZone ? state.activeZone.kind : null,
    series: state.series.length,
    aspectEnabled: !!(state.terrainContext && state.terrainContext.aspect_enabled),
    mapLoaded: !!(state.map && state.map.loaded()),
    mapZoom: state.map ? state.map.getZoom() : null,
    mapCenter: state.map ? state.map.getCenter().toArray() : null,
    resultBounds: state.resultBounds,
    filterVisible: !$("filterChip").hidden,
  }),
};

boot();
