/* Markets dashboard: indices, main index chart, breadth, sectors, movers, flows, global cues, headlines, calendar. */
(function (P) {
  'use strict';
  P.views = P.views || {};
  const state = { index: 'nifty50', range: 126, movers: 'gainers' };
  const RANGES = [['1M', 21], ['3M', 63], ['6M', 126], ['1Y', 252]];

  function indexCards(M) {
    if (!M.indices.length) {
      const lv = M.live || {};
      return '<div class="panel" style="margin-bottom:14px"><b>Index levels appear here once Kite is connected for the day.</b> <span class="small mute">' +
        (lv.reason === 'login' ? 'Log in on your Kite login page' + (lv.loginUrl ? ' (<a href="' + P.esc(lv.loginUrl) + '" target="_blank" rel="noopener">open it</a>)' : '') + ', then refresh.' : 'Loading…') + '</span></div>';
    }
    return '<div class="idx">' + M.indices.map(function (ix) {
      return '<button class="icard' + (ix.id === state.index ? ' on' : '') + '" data-ix="' + ix.id + '" type="button">' +
        '<div class="n">' + P.esc(ix.name) + '</div>' +
        '<div class="v" data-ipx="' + ix.id + '">' + P.fmt(ix.price) + '</div>' +
        '<div class="small ' + P.cls(ix.chg) + '" data-ich="' + ix.id + '">' + P.signed(ix.chg) + ' (' + P.pct(ix.chgPct) + ')</div>' +
        P.chart.spark(ix.hist.slice(-30).map(function (h) { return h.c; }), ix.chg) + '</button>';
    }).join('') + '</div>';
  }

  function moversTable(M) {
    // Real data: skip thinly traded stocks (under ₹1 Cr a day) so movers are meaningful.
    let list = M.source === 'real' ? M.stocks.filter(function (s) { return s.srv && s.srv.turn20 >= 1; }) : M.stocks.slice();
    if (state.movers === 'gainers') list.sort(function (a, b) { return b.chgPct - a.chgPct; });
    else if (state.movers === 'losers') list.sort(function (a, b) { return a.chgPct - b.chgPct; });
    else if (state.movers === 'active') list.sort(function (a, b) { return b.volume * b.price - a.volume * a.price; });
    else if (state.movers === 'high') list.sort(function (a, b) { return M.stats(b).fromHigh - M.stats(a).fromHigh; });
    else list.sort(function (a, b) { return M.stats(a).fromLow - M.stats(b).fromLow; });
    list = list.slice(0, 8);
    const extra = state.movers === 'active' ? 'Value traded' : state.movers === 'high' ? 'From 52w high' : state.movers === 'low' ? 'From 52w low' : 'Volume';
    return '<table class="stack"><thead><tr><th>Stock</th><th class="num">Price</th><th class="num">Change</th><th class="num">' + extra + '</th></tr></thead><tbody>' +
      list.map(function (s) {
        const st = M.stats(s);
        const ex = state.movers === 'active' ? '₹' + P.fmt(s.volume * s.price / 1e7, 0) + ' Cr' : state.movers === 'high' ? P.pct(st.fromHigh, 1) : state.movers === 'low' ? P.pct(st.fromLow, 1) : P.vol(s.volume);
        return '<tr class="row" data-go="stock-' + s.id + '"><td><span class="sym">' + P.esc(s.sym) + '</span><span class="nm">' + P.esc(s.name) + '</span></td>' +
          '<td class="num">' + P.ui.px(s) + '</td><td class="num">' + P.ui.ch(s) + '</td><td class="num">' + ex + '</td></tr>';
      }).join('') + '</tbody></table>';
  }

  function drawMain(root, M) {
    if (!M.indices.length) return;
    const ix = M.indices.find(function (i) { return i.id === state.index; }) || M.indices[0];
    state.index = ix.id;
    const hist = ix.hist.slice(-state.range);
    const first = hist[0].c, chg = (ix.price / first - 1) * 100;
    root.querySelector('#mainHead').innerHTML = '<div><h2>' + P.esc(ix.name) + '</h2><div class="mute small">' + RANGES.find(function (r) { return r[1] === state.range; })[0] + ' change <b class="' + P.cls(chg) + '">' + P.pct(chg) + '</b> · range ' + P.fmt(Math.min.apply(null, hist.map(function (h) { return h.l; }))) + ' to ' + P.fmt(Math.max.apply(null, hist.map(function (h) { return h.h; }))) + '</div></div>' +
      '<div class="seg" id="rangeSeg">' + RANGES.map(function (r) { return '<button type="button" data-r="' + r[1] + '" class="' + (r[1] === state.range ? 'on' : '') + '">' + r[0] + '</button>'; }).join('') + '</div>';
    const closes = ix.hist.map(function (h) { return h.c; });
    const s50 = P.ind.sma(closes, 50);
    P.chart.price(root.querySelector('#mainFig'), { hist: ix.hist, show: state.range, type: state.range <= 63 ? 'candle' : 'line', overlays: [{ values: s50, color: 'var(--accent)', dash: '5 4' }] });
  }

  function breadth(M) {
    const b = M.breadth(), t = b.adv + b.dec + b.unch;
    return '<div class="phead"><h2>Market breadth</h2><span class="mute small">' + t + ' stocks</span></div>' +
      '<div class="breadth"><i style="width:' + (b.adv / t * 100) + '%;background:var(--up)"></i><i style="width:' + (b.unch / t * 100) + '%;background:var(--line)"></i><i style="width:' + (b.dec / t * 100) + '%;background:var(--dn)"></i></div>' +
      '<div class="small" style="display:flex;justify-content:space-between"><span class="up">' + b.adv + ' advancing</span><span class="mute">' + b.unch + ' flat</span><span class="dn">' + b.dec + ' declining</span></div>' +
      '<p class="small mute" style="margin:8px 0 0">Advance/decline ratio <b style="color:var(--ink)">' + (b.dec ? (b.adv / b.dec).toFixed(2) : '∞') + '</b></p>';
  }

  P.views.markets = {
    title: 'Markets',
    render: function (root) {
      const M = P.market, real = M.source === 'real';
      const sp = M.sectorPerf('chgPct');
      const flows = M.flows();
      const fmax = Math.max.apply(null, flows.map(function (f) { return Math.max(Math.abs(f.fii), Math.abs(f.dii)); }));
      const fsum = flows.reduce(function (a, f) { return [a[0] + f.fii, a[1] + f.dii]; }, [0, 0]);
      root.innerHTML =
        '<div class="pagehead"><div><h1>Market pulse</h1><p>Indices, breadth, sector rotation and today\'s movers at a glance. Click any stock to open its analysis page.</p></div></div>' +
        indexCards(M) +
        '<div class="grid">' +
        (M.indices.length ? '<section class="panel c8 grow"><div class="phead" id="mainHead"></div><div class="fig" id="mainFig"></div><p class="note">Dashed pink line is the 50-day moving average. 1M and 3M show candles.</p></section>' : '<section class="panel c8"><div class="phead"><h2>Biggest stocks by value traded</h2><span class="small mute">20-day average</span></div><div class="scroll" id="topTurn"></div></section>') +
        '<section class="c4" style="display:grid;gap:14px;align-content:start"><div class="panel" id="breadth">' + breadth(M) + '</div>' +
        '<div class="panel"><div class="phead"><h2>Sectors today</h2><a class="small mute" href="#heatmap">Heatmap</a></div><div id="sectors">' + P.chart.divBars(sp.map(function (x) { return { label: x.sector, value: x.chg }; })) + '</div></div></section>' +
        '<section class="panel c7"><div class="phead"><h2>Movers</h2><div class="seg" id="movSeg">' +
        [['gainers', 'Gainers'], ['losers', 'Losers'], ['active', 'Most active'], ['high', 'Near 52w high'], ['low', 'Near 52w low']].map(function (m) { return '<button type="button" data-m="' + m[0] + '" class="' + (state.movers === m[0] ? 'on' : '') + '">' + m[1] + '</button>'; }).join('') +
        '</div></div><div class="scroll" id="movers">' + moversTable(M) + '</div></section>' +
        (real ? '' : '<section class="panel c5"><div class="phead"><h2>FII / DII cash flows</h2><span class="mute small">₹ crore, 10 sessions</span></div>' +
        '<div class="bars">' + flows.map(function (f) {
          const bar = function (v, c) { return '<div class="track" title="' + P.fmt(v, 0) + '"><span class="mid"></span><i style="' + (v >= 0 ? 'left:50%' : 'right:50%') + ';width:' + (Math.abs(v) / fmax * 50) + '%;background:' + c + '"></i></div>'; };
          return '<div class="bar" style="grid-template-columns:56px minmax(0,1fr) minmax(0,1fr)"><span class="small mute">' + P.esc(P.dateStr(f.d)) + '</span>' + bar(f.fii, 'var(--ink)') + bar(f.dii, 'var(--accent)') + '</div>';
        }).join('') + '</div>' +
        '<p class="small" style="margin:10px 0 0"><span style="color:var(--ink)">■</span> FII net <b class="' + P.cls(fsum[0]) + '">' + P.signed(fsum[0], 0) + '</b> &nbsp; <span style="color:var(--accent)">■</span> DII net <b class="' + P.cls(fsum[1]) + '">' + P.signed(fsum[1], 0) + '</b></p></section>') +
        (real ? '<section class="panel c5"><div class="phead"><h2>Volume shockers</h2><span class="small mute">Today vs 20-day average</span></div><div class="scroll" id="shock"></div></section>' : '') +
        (real ? '' : '<section class="panel c4"><div class="phead"><h2>Global cues</h2></div><table><tbody>' + P.SAMPLE.global.map(function (g) {
          return '<tr><td>' + P.esc(g[0]) + (g[3] ? ' <span class="mute small">' + P.esc(g[3]) + '</span>' : '') + '</td><td class="num">' + P.fmt(g[1], g[1] < 1000 ? 2 : 0) + '</td><td class="num ' + P.cls(g[2]) + '">' + P.pct(g[2]) + '</td></tr>';
        }).join('') + '</tbody></table></section>' +
        '<section class="panel c4"><div class="phead"><h2>Headlines</h2><span class="tag">Sample</span></div><div class="news">' + P.SAMPLE.news.slice(0, 6).map(function (n) {
          return '<article><h3>' + P.esc(n[1]) + '</h3><p>' + P.esc(n[0]) + '</p></article>';
        }).join('') + '</div></section>') +
        '<section class="panel c4"><div class="phead"><h2>My market calendar</h2></div>' +
        '<form id="calForm" class="ctrls" style="margin-bottom:10px"><input type="date" id="calDate" required style="flex:1 1 130px"><input id="calText" placeholder="Results, RBI policy, expiry…" required style="flex:2 1 160px"><button class="btn sm" type="submit">Add</button></form><div id="calList"></div></section>' +
        '</div>';
      drawMain(root, M);
      extras(root, M);
      renderCal(root);

      if (root.querySelector('.idx')) root.querySelector('.idx').addEventListener('click', function (e) {
        const b = e.target.closest('[data-ix]'); if (!b) return;
        state.index = b.dataset.ix;
        root.querySelectorAll('.icard').forEach(function (c) { c.classList.toggle('on', c.dataset.ix === state.index); });
        drawMain(root, M);
      });
      if (root.querySelector('#mainHead')) root.querySelector('#mainHead').addEventListener('click', function (e) {
        const b = e.target.closest('[data-r]'); if (!b) return;
        state.range = +b.dataset.r; drawMain(root, M);
      });
      root.querySelector('#movSeg').addEventListener('click', function (e) {
        const b = e.target.closest('[data-m]'); if (!b) return;
        state.movers = b.dataset.m;
        root.querySelectorAll('#movSeg button').forEach(function (x) { x.classList.toggle('on', x === b); });
        root.querySelector('#movers').innerHTML = moversTable(M);
      });
      root.querySelector('#calForm').addEventListener('submit', function (e) {
        e.preventDefault();
        const cal = P.store.get('calendar', []);
        cal.push({ d: root.querySelector('#calDate').value, t: root.querySelector('#calText').value.trim() });
        cal.sort(function (a, b) { return a.d < b.d ? -1 : 1; });
        P.store.set('calendar', cal); root.querySelector('#calText').value = ''; renderCal(root);
      });
      root.querySelector('#calList').addEventListener('click', function (e) {
        const b = e.target.closest('[data-del]'); if (!b) return;
        const cal = P.store.get('calendar', []); cal.splice(+b.dataset.del, 1); P.store.set('calendar', cal); renderCal(root);
      });
    },
    // Called on every simulated tick while this view is open.
    tick: function (root) {
      const M = P.market;
      const b = root.querySelector('#breadth'); if (b) b.innerHTML = breadth(M);
      const sec = root.querySelector('#sectors'); if (sec) sec.innerHTML = P.chart.divBars(M.sectorPerf('chgPct').map(function (x) { return { label: x.sector, value: x.chg }; }));
      const mv = root.querySelector('#movers'); if (mv && state.movers !== 'high' && state.movers !== 'low') mv.innerHTML = moversTable(M);
      extras(root, M);
    }
  };

  // Real-data panels: most traded stocks, and stocks trading far above their usual volume.
  function extras(root, M) {
    const row = function (s, ex) {
      return '<tr class="row" data-go="stock-' + s.id + '"><td><span class="sym">' + P.esc(s.sym) + '</span><span class="nm">' + P.esc(s.name) + '</span></td><td class="num">' + P.ui.px(s) + '</td><td class="num">' + P.ui.ch(s) + '</td><td class="num">' + ex + '</td></tr>';
    };
    const top = root.querySelector('#topTurn');
    if (top) top.innerHTML = '<table class="stack"><tbody>' + M.stocks.slice().sort(function (a, b) { return b.wt - a.wt; }).slice(0, 10).map(function (s) { return row(s, '₹' + P.fmt(s.wt, 0) + ' Cr/day'); }).join('') + '</tbody></table>';
    const sh = root.querySelector('#shock');
    if (sh) sh.innerHTML = '<table class="stack"><tbody>' + M.stocks.filter(function (s) { return s.srv && s.srv.turn20 >= 1 && s.srv.avgVol20; })
      .sort(function (a, b) { return M.stats(b).relVol - M.stats(a).relVol; }).slice(0, 8).map(function (s) { return row(s, P.fmt(M.stats(s).relVol, 1) + '×'); }).join('') + '</tbody></table>';
  }

  function renderCal(root) {
    const cal = P.store.get('calendar', []);
    root.querySelector('#calList').innerHTML = cal.length ? '<table><tbody>' + cal.map(function (c, i) {
      const d = new Date(c.d + 'T00:00:00');
      return '<tr><td class="nowrap"><b>' + P.esc(isNaN(d) ? c.d : P.dateStr(d, true)) + '</b></td><td>' + P.esc(c.t) + '</td><td class="num"><button class="btn ghost sm" type="button" data-del="' + i + '" aria-label="Remove">✕</button></td></tr>';
    }).join('') + '</tbody></table>' : '<div class="empty small">No events yet. Add results dates, policy meetings or expiry days you want to track. Saved in this browser.</div>';
  }
})(window.P);
