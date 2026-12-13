/* Stock detail: price chart with overlays, key stats, technical read, scorecard, returns, peers, notes. */
(function (P) {
  'use strict';
  const RANGES = [['1M', 21], ['3M', 63], ['6M', 126], ['1Y', 252], ['2Y', 504]];
  const st8 = { range: 126, type: 'candle', sma20: true, sma50: true, vol: true };

  function chart(root, s) {
    const n = Math.min(st8.range, s.hist.length);
    const closes = s.hist.map(function (h) { return h.c; });
    const ov = [];
    if (st8.sma20) ov.push({ values: P.ind.sma(closes, 20).slice(-n), color: '#2f8fd8' });
    if (st8.sma50) ov.push({ values: P.ind.sma(closes, 50).slice(-n), color: 'var(--accent)' });
    P.chart.price(root.querySelector('#stFig'), { hist: s.hist.slice(-n), type: st8.type, volume: st8.vol, overlays: ov });
    const dFig = root.querySelector('#stDel');
    if (dFig) {
      const avg = s.hist.map(function (h, i, a) {
        const w = a.slice(Math.max(0, i - 19), i + 1).map(function (x) { return x.dp; }).filter(function (v) { return v != null; });
        return w.length >= 5 ? w.reduce(function (t, v) { return t + v; }, 0) / w.length : null;
      });
      P.chart.deliv(dFig, { hist: s.hist.slice(-n), avg: avg.slice(-n) });
    }
    root.querySelectorAll('#stCtl [data-r]').forEach(function (b) { b.classList.toggle('on', +b.dataset.r === st8.range); });
    root.querySelectorAll('#stCtl [data-t]').forEach(function (b) { b.classList.toggle('on', b.dataset.t === st8.type); });
    root.querySelectorAll('#stCtl [data-o]').forEach(function (b) { b.classList.toggle('on', !!st8[b.dataset.o]); });
  }

  function scoreBlock(s) {
    const sc = P.market.score(s);
    const row = function (label, v) {
      return '<div class="bar"><span>' + label + '</span><div class="track"><i style="left:0;width:' + (v / 25 * 100) + '%;background:' + (v >= 15 ? 'var(--up)' : v >= 9 ? '#d79b1d' : 'var(--dn)') + '"></i></div><span class="num">' + v.toFixed(0) + '/25</span></div>';
    };
    const verdict = sc.total >= 65 ? 'Strong on most pillars' : sc.total >= 50 ? 'Mixed, worth a closer look' : 'Weak on several pillars';
    return '<div class="phead"><h2>Scorecard</h2><span class="big" style="font-size:30px">' + sc.total + '<span class="mute" style="font-size:15px">/100</span></span></div>' +
      '<div class="score">' + sc.pillars.map(function (x) { return row(x[0], x[1]); }).join('') + '</div>' +
      '<div class="verdict">' + verdict + '</div>' +
      (sc.real ? '<p class="note">Momentum uses 3-month and 1-year returns; trend uses the 50 and 200-day averages; delivery uses the 20-day average delivery %; risk uses 60-day volatility. Add P/E and ROE on My data to score valuation and quality. Rule-based, not advice.</p>' :
      '<p class="note">Valuation compares P/E ' + P.fmt(s.pe, 1) + ' with the ' + P.esc(s.sector) + ' median of ' + P.fmt(sc.secPE, 1) + '. Momentum uses 3-month return and moving averages; quality uses ROE; risk uses 60-day volatility. Rule-based, not advice.</p>');
  }

  P.views.stock = {
    title: 'Stock',
    render: function (root, id) {
      const M = P.market, s = M.byId[id];
      if (!s) { root.innerHTML = '<div class="empty">No stock called "' + P.esc(id) + '". Try the search box above.</div>'; return; }
      if (M.source === 'real' && !s.full) {
        root.innerHTML = '<p class="loading">Loading ' + P.esc(s.sym) + ' history…</p>';
        const self = this;
        M.ensureFull([s.id]).then(function () { if (location.hash === '#stock-' + id) self.render(root, id); });
        return;
      }
      const st = M.stats(s);
      const wl = P.store.get('watchlist', P.ui.defaultWatch);
      const inWl = wl.some(function (w) { return w.id === s.id; });
      const peers = M.stocks.filter(function (x) { return x.sector === s.sector; }).sort(function (a, b) { return b.wt - a.wt; }).slice(0, 15);
      if (peers.indexOf(s) < 0) peers.push(s);
      const real = s.pe == null;
      const tech = M.technicalView(s);
      const notes = P.store.get('notes', {});
      document.title = s.sym + ' · Nivesh Desk';

      root.innerHTML =
        '<div class="shead"><div><div class="ctrls"><span class="tag">' + P.esc(s.sector) + '</span><span class="tag">NSE: ' + P.esc(s.sym) + '</span></div>' +
        '<h1 style="margin-top:8px">' + P.esc(s.name) + '</h1>' +
        '<div class="ctrls" style="margin-top:8px;align-items:baseline"><span class="big">₹' + P.ui.px(s) + '</span><span style="font-size:18px">' + P.ui.ch(s, true) + '</span></div></div>' +
        '<div class="ctrls"><button class="star' + (inWl ? ' on' : '') + '" id="stStar" type="button" aria-label="Toggle watchlist" title="Watchlist">' + (inWl ? '★' : '☆') + '</button>' +
        '<a class="btn ghost" href="#compare" id="stCmp">Compare</a></div></div>' +
        '<div class="grid">' +
        '<section class="panel c8 grow"><div class="phead" id="stCtl"><div class="seg">' + RANGES.map(function (r) { return '<button type="button" data-r="' + r[1] + '">' + r[0] + '</button>'; }).join('') + '</div>' +
        '<div class="seg"><button type="button" data-t="candle">Candles</button><button type="button" data-t="line">Line</button></div>' +
        '<div class="seg"><button type="button" data-o="sma20"><span style="color:#2f8fd8">●</span> SMA 20</button><button type="button" data-o="sma50"><span style="color:var(--accent)">●</span> SMA 50</button><button type="button" data-o="vol">Volume</button></div></div>' +
        '<div class="fig" id="stFig" style="min-height:380px"></div></section>' +
        '<section class="panel c4">' + scoreBlock(s) + '</section>' +
        (M.source === 'real' ? '<section class="panel c8 grow"><div class="phead"><h2>Delivery %</h2><span class="small mute">Share of traded shares actually taken home. <b style="color:var(--accent)">■</b> 1.5× its 20-day average or more</span></div><div class="fig sm" id="stDel" style="min-height:180px"></div></section>' +
          '<section class="panel c4"><div class="phead"><h2>Swing levels</h2></div><div class="kv" style="grid-template-columns:1fr">' +
          [['Previous 20-day high', st.hi20p, st.hi20p && s.price > st.hi20p ? 'Broken out above' : null],
           ['Previous 20-day low', st.lo20p, st.lo20p && s.price < st.lo20p ? 'Broken down below' : null],
           ['Previous 52-week high', st.hi52p, st.hi52p && s.price > st.hi52p ? 'New 52-week high' : null],
           ['20-day average', st.sma20, null], ['50-day average', st.sma50, null]].map(function (k) {
            return '<div><span>' + k[0] + '</span><b class="nowrap">₹' + P.fmt(k[1]) + (k[1] ? ' <span class="small ' + P.cls(s.price - k[1]) + '">' + P.pct((s.price / k[1] - 1) * 100, 1) + '</span>' : '') + (k[2] ? ' <span class="chip up">' + k[2] + '</span>' : '') + '</b></div>';
          }).join('') +
          '<div><span>ATR (14 days)</span><b class="nowrap">₹' + P.fmt(st.atr) + ' <span class="small mute">' + P.fmt(st.atrPct, 1) + '%</span></b></div>' +
          '<div><span>Price − 2 ATR</span><b class="nowrap">₹' + P.fmt(st.atr ? s.price - 2 * st.atr : null) + '</b></div>' +
          '</div><p class="note">The previous highs and lows leave out the latest day, so price above them is a fresh breakout. Price − 2 ATR is a common volatility-based stop distance, for reference only.</p></section>' : '') +
        '<section class="panel c6"><div class="phead"><h2>Key numbers</h2></div><div class="kv">' +
        (real ? [['Value traded', '₹' + P.fmt(st.turn20, 1) + ' Cr/day'], ['Delivery (latest)', st.deliv == null ? '–' : P.fmt(st.deliv, 1) + '%'], ['Delivery (20-day avg)', st.deliv20 == null ? '–' : P.fmt(st.deliv20, 1) + '%'], ['ISIN', P.esc(s.isin || '–')], ['Series', P.esc(s.series || '–')], ['Indices', P.esc((s.ix || []).map(function (t) { return { N50: 'Nifty 50', N500: 'Nifty 500', NTM: 'Total Market' }[t]; }).join(', ') || '–')]] :
        [['Market cap', P.cap(s.mcap)], ['P/E', P.fmt(s.pe, 1)], ['P/B', P.fmt(s.pb, 1)], ['ROE', P.fmt(s.roe, 1) + '%'], ['Dividend yield', P.fmt(s.dy, 2) + '%'], ['Beta', P.fmt(s.beta, 2)]]).concat([
         ['52w high', '₹' + P.fmt(st.hi52)], ['52w low', '₹' + P.fmt(st.lo52)], ['From 52w high', P.pct(st.fromHigh, 1)], ['Volatility (ann.)', P.fmt(st.volat, 1) + '%'],
         ['Volume today', P.vol(s.volume)], ['vs 20-day avg vol', P.fmt(st.relVol, 2) + '×']]).map(function (k) { return '<div><span>' + k[0] + '</span><b class="nowrap">' + k[1] + '</b></div>'; }).join('') +
        '</div>' +
        '<div style="margin-top:14px"><div class="small mute" style="margin-bottom:6px">52-week range</div>' +
        '<div class="track" style="position:relative;height:8px;background:linear-gradient(90deg,var(--dn),#8a979d,var(--up));border-radius:4px"><i style="position:absolute;top:-4px;width:4px;height:16px;border-radius:2px;background:var(--ink);left:calc(' + ((s.price - st.lo52) / (st.hi52 - st.lo52) * 100).toFixed(1) + '% - 2px)"></i></div>' +
        '<div class="small mute" style="display:flex;justify-content:space-between;margin-top:4px"><span>₹' + P.fmt(st.lo52) + '</span><span>₹' + P.fmt(st.hi52) + '</span></div></div></section>' +
        '<section class="panel c6"><div class="phead"><h2>Technical read</h2></div><div class="chips" style="margin-bottom:14px">' +
        tech.map(function (t) { return '<span class="chip ' + t[1] + '" style="' + (t[1] ? '' : 'background:var(--panel2)') + '">' + P.esc(t[0]) + '</span>'; }).join('') + '</div>' +
        '<div class="kv">' + [['SMA 20', st.sma20], ['SMA 50', st.sma50], ['SMA 200', st.sma200], ['MACD', st.macd.line], ['MACD signal', st.macd.signal], ['RSI (14)', st.rsi]].map(function (k) {
          return '<div><span>' + k[0] + '</span><b>' + P.fmt(k[1], k[0].indexOf('RSI') === 0 ? 1 : 2) + '</b></div>';
        }).join('') + '</div>' +
        '<h3 style="margin:16px 0 8px">Returns</h3>' + P.chart.divBars([['1 week', st.r1w], ['1 month', st.r1m], ['3 months', st.r3m], ['6 months', st.r6m], ['1 year', st.r1y]].map(function (r) { return { label: r[0], value: r[1] }; })) + '</section>' +
        '<section class="panel c8"><div class="phead"><h2>' + P.esc(s.sector) + ' peers</h2><span class="small mute">' + peers.length + ' most traded</span></div><div class="scroll"><table class="stack"><thead><tr><th>Stock</th><th class="num">Price</th><th class="num">1D</th><th class="num">1Y</th>' + (real ? '<th class="num">Traded/day</th><th class="num">Delivery</th>' : '<th class="num">Market cap</th><th class="num">P/E</th><th class="num">ROE</th>') + '<th class="num">Score</th></tr></thead><tbody>' +
        peers.map(function (p) {
          const ps = M.stats(p);
          return '<tr class="row' + (p === s ? ' hit' : '') + '" data-go="stock-' + p.id + '"><td><span class="sym">' + P.esc(p.sym) + '</span><span class="nm">' + P.esc(p.name) + '</span></td><td class="num">' + P.ui.px(p) + '</td><td class="num">' + P.ui.ch(p) + '</td><td class="num ' + P.cls(ps.r1y) + '">' + P.pct(ps.r1y, 1) + '</td>' + (real ? '<td class="num">₹' + P.fmt(ps.turn20, 0) + ' Cr</td><td class="num">' + (ps.deliv20 == null ? '–' : P.fmt(ps.deliv20, 0) + '%') + '</td>' : '<td class="num">' + P.cap(p.mcap) + '</td><td class="num">' + P.fmt(p.pe, 1) + '</td><td class="num">' + P.fmt(p.roe, 1) + '%</td>') + '<td class="num"><b>' + M.score(p).total + '</b></td></tr>';
        }).join('') + '</tbody></table></div></section>' +
        '<section class="panel c4"><div class="phead"><h2>My notes</h2><span class="small mute" id="noteMsg"></span></div><textarea id="stNote" placeholder="Your thesis, targets, stop-loss, things to check…">' + P.esc(notes[s.id] || '') + '</textarea><p class="note">Saved in this browser as you type.</p></section>' +
        '</div>';

      chart(root, s);
      root.querySelector('#stCtl').addEventListener('click', function (e) {
        const b = e.target.closest('button'); if (!b) return;
        if (b.dataset.r) st8.range = +b.dataset.r;
        if (b.dataset.t) st8.type = b.dataset.t;
        if (b.dataset.o) st8[b.dataset.o] = !st8[b.dataset.o];
        chart(root, s);
      });
      root.querySelector('#stStar').addEventListener('click', function () {
        let w = P.store.get('watchlist', P.ui.defaultWatch);
        const has = w.some(function (x) { return x.id === s.id; });
        w = has ? w.filter(function (x) { return x.id !== s.id; }) : w.concat([{ id: s.id }]);
        P.store.set('watchlist', w);
        this.classList.toggle('on', !has); this.textContent = has ? '☆' : '★';
      });
      root.querySelector('#stCmp').addEventListener('click', function () {
        const c = P.store.get('compare', []);
        if (c.indexOf(s.id) < 0) { c.unshift(s.id); P.store.set('compare', c.slice(0, 4)); }
      });
      let tmr;
      root.querySelector('#stNote').addEventListener('input', function (e) {
        clearTimeout(tmr);
        tmr = setTimeout(function () { const n = P.store.get('notes', {}); n[s.id] = e.target.value; P.store.set('notes', n); root.querySelector('#noteMsg').textContent = 'Saved'; }, 400);
      });
    }
  };
})(window.P);
