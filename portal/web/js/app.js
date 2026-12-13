/* App shell: shared UI bits, hash router, ticker tape, search, live tick wiring. */
(function (P) {
  'use strict';
  const M = P.market;
  const root = document.getElementById('app');
  let current = null;

  P.ui = {
    defaultWatch: [{ id: 'reliance' }, { id: 'hdfcbank' }, { id: 'tcs' }, { id: 'infy' }, { id: 'sbin' }],
    px: function (s) { return '<span data-px="' + s.id + '">' + P.fmt(s.price) + '</span>'; },
    ch: function (s, withAbs) {
      return '<span class="chip ' + P.cls(s.chg) + '" data-ch="' + s.id + '"' + (withAbs ? ' data-abs="1"' : '') + '>' + (withAbs ? P.signed(s.chg) + ' (' + P.pct(s.chgPct) + ')' : P.pct(s.chgPct)) + '</span>';
    }
  };

  // ---- ticker ----
  function tickerHTML() {
    const items = M.indices.filter(function (i) { return i.id !== 'vix'; }).map(function (ix) {
      return '<a href="#markets"><b>' + P.esc(ix.name) + '</b><span data-ipx="' + ix.id + '">' + P.fmt(ix.price) + '</span><span class="' + P.cls(ix.chg) + '" data-ich="' + ix.id + '" data-short="1">' + P.pct(ix.chgPct) + '</span></a>';
    }).concat(M.stocks.slice().sort(function (a, b) { return b.wt - a.wt; }).slice(0, 30).map(function (s) {
      return '<a href="#stock-' + s.id + '"><b>' + P.esc(s.sym) + '</b><span data-px="' + s.id + '">' + P.fmt(s.price) + '</span><span class="' + P.cls(s.chg) + '" data-tch="' + s.id + '">' + (s.chg >= 0 ? '▲ ' : '▼ ') + P.pct(s.chgPct) + '</span></a>';
    })).join('');
    return items + items; // doubled for a seamless loop
  }

  // ---- live updates of any price on screen ----
  function paint() {
    document.querySelectorAll('[data-px]').forEach(function (el) { const s = M.byId[el.dataset.px]; if (s) el.textContent = P.fmt(s.price); });
    document.querySelectorAll('[data-ch]').forEach(function (el) {
      const s = M.byId[el.dataset.ch]; if (!s) return;
      el.textContent = el.dataset.abs ? P.signed(s.chg) + ' (' + P.pct(s.chgPct) + ')' : P.pct(s.chgPct);
      el.className = 'chip ' + P.cls(s.chg);
    });
    document.querySelectorAll('[data-tch]').forEach(function (el) {
      const s = M.byId[el.dataset.tch]; if (!s) return;
      el.textContent = (s.chg >= 0 ? '▲ ' : '▼ ') + P.pct(s.chgPct); el.className = P.cls(s.chg);
    });
    const ix = {}; M.indices.forEach(function (i) { ix[i.id] = i; });
    document.querySelectorAll('[data-ipx]').forEach(function (el) { const i = ix[el.dataset.ipx]; if (i) el.textContent = P.fmt(i.price); });
    document.querySelectorAll('[data-ich]').forEach(function (el) {
      const i = ix[el.dataset.ich]; if (!i) return;
      el.textContent = el.dataset.short ? P.pct(i.chgPct) : P.signed(i.chg) + ' (' + P.pct(i.chgPct) + ')';
      el.className = (el.dataset.short ? '' : 'small ') + P.cls(i.chg);
    });
    if (current && current.view.tick) current.view.tick(root);
    clock();
  }
  function clock() {
    const el = document.getElementById('clock'), t = M.lastTick.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    if (M.source !== 'real') { el.textContent = (M.running() ? 'Simulated ticks every 3s · ' : 'Ticks paused · ') + 'updated ' + t; return; }
    const lv = M.live, asOf = P.dateStr(new Date(M.asOf + 'T00:00:00'), true);
    if (lv && lv.ok && lv.open) el.textContent = 'Live prices from Kite · updated ' + t;
    else if (lv && lv.ok) el.textContent = 'Market closed · last prices from Kite';
    else if (lv && lv.reason === 'login') el.innerHTML = 'Closing prices of ' + P.esc(asOf) + ' · <a href="' + P.esc(lv.loginUrl || '#') + '" target="_blank" rel="noopener">Log in to Kite</a> for live prices';
    else el.textContent = 'Closing prices of ' + asOf;
  }

  // ---- router (#markets, #stock-tcs, …) ----
  function route() {
    const h = (location.hash || '#desk').slice(1);
    let name = h, param = null;
    if (h.indexOf('stock-') === 0) { name = 'stock'; param = h.slice(6); }
    const view = P.views[name] || P.views.desk;
    P.chart.reset();
    document.title = (view.title + ' · ') + 'Dhamnal Wealth';
    document.querySelectorAll('#nav a').forEach(function (a) { a.classList.toggle('on', a.getAttribute('href') === '#' + (P.views[name] ? name : 'desk')); });
    current = { view: view, param: param };
    root.innerHTML = '';
    view.render(root, param);
    window.scrollTo(0, 0);
  }

  // Row click navigation for any table row with data-go.
  root.addEventListener('click', function (e) {
    if (e.target.closest('a,button,input,select,textarea')) return;
    const tr = e.target.closest('[data-go]'); if (tr) location.hash = tr.dataset.go;
  });

  // ---- search ----
  const sIn = document.getElementById('search'), sRes = document.getElementById('searchRes');
  let hl = 0;
  function searchMatches(q) {
    q = q.trim().toLowerCase(); if (!q) return [];
    return M.stocks.filter(function (s) { return s.sym.toLowerCase().indexOf(q) >= 0 || s.name.toLowerCase().indexOf(q) >= 0; })
      .sort(function (a, b) { return (b.sym.toLowerCase().indexOf(q) === 0) - (a.sym.toLowerCase().indexOf(q) === 0) || b.wt - a.wt; }).slice(0, 8);
  }
  function showSearch() {
    const m = searchMatches(sIn.value);
    hl = Math.min(hl, Math.max(0, m.length - 1));
    sRes.innerHTML = m.map(function (s, i) {
      return '<a href="#stock-' + s.id + '" class="' + (i === hl ? 'hl' : '') + '"><span><b>' + P.esc(s.sym) + '</b> <span class="mute small">' + P.esc(s.name) + '</span></span><span class="' + P.cls(s.chg) + ' small">' + P.pct(s.chgPct) + '</span></a>';
    }).join('') || (sIn.value.trim() ? '<div class="empty small">No match</div>' : '');
    sRes.classList.toggle('open', !!sIn.value.trim());
  }
  sIn.addEventListener('input', function () { hl = 0; showSearch(); });
  sIn.addEventListener('keydown', function (e) {
    const m = searchMatches(sIn.value);
    if (e.key === 'ArrowDown') { hl = Math.min(hl + 1, m.length - 1); showSearch(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { hl = Math.max(hl - 1, 0); showSearch(); e.preventDefault(); }
    else if (e.key === 'Enter' && m[hl]) { location.hash = 'stock-' + m[hl].id; close(); }
    else if (e.key === 'Escape') close();
  });
  sRes.addEventListener('click', function () { setTimeout(close, 0); });
  document.addEventListener('click', function (e) { if (!e.target.closest('.search')) sRes.classList.remove('open'); });
  function close() { sIn.value = ''; sRes.classList.remove('open'); sIn.blur(); }
  document.addEventListener('keydown', function (e) {
    if (e.key === '/' && !e.target.closest('input,textarea,select')) { e.preventDefault(); sIn.focus(); }
  });

  // ---- ticks toggle ----
  const tickBtn = document.getElementById('tickBtn');
  tickBtn.addEventListener('click', function () {
    if (M.running()) { M.stop(); tickBtn.textContent = 'Resume ticks'; } else { M.start(); tickBtn.textContent = 'Pause ticks'; }
    clock();
  });

  function setPill() {
    const pill = document.getElementById('dataPill');
    if (M.source === 'real') {
      document.getElementById('footNote').innerHTML = '<strong>Dhamnal Wealth</strong>, your private market desk. Prices and delivery come from your BigQuery tables (NSE via Kite), live prices from your Kite login. Sectors follow NSE\'s industry lists. Nothing here is investment advice. <a href="logout">Sign out</a>';
      const live = M.live && M.live.ok && M.live.open;
      pill.textContent = live ? 'Live' : 'Your data'; pill.classList.add('real');
      tickBtn.hidden = true;
    } else pill.textContent = M.source === 'mixed' ? 'Sample + your data' : 'Sample data';
  }

  P.app = {
    reload: function () {
      if (M.source === 'real') M.reloadReal(); else M.load();
      setPill();
      document.getElementById('tickerTrack').innerHTML = tickerHTML();
    }
  };

  // ---- live prices (real mode): every 15 s while the page is visible ----
  let indicesAt = 0;
  function pollLive() {
    if (document.hidden) return;
    fetch('api/live').then(function (r) { return r.json(); }).then(function (p) {
      M.applyLive(p); setPill(); clock();
      if (p.ok && Date.now() - indicesAt > 30 * 60 * 1000) {
        indicesAt = Date.now();
        fetch('api/indices').then(function (r) { return r.json(); }).then(function (j) {
          const had = M.indices.length;
          M.loadIndices(j);
          document.getElementById('tickerTrack').innerHTML = tickerHTML();
          if (!had && M.indices.length && current && current.view === P.views.markets) route();
        }).catch(function () { indicesAt = 0; });
      }
    }).catch(function () { /* offline for a moment; try again next round */ });
  }

  // ---- boot: your data from the server if there is one, otherwise sample data ----
  function start() {
    setPill();
    document.getElementById('tickerTrack').innerHTML = tickerHTML();
    M.onTick(paint);
    window.addEventListener('hashchange', route);
    route();
    if (M.source === 'real') { pollLive(); setInterval(pollLive, 15000); document.addEventListener('visibilitychange', pollLive); }
    else M.start();
    clock();
  }
  root.innerHTML = '<p class="loading">Loading market data…</p>';
  (location.protocol === 'file:' ? Promise.reject('no server') : fetch('api/market')).then(function (r) {
    if (r.status === 401) { location.href = 'login'; throw 'login'; }
    if (r.status >= 500) { root.innerHTML = '<div class="empty">Could not load your data from BigQuery right now (error ' + r.status + '). Refresh in a minute.</div>'; throw 'shown'; }
    if (!r.ok || (r.headers.get('content-type') || '').indexOf('json') < 0) throw 'no server';
    return r.json();
  }).then(function (j) {
    if (!j.stocks || !j.stocks.length) throw 'empty';
    try { M.loadReal(j); } catch (err) {
      // Never fall back to made-up numbers on your own site: say what went wrong instead.
      console.error(err);
      root.innerHTML = '<div class="empty">Your data loaded but could not be shown (' + P.esc(err && err.message || err) + '). Please send this message to Claude.</div>';
      throw 'shown';
    }
    start();
  }).catch(function (e) {
    if (e === 'login' || e === 'shown') return;
    if (e === 'empty') { root.innerHTML = '<div class="empty">No price data came back from BigQuery yet. Try again in a minute.</div>'; return; }
    M.load(); start();
  });
})(window.P);
