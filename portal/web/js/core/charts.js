/* Dependency-free SVG charts: sparkline, price chart (line/candles + volume + overlays), multi-line. */
(function (P) {
  'use strict';
  const C = P.chart = {};
  const observers = [];

  // Redraw on resize; observers are dropped when the route changes.
  C.mount = function (el, draw) {
    const ro = new ResizeObserver(function () { draw(); });
    ro.observe(el); observers.push(ro); draw();
    return draw;
  };
  C.reset = function () { while (observers.length) observers.pop().disconnect(); };

  function niceTicks(lo, hi, count) {
    const span = hi - lo || 1, raw = span / count, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map(function (m) { return m * mag; }).find(function (s) { return span / s <= count; }) || raw;
    const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(+v.toFixed(6));
    return out;
  }
  function shortNum(v) {
    const a = Math.abs(v);
    if (a >= 1e5) return (v / 1000).toFixed(0) + 'k';
    if (a >= 1e4) return (v / 1000).toFixed(1) + 'k';
    if (a >= 100) return v.toFixed(0);
    return v.toFixed(a >= 10 ? 1 : 2);
  }

  C.spark = function (values, dir) {
    if (!values || values.length < 2) return '';
    const lo = Math.min.apply(null, values), hi = Math.max.apply(null, values), span = hi - lo || 1;
    const pts = values.map(function (v, i) { return (i / (values.length - 1) * 100).toFixed(2) + ',' + (28 - (v - lo) / span * 26).toFixed(2); }).join(' ');
    const col = dir == null ? (values[values.length - 1] >= values[0] ? 'var(--up)' : 'var(--dn)') : (dir >= 0 ? 'var(--up)' : 'var(--dn)');
    return '<svg viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><polyline points="' + pts + '" style="fill:none;stroke:' + col + ';stroke-width:1.6" vector-effect="non-scaling-stroke"/></svg>';
  };

  // opts: {hist:[{d,o,h,l,c,v}], type:'line'|'candle', volume:bool, overlays:[{values,color,label}], decimals,
  //        show: how many of the latest bars to show first}. Zoom: mouse wheel, pinch, or the − / + buttons.
  //        Pan: drag left/right. Double-click or Reset goes back to the starting view.
  C.price = function (fig, o) {
    fig.innerHTML = '<svg role="img" aria-label="Price chart. Scroll or pinch to zoom, drag to move."></svg><div class="tip"></div>' +
      '<div class="zoomctl"><button type="button" data-z="out" aria-label="Zoom out">−</button><button type="button" data-z="in" aria-label="Zoom in">+</button><button type="button" data-z="reset">Reset</button></div>';
    const svg = fig.querySelector('svg'), tip = fig.querySelector('.tip');
    const full = o.hist, N = full.length, MIN = Math.min(N, 10);
    const startShow = Math.max(MIN, Math.min(N, o.show || N));
    let a = N - startShow, b = N;                       // visible bars are full[a..b)
    let L = null;
    function setView(na, nb) {
      let w = Math.round(Math.max(MIN, Math.min(N, nb - na)));
      na = Math.round(na); if (na < 0) na = 0; if (na + w > N) na = N - w;
      if (na === a && na + w === b) return;
      a = na; b = na + w; draw();
    }
    // Zoom by factor f (<1 = in) keeping the bar under fx (0..1 across the plot) in place.
    function zoom(f, fx) {
      const w = b - a, nw = Math.max(MIN, Math.min(N, w * f));
      const anchor = a + w * (fx == null ? 1 : fx);
      setView(anchor - nw * (fx == null ? 1 : fx), anchor - nw * (fx == null ? 1 : fx) + nw);
    }
    function draw() {
      const W = svg.clientWidth, H = svg.clientHeight; if (!W || !H) return;
      const data = full.slice(a, b), n = data.length, narrow = W < 520;
      const ovs = (o.overlays || []).map(function (ov) { return Object.assign({}, ov, { values: ov.values.slice(a, b) }); });
      const padL = 6, padR = narrow ? 46 : 62, padT = 10, padB = 24;
      const volH = o.volume ? Math.round(H * 0.17) : 0, gap = volH ? 8 : 0;
      const ph = H - padT - padB - volH - gap;
      let lo = Infinity, hi = -Infinity;
      data.forEach(function (x) { lo = Math.min(lo, o.type === 'candle' ? x.l : x.c); hi = Math.max(hi, o.type === 'candle' ? x.h : x.c); });
      ovs.forEach(function (ov) { ov.values.forEach(function (v) { if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }); });
      const pad = (hi - lo) * 0.06 || 1; lo -= pad; hi += pad;
      const step = (W - padL - padR) / n;
      const x = function (i) { return padL + (i + 0.5) * step; };
      const y = function (v) { return padT + (hi - v) / (hi - lo) * ph; };
      const up = data[n - 1].c >= data[0].c, col = up ? 'var(--up)' : 'var(--dn)';
      let s = '';
      niceTicks(lo, hi, narrow ? 4 : 6).forEach(function (t) {
        s += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + y(t) + '" y2="' + y(t) + '" style="stroke:var(--line)"/>';
        s += '<text x="' + (W - padR + 6) + '" y="' + (y(t) + 4) + '">' + shortNum(t) + '</text>';
      });
      const nl = narrow ? 3 : 6;
      for (let k = 0; k < nl; k++) {
        const i = Math.round(k * (n - 1) / (nl - 1));
        s += '<text x="' + x(i) + '" y="' + (H - 6) + '" text-anchor="' + (k === 0 ? 'start' : k === nl - 1 ? 'end' : 'middle') + '">' + P.esc(P.dateStr(data[i].d, n > 130)) + '</text>';
      }
      if (o.type === 'candle') {
        const bw = Math.max(1, step * 0.62);
        data.forEach(function (d, i) {
          const c = d.c >= d.o ? 'var(--up)' : 'var(--dn)';
          const top = y(Math.max(d.o, d.c)), bh = Math.max(1, Math.abs(y(d.o) - y(d.c)));
          s += '<line x1="' + x(i) + '" x2="' + x(i) + '" y1="' + y(d.h) + '" y2="' + y(d.l) + '" style="stroke:' + c + '"/>';
          s += '<rect x="' + (x(i) - bw / 2) + '" y="' + top + '" width="' + bw + '" height="' + bh + '" style="fill:' + c + '"/>';
        });
      } else {
        const pts = data.map(function (d, i) { return x(i).toFixed(1) + ',' + y(d.c).toFixed(1); });
        s += '<path d="M' + pts.join('L') + 'L' + x(n - 1) + ',' + (padT + ph) + 'L' + x(0) + ',' + (padT + ph) + 'Z" style="fill:' + col + ';opacity:.09"/>';
        s += '<path d="M' + pts.join('L') + '" style="fill:none;stroke:' + col + ';stroke-width:2"/>';
      }
      ovs.forEach(function (ov) {
        let d = '', started = false;
        ov.values.forEach(function (v, i) { if (v == null) return; d += (started ? 'L' : 'M') + x(i).toFixed(1) + ',' + y(v).toFixed(1); started = true; });
        s += '<path d="' + d + '" style="fill:none;stroke:' + ov.color + ';stroke-width:1.5;stroke-dasharray:' + (ov.dash || 'none') + '"/>';
      });
      if (volH) {
        const vmax = Math.max.apply(null, data.map(function (d) { return d.v; }));
        const vb = padT + ph + gap + volH, bw = Math.max(1, step * 0.62);
        data.forEach(function (d, i) {
          const h = d.v / vmax * volH;
          s += '<rect x="' + (x(i) - bw / 2) + '" y="' + (vb - h) + '" width="' + bw + '" height="' + h + '" style="fill:' + (d.c >= d.o ? 'var(--up)' : 'var(--dn)') + ';opacity:.35"/>';
        });
      }
      // last price marker
      const ly = y(full[N - 1].c);                     // latest price, even when looking at older days
      s += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + ly + '" y2="' + ly + '" style="stroke:var(--accent);stroke-dasharray:3 3"/>';
      s += '<rect x="' + (W - padR + 2) + '" y="' + (ly - 9) + '" width="' + (padR - 2) + '" height="18" rx="4" style="fill:var(--accent)"/>';
      s += '<text x="' + (W - padR + 6) + '" y="' + (ly + 4) + '" style="fill:#fff;font-weight:600">' + shortNum(full[N - 1].c) + '</text>';
      s += '<line class="xh" x1="0" x2="0" y1="' + padT + '" y2="' + (H - padB) + '" style="stroke:var(--mute);stroke-dasharray:2 3;display:none"/>';
      svg.innerHTML = s;
      L = { x: x, step: step, padL: padL, padR: padR, W: W, n: n };
      fig.querySelector('[data-z="reset"]').hidden = a === N - startShow && b === N;
    }
    function frac(clientX) {
      const r = svg.getBoundingClientRect();
      return L ? Math.max(0, Math.min(1, (clientX - r.left - L.padL) / (L.W - L.padL - L.padR))) : 1;
    }
    // Mouse wheel / trackpad: zoom around the pointer; sideways swipe pans.
    svg.addEventListener('wheel', function (e) {
      e.preventDefault();
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) { const w = b - a; setView(a + e.deltaX / 40 * Math.max(1, w / 60), b + e.deltaX / 40 * Math.max(1, w / 60)); return; }
      zoom(Math.exp(e.deltaY * 0.0015), frac(e.clientX));
    }, { passive: false });
    // Drag to pan (mouse or one finger); two fingers pinch to zoom.
    const pts = new Map(); let drag = null, pinch = null;
    svg.style.touchAction = 'pan-y';
    svg.addEventListener('pointerdown', function (e) {
      pts.set(e.pointerId, e.clientX); svg.setPointerCapture(e.pointerId);
      if (pts.size === 1) drag = { x: e.clientX, a: a, b: b };
      if (pts.size === 2) { const xs = Array.from(pts.values()); pinch = { dist: Math.abs(xs[0] - xs[1]) || 1, a: a, b: b, fx: frac((xs[0] + xs[1]) / 2) }; drag = null; }
    });
    svg.addEventListener('pointermove', function (e) {
      if (!pts.has(e.pointerId)) return;
      pts.set(e.pointerId, e.clientX);
      if (pinch && pts.size === 2) {
        const xs = Array.from(pts.values()), d = Math.abs(xs[0] - xs[1]) || 1;
        const w0 = pinch.b - pinch.a, nw = Math.max(MIN, Math.min(N, w0 * pinch.dist / d));
        const anchor = pinch.a + w0 * pinch.fx;
        setView(anchor - nw * pinch.fx, anchor - nw * pinch.fx + nw);
      } else if (drag && L) {
        const shift = (drag.x - e.clientX) / L.step;
        setView(drag.a + shift, drag.b + shift);
        tip.style.display = 'none';
      }
    });
    const up = function (e) { pts.delete(e.pointerId); if (pts.size < 2) pinch = null; if (!pts.size) drag = null; };
    svg.addEventListener('pointerup', up); svg.addEventListener('pointercancel', up);
    svg.addEventListener('dblclick', function () { setView(N - startShow, N); });
    fig.querySelector('.zoomctl').addEventListener('click', function (e) {
      const z = e.target.closest('[data-z]'); if (!z) return;
      if (z.dataset.z === 'in') zoom(0.67); else if (z.dataset.z === 'out') zoom(1.5); else setView(N - startShow, N);
    });
    svg.addEventListener('mousemove', function (e) {
      if (!L) return;
      const r = svg.getBoundingClientRect(), mx = e.clientX - r.left;
      const i = Math.max(0, Math.min(L.n - 1, Math.floor((mx - L.padL) / L.step)));
      const d = full[a + i], dp = o.decimals == null ? 2 : o.decimals;
      const prev = a + i ? full[a + i - 1].c : d.o, ch = (d.c / prev - 1) * 100;
      tip.innerHTML = '<b>' + P.esc(P.dateStr(d.d, true)) + '</b><br>O ' + P.fmt(d.o, dp) + ' H ' + P.fmt(d.h, dp) + '<br>L ' + P.fmt(d.l, dp) + ' C ' + P.fmt(d.c, dp) + ' <span style="color:' + (ch >= 0 ? '#3fd89a' : '#ff7088') + '">' + P.pct(ch) + '</span>' + (o.volume ? '<br>Vol ' + P.vol(d.v) : '');
      tip.style.display = 'block';
      const tx = L.x(i);
      tip.style.left = Math.min(Math.max(0, tx + 12), L.W - tip.offsetWidth) + 'px'; tip.style.top = '8px';
      const xh = svg.querySelector('.xh'); xh.setAttribute('x1', tx); xh.setAttribute('x2', tx); xh.style.display = '';
    });
    svg.addEventListener('mouseleave', function () { tip.style.display = 'none'; const xh = svg.querySelector('.xh'); if (xh) xh.style.display = 'none'; });
    C.mount(fig, draw);
  };

  // Multi-series line chart. opts: {dates, series:[{name,values,color}], yfmt}
  C.lines = function (fig, o) {
    fig.innerHTML = '<svg role="img" aria-label="Comparison chart"></svg><div class="tip"></div>';
    const svg = fig.querySelector('svg'), tip = fig.querySelector('.tip');
    let L = null;
    function draw() {
      const W = svg.clientWidth, H = svg.clientHeight; if (!W || !H) return;
      const n = o.dates.length, narrow = W < 520, padL = 6, padR = narrow ? 46 : 58, padT = 10, padB = 24, ph = H - padT - padB;
      let lo = Infinity, hi = -Infinity;
      o.series.forEach(function (s) { s.values.forEach(function (v) { lo = Math.min(lo, v); hi = Math.max(hi, v); }); });
      const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
      const step = (W - padL - padR) / Math.max(1, n - 1);
      const x = function (i) { return padL + i * step; }, y = function (v) { return padT + (hi - v) / (hi - lo) * ph; };
      let s = '';
      niceTicks(lo, hi, narrow ? 4 : 6).forEach(function (t) {
        s += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + y(t) + '" y2="' + y(t) + '" style="stroke:' + (t === 0 ? 'var(--mute)' : 'var(--line)') + '"/>';
        s += '<text x="' + (W - padR + 6) + '" y="' + (y(t) + 4) + '">' + P.esc(o.yfmt ? o.yfmt(t) : shortNum(t)) + '</text>';
      });
      const nl = narrow ? 3 : 6;
      for (let k = 0; k < nl; k++) {
        const i = Math.round(k * (n - 1) / (nl - 1));
        s += '<text x="' + x(i) + '" y="' + (H - 6) + '" text-anchor="' + (k === 0 ? 'start' : k === nl - 1 ? 'end' : 'middle') + '">' + P.esc(P.dateStr(o.dates[i], n > 130)) + '</text>';
      }
      o.series.forEach(function (sr) {
        s += '<path d="M' + sr.values.map(function (v, i) { return x(i).toFixed(1) + ',' + y(v).toFixed(1); }).join('L') + '" style="fill:none;stroke:' + sr.color + ';stroke-width:2"/>';
      });
      s += '<line class="xh" y1="' + padT + '" y2="' + (H - padB) + '" style="stroke:var(--mute);stroke-dasharray:2 3;display:none"/>';
      svg.innerHTML = s;
      L = { x: x, step: step, padL: padL, W: W, n: n };
    }
    svg.addEventListener('mousemove', function (e) {
      if (!L) return;
      const r = svg.getBoundingClientRect();
      const i = Math.max(0, Math.min(L.n - 1, Math.round((e.clientX - r.left - L.padL) / L.step)));
      tip.innerHTML = '<b>' + P.esc(P.dateStr(o.dates[i], true)) + '</b>' + o.series.map(function (sr) {
        return '<br><span style="color:' + sr.color + '">■</span> ' + P.esc(sr.name) + ' ' + P.esc(o.yfmt ? o.yfmt(sr.values[i]) : P.fmt(sr.values[i]));
      }).join('');
      tip.style.display = 'block';
      tip.style.left = Math.min(Math.max(0, L.x(i) + 12), L.W - tip.offsetWidth) + 'px'; tip.style.top = '8px';
      const xh = svg.querySelector('.xh'); xh.setAttribute('x1', L.x(i)); xh.setAttribute('x2', L.x(i)); xh.style.display = '';
    });
    svg.addEventListener('mouseleave', function () { tip.style.display = 'none'; });
    C.mount(fig, draw);
  };

  // Horizontal diverging bar rows (HTML). rows: [{label, value, href}]
  C.divBars = function (rows, maxAbs) {
    maxAbs = maxAbs || Math.max.apply(null, rows.map(function (r) { return Math.abs(r.value); })) || 1;
    return '<div class="bars">' + rows.map(function (r) {
      const w = Math.min(50, Math.abs(r.value) / maxAbs * 50);
      const pos = r.value >= 0 ? 'left:50%;width:' + w + '%;background:var(--up)' : 'right:50%;width:' + w + '%;background:var(--dn)';
      return '<div class="bar"><span class="nowrap" style="overflow:hidden;text-overflow:ellipsis">' + P.esc(r.label) + '</span><div class="track"><span class="mid"></span><i style="' + pos + '"></i></div><span class="num ' + P.cls(r.value) + '">' + P.esc(r.text || P.pct(r.value)) + '</span></div>';
    }).join('') + '</div>';
  };
})(window.P);
