/* Swing desk: daily setups for 2 to 20 day trades (breakouts, volume and delivery spikes, pullbacks),
   market pulse, and sector strength. Rule-based screens on your own data, not advice. */
(function (P) {
  'use strict';
  const DEF = { setup: 'all', turnMin: 5, sector: '', sortKey: '', sortDir: -1 };
  let f = Object.assign({}, DEF, P.store.get('swing', {}));
  let showAll = false;
  let secPeriod = P.store.get('swingSecPeriod', 'r1m');

  // Each setup: [key, label, short explanation, test(row), default sort].
  const SETUPS = [
    ['breakout', '20-day breakout', 'Price above the highest high of the previous 20 days, on at least 1.5× normal volume.',
      function (r) { return r.st.hi20p != null && r.price > r.st.hi20p && r.relVol >= 1.5; }, 'relVol'],
    ['high52', '52-week high', 'Price above the highest high of the previous year: no overhead sellers left.',
      function (r) { return r.st.hi52p != null && r.s.srv.days >= 200 && r.price > r.st.hi52p; }, 'r1m'],
    ['volume', 'Volume spike', 'Up today on at least 2× the 20-day average volume: big buyers showing up.',
      function (r) { return r.relVol >= 2 && r.chgPct > 0; }, 'relVol'],
    ['delivery', 'Delivery spike', 'Latest delivery % at least 1.5× its 20-day average and above 40%: shares being taken home, not just traded.',
      function (r) { return r.st.deliv != null && r.st.deliv20 && r.st.deliv >= 40 && r.st.deliv >= 1.5 * r.st.deliv20; }, 'delivX'],
    ['pullback', 'Pullback in uptrend', 'Above a rising 50-day average, back within 3% of the 20-day average, RSI 40 to 60: a dip inside a trend.',
      function (r) { return r.st.sma20 && r.st.sma50 && r.price > r.st.sma50 && r.st.sma20 > r.st.sma50 && Math.abs(r.vs20) <= 3 && r.st.rsi >= 40 && r.st.rsi <= 60; }, 'r1m'],
    ['leader', 'Leaders of strong sectors', 'In one of the 3 strongest sectors over a month, beating that sector, and above the 20-day average.',
      function (r, ctx) { return ctx.topSecs.indexOf(r.s.sector) >= 0 && r.st.r1m > ctx.secR1m[r.s.sector] && r.price > r.st.sma20; }, 'r1m']
  ];

  const COLS = [
    ['sym', 'Stock'], ['price', 'Price'], ['chgPct', '1D'], ['r1w', '1W'], ['r1m', '1M'], ['relVol', 'Vol ×'],
    ['deliv', 'Delivery'], ['rsi', 'RSI'], ['vs20h', 'vs 20D high'], ['atrPct', 'ATR']
  ];

  function liquid() {
    const min = +f.turnMin || 0;
    return P.market.stocks.filter(function (s) { return s.srv && (s.srv.turn20 || 0) >= min; });
  }

  function rowOf(s) {
    const st = P.market.stats(s);
    return {
      s: s, st: st, sym: s.sym, price: s.price, chgPct: s.chgPct, r1w: st.r1w, r1m: st.r1m, relVol: st.relVol,
      deliv: st.deliv, delivX: st.deliv != null && st.deliv20 ? st.deliv / st.deliv20 : null, rsi: st.rsi,
      vs20: st.sma20 ? (s.price / st.sma20 - 1) * 100 : null,
      vs20h: st.hi20p ? (s.price / st.hi20p - 1) * 100 : null, atrPct: st.atrPct, turn: st.turn20
    };
  }

  // Sector numbers over liquid stocks: average return (equal weight), share above the 20-day average, setups.
  function sectorTable(rows) {
    const by = {};
    rows.forEach(function (r) {
      const k = r.s.sector; if (!k || k === 'Other') return;
      const b = by[k] || (by[k] = { sector: k, n: 0, r1w: 0, r1m: 0, chg: 0, above: 0, hits: 0 });
      b.n++; b.r1w += r.r1w || 0; b.r1m += r.r1m || 0; b.chg += r.chgPct || 0;
      if (r.st.sma20 && r.price > r.st.sma20) b.above++;
      if (r.hits.length) b.hits++;
    });
    return Object.keys(by).map(function (k) {
      const b = by[k];
      return { sector: k, n: b.n, r1w: b.r1w / b.n, r1m: b.r1m / b.n, chg: b.chg / b.n, above: b.above / b.n * 100, hits: b.hits };
    }).filter(function (b) { return b.n >= 3; });
  }

  function compute() {
    const rows = liquid().map(rowOf);
    // Sector context for the "leaders" setup.
    const pre = sectorTable(rows.map(function (r) { r.hits = []; return r; }));
    const ctx = { secR1m: {}, topSecs: pre.slice().sort(function (a, b) { return b.r1m - a.r1m; }).slice(0, 3).map(function (b) { return b.sector; }) };
    pre.forEach(function (b) { ctx.secR1m[b.sector] = b.r1m; });
    rows.forEach(function (r) {
      r.hits = SETUPS.filter(function (x) { try { return x[3](r, ctx); } catch (e) { return false; } }).map(function (x) { return x[0]; });
    });
    return { rows: rows, secs: sectorTable(rows), ctx: ctx };
  }

  function pulse(rows) {
    const n = rows.length || 1, c = function (fn) { return rows.filter(fn).length; };
    const adv = c(function (r) { return r.chgPct > 0; }), dec = c(function (r) { return r.chgPct < 0; });
    const a20 = c(function (r) { return r.st.sma20 && r.price > r.st.sma20; }) / n * 100;
    const a50 = c(function (r) { return r.st.sma50 && r.price > r.st.sma50; }) / n * 100;
    const bo = c(function (r) { return r.hits.indexOf('breakout') >= 0; }), hi = c(function (r) { return r.hits.indexOf('high52') >= 0; });
    const mood = a20 >= 60 ? ['Healthy: most stocks above their 20-day average', 'up'] : a20 <= 35 ? ['Weak: most stocks below their 20-day average, be choosy', 'dn'] : ['Mixed: about half the market is trending', ''];
    const card = function (label, val, sub, cls) {
      return '<div class="icard" style="cursor:default"><div class="n">' + label + '</div><div class="v ' + (cls || '') + '">' + val + '</div><div class="small mute">' + sub + '</div></div>';
    };
    return '<div class="idx">' +
      card('Advancing / declining', adv + ' / ' + dec, 'today, of ' + rows.length + ' liquid stocks', adv >= dec ? 'up' : 'dn') +
      card('Above 20-day avg', P.fmt(a20, 0) + '%', 'short-term breadth', a20 >= 50 ? 'up' : 'dn') +
      card('Above 50-day avg', P.fmt(a50, 0) + '%', 'medium-term breadth', a50 >= 50 ? 'up' : 'dn') +
      card('20-day breakouts', bo, 'with volume, today') +
      card('New 52-week highs', hi, 'today') +
      '<div class="icard" style="cursor:default"><div class="n">Market mood</div><div class="small ' + mood[1] + '" style="margin-top:6px;font-weight:600">' + mood[0] + '</div></div>' +
      '</div>';
  }

  function secPanel(secs) {
    const list = secs.slice().sort(function (a, b) { return b[secPeriod] - a[secPeriod]; });
    const lab = { chg: '1D', r1w: '1W', r1m: '1M' }[secPeriod];
    return '<table><thead><tr><th>Sector</th><th class="num">' + lab + '</th><th class="num">Above 20D</th><th class="num">Setups</th></tr></thead><tbody>' +
      list.map(function (b, i) {
        const v = b[secPeriod];
        return '<tr class="row' + (f.sector === b.sector ? ' hit' : '') + '" data-sec="' + P.esc(b.sector) + '" style="cursor:pointer"><td><span class="sym">' + (i + 1) + '. ' + P.esc(b.sector) + '</span><span class="nm">' + b.n + ' stocks</span></td>' +
          '<td class="num ' + P.cls(v) + '">' + P.pct(v, secPeriod === 'chg' ? 2 : 1) + '</td>' +
          '<td class="num">' + P.fmt(b.above, 0) + '%</td><td class="num">' + (b.hits || '–') + '</td></tr>';
      }).join('') + '</tbody></table>';
  }

  function setupTable(root, data) {
    const def = SETUPS.find(function (x) { return x[0] === f.setup; });
    let list = data.rows.filter(function (r) { return f.setup === 'all' ? r.hits.length : r.hits.indexOf(f.setup) >= 0; });
    if (f.sector) list = list.filter(function (r) { return r.s.sector === f.sector; });
    const key = f.sortKey || (def ? def[4] : 'relVol'), dir = f.sortDir || -1;
    list.sort(function (a, b) {
      const x = a[key], y = b[key];
      if (f.setup === 'all' && !f.sortKey && a.hits.length !== b.hits.length) return b.hits.length - a.hits.length;
      if (x == null || y == null) return (x == null) - (y == null);
      return (typeof x === 'string' ? x.localeCompare(y) : x - y) * dir;
    });
    root.querySelector('#swCount').textContent = list.length + ' stock' + (list.length === 1 ? '' : 's') + (f.sector ? ' in ' + f.sector : '');
    root.querySelector('#swWhat').textContent = def ? def[2] : 'Every liquid stock that matches at least one setup, most setups first.';
    const label = { breakout: 'Breakout', high52: '52W high', volume: 'Volume', delivery: 'Delivery', pullback: 'Pullback', leader: 'Leader' };
    const shown = list.slice(0, showAll ? 300 : 40);
    root.querySelector('#swTable').innerHTML = list.length ? '<table><thead><tr>' + COLS.map(function (c) {
      return '<th class="sort' + (c[0] === 'sym' ? '' : ' num') + '" data-k="' + c[0] + '">' + c[1] + (key === c[0] ? (dir > 0 ? ' ▲' : ' ▼') : '') + '</th>';
    }).join('') + '<th>Setups</th></tr></thead><tbody>' + shown.map(function (r) {
      const s = r.s;
      return '<tr class="row" data-go="stock-' + s.id + '"><td><span class="sym">' + P.esc(s.sym) + '</span><span class="nm">' + P.esc(s.sector === 'Other' ? s.name : s.sector) + '</span></td>' +
        '<td class="num">' + P.ui.px(s) + '</td><td class="num">' + P.ui.ch(s) + '</td>' +
        '<td class="num ' + P.cls(r.r1w) + '">' + P.pct(r.r1w, 1) + '</td><td class="num ' + P.cls(r.r1m) + '">' + P.pct(r.r1m, 1) + '</td>' +
        '<td class="num' + (r.relVol >= 2 ? ' up' : '') + '">' + P.fmt(r.relVol, 1) + '×</td>' +
        '<td class="num">' + (r.deliv == null ? '–' : P.fmt(r.deliv, 0) + '%' + (r.st.deliv20 ? ' <span class="mute small">/ ' + P.fmt(r.st.deliv20, 0) + '</span>' : '')) + '</td>' +
        '<td class="num">' + P.fmt(r.rsi, 0) + '</td><td class="num ' + P.cls(r.vs20h) + '">' + P.pct(r.vs20h, 1) + '</td>' +
        '<td class="num">' + P.fmt(r.atrPct, 1) + '%</td>' +
        '<td class="nowrap">' + r.hits.map(function (h) { return '<span class="tag">' + P.esc(label[h]) + '</span>'; }).join(' ') + '</td></tr>';
    }).join('') + '</tbody></table>' + (list.length > shown.length ? '<p class="small mute">Showing ' + shown.length + ' of ' + list.length + '. ' + (showAll ? 'Narrow by setup or sector to see the rest.' : '<button class="btn ghost sm" type="button" id="swMore">Show more</button>') + '</p>' : '') :
      '<div class="empty">Nothing matches this setup today' + (f.sector ? ' in ' + P.esc(f.sector) + '. <a href="#swing" data-clr="1">Show all sectors</a>' : '') + '.</div>';
    P.store.set('swing', f);
  }

  function render(root) {
    const M = P.market;
    if (M.source !== 'real') {
      root.innerHTML = '<div class="pagehead"><div><h1>Swing desk</h1><p>The swing desk needs your real market data from BigQuery. It shows up once the site runs on Google Cloud.</p></div></div><div class="empty">Running on sample data. Open <a href="#screener">Screener</a> to look around.</div>';
      return;
    }
    const data = compute();
    const counts = {}; SETUPS.forEach(function (x) { counts[x[0]] = 0; });
    data.rows.forEach(function (r) { if (!f.sector || r.s.sector === f.sector) r.hits.forEach(function (h) { counts[h]++; }); });
    const any = data.rows.filter(function (r) { return r.hits.length && (!f.sector || r.s.sector === f.sector); }).length;
    root.innerHTML = '<div class="pagehead"><div><h1>Swing desk</h1><p>Today\'s setups for 2 to 20 day trades, from your BigQuery prices and NSE delivery data up to ' + P.esc(P.dateStr(new Date(M.asOf + 'T00:00:00'), true)) + (M.live && M.live.ok && M.live.open ? ', moved with live Kite prices' : '') + '. These are rule-based screens to study, not buy signals.</p></div>' +
      '<div class="ctrls"><label class="small">Min traded ₹ Cr/day <input id="swTurn" value="' + P.esc(f.turnMin) + '" inputmode="decimal" style="width:70px"></label></div></div>' +
      pulse(data.rows) +
      '<div class="grid">' +
      '<section class="panel c4"><div class="phead"><h2>Sector strength</h2><div class="seg" id="swSecSeg">' + [['chg', '1D'], ['r1w', '1W'], ['r1m', '1M']].map(function (p) { return '<button type="button" data-p="' + p[0] + '" class="' + (p[0] === secPeriod ? 'on' : '') + '">' + p[1] + '</button>'; }).join('') + '</div></div>' +
      '<p class="note" style="margin:0 0 8px">Equal-weight average of liquid stocks. Click a sector to see only its setups. <a href="#heatmap">Heatmap</a></p>' +
      '<div class="scroll" id="swSecs">' + secPanel(data.secs) + '</div></section>' +
      '<section class="panel c8"><div class="phead"><h2 id="swCount"></h2>' + (f.sector ? '<button class="btn ghost sm" type="button" data-clr="1">All sectors ✕</button>' : '') + '</div>' +
      '<div class="chips" id="swSetups" style="margin-bottom:10px"><button type="button" data-s="all" class="' + (f.setup === 'all' ? 'on' : '') + '">Any setup<i>' + any + '</i></button>' +
      SETUPS.map(function (x) { return '<button type="button" data-s="' + x[0] + '" class="' + (f.setup === x[0] ? 'on' : '') + '">' + x[1] + '<i>' + counts[x[0]] + '</i></button>'; }).join('') + '</div>' +
      '<p class="note" id="swWhat" style="margin:0 0 10px"></p>' +
      '<div class="scroll" id="swTable"></div>' +
      '<p class="note">Vol × is today\'s volume against the 20-day average. Delivery shows the latest day / 20-day average. ATR is a typical day\'s range as % of price: a stop 1.5 to 2 ATR away gives a trade room to breathe.</p></section>' +
      '</div>';
    setupTable(root, data);

    root.querySelector('#swSetups').addEventListener('click', function (e) {
      const b = e.target.closest('[data-s]'); if (!b) return;
      showAll = false; f.setup = b.dataset.s; f.sortKey = ''; f.sortDir = -1; render(root);
    });
    root.querySelector('#swSecSeg').addEventListener('click', function (e) {
      const b = e.target.closest('[data-p]'); if (!b) return;
      secPeriod = b.dataset.p; P.store.set('swingSecPeriod', secPeriod); render(root);
    });
    root.querySelector('#swSecs').addEventListener('click', function (e) {
      const tr = e.target.closest('[data-sec]'); if (!tr) return;
      f.sector = f.sector === tr.dataset.sec ? '' : tr.dataset.sec; render(root);
    });
    root.querySelector('.grid').addEventListener('click', function (e) {
      if (e.target.closest('[data-clr]')) { e.preventDefault(); f.sector = ''; render(root); }
      if (e.target.closest('#swMore')) { showAll = true; setupTable(root, data); }
    });
    root.querySelector('#swTable').addEventListener('click', function (e) {
      const th = e.target.closest('th[data-k]'); if (!th) return;
      const k = th.dataset.k;
      f.sortDir = f.sortKey === k ? -f.sortDir : (k === 'sym' ? 1 : -1); f.sortKey = k;
      setupTable(root, data);
    });
    let tmr;
    root.querySelector('#swTurn').addEventListener('input', function (e) {
      clearTimeout(tmr); tmr = setTimeout(function () { f.turnMin = e.target.value; render(root); }, 400);
    });
  }

  P.views.swing = {
    title: 'Swing desk',
    render: render,
    // Live prices move every 15 s; redraw at most once a minute so the table doesn't jump under the cursor.
    tick: function (root) {
      const now = Date.now();
      if (now - (this._at || 0) < 60000 || root.querySelector('input:focus')) return;
      this._at = now; render(root);
    }
  };
})(window.P);
