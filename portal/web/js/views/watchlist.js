/* Watchlist with price alerts, saved in this browser. */
(function (P) {
  'use strict';

  function list() { return P.store.get('watchlist', P.ui.defaultWatch).filter(function (w) { return P.market.byId[w.id]; }); }
  function status(w, s) {
    if (w.above && s.price >= +w.above) return ['Above ₹' + P.fmt(+w.above), true];
    if (w.below && s.price <= +w.below) return ['Below ₹' + P.fmt(+w.below), true];
    return [w.above || w.below ? 'Watching' : 'No alert', false];
  }

  function body(root) {
    const M = P.market, wl = list();
    const hits = wl.filter(function (w) { return status(w, M.byId[w.id])[1]; }).length;
    root.querySelector('#wlSum').innerHTML = wl.length + ' stocks · <b class="' + (hits ? 'dn' : '') + '">' + hits + ' alert' + (hits === 1 ? '' : 's') + ' triggered</b>';
    root.querySelector('#wlBody').innerHTML = wl.length ? '<table class="stack wl"><thead><tr><th>Stock</th><th class="num">Price</th><th class="num">Change</th><th>1 month</th><th class="num">RSI</th><th class="num">Alert above</th><th class="num">Alert below</th><th>Status</th><th></th></tr></thead><tbody>' +
      wl.map(function (w) {
        const s = M.byId[w.id], st = M.stats(s), stt = status(w, s);
        return '<tr data-id="' + s.id + '" class="' + (stt[1] ? 'hit' : '') + '"><td><a href="#stock-' + s.id + '" class="sym" style="text-decoration:none">' + P.esc(s.sym) + '</a><span class="nm">' + P.esc(s.name) + '</span></td>' +
          '<td class="num">' + P.ui.px(s) + '</td><td class="num">' + P.ui.ch(s) + '</td>' +
          '<td style="width:120px"><div style="height:30px">' + P.chart.spark(s.hist.slice(-21).map(function (h) { return h.c; })) + '</div></td>' +
          '<td class="num">' + P.fmt(st.rsi, 0) + '</td>' +
          '<td class="num"><input data-a="above" inputmode="decimal" value="' + P.esc(w.above || '') + '" aria-label="Alert above price"></td>' +
          '<td class="num"><input data-a="below" inputmode="decimal" value="' + P.esc(w.below || '') + '" aria-label="Alert below price"></td>' +
          '<td class="st small' + (stt[1] ? ' dn' : ' mute') + '">' + P.esc(stt[0]) + '</td>' +
          '<td class="num"><button class="btn ghost sm" type="button" data-rm="' + s.id + '" aria-label="Remove">✕</button></td></tr>';
      }).join('') + '</tbody></table>' : '<div class="empty">Your watchlist is empty. Add a stock above, or press ☆ on any stock page.</div>';
  }

  P.views.watchlist = {
    title: 'Watchlist',
    render: function (root) {
      const M = P.market;
      root.innerHTML = '<div class="pagehead"><div><h1>Watchlist</h1><p>Track the stocks you care about and set price alerts. A row lights up when an alert level is crossed. Saved in this browser.</p></div>' +
        '<form class="ctrls" id="wlAdd"><select id="wlSel" aria-label="Stock to add">' + M.stocks.slice().sort(function (a, b) { return a.sym.localeCompare(b.sym); }).map(function (s) { return '<option value="' + s.id + '">' + P.esc(s.sym + ' · ' + s.name) + '</option>'; }).join('') + '</select><button class="btn" type="submit">Add</button></form></div>' +
        '<section class="panel"><div class="phead"><h2 id="wlSum"></h2></div><div class="scroll" id="wlBody"></div></section>';
      body(root);
      root.querySelector('#wlAdd').addEventListener('submit', function (e) {
        e.preventDefault();
        const id = root.querySelector('#wlSel').value, w = list();
        if (!w.some(function (x) { return x.id === id; })) { w.push({ id: id }); P.store.set('watchlist', w); }
        body(root);
      });
      root.querySelector('#wlBody').addEventListener('click', function (e) {
        const b = e.target.closest('[data-rm]'); if (!b) return;
        P.store.set('watchlist', list().filter(function (x) { return x.id !== b.dataset.rm; })); body(root);
      });
      root.querySelector('#wlBody').addEventListener('change', function (e) {
        const a = e.target.dataset.a; if (!a) return;
        const id = e.target.closest('tr').dataset.id, w = list();
        w.forEach(function (x) { if (x.id === id) x[a] = e.target.value.trim(); });
        P.store.set('watchlist', w); body(root);
      });
    },
    tick: function (root) {
      // Update alert states without rebuilding inputs the person may be typing in.
      const M = P.market;
      list().forEach(function (w) {
        const tr = root.querySelector('tr[data-id="' + w.id + '"]'); if (!tr) return;
        const stt = status(w, M.byId[w.id]);
        tr.classList.toggle('hit', stt[1]);
        const c = tr.querySelector('.st'); c.textContent = stt[0]; c.className = 'st small' + (stt[1] ? ' dn' : ' mute');
      });
    }
  };
})(window.P);
