/* Screener: filter the universe on fundamentals and technicals, with presets and a sortable table. */
(function (P) {
  'use strict';
  const DEF = { idx: '', delivMin: '', turnMin: '', sector: '', capMin: '', peMin: '', peMax: '', roeMin: '', rsiMin: '', rsiMax: '', r1yMin: '', fromHighMax: '', aboveSma: '', q: '' };
  let f = Object.assign({}, DEF, P.store.get('screener', {}));
  let sort = { key: 'score', dir: -1 };

  const PRESETS = [
    ['Value', { peMax: 20, roeMin: 15 }],
    ['Quality compounders', { roeMin: 20, capMin: 100000 }],
    ['Momentum', { r1yMin: 15, aboveSma: '50' }],
    ['Near 52w high', { fromHighMax: 5 }],
    ['Oversold', { rsiMax: 35 }],
    ['Large caps', { capMin: 200000 }]
  ];

  const REAL_COLS = [
    ['sym', 'Stock'], ['price', 'Price'], ['chgPct', '1D'], ['r1m', '1M'], ['r1y', '1Y'], ['turn', 'Traded/day'],
    ['deliv', 'Delivery'], ['relVol', 'Vol × avg'], ['rsi', 'RSI'], ['fromHigh', 'From 52w H'], ['score', 'Score']
  ];
  const REAL_PRESETS = [
    ['Momentum', { r1yMin: 15, aboveSma: '50', turnMin: 5 }],
    ['Near 52w high', { fromHighMax: 5, turnMin: 5 }],
    ['Oversold', { rsiMax: 35, turnMin: 5 }],
    ['High delivery', { delivMin: 60, turnMin: 5 }],
    ['Nifty 50', { idx: 'N50' }],
    ['Nifty 500 uptrend', { idx: 'N500', aboveSma: '200' }]
  ];
  const real = function () { return P.market.source === 'real'; };
  const COLS_SAMPLE = [
    ['sym', 'Stock'], ['price', 'Price'], ['chgPct', '1D'], ['r1m', '1M'], ['r1y', '1Y'], ['mcap', 'Market cap'],
    ['pe', 'P/E'], ['roe', 'ROE'], ['dy', 'Div yld'], ['rsi', 'RSI'], ['fromHigh', 'From 52w H'], ['score', 'Score']
  ];
  function cols() { return real() ? REAL_COLS : COLS_SAMPLE; }
  function presets() { return real() ? REAL_PRESETS : PRESETS; }

  function rows() {
    const M = P.market, num = function (v) { return v === '' || v == null ? null : +v; };
    return M.stocks.map(function (s) {
      const st = M.stats(s);
      return { s: s, sym: s.sym, price: s.price, chgPct: s.chgPct, r1m: st.r1m, r1y: st.r1y, mcap: s.mcap, pe: s.pe, roe: s.roe, dy: s.dy, rsi: st.rsi, fromHigh: st.fromHigh, score: M.score(s).total, st: st, turn: st.turn20, deliv: st.deliv20, relVol: st.relVol };
    }).filter(function (r) {
      const s = r.s;
      if (f.q && (s.sym + ' ' + s.name).toLowerCase().indexOf(f.q.toLowerCase()) < 0) return false;
      if (f.sector && s.sector !== f.sector) return false;
      if (f.idx && (s.ix || []).indexOf(f.idx) < 0) return false;
      if (num(f.delivMin) != null && !(r.deliv >= num(f.delivMin))) return false;
      if (num(f.turnMin) != null && !(r.turn >= num(f.turnMin))) return false;
      if (num(f.capMin) != null && s.mcap < num(f.capMin)) return false;
      if (num(f.peMin) != null && s.pe < num(f.peMin)) return false;
      if (num(f.peMax) != null && (s.pe > num(f.peMax) || s.pe <= 0)) return false;
      if (num(f.roeMin) != null && s.roe < num(f.roeMin)) return false;
      if (num(f.rsiMin) != null && r.rsi < num(f.rsiMin)) return false;
      if (num(f.rsiMax) != null && r.rsi > num(f.rsiMax)) return false;
      if (num(f.r1yMin) != null && r.r1y < num(f.r1yMin)) return false;
      if (num(f.fromHighMax) != null && r.fromHigh < -num(f.fromHighMax)) return false;
      if (f.aboveSma === '50' && !(s.price > r.st.sma50)) return false;
      if (f.aboveSma === '200' && !(s.price > r.st.sma200)) return false;
      return true;
    }).sort(function (a, b) {
      const x = a[sort.key], y = b[sort.key];
      if (x == null || y == null) return (x == null) - (y == null);   // blanks last
      return (typeof x === 'string' ? x.localeCompare(y) : x - y) * sort.dir;
    });
  }

  function table(root) {
    const list = rows();
    root.querySelector('#scrCount').textContent = list.length + ' of ' + P.market.stocks.length + ' stocks match';
    const shown = list.slice(0, 100);
    root.querySelector('#scrTable').innerHTML = list.length ? '<table><thead><tr>' + cols().map(function (c) {
      return '<th class="sort' + (c[0] === 'sym' ? '' : ' num') + '" data-k="' + c[0] + '">' + c[1] + (sort.key === c[0] ? (sort.dir > 0 ? ' ▲' : ' ▼') : '') + '</th>';
    }).join('') + '</tr></thead><tbody>' + shown.map(function (r) {
      const s = r.s;
      return '<tr class="row" data-go="stock-' + s.id + '"><td><span class="sym">' + P.esc(s.sym) + '</span><span class="nm">' + P.esc(real() ? s.name : s.sector) + '</span></td>' +
        '<td class="num">' + P.ui.px(s) + '</td><td class="num ' + P.cls(r.chgPct) + '">' + P.pct(r.chgPct) + '</td>' +
        '<td class="num ' + P.cls(r.r1m) + '">' + P.pct(r.r1m, 1) + '</td><td class="num ' + P.cls(r.r1y) + '">' + P.pct(r.r1y, 1) + '</td>' +
        (real() ? '<td class="num">₹' + P.fmt(r.turn, r.turn < 10 ? 1 : 0) + ' Cr</td><td class="num">' + (r.deliv == null ? '–' : P.fmt(r.deliv, 0) + '%') + '</td><td class="num">' + P.fmt(r.relVol, 1) + '×</td>' +
          '<td class="num">' + P.fmt(r.rsi, 0) + '</td><td class="num">' + P.pct(r.fromHigh, 1) + '</td><td class="num"><b>' + r.score + '</b></td></tr>' :
        '<td class="num">' + P.cap(r.mcap) + '</td><td class="num">' + P.fmt(r.pe, 1) + '</td><td class="num">' + P.fmt(r.roe, 1) + '%</td><td class="num">' + P.fmt(r.dy, 1) + '%</td>' +
        '<td class="num">' + P.fmt(r.rsi, 0) + '</td><td class="num">' + P.pct(r.fromHigh, 1) + '</td><td class="num"><b>' + r.score + '</b></td></tr>');
    }).join('') + '</tbody></table>' + (list.length > shown.length ? '<p class="small mute">Showing the first 100. Narrow the filters or sort to see others; Copy as CSV includes all ' + list.length + '.</p>' : '') : '<div class="empty">No stocks match these filters. Loosen one or press Reset.</div>';
    P.store.set('screener', f);
  }

  function field(label, key, attrs) {
    return '<label>' + label + '<input data-f="' + key + '" value="' + P.esc(f[key]) + '" inputmode="decimal" ' + (attrs || '') + '></label>';
  }

  P.views.screener = {
    title: 'Screener',
    render: function (root) {
      const M = P.market;
      root.innerHTML = '<div class="pagehead"><div><h1>Stock screener</h1><p>' + (real() ? 'Filter every NSE stock on returns, trend, delivery and liquidity. Score is a transparent rule-based 0 to 100 rating (momentum, trend, delivery, volatility), not a recommendation.' : 'Combine valuation, quality and technical filters. Score is a transparent rule-based 0 to 100 rating (valuation vs sector, momentum, ROE, volatility), not a recommendation.') + '</p></div></div>' +
        '<div class="scr"><aside class="panel filters" id="flt">' +
        '<div><div class="small mute" style="margin-bottom:6px;font-weight:600">Presets</div><div class="presets">' + presets().map(function (p, i) { return '<button class="btn ghost sm" type="button" data-pre="' + i + '">' + p[0] + '</button>'; }).join('') + '</div></div>' +
        '<label>Name or symbol<input data-f="q" value="' + P.esc(f.q) + '" placeholder="Type to filter"></label>' +
        '<label>Sector<select data-f="sector"><option value="">All sectors</option>' + M.sectors.map(function (s) { return '<option' + (s === f.sector ? ' selected' : '') + '>' + P.esc(s) + '</option>'; }).join('') + '</select></label>' +
        (real() ? '<label>Index<select data-f="idx"><option value="">All NSE stocks</option>' + [['N50', 'Nifty 50'], ['N500', 'Nifty 500'], ['NTM', 'Nifty Total Market']].map(function (o) { return '<option value="' + o[0] + '"' + (f.idx === o[0] ? ' selected' : '') + '>' + o[1] + '</option>'; }).join('') + '</select></label>' +
          field('Min value traded (₹ Cr/day)', 'turnMin', 'placeholder="e.g. 5"') + field('Min delivery % (20-day)', 'delivMin', 'placeholder="e.g. 50"') :
        field('Min market cap (₹ Cr)', 'capMin', 'placeholder="e.g. 50000"') +
        '<div class="two">' + field('P/E min', 'peMin') + field('P/E max', 'peMax') + '</div>' +
        field('Min ROE %', 'roeMin')) +
        '<div class="two">' + field('RSI min', 'rsiMin') + field('RSI max', 'rsiMax') + '</div>' +
        field('Min 1Y return %', 'r1yMin') +
        field('Within % of 52w high', 'fromHighMax') +
        '<label>Trend<select data-f="aboveSma"><option value="">Any</option><option value="50"' + (f.aboveSma === '50' ? ' selected' : '') + '>Above 50-day average</option><option value="200"' + (f.aboveSma === '200' ? ' selected' : '') + '>Above 200-day average</option></select></label>' +
        '<div class="ctrls"><button class="btn ghost" type="button" id="scrReset">Reset</button><button class="btn ghost" type="button" id="scrCopy">Copy as CSV</button></div><span class="small mute" id="scrMsg"></span>' +
        '</aside><section class="panel"><div class="phead"><h2 id="scrCount"></h2><span class="small mute">Click a header to sort</span></div><div class="scroll" id="scrTable"></div></section></div>';
      table(root);
      const flt = root.querySelector('#flt');
      flt.addEventListener('input', function (e) { const k = e.target.dataset.f; if (!k) return; f[k] = e.target.value; table(root); });
      flt.addEventListener('click', function (e) {
        const b = e.target.closest('[data-pre]'); if (!b) return;
        f = Object.assign({}, DEF, presets()[+b.dataset.pre][1]); P.views.screener.render(root);
      });
      root.querySelector('#scrReset').addEventListener('click', function () { f = Object.assign({}, DEF); P.views.screener.render(root); });
      root.querySelector('#scrCopy').addEventListener('click', function () {
        const csv = ['Symbol,Name,Sector,Price,Change%,1M%,1Y%,MarketCapCr,PE,ROE,DivYield,RSI,From52wHigh%,Score,TradedCrPerDay,Delivery20d%'].concat(rows().map(function (r) {
          const fx = function (v, d) { return v == null || isNaN(v) ? '' : (+v).toFixed(d); };
          return [r.s.sym, '"' + r.s.name.replace(/"/g, '""') + '"', r.s.sector, fx(r.price, 2), fx(r.chgPct, 2), fx(r.r1m, 2), fx(r.r1y, 2), fx(r.mcap, 0), fx(r.pe, 1), fx(r.roe, 1), fx(r.dy, 2), fx(r.rsi, 0), fx(r.fromHigh, 2), r.score, fx(r.turn, 2), fx(r.deliv, 1)].join(',');
        })).join('\n');
        const msg = root.querySelector('#scrMsg');
        navigator.clipboard.writeText(csv).then(function () { msg.textContent = 'Copied. Paste into Excel or Google Sheets.'; }, function () { msg.textContent = 'Copy was blocked by the browser.'; });
      });
      root.querySelector('#scrTable').addEventListener('click', function (e) {
        const th = e.target.closest('th[data-k]'); if (!th) return;
        const k = th.dataset.k; sort = { key: k, dir: sort.key === k ? -sort.dir : (k === 'sym' ? 1 : -1) }; table(root);
      });
    }
  };
})(window.P);
