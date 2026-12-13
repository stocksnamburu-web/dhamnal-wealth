/* Shared helpers: formatting, escaping, seeded randomness, storage, indicators. */
window.P = window.P || {};
(function (P) {
  'use strict';

  // Seeded pseudo-random generator so sample data is the same on every load.
  P.rng = function (seed) {
    let s = seed >>> 0 || 1;
    return function () {
      s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
      return s / 4294967296;
    };
  };
  P.hash = function (str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  };
  P.gauss = function (r) {
    const u = Math.max(r(), 1e-9), v = r();
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
  };

  P.esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  P.fmt = function (n, d) {
    if (n == null || isNaN(n)) return '–';
    d = d == null ? 2 : d;
    return Number(n).toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
  };
  P.pct = function (n, d) {
    if (n == null || isNaN(n)) return '–';
    return (n > 0 ? '+' : '') + n.toFixed(d == null ? 2 : d) + '%';
  };
  P.signed = function (n, d) {
    if (n == null || isNaN(n)) return '–';
    return (n > 0 ? '+' : '') + P.fmt(n, d);
  };
  // Market cap is held in ₹ crore.
  P.cap = function (cr) {
    if (cr == null) return '–';
    if (cr >= 100000) return '₹' + P.fmt(cr / 100000, 2) + ' L Cr';
    return '₹' + P.fmt(cr, 0) + ' Cr';
  };
  P.vol = function (v) {
    if (v >= 1e7) return P.fmt(v / 1e7, 2) + ' Cr';
    if (v >= 1e5) return P.fmt(v / 1e5, 2) + ' L';
    return P.fmt(v, 0);
  };
  P.cls = function (n) { return n > 0 ? 'up' : n < 0 ? 'dn' : ''; };
  P.dateStr = function (d, withYear) {
    return d.toLocaleDateString('en-IN', withYear ? { day: 'numeric', month: 'short', year: '2-digit' } : { day: 'numeric', month: 'short' });
  };

  P.store = {
    get: function (k, def) {
      try { const v = localStorage.getItem('nivesh.' + k); return v == null ? def : JSON.parse(v); } catch (e) { return def; }
    },
    set: function (k, v) {
      try { localStorage.setItem('nivesh.' + k, JSON.stringify(v)); } catch (e) { /* storage unavailable */ }
    }
  };

  // ---- indicators ----
  P.ind = {
    sma: function (a, n) {
      const out = new Array(a.length).fill(null); let sum = 0;
      for (let i = 0; i < a.length; i++) {
        sum += a[i]; if (i >= n) sum -= a[i - n];
        if (i >= n - 1) out[i] = sum / n;
      }
      return out;
    },
    ema: function (a, n) {
      const k = 2 / (n + 1), out = []; let e = a[0];
      for (let i = 0; i < a.length; i++) { e = i ? a[i] * k + e * (1 - k) : a[0]; out.push(e); }
      return out;
    },
    rsi: function (a, n) {
      n = n || 14; if (a.length <= n) return null;
      let g = 0, l = 0;
      for (let i = 1; i <= n; i++) { const d = a[i] - a[i - 1]; if (d > 0) g += d; else l -= d; }
      g /= n; l /= n;
      for (let i = n + 1; i < a.length; i++) {
        const d = a[i] - a[i - 1];
        g = (g * (n - 1) + Math.max(d, 0)) / n;
        l = (l * (n - 1) + Math.max(-d, 0)) / n;
      }
      return l === 0 ? 100 : 100 - 100 / (1 + g / l);
    },
    macd: function (a) {
      const e12 = P.ind.ema(a, 12), e26 = P.ind.ema(a, 26);
      const line = a.map(function (_, i) { return e12[i] - e26[i]; });
      const sig = P.ind.ema(line, 9);
      return { line: line[line.length - 1], signal: sig[sig.length - 1] };
    },
    stdev: function (a) {
      const m = a.reduce(function (s, x) { return s + x; }, 0) / a.length;
      return Math.sqrt(a.reduce(function (s, x) { return s + (x - m) * (x - m); }, 0) / a.length);
    },
    median: function (a) {
      const s = a.slice().sort(function (x, y) { return x - y; }); const m = s.length >> 1;
      return s.length ? (s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2) : null;
    }
  };
})(window.P);
