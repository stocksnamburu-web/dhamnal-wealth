/*
  Market model: turns raw rows (sample or user-imported) into stocks and indices with
  daily OHLCV history, computes analytics, and runs the simulated "live" ticks.
  To plug in real data later, produce the same shape in P.market.load().
*/
(function (P) {
  'use strict';
  const DAYS = 260; // about one trading year

  function tradingDates(n) {
    const out = []; const d = new Date(); d.setHours(0, 0, 0, 0);
    while (out.length < n) {
      const wd = d.getDay();
      if (wd !== 0 && wd !== 6) out.unshift(new Date(d));
      d.setDate(d.getDate() - 1);
    }
    return out;
  }

  function genHistory(seedKey, last, dailyVolPct, baseVolume, dates) {
    const r = P.rng(P.hash(seedKey));
    const vol = dailyVolPct / 100;
    const drift = (r() - 0.35) * 0.0016; // gentle per-stock trend
    const n = dates.length, rets = [];
    for (let i = 0; i < n; i++) rets.push(drift + vol * P.gauss(r));
    const closes = new Array(n); closes[n - 1] = last;
    for (let i = n - 1; i > 0; i--) closes[i - 1] = closes[i] / (1 + rets[i]);
    return closes.map(function (c, i) {
      const prev = i ? closes[i - 1] : c / (1 + rets[0]);
      const o = prev * (1 + vol * 0.3 * P.gauss(r));
      const h = Math.max(o, c) * (1 + Math.abs(P.gauss(r)) * vol * 0.45);
      const l = Math.min(o, c) * (1 - Math.abs(P.gauss(r)) * vol * 0.45);
      const v = Math.round(baseVolume * (0.55 + r() * 0.9) * (1 + Math.abs(rets[i]) * 25));
      return { d: dates[i], o: +o.toFixed(2), h: +h.toFixed(2), l: +l.toFixed(2), c: +c.toFixed(2), v: v };
    });
  }

  function slug(sym) { return sym.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''); }

  function makeStock(row, dates) {
    const s = {
      sym: row[0], name: row[1], sector: row[2], mcap: row[4], pe: row[5], pb: row[6],
      roe: row[7], dy: row[8], beta: row[9]
    };
    s.id = slug(s.sym);
    const dv = 1.1 + (s.beta || 1) * 0.7;
    const baseVol = Math.max(2e5, (s.mcap * 1e7) / row[3] * 0.0025);
    s.hist = genHistory('s:' + s.sym, row[3], dv, baseVol, dates);
    s.shares = (s.mcap * 1e7) / row[3];
    refresh(s);
    return s;
  }

  function makeIndex(row, dates) {
    const ix = { id: row[0], name: row[1], isIndex: true };
    ix.hist = genHistory('i:' + row[0], row[2], row[3], 1e8, dates);
    refresh(ix);
    return ix;
  }

  function refresh(s) {
    const h = s.hist, last = h[h.length - 1], prev = h.length > 1 ? h[h.length - 2] : last; // new listings have 1 day
    s.price = last.c; s.prev = last.live && s.qPrev ? s.qPrev : prev.c;
    s.chg = s.price - s.prev; s.chgPct = (s.chg / s.prev) * 100;
    s.volume = last.v;
    if (s.shares) s.mcap = (s.shares * s.price) / 1e7;
    s.wt = s.mcap || (s.srv && s.srv.turn20) || 0.01; // size used by heatmap and sorting
    s._stats = null;
  }

  function ret(h, days) {
    const i = Math.max(0, h.length - 1 - days);
    return (h[h.length - 1].c / h[i].c - 1) * 100;
  }

  // Analytics used across views (cached until the next tick).
  function stats(s) {
    if (s._stats) return s._stats;
    if (s.srv && !s.full) { s._stats = srvStats(s); return s._stats; }
    const h = s.hist, closes = h.map(function (x) { return x.c; });
    const last = closes[closes.length - 1];
    const yr = h.slice(-252);
    const hi = Math.max.apply(null, yr.map(function (x) { return x.h; }));
    const lo = Math.min.apply(null, yr.map(function (x) { return x.l; }));
    const dailyRets = closes.slice(-60).map(function (c, i, a) { return i ? c / a[i - 1] - 1 : 0; }).slice(1);
    const sma20 = P.ind.sma(closes, 20), sma50 = P.ind.sma(closes, 50), sma200 = P.ind.sma(closes, 200);
    const avgVol20 = h.slice(-21, -1).reduce(function (t, x) { return t + x.v; }, 0) / 20;
    const st = {
      r1w: ret(h, 5), r1m: ret(h, 21), r3m: ret(h, 63), r6m: ret(h, 126), r1y: ret(h, 251),
      hi52: hi, lo52: lo, fromHigh: (last / hi - 1) * 100, fromLow: (last / lo - 1) * 100,
      rsi: P.ind.rsi(closes, 14), macd: P.ind.macd(closes),
      sma20: sma20[sma20.length - 1], sma50: sma50[sma50.length - 1], sma200: sma200[sma200.length - 1],
      volat: P.ind.stdev(dailyRets) * Math.sqrt(252) * 100,
      relVol: avgVol20 ? s.volume / avgVol20 : 1
    };
    if (s.srv) { st.deliv = s.srv.deliv; st.deliv20 = s.srv.deliv20; st.turn20 = s.srv.turn20; }
    s._stats = st;
    return st;
  }

  // Stats computed on the server from about 2 years of history, moved with today's live price.
  function srvStats(s) {
    const x = s.srv, f = s.base ? s.price / s.base : 1;
    const adj = function (r) { return r == null ? null : ((1 + r / 100) * f - 1) * 100; };
    const hi = Math.max(x.hi52 || s.price, s.price), lo = Math.min(x.lo52 || s.price, s.price);
    return {
      r1w: adj(x.r1w), r1m: adj(x.r1m), r3m: adj(x.r3m), r6m: adj(x.r6m), r1y: adj(x.r1y),
      hi52: hi, lo52: lo, fromHigh: (s.price / hi - 1) * 100, fromLow: (s.price / lo - 1) * 100,
      rsi: x.rsi, macd: { line: x.macd, signal: x.macdSig }, sma20: x.sma20, sma50: x.sma50, sma200: x.sma200,
      volat: x.volat, relVol: x.avgVol20 ? s.volume / x.avgVol20 : 1, deliv: x.deliv, deliv20: x.deliv20, turn20: x.turn20
    };
  }

  // Rule-based scorecard, 0 to 25 per pillar. Transparent, not advice.
  function score(s) {
    const st = stats(s);
    if (s.pe == null) {
      const cl = function (x) { return Math.max(0, Math.min(25, x)); };
      const mom = cl(12.5 + (st.r3m || 0) * 0.4 + (st.r1y || 0) * 0.1);
      let trend = 12.5;
      if (st.sma50) trend += s.price > st.sma50 ? 6 : -6;
      if (st.sma200) trend += s.price > st.sma200 ? 6.5 : -6.5;
      const deliv = st.deliv20 == null ? 12.5 : cl(st.deliv20 / 2.4);
      const rk = cl(25 - ((st.volat || 30) - 15) * 0.6);
      return { pillars: [['Momentum', mom], ['Trend', cl(trend)], ['Delivery', deliv], ['Low risk', rk]],
        momentum: mom, total: Math.round(mom + cl(trend) + deliv + rk), real: true };
    }
    const peers = P.market.stocks.filter(function (x) { return x.sector === s.sector && x.pe > 0; });
    const secPE = P.ind.median(peers.map(function (x) { return x.pe; })) || s.pe;
    const clamp = function (x) { return Math.max(0, Math.min(25, x)); };
    const valuation = s.pe > 0 ? clamp(12.5 * secPE / s.pe) : 5;
    let momentum = 12.5 + st.r3m * 0.6;
    if (st.sma50 && s.price > st.sma50) momentum += 4; else momentum -= 4;
    if (st.sma200 && s.price > st.sma200) momentum += 3; else momentum -= 3;
    momentum = clamp(momentum);
    const quality = clamp((s.roe || 0) * 0.9);
    const risk = clamp(25 - (st.volat - 12) * 0.9);
    const total = Math.round(valuation + momentum + quality + risk);
    return { valuation: valuation, momentum: momentum, quality: quality, risk: risk, total: total, secPE: secPE,
      pillars: [['Valuation', valuation], ['Momentum', momentum], ['Quality', quality], ['Low risk', risk]] };
  }

  function technicalView(s) {
    const st = stats(s), out = [];
    if (st.rsi != null) out.push(st.rsi > 70 ? ['RSI ' + st.rsi.toFixed(0) + ', overbought', 'dn'] : st.rsi < 30 ? ['RSI ' + st.rsi.toFixed(0) + ', oversold', 'up'] : ['RSI ' + st.rsi.toFixed(0) + ', neutral', '']);
    if (st.sma50) out.push(s.price > st.sma50 ? ['Above 50-day average', 'up'] : ['Below 50-day average', 'dn']);
    if (st.sma200) out.push(s.price > st.sma200 ? ['Above 200-day average', 'up'] : ['Below 200-day average', 'dn']);
    if (st.macd && st.macd.line != null) out.push(st.macd.line > st.macd.signal ? ['MACD above signal, bullish', 'up'] : ['MACD below signal, bearish', 'dn']);
    if (st.deliv20 != null) out.push(['Delivery ' + st.deliv20.toFixed(0) + '% (20-day avg)', st.deliv20 >= 50 ? 'up' : '']);
    if (st.fromHigh > -3) out.push(['Within 3% of 52-week high', 'up']);
    if (st.fromLow < 5) out.push(['Within 5% of 52-week low', 'dn']);
    if (st.relVol > 1.5) out.push(['Volume ' + st.relVol.toFixed(1) + '× the 20-day average', '']);
    return out;
  }

  // ---- simulated ticks ----
  const tickRng = P.rng(Date.now() % 100000);
  function tick() {
    const mkt = P.market; const marketMood = P.gauss(tickRng) * 0.0006;
    mkt.stocks.forEach(function (s) {
      const last = s.hist[s.hist.length - 1];
      const move = marketMood * (s.beta || 1) + P.gauss(tickRng) * 0.0009;
      last.c = +(last.c * (1 + move)).toFixed(2);
      last.h = Math.max(last.h, last.c); last.l = Math.min(last.l, last.c);
      last.v += Math.round(last.v * 0.002 * tickRng());
      refresh(s);
    });
    mkt.indices.forEach(function (ix) {
      const last = ix.hist[ix.hist.length - 1];
      const m = ix.id === 'vix' ? -marketMood * 6 + P.gauss(tickRng) * 0.002 : marketMood * (ix.id === 'midcap' ? 1.2 : 1) + P.gauss(tickRng) * 0.0002;
      last.c = +(last.c * (1 + m)).toFixed(2);
      last.h = Math.max(last.h, last.c); last.l = Math.min(last.l, last.c);
      refresh(ix);
    });
    mkt.lastTick = new Date();
    mkt.listeners.forEach(function (fn) { try { fn(); } catch (e) { console.error(e); } });
  }

  P.market = {
    stocks: [], indices: [], byId: {}, dates: [], listeners: [], source: 'sample', lastTick: new Date(),
    load: function () {
      this.source = 'sample'; this.live = null;
      const dates = tradingDates(DAYS);
      this.dates = dates;
      let rows = P.SAMPLE.stocks.map(function (r) { return r.slice(); });
      const user = P.store.get('userRows', null);
      if (user && user.length) {
        const map = {}; rows.forEach(function (r) { map[r[0]] = r; });
        user.forEach(function (u) {
          const base = map[u[0]];
          if (base) { for (let i = 1; i < u.length; i++) if (u[i] !== null && u[i] !== '' && !Number.isNaN(u[i])) base[i] = u[i]; }
          else rows.push([u[0], u[1] || u[0], u[2] || 'Other', u[3] || 100, u[4] || 1000, u[5] || 0, u[6] || 0, u[7] || 0, u[8] || 0, u[9] || 1]);
        });
        this.source = 'mixed';
      }
      this.stocks = rows.filter(function (r) { return r[3] > 0; }).map(function (r) { return makeStock(r, dates); });
      this.indices = P.SAMPLE.indices.map(function (r) { return makeIndex(r, dates); });
      this.byId = {};
      const self = this;
      this.stocks.forEach(function (s) { self.byId[s.id] = s; });
      this.sectors = Array.from(new Set(this.stocks.map(function (s) { return s.sector; }))).sort();
    },
    stats: stats, score: score, technicalView: technicalView,
    onTick: function (fn) { this.listeners.push(fn); },
    _timer: null,
    start: function () { if (!this._timer) this._timer = setInterval(tick, 3000); },
    stop: function () { clearInterval(this._timer); this._timer = null; },
    running: function () { return !!this._timer; },
    sectorPerf: function (field) {
      const by = {};
      this.heatStocks().forEach(function (s) {
        const v = field === 'chgPct' ? s.chgPct : stats(s)[field];
        if (v == null || isNaN(v)) return;
        const b = by[s.sector] || (by[s.sector] = { sector: s.sector, w: 0, sum: 0, n: 0, mcap: 0 });
        b.w += s.wt; b.sum += v * s.wt; b.n++; b.mcap += s.wt;
      });
      return Object.keys(by).map(function (k) { const b = by[k]; return { sector: k, chg: b.sum / b.w, n: b.n, mcap: b.mcap }; })
        .sort(function (a, b) { return b.chg - a.chg; });
    },
    breadth: function () {
      let a = 0, d = 0, u = 0;
      this.stocks.forEach(function (s) { if (s.chgPct > 0.02) a++; else if (s.chgPct < -0.02) d++; else u++; });
      return { adv: a, dec: d, unch: u };
    },
    // Stocks shown on heatmap / sector bars: in real mode the NSE 500 (they have sectors).
    heatStocks: function () {
      if (this.source !== 'real') return this.stocks;
      return this.stocks.filter(function (s) { return s.sector !== 'Other'; });
    },

    // ---------- real data from the server ----------
    loadReal: function (json) {
      this._json = json; this.source = 'real'; this.asOf = json.asOf;
      const self = this, user = {};
      (P.store.get('userRows', []) || []).forEach(function (u) { user[u[0]] = u; });
      this.stocks = json.stocks.filter(function (x) { return x && x.s && x.cl && x.cl.length; }).map(function (x) {
        const s = { sym: x.s, name: x.n, isin: x.i, series: x.se, sector: x.sec || 'Other', industry: x.ind || '', basic: x.bi || '', ix: x.ix || [], id: slug(x.s),
          mcap: null, pe: null, pb: null, roe: null, dy: null, beta: null, srv: x.st, base: x.c, full: false };
        const u = user[x.s]; // fundamentals the person pasted on "My data"
        if (u) { if (u[2]) s.sector = u[2]; ['mcap', 'pe', 'pb', 'roe', 'dy', 'beta'].forEach(function (k, i) { if (u[i + 4] != null) s[k] = u[i + 4]; }); }
        const last = new Date(x.d + 'T00:00:00'), dates = [], d = new Date(last);
        while (dates.length < x.cl.length) { if (d.getDay() % 6) dates.unshift(new Date(d)); d.setDate(d.getDate() - 1); }
        s.hist = x.cl.map(function (c, i) { return { d: dates[i], o: c, h: c, l: c, c: c, v: 0 }; });
        Object.assign(s.hist[s.hist.length - 1], { o: x.o, h: x.h, l: x.l, c: x.c, v: x.v });
        if (s.hist.length > 1) s.hist[s.hist.length - 2].c = x.p;
        refresh(s);
        return s;
      });
      this.byId = {};
      this.stocks.forEach(function (s) { self.byId[s.id] = s; });
      this.sectors = Array.from(new Set(this.stocks.map(function (s) { return s.sector; }))).sort();
      this.indices = this.indices && this.source === 'real' ? this.indices.filter(function (i) { return i.real; }) : [];
      this.dates = this.stocks.length ? this.stocks[0].hist.map(function (h) { return h.d; }) : [];
    },
    // Load a stock's full daily history (about 2 years) the first time it is opened.
    ensureFull: function (ids) {
      const self = this;
      return Promise.all(ids.map(function (id) {
        const s = self.byId[id];
        if (!s || s.full || self.source !== 'real') return null;
        return s._loading || (s._loading = fetch('api/history/' + encodeURIComponent(s.sym)).then(function (r) { return r.json(); }).then(function (h) {
          s.hist = h.d.map(function (d, i) { return { d: new Date(d + 'T00:00:00'), o: h.o[i], h: h.h[i], l: h.l[i], c: h.c[i], v: h.v[i], dp: h.dp[i] }; });
          s.full = true; s._loading = null; refresh(s);
          if (self.live && self.live.ok) self.applyQuote(s, self.live.q[s.sym], self.live.open);
        }).catch(function (e) { s._loading = null; console.error(e); }));
      }));
    },
    // Live quotes: {q: {SYM: [ltp, prevClose, open, high, low, volume]}, ix: {...}}
    applyLive: function (p) {
      this.live = p; this.lastTick = new Date();
      if (!p || !p.ok) return;
      const self = this;
      this.stocks.forEach(function (s) { self.applyQuote(s, p.q[s.sym], p.open); });
      this.indices.forEach(function (ix) { self.applyQuote(ix, p.ix[ix.id], p.open); });
      this.listeners.forEach(function (fn) { try { fn(); } catch (e) { console.error(e); } });
    },
    // One Kite quote [ltp, prevClose, open, high, low, volume] onto a stock's daily candles.
    // A quote is only ever a candle for its own trading day: if our last stored day is older than the
    // day before the quote's day, it becomes a new candle; otherwise it updates that day's candle.
    applyQuote: function (s, q, open) {
      if (!q || !q[0]) return;
      const h = s.hist, last = h[h.length - 1];
      const today = new Date(); today.setHours(0, 0, 0, 0);
      const prev = h.length > 1 ? h[h.length - 2] : null;
      // Is the stored last close the same as Kite's previous close? Then the quote is a newer day.
      const newer = open ? +last.d < +today : (q[1] && Math.abs(last.c - q[1]) / q[1] < 0.0005 && Math.abs(last.c - q[0]) > 1e-9);
      if (newer) {
        let d = open ? new Date(today) : new Date(last.d.getTime() + 86400000);
        while (!open && d.getDay() % 6 === 0) d = new Date(d.getTime() + 86400000);
        h.push({ d: d, o: q[2] || q[0], h: Math.max(q[3] || q[0], q[0]), l: Math.min(q[4] || q[0], q[0]), c: q[0], v: q[5] || 0, live: true });
        if (s.srv) s.base = q[1] || s.base;
      } else if (!prev || !q[1] || Math.abs(prev.c - q[1]) / q[1] < 0.02) {
        // Same day as our last candle: keep its open, widen high/low only with sane values.
        last.c = q[0]; last.live = true;
        if (q[3] && q[3] >= q[0]) last.h = Math.max(last.h, q[3]);
        if (q[4] && q[4] <= q[0]) last.l = Math.min(last.l, q[4]);
        if (q[5]) last.v = Math.max(last.v || 0, q[5]);
      } else return;                                  // quote doesn't line up with our days: ignore it
      if (q[1]) s.qPrev = q[1];
      refresh(s);
    },
    loadIndices: function (j) {
      if (!j || !j.ok) return;
      const order = ['nifty50', 'sensex', 'niftybank', 'niftyit', 'midcap', 'vix'];
      this.indices = order.filter(function (id) { return j.indices[id] && j.indices[id].c.length > 1; }).map(function (id) {
        const x = j.indices[id];
        const ix = { id: id, name: x.name, isIndex: true, real: true,
          hist: x.d.map(function (d, i) { return { d: new Date(d + 'T00:00:00'), o: x.o[i], h: x.h[i], l: x.l[i], c: x.c[i], v: 0 }; }) };
        refresh(ix); return ix;
      });
      if (this.live) this.applyLive(this.live);
    },
    reloadReal: function () { if (this._json) { const ix = this.indices; this.loadReal(this._json); this.indices = ix; if (this.live) this.applyLive(this.live); } },

    flows: function () {
      // Sample FII/DII net cash flows (₹ crore) for the last 10 sessions.
      const r = P.rng(P.hash('flows')); const ds = this.dates.slice(-10);
      return ds.map(function (d) { return { d: d, fii: Math.round((r() - 0.55) * 6000), dii: Math.round((r() - 0.3) * 5000) }; });
    }
  };
})(window.P);
