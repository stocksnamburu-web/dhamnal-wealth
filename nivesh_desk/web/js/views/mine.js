/* Personal tracking: My desk (overview + backup), Holdings, To-dos, Notes. Everything is saved in this browser. */
(function (P) {
  'use strict';
  const S = P.store;
  const today = function () { return new Date().toISOString().slice(0, 10); };
  const uid = function () { return Date.now().toString(36) + Math.random().toString(36).slice(2, 6); };
  const stockOpts = function (sel) {
    return P.market.stocks.slice().sort(function (a, b) { return a.sym.localeCompare(b.sym); }).map(function (s) {
      return '<option value="' + s.id + '"' + (s.id === sel ? ' selected' : '') + '>' + P.esc(s.sym + ' · ' + s.name) + '</option>';
    }).join('');
  };
  const money = function (n) { return '₹' + P.fmt(n, 0); };

  // ---------- data ----------
  function holdings() { return S.get('holdings', []).filter(function (h) { return P.market.byId[h.id]; }); }
  function todos() { return S.get('todos', []); }
  function notes() { return S.get('notes', []); }

  function portfolio() {
    const M = P.market; let inv = 0, val = 0, day = 0;
    const rows = holdings().map(function (h) {
      const s = M.byId[h.id], q = +h.qty || 0, cost = q * (+h.avg || 0), v = q * s.price;
      inv += cost; val += v; day += q * s.chg;
      return { h: h, s: s, cost: cost, val: v, pl: v - cost, plPct: cost ? (v - cost) / cost * 100 : 0, day: q * s.chg };
    });
    return { rows: rows, inv: inv, val: val, pl: val - inv, plPct: inv ? (val - inv) / inv * 100 : 0, day: day };
  }

  function card(label, value, sub, cls) {
    return '<div class="icard" style="cursor:default"><div class="n">' + label + '</div><div class="v ' + (cls || '') + '">' + value + '</div><div class="small mute">' + sub + '</div></div>';
  }

  // ---------- My desk ----------
  P.views.desk = {
    title: 'My desk',
    render: function (root) {
      const pf = portfolio(), td = todos(), open = td.filter(function (t) { return !t.done; });
      const late = open.filter(function (t) { return t.due && t.due < today(); });
      const nt = notes().slice().sort(function (a, b) { return b.at - a.at; });
      root.innerHTML = '<div class="pagehead"><div><h1>My desk</h1><p>Your personal tracker: holdings, to-dos and notes in one place. Saved privately in this browser; use Backup below to move it to another device.</p></div></div>' +
        '<div class="idx" id="deskCards"></div>' +
        '<div class="grid">' +
        '<section class="panel c7"><div class="phead"><h2>Holdings</h2><a class="btn ghost sm" href="#holdings">Open</a></div><div class="scroll" id="deskHold"></div></section>' +
        '<section class="panel c5"><div class="phead"><h2>Open to-dos</h2><a class="btn ghost sm" href="#todos">Open</a></div>' +
        (open.length ? '<table><tbody>' + open.slice().sort(function (a, b) { return (a.due || '9') < (b.due || '9') ? -1 : 1; }).slice(0, 8).map(function (t) {
          return '<tr><td>' + P.esc(t.text) + (t.cat ? ' <span class="tag">' + P.esc(t.cat) + '</span>' : '') + '</td><td class="num small ' + (t.due && t.due < today() ? 'dn' : 'mute') + '">' + (t.due ? P.dateStr(new Date(t.due + 'T00:00')) : '') + '</td></tr>';
        }).join('') + '</tbody></table>' : '<div class="empty">Nothing open. <a href="#todos">Add a to-do</a>.</div>') + '</section>' +
        '<section class="panel c7"><div class="phead"><h2>Latest notes</h2><a class="btn ghost sm" href="#notes">Open</a></div>' +
        (nt.length ? nt.slice(0, 4).map(function (n) {
          return '<div style="padding:8px 0;border-bottom:1px solid var(--line)"><b>' + P.esc(n.title || 'Untitled') + '</b> <span class="small mute">' + P.dateStr(new Date(n.at), true) + '</span><div class="small mute">' + P.esc((n.body || '').slice(0, 140)) + '</div></div>';
        }).join('') : '<div class="empty">No notes yet. <a href="#notes">Write one</a>.</div>') + '</section>' +
        '<section class="panel c5"><div class="phead"><h2>Backup</h2></div>' +
        '<p class="small">Your data lives only in this browser. Download a backup file now and then, and load it on another phone or laptop to carry everything over.</p>' +
        '<div class="ctrls"><button class="btn" type="button" id="bkDown">Download backup</button><label class="btn ghost" style="cursor:pointer">Load backup<input type="file" id="bkUp" accept=".json,application/json" hidden></label></div><p class="small" id="bkMsg" role="status"></p></section>' +
        '</div>';
      this.tick(root);
      root.querySelector('#deskCards').dataset.late = late.length;
      root.querySelector('#bkDown').addEventListener('click', function () {
        const data = {}; ['holdings', 'todos', 'notes', 'watchlist', 'userRows'].forEach(function (k) { data[k] = S.get(k, null); });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([JSON.stringify({ app: 'my-portal', saved: new Date().toISOString(), data: data }, null, 1)], { type: 'application/json' }));
        a.download = 'my-portal-backup-' + today() + '.json'; a.click();
        root.querySelector('#bkMsg').textContent = 'Backup downloaded.';
      });
      root.querySelector('#bkUp').addEventListener('change', function (e) {
        const f = e.target.files[0]; if (!f) return;
        f.text().then(function (t) {
          const j = JSON.parse(t); if (!j || !j.data) throw new Error();
          Object.keys(j.data).forEach(function (k) { if (j.data[k] != null) S.set(k, j.data[k]); });
          P.app.reload(); P.views.desk.render(root);
          root.querySelector('#bkMsg').textContent = 'Backup loaded.';
        }).catch(function () { root.querySelector('#bkMsg').textContent = 'That file is not a portal backup.'; });
      });
    },
    tick: function (root) {
      const pf = portfolio(), td = todos(), open = td.filter(function (t) { return !t.done; });
      const late = open.filter(function (t) { return t.due && t.due < today(); }).length;
      root.querySelector('#deskCards').innerHTML =
        card('Portfolio value', money(pf.val), 'Invested ' + money(pf.inv)) +
        card('Total gain', P.signed(pf.pl, 0), P.pct(pf.plPct), P.cls(pf.pl)) +
        card("Today's move", P.signed(pf.day, 0), pf.val ? P.pct(pf.day / (pf.val - pf.day) * 100) : '–', P.cls(pf.day)) +
        card('Open to-dos', open.length, late ? '<span class="dn">' + late + ' overdue</span>' : 'none overdue') +
        card('Done', td.length - open.length, 'of ' + td.length + ' to-dos') +
        card('Notes', notes().length, 'in your journal');
      const box = root.querySelector('#deskHold');
      box.innerHTML = pf.rows.length ? '<table><thead><tr><th>Stock</th><th class="num">Value</th><th class="num">Gain</th><th class="num">Today</th></tr></thead><tbody>' +
        pf.rows.sort(function (a, b) { return b.val - a.val; }).map(function (r) {
          return '<tr data-go="stock-' + r.s.id + '" style="cursor:pointer"><td><b>' + P.esc(r.s.sym) + '</b> <span class="small mute">' + r.h.qty + ' sh</span></td><td class="num">' + money(r.val) + '</td><td class="num ' + P.cls(r.pl) + '">' + P.pct(r.plPct) + '</td><td class="num">' + P.ui.ch(r.s) + '</td></tr>';
        }).join('') + '</tbody></table>' : '<div class="empty">No holdings yet. <a href="#holdings">Add what you own</a>.</div>';
    }
  };

  // ---------- Holdings ----------
  function holdBody(root) {
    const pf = portfolio();
    root.querySelector('#hSum').innerHTML = pf.rows.length + ' holdings · value <b>' + money(pf.val) + '</b> · gain <b class="' + P.cls(pf.pl) + '">' + P.signed(pf.pl, 0) + ' (' + P.pct(pf.plPct) + ')</b>';
    root.querySelector('#hBody').innerHTML = pf.rows.length ? '<table class="stack wl"><thead><tr><th>Stock</th><th class="num">Qty</th><th class="num">Avg cost</th><th class="num">Price</th><th class="num">Invested</th><th class="num">Value</th><th class="num">Gain</th><th class="num">Weight</th><th></th></tr></thead><tbody>' +
      pf.rows.map(function (r) {
        return '<tr data-k="' + r.h.k + '"><td><a href="#stock-' + r.s.id + '" class="sym" style="text-decoration:none">' + P.esc(r.s.sym) + '</a><span class="nm">' + P.esc(r.s.name) + '</span></td>' +
          '<td class="num"><input data-f="qty" inputmode="decimal" value="' + P.esc(r.h.qty) + '" aria-label="Quantity"></td>' +
          '<td class="num"><input data-f="avg" inputmode="decimal" value="' + P.esc(r.h.avg) + '" aria-label="Average cost"></td>' +
          '<td class="num">' + P.ui.px(r.s) + '</td><td class="num">' + money(r.cost) + '</td><td class="num" data-v>' + money(r.val) + '</td>' +
          '<td class="num ' + P.cls(r.pl) + '" data-pl>' + P.signed(r.pl, 0) + '<br><span class="small">' + P.pct(r.plPct) + '</span></td>' +
          '<td class="num small mute">' + (pf.val ? P.fmt(r.val / pf.val * 100, 1) + '%' : '–') + '</td>' +
          '<td class="num"><button class="btn ghost sm" type="button" data-rm aria-label="Remove">✕</button></td></tr>';
      }).join('') + '</tbody></table>' : '<div class="empty">Add the stocks you own with quantity and average buy price to see your gain or loss.</div>';
  }
  P.views.holdings = {
    title: 'Holdings',
    render: function (root) {
      root.innerHTML = '<div class="pagehead"><div><h1>Holdings</h1><p>What you own, what you paid, and where it stands now. Prices follow the portal\'s data (sample until you add your own on My data).</p></div>' +
        '<form class="ctrls" id="hAdd"><select id="hSel" aria-label="Stock">' + stockOpts() + '</select><input id="hQty" inputmode="decimal" placeholder="Qty" style="width:90px" required><input id="hAvg" inputmode="decimal" placeholder="Avg ₹" style="width:110px" required><button class="btn" type="submit">Add</button></form></div>' +
        '<section class="panel"><div class="phead"><h2 id="hSum"></h2></div><div class="scroll" id="hBody"></div></section>';
      holdBody(root);
      root.querySelector('#hAdd').addEventListener('submit', function (e) {
        e.preventDefault();
        const q = parseFloat(root.querySelector('#hQty').value), a = parseFloat(root.querySelector('#hAvg').value.replace(/[₹,]/g, ''));
        if (!(q > 0) || !(a > 0)) return;
        const h = holdings(); h.push({ k: uid(), id: root.querySelector('#hSel').value, qty: q, avg: a }); S.set('holdings', h);
        root.querySelector('#hQty').value = root.querySelector('#hAvg').value = ''; holdBody(root);
      });
      const body = root.querySelector('#hBody');
      body.addEventListener('click', function (e) {
        if (!e.target.closest('[data-rm]')) return;
        const k = e.target.closest('tr').dataset.k; S.set('holdings', holdings().filter(function (h) { return h.k !== k; })); holdBody(root);
      });
      body.addEventListener('change', function (e) {
        const f = e.target.dataset.f; if (!f) return;
        const k = e.target.closest('tr').dataset.k, h = holdings(), v = parseFloat(e.target.value.replace(/[₹,]/g, ''));
        h.forEach(function (x) { if (x.k === k && v > 0) x[f] = v; }); S.set('holdings', h); holdBody(root);
      });
    },
    tick: function (root) {
      const pf = portfolio();
      root.querySelector('#hSum').innerHTML = pf.rows.length + ' holdings · value <b>' + money(pf.val) + '</b> · gain <b class="' + P.cls(pf.pl) + '">' + P.signed(pf.pl, 0) + ' (' + P.pct(pf.plPct) + ')</b>';
      pf.rows.forEach(function (r) {
        const tr = root.querySelector('tr[data-k="' + r.h.k + '"]'); if (!tr) return;
        tr.querySelector('[data-v]').textContent = money(r.val);
        const pl = tr.querySelector('[data-pl]'); pl.className = 'num ' + P.cls(r.pl);
        pl.innerHTML = P.signed(r.pl, 0) + '<br><span class="small">' + P.pct(r.plPct) + '</span>';
      });
    }
  };

  // ---------- To-dos ----------
  let tdFilter = 'open';
  function todoBody(root) {
    const all = todos(), t0 = today();
    const list = all.filter(function (t) { return tdFilter === 'all' || (tdFilter === 'done' ? t.done : !t.done); })
      .sort(function (a, b) { return (a.done - b.done) || ((a.due || '9') < (b.due || '9') ? -1 : 1); });
    root.querySelectorAll('#tdSeg button').forEach(function (b) { b.classList.toggle('on', b.dataset.f === tdFilter); });
    root.querySelector('#tdSum').textContent = all.filter(function (t) { return !t.done; }).length + ' open · ' + all.filter(function (t) { return t.done; }).length + ' done';
    root.querySelector('#tdBody').innerHTML = list.length ? '<table><tbody>' + list.map(function (t) {
      const late = !t.done && t.due && t.due < t0;
      return '<tr data-k="' + t.k + '"><td style="width:36px"><input type="checkbox" data-done ' + (t.done ? 'checked' : '') + ' aria-label="Done" style="min-height:0;width:18px;height:18px"></td>' +
        '<td' + (t.done ? ' class="mute" style="text-decoration:line-through"' : '') + '>' + P.esc(t.text) + (t.cat ? ' <span class="tag">' + P.esc(t.cat) + '</span>' : '') + '</td>' +
        '<td class="num small ' + (late ? 'dn' : 'mute') + '">' + (t.due ? (late ? 'Overdue · ' : 'Due ') + P.dateStr(new Date(t.due + 'T00:00'), true) : '') + '</td>' +
        '<td class="num"><button class="btn ghost sm" type="button" data-rm aria-label="Delete">✕</button></td></tr>';
    }).join('') + '</tbody></table>' : '<div class="empty">' + (tdFilter === 'done' ? 'Nothing finished yet.' : 'All clear. Add something above.') + '</div>';
  }
  P.views.todos = {
    title: 'To-dos',
    render: function (root) {
      const cats = Array.from(new Set(todos().map(function (t) { return t.cat; }).filter(Boolean).concat(['Investing', 'Personal', 'Work', 'Bills'])));
      root.innerHTML = '<div class="pagehead"><div><h1>To-dos</h1><p>Anything you want to remember to do: research a stock, pay a bill, review a goal. Tick it off when done.</p></div></div>' +
        '<section class="panel"><form class="ctrls" id="tdAdd" style="margin-bottom:14px"><input id="tdText" placeholder="What needs doing?" style="flex:1 1 260px" required><input id="tdCat" list="tdCats" placeholder="Category" style="width:140px"><datalist id="tdCats">' + cats.map(function (c) { return '<option value="' + P.esc(c) + '">'; }).join('') + '</datalist><input id="tdDue" type="date" aria-label="Due date"><button class="btn" type="submit">Add</button></form>' +
        '<div class="phead"><h2 id="tdSum"></h2><div class="seg" id="tdSeg"><button type="button" data-f="open">Open</button><button type="button" data-f="done">Done</button><button type="button" data-f="all">All</button></div></div><div class="scroll" id="tdBody"></div></section>';
      todoBody(root);
      root.querySelector('#tdAdd').addEventListener('submit', function (e) {
        e.preventDefault();
        const text = root.querySelector('#tdText').value.trim(); if (!text) return;
        const t = todos(); t.push({ k: uid(), text: text, cat: root.querySelector('#tdCat').value.trim(), due: root.querySelector('#tdDue').value, done: false });
        S.set('todos', t); root.querySelector('#tdText').value = ''; todoBody(root); root.querySelector('#tdText').focus();
      });
      root.querySelector('#tdSeg').addEventListener('click', function (e) { const b = e.target.closest('button'); if (b) { tdFilter = b.dataset.f; todoBody(root); } });
      const body = root.querySelector('#tdBody');
      body.addEventListener('change', function (e) {
        if (!e.target.matches('[data-done]')) return;
        const k = e.target.closest('tr').dataset.k, t = todos(); t.forEach(function (x) { if (x.k === k) x.done = e.target.checked; }); S.set('todos', t); todoBody(root);
      });
      body.addEventListener('click', function (e) {
        if (!e.target.closest('[data-rm]')) return;
        const k = e.target.closest('tr').dataset.k; S.set('todos', todos().filter(function (x) { return x.k !== k; })); todoBody(root);
      });
    }
  };

  // ---------- Notes ----------
  let noteQ = '';
  function noteBody(root) {
    const q = noteQ.toLowerCase();
    const list = notes().filter(function (n) { return !q || (n.title + ' ' + n.body + ' ' + (n.stock || '')).toLowerCase().indexOf(q) >= 0; }).sort(function (a, b) { return b.at - a.at; });
    root.querySelector('#nBody').innerHTML = list.length ? list.map(function (n) {
      const s = n.stock && P.market.byId[n.stock];
      return '<article class="panel" style="margin-bottom:10px" data-k="' + n.k + '"><div class="phead" style="margin-bottom:6px"><h3>' + P.esc(n.title || 'Untitled') + '</h3><span class="small mute">' + P.dateStr(new Date(n.at), true) +
        (s ? ' · <a href="#stock-' + s.id + '">' + P.esc(s.sym) + '</a>' : '') + ' <button class="btn ghost sm" type="button" data-rm aria-label="Delete note">✕</button></span></div><div class="small" style="white-space:pre-wrap">' + P.esc(n.body) + '</div></article>';
    }).join('') : '<div class="empty">' + (q ? 'No notes match.' : 'No notes yet. Jot down ideas, reasons you bought something, or anything to remember.') + '</div>';
  }
  P.views.notes = {
    title: 'Notes',
    render: function (root) {
      root.innerHTML = '<div class="pagehead"><div><h1>Notes</h1><p>A simple journal. Link a note to a stock to keep your reasons for buying or selling next to it.</p></div></div>' +
        '<div class="grid"><section class="panel c5"><div class="phead"><h2>New note</h2></div><form id="nAdd" style="display:grid;gap:8px">' +
        '<input id="nTitle" placeholder="Title"><select id="nStock" aria-label="Linked stock"><option value="">No linked stock</option>' + stockOpts() + '</select>' +
        '<textarea id="nText" placeholder="Write here…" required></textarea><div class="ctrls"><button class="btn" type="submit">Save note</button></div></form></section>' +
        '<section class="c7"><div class="ctrls" style="margin-bottom:10px"><input id="nQ" type="search" placeholder="Search notes" style="flex:1" aria-label="Search notes"></div><div id="nBody"></div></section></div>';
      noteQ = ''; noteBody(root);
      root.querySelector('#nAdd').addEventListener('submit', function (e) {
        e.preventDefault();
        const body = root.querySelector('#nText').value.trim(); if (!body) return;
        const n = notes(); n.push({ k: uid(), at: Date.now(), title: root.querySelector('#nTitle').value.trim(), stock: root.querySelector('#nStock').value, body: body });
        S.set('notes', n); e.target.reset(); noteBody(root);
      });
      root.querySelector('#nQ').addEventListener('input', function (e) { noteQ = e.target.value; noteBody(root); });
      root.querySelector('#nBody').addEventListener('click', function (e) {
        if (!e.target.closest('[data-rm]')) return;
        const k = e.target.closest('[data-k]').dataset.k; S.set('notes', notes().filter(function (x) { return x.k !== k; })); noteBody(root);
      });
    }
  };
})(window.P);
