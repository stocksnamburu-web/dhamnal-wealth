/* Sector heatmap: tiles sized by market cap, coloured by return over the chosen period. */
(function (P) {
  'use strict';
  const PERIODS = [['1D', 'chgPct', 3], ['1W', 'r1w', 6], ['1M', 'r1m', 10], ['3M', 'r3m', 18], ['1Y', 'r1y', 35]];
  let period = 'chgPct';

  function mix(a, b, t) {
    const pa = [1, 3, 5].map(function (i) { return parseInt(a.substr(i, 2), 16); });
    const pb = [1, 3, 5].map(function (i) { return parseInt(b.substr(i, 2), 16); });
    return 'rgb(' + pa.map(function (v, i) { return Math.round(v + (pb[i] - v) * t); }).join(',') + ')';
  }
  P.heatColor = function (v, scale) {
    const t = Math.max(-1, Math.min(1, v / scale));
    return t >= 0 ? mix('#5d6b72', '#06804b', t) : mix('#5d6b72', '#b3152f', -t);
  };
  function val(s) { return period === 'chgPct' ? s.chgPct : P.market.stats(s)[period]; }

  function build(root) {
    const M = P.market, scale = PERIODS.find(function (p) { return p[1] === period; })[2];
    const secs = M.sectorPerf(period).sort(function (a, b) { return b.mcap - a.mcap; });
    const total = secs.reduce(function (t, s) { return t + s.mcap; }, 0);
    root.querySelector('#hm').innerHTML = secs.map(function (sec) {
      const list = M.heatStocks().filter(function (s) { return s.sector === sec.sector; }).sort(function (a, b) { return b.wt - a.wt; }).slice(0, M.source === 'real' ? 30 : 999);
      const share = sec.mcap / total;
      return '<div class="hsec" style="flex:' + (share * 100).toFixed(2) + ' 1 ' + Math.max(220, Math.round(share * 1500)) + 'px"><h3><span>' + P.esc(sec.sector) + '</span><span class="' + P.cls(sec.chg) + '">' + P.pct(sec.chg) + '</span></h3><div class="htiles">' +
        list.map(function (s) {
          const v = val(s);
          return '<a class="htile" href="#stock-' + s.id + '" style="flex:' + Math.max(1, Math.sqrt(s.wt * (M.source === 'real' ? 400 : 1))).toFixed(0) + ' 1 ' + Math.max(70, Math.round(Math.sqrt(s.wt * (M.source === 'real' ? 400 : 1)) / 4)) + 'px;background:' + P.heatColor(v, scale) + '" title="' + P.esc(s.name) + ' · ' + (s.mcap ? P.cap(s.mcap) : '₹' + P.fmt(s.wt, 0) + ' Cr traded a day') + '"><b>' + P.esc(s.sym) + '</b><span>' + P.pct(v) + '</span></a>';
        }).join('') + '</div></div>';
    }).join('');
    root.querySelector('#hmScale').textContent = '−' + scale + '%';
    root.querySelector('#hmScale2').textContent = '+' + scale + '%';
  }

  P.views.heatmap = {
    title: 'Heatmap',
    render: function (root) {
      root.innerHTML = '<div class="pagehead"><div><h1>Sector heatmap</h1><p>' + (P.market.source === 'real' ? 'NSE 500 stocks grouped by NSE industry, sized by value traded (top 30 per industry) and coloured by return.' : 'Each tile is a stock, sized by market cap and coloured by its return.') + ' Spot rotation: which sectors lead, which lag, and who breaks from their pack.</p></div>' +
        '<div class="ctrls"><div class="seg" id="hmSeg">' + PERIODS.map(function (p) { return '<button type="button" data-p="' + p[1] + '" class="' + (p[1] === period ? 'on' : '') + '">' + p[0] + '</button>'; }).join('') + '</div>' +
        '<div class="legend"><span id="hmScale"></span><i></i><span id="hmScale2"></span></div></div></div><div class="hm" id="hm"></div>';
      build(root);
      root.querySelector('#hmSeg').addEventListener('click', function (e) {
        const b = e.target.closest('[data-p]'); if (!b) return;
        period = b.dataset.p;
        root.querySelectorAll('#hmSeg button').forEach(function (x) { x.classList.toggle('on', x === b); });
        build(root);
      });
    },
    tick: function (root) { if (period === 'chgPct') build(root); }
  };
})(window.P);
