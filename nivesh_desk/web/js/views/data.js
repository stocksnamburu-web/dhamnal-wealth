/* My data: paste CSV exports to override or extend the sample universe. */
(function (P) {
  'use strict';
  const FIELDS = ['symbol', 'name', 'sector', 'price', 'mcap', 'pe', 'pb', 'roe', 'dy', 'beta'];
  const ALIASES = {
    symbol: ['symbol', 'sym', 'ticker', 'scrip'], name: ['name', 'company', 'company name'], sector: ['sector', 'industry'],
    price: ['price', 'ltp', 'close', 'last', 'last price'], mcap: ['mcap', 'market cap', 'marketcap', 'market cap (cr)', 'mcap cr'],
    pe: ['pe', 'p/e', 'pe ratio'], pb: ['pb', 'p/b'], roe: ['roe', 'roe %'], dy: ['dy', 'div yield', 'dividend yield'], beta: ['beta']
  };

  function splitLine(line) {
    const out = []; let cur = '', q = false;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (c === '"') { if (q && line[i + 1] === '"') { cur += '"'; i++; } else q = !q; }
      else if ((c === ',' || c === '\t') && !q) { out.push(cur.trim()); cur = ''; }
      else cur += c;
    }
    out.push(cur.trim()); return out;
  }

  function parse(text) {
    const lines = text.split(/\r?\n/).filter(function (l) { return l.trim(); });
    if (lines.length < 2) throw new Error('Paste a header row and at least one data row.');
    const head = splitLine(lines[0]).map(function (h) { return h.toLowerCase(); });
    const idx = {};
    FIELDS.forEach(function (f) { idx[f] = head.findIndex(function (h) { return ALIASES[f].indexOf(h) >= 0; }); });
    if (idx.symbol < 0 || idx.price < 0) throw new Error('Need at least a "symbol" and a "price" column.');
    return lines.slice(1).map(function (l) {
      const c = splitLine(l);
      const get = function (f, numeric) {
        if (idx[f] < 0) return null;
        const v = c[idx[f]]; if (v == null || v === '') return null;
        if (!numeric) return v;
        const n = parseFloat(String(v).replace(/[₹,%\s]/g, ''));
        return isNaN(n) ? null : n;
      };
      return [String(get('symbol') || '').toUpperCase(), get('name'), get('sector'), get('price', 1), get('mcap', 1), get('pe', 1), get('pb', 1), get('roe', 1), get('dy', 1), get('beta', 1)];
    }).filter(function (r) { return r[0] && r[3] > 0; });
  }

  P.views.data = {
    title: 'My data',
    render: function (root) {
      const user = P.store.get('userRows', []);
      const template = 'symbol,name,sector,price,mcap,pe,pb,roe,dy,beta\nTCS,Tata Consultancy Services,IT,3450,1250000,26,13,50,1.7,0.7\nNEWCO,New Company Ltd,Industrials,512.4,18000,22,3.1,14,0.6,1.1';
      root.innerHTML = '<div class="pagehead"><div><h1>My data</h1><p>The portal runs on built-in sample data. Paste your own export here (CSV or copied from Excel/Sheets) to override prices and fundamentals or add new stocks. It is stored only in this browser.</p></div></div>' +
        '<div class="grid"><section class="panel c7"><div class="phead"><h2>Paste data</h2><span class="small mute">' + (user.length ? user.length + ' of your rows active' : 'Using sample data only') + '</span></div>' +
        '<textarea id="csv" style="min-height:220px" placeholder="symbol,name,sector,price,mcap,pe,pb,roe,dy,beta"></textarea>' +
        '<div class="ctrls" style="margin-top:10px"><button class="btn" type="button" id="apply">Apply my data</button><button class="btn ghost" type="button" id="clear">Back to sample data</button><button class="btn ghost" type="button" id="tpl">Insert template</button></div>' +
        '<p class="small" id="msg" role="status"></p></section>' +
        '<section class="panel c5"><div class="phead"><h2>How columns are read</h2></div>' +
        '<p class="small">Required: <b>symbol</b> and <b>price</b> (also read as LTP, close or last). Optional: name, sector, mcap (₹ crore), pe, pb, roe, dy (dividend yield %), beta. Commas, ₹ and % signs are stripped.</p>' +
        '<p class="small">Matching symbols update the existing stock; new symbols are added. Price history is generated around your price until a real history feed is connected.</p>' +
        '<h3 style="margin:14px 0 6px">Wiring real data later</h3><p class="small">Swap <code>js/data/sample-data.js</code> for a file produced from NSE/BSE bhavcopy or your data pull, in the same row format. Everything else reads from <code>P.market</code>, so the views keep working.</p></section></div>';
      const msg = root.querySelector('#msg');
      root.querySelector('#tpl').addEventListener('click', function () { root.querySelector('#csv').value = template; });
      root.querySelector('#apply').addEventListener('click', function () {
        try {
          const rows = parse(root.querySelector('#csv').value);
          if (!rows.length) throw new Error('No usable rows found.');
          const prev = P.store.get('userRows', []), map = {};
          prev.concat(rows).forEach(function (r) { map[r[0]] = r; });
          P.store.set('userRows', Object.keys(map).map(function (k) { return map[k]; }));
          P.app.reload();
          msg.className = 'small up'; msg.textContent = 'Applied ' + rows.length + ' rows. Open Markets or Screener to see them.';
          root.querySelector('.phead .mute').textContent = P.store.get('userRows', []).length + ' of your rows active';
        } catch (e) { msg.className = 'small dn'; msg.textContent = e.message; }
      });
      root.querySelector('#clear').addEventListener('click', function () {
        P.store.set('userRows', []); P.app.reload(); msg.className = 'small'; msg.textContent = 'Back to sample data.';
        root.querySelector('.phead .mute').textContent = 'Using sample data only';
      });
    }
  };
})(window.P);
