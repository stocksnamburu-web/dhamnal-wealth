/* Compare up to four stocks: rebased performance chart and side-by-side metrics. */
(function (P) {
  'use strict';
  const COLORS = ['#ff2e7e', '#2f8fd8', '#d79b1d', '#7a5cc7'];
  const RANGES = [['1M', 21], ['3M', 63], ['6M', 126], ['1Y', 252]];
  let range = 126;

  function sel() {
    const ids = P.store.get('compare', ['tcs', 'infy', 'hcltech']).filter(function (id) { return P.market.byId[id]; });
    return ids.slice(0, 4);
  }

  function draw(root) {
    const M = P.market, ids = sel();
    root.querySelector('#cmpChips').innerHTML = ids.map(function (id, i) {
      return '<button type="button" data-rm="' + id + '" title="Remove"><span style="color:' + COLORS[i] + '">●</span> ' + P.esc(M.byId[id].sym) + '<i>✕</i></button>';
    }).join('') + (ids.length < 4 ? '<span class="small mute" style="align-self:center">Add up to ' + (4 - ids.length) + ' more</span>' : '');
    root.querySelectorAll('#cmpSeg button').forEach(function (b) { b.classList.toggle('on', +b.dataset.r === range); });
    if (!ids.length) { root.querySelector('#cmpFig').innerHTML = '<div class="empty">Pick stocks to compare.</div>'; root.querySelector('#cmpTbl').innerHTML = ''; return; }
    if (ids.some(function (id) { return M.source === 'real' && !M.byId[id].full; })) {
      root.querySelector('#cmpFig').innerHTML = '<p class="loading">Loading history…</p>';
      M.ensureFull(ids).then(function () { if (location.hash === '#compare') draw(root); });
      return;
    }
    const n = Math.min.apply(null, [range].concat(ids.map(function (id) { return M.byId[id].hist.length; })));
    const dates = M.byId[ids[0]].hist.slice(-n).map(function (h) { return h.d; });
    const series = ids.map(function (id, i) {
      const h = M.byId[id].hist.slice(-n), b = h[0].c;
      return { name: M.byId[id].sym, color: COLORS[i], values: h.map(function (x) { return (x.c / b - 1) * 100; }) };
    });
    P.chart.lines(root.querySelector('#cmpFig'), { dates: dates, series: series, yfmt: function (v) { return P.pct(v, Math.abs(v) < 10 ? 1 : 0); } });
    const rows = [
      ['Price', function (s) { return '₹' + P.fmt(s.price); }],
      ['Return over range', function (s) { const h = s.hist.slice(-n); const r = (s.price / h[0].c - 1) * 100; return '<b class="' + P.cls(r) + '">' + P.pct(r) + '</b>'; }],
      ['Value traded', function (s) { return s.srv ? '₹' + P.fmt(s.srv.turn20, 0) + ' Cr/day' : '–'; }],
      ['Delivery (20-day)', function (s) { return s.srv && s.srv.deliv20 != null ? P.fmt(s.srv.deliv20, 1) + '%' : '–'; }],
      ['Market cap', function (s) { return P.cap(s.mcap); }],
      ['P/E', function (s) { return P.fmt(s.pe, 1); }],
      ['P/B', function (s) { return P.fmt(s.pb, 1); }],
      ['ROE', function (s) { return P.fmt(s.roe, 1) + '%'; }],
      ['Dividend yield', function (s) { return P.fmt(s.dy, 2) + '%'; }],
      ['RSI (14)', function (s) { return P.fmt(M.stats(s).rsi, 0); }],
      ['Volatility (ann.)', function (s) { return P.fmt(M.stats(s).volat, 1) + '%'; }],
      ['From 52w high', function (s) { return P.pct(M.stats(s).fromHigh, 1); }],
      ['Score', function (s) { return '<b>' + M.score(s).total + '</b>'; }]
    ];
    root.querySelector('#cmpTbl').innerHTML = '<table><thead><tr><th>Metric</th>' + ids.map(function (id, i) { return '<th class="num"><span style="color:' + COLORS[i] + '">●</span> ' + P.esc(M.byId[id].sym) + '</th>'; }).join('') + '</tr></thead><tbody>' +
      rows.map(function (r) { return '<tr><td class="mute">' + r[0] + '</td>' + ids.map(function (id) { return '<td class="num">' + r[1](M.byId[id]) + '</td>'; }).join('') + '</tr>'; }).join('') + '</tbody></table>';
  }

  P.views.compare = {
    title: 'Compare',
    render: function (root) {
      const M = P.market;
      root.innerHTML = '<div class="pagehead"><div><h1>Compare stocks</h1><p>All lines start at 0% on the first day of the range, so you see relative performance regardless of share price.</p></div>' +
        '<form class="ctrls" id="cmpAdd"><select id="cmpSel" aria-label="Stock to compare">' + M.stocks.slice().sort(function (a, b) { return a.sym.localeCompare(b.sym); }).map(function (s) { return '<option value="' + s.id + '">' + P.esc(s.sym + ' · ' + s.name) + '</option>'; }).join('') + '</select><button class="btn" type="submit">Add</button></form></div>' +
        '<div class="grid"><section class="panel c12"><div class="phead"><div class="chips" id="cmpChips"></div><div class="seg" id="cmpSeg">' + RANGES.map(function (r) { return '<button type="button" data-r="' + r[1] + '">' + r[0] + '</button>'; }).join('') + '</div></div><div class="fig" id="cmpFig"></div></section>' +
        '<section class="panel c12"><div class="scroll" id="cmpTbl"></div></section></div>';
      draw(root);
      root.querySelector('#cmpAdd').addEventListener('submit', function (e) {
        e.preventDefault();
        const ids = sel(), id = root.querySelector('#cmpSel').value;
        if (ids.indexOf(id) < 0) { ids.push(id); P.store.set('compare', ids.slice(-4)); }
        draw(root);
      });
      root.querySelector('#cmpChips').addEventListener('click', function (e) {
        const b = e.target.closest('[data-rm]'); if (!b) return;
        P.store.set('compare', sel().filter(function (x) { return x !== b.dataset.rm; })); draw(root);
      });
      root.querySelector('#cmpSeg').addEventListener('click', function (e) {
        const b = e.target.closest('[data-r]'); if (!b) return; range = +b.dataset.r; draw(root);
      });
    }
  };
})(window.P);
