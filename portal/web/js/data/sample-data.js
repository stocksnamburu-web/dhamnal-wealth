/*
  SAMPLE DATA. Approximate, illustrative values only, not live or official quotes.
  Replace this file (or use the "My data" page) with real data pulled from NSE/BSE exports.

  Stock row: [symbol, name, sector, lastPrice, marketCapCr, PE, PB, ROE%, dividendYield%, beta]
  Index row: [id, name, lastValue, typicalDailyVol%]
*/
window.P = window.P || {};
P.SAMPLE = {
  label: 'Sample data',
  stocks: [
    ['RELIANCE', 'Reliance Industries', 'Energy', 1290, 1745000, 25, 2.2, 9, 0.4, 1.0],
    ['TCS', 'Tata Consultancy Services', 'IT', 3450, 1250000, 26, 13, 50, 1.7, 0.7],
    ['HDFCBANK', 'HDFC Bank', 'Banking', 1720, 1315000, 19, 2.6, 14, 1.1, 0.9],
    ['ICICIBANK', 'ICICI Bank', 'Banking', 1290, 915000, 18, 3.2, 18, 0.8, 1.0],
    ['INFY', 'Infosys', 'IT', 1620, 672000, 24, 7.2, 30, 2.6, 0.8],
    ['BHARTIARTL', 'Bharti Airtel', 'Telecom', 1640, 985000, 70, 9, 16, 0.5, 0.7],
    ['SBIN', 'State Bank of India', 'Banking', 790, 705000, 9, 1.5, 18, 1.7, 1.3],
    ['ITC', 'ITC', 'FMCG', 465, 580000, 28, 7.5, 28, 2.9, 0.6],
    ['LT', 'Larsen & Toubro', 'Infra', 3650, 502000, 34, 5.5, 15, 0.8, 1.1],
    ['HINDUNILVR', 'Hindustan Unilever', 'FMCG', 2380, 559000, 54, 11, 20, 1.8, 0.5],
    ['KOTAKBANK', 'Kotak Mahindra Bank', 'Banking', 1790, 356000, 18, 2.6, 14, 0.1, 0.9],
    ['AXISBANK', 'Axis Bank', 'Banking', 1140, 352000, 13, 2, 17, 0.1, 1.1],
    ['BAJFINANCE', 'Bajaj Finance', 'Financials', 6900, 427000, 29, 5.4, 20, 0.5, 1.3],
    ['SBILIFE', 'SBI Life Insurance', 'Financials', 1600, 160000, 70, 10, 15, 0.2, 0.7],
    ['MARUTI', 'Maruti Suzuki', 'Auto', 11200, 352000, 25, 4, 16, 1.1, 0.8],
    ['M&M', 'Mahindra & Mahindra', 'Auto', 2950, 367000, 29, 5, 18, 0.7, 1.1],
    ['TATAMOTORS', 'Tata Motors', 'Auto', 760, 280000, 8, 2.8, 35, 0.8, 1.5],
    ['BAJAJ-AUTO', 'Bajaj Auto', 'Auto', 8900, 248000, 33, 9, 28, 0.9, 0.9],
    ['EICHERMOT', 'Eicher Motors', 'Auto', 5400, 148000, 33, 7, 23, 1.0, 0.9],
    ['HEROMOTOCO', 'Hero MotoCorp', 'Auto', 4300, 86000, 21, 5, 23, 3.3, 0.9],
    ['SUNPHARMA', 'Sun Pharmaceutical', 'Pharma', 1760, 422000, 37, 6, 17, 0.8, 0.6],
    ['DRREDDY', "Dr. Reddy's Laboratories", 'Pharma', 1240, 103000, 18, 3.2, 19, 0.6, 0.5],
    ['CIPLA', 'Cipla', 'Pharma', 1480, 119000, 25, 3.8, 16, 0.9, 0.5],
    ['APOLLOHOSP', 'Apollo Hospitals', 'Pharma', 7100, 102000, 70, 12, 15, 0.2, 0.7],
    ['HCLTECH', 'HCL Technologies', 'IT', 1780, 483000, 28, 7, 25, 2.9, 0.7],
    ['WIPRO', 'Wipro', 'IT', 290, 303000, 24, 3.8, 16, 0.3, 0.8],
    ['TECHM', 'Tech Mahindra', 'IT', 1580, 154000, 40, 5.4, 13, 2.5, 0.9],
    ['NTPC', 'NTPC', 'Power', 360, 349000, 16, 2, 13, 2.2, 1.0],
    ['POWERGRID', 'Power Grid Corporation', 'Power', 310, 288000, 18, 3.3, 18, 3.6, 0.8],
    ['TATAPOWER', 'Tata Power', 'Power', 385, 123000, 30, 3.6, 12, 0.5, 1.4],
    ['ONGC', 'Oil & Natural Gas Corp', 'Energy', 255, 321000, 8, 0.9, 13, 4.8, 1.1],
    ['COALINDIA', 'Coal India', 'Energy', 385, 237000, 7, 2.6, 38, 6.5, 0.9],
    ['TATASTEEL', 'Tata Steel', 'Metals', 145, 181000, 60, 2.1, 3, 2.5, 1.5],
    ['JSWSTEEL', 'JSW Steel', 'Metals', 960, 235000, 40, 3, 8, 0.8, 1.3],
    ['HINDALCO', 'Hindalco Industries', 'Metals', 640, 144000, 10, 1.3, 12, 0.5, 1.4],
    ['ULTRACEMCO', 'UltraTech Cement', 'Infra', 11300, 326000, 48, 5, 11, 0.6, 0.8],
    ['ADANIPORTS', 'Adani Ports & SEZ', 'Infra', 1250, 270000, 28, 4.6, 17, 0.5, 1.4],
    ['ADANIENT', 'Adani Enterprises', 'Infra', 2400, 277000, 45, 6, 10, 0.05, 1.6],
    ['BEL', 'Bharat Electronics', 'Capital Goods', 300, 219000, 45, 11, 25, 0.8, 1.2],
    ['HAL', 'Hindustan Aeronautics', 'Capital Goods', 4300, 287000, 36, 9, 26, 0.8, 1.3],
    ['ASIANPAINT', 'Asian Paints', 'Consumer', 2350, 225000, 52, 11, 22, 1.4, 0.6],
    ['TITAN', 'Titan Company', 'Consumer', 3400, 302000, 85, 25, 31, 0.3, 0.9],
    ['TRENT', 'Trent', 'Consumer', 5100, 181000, 110, 30, 28, 0.1, 1.2],
    ['DMART', 'Avenue Supermarts', 'Consumer', 3800, 247000, 85, 11, 13, 0, 0.6],
    ['ETERNAL', 'Eternal', 'Consumer', 260, 251000, 300, 10, 3, 0, 1.5],
    ['NESTLEIND', 'Nestle India', 'FMCG', 2250, 217000, 68, 55, 90, 1.2, 0.4],
    ['BRITANNIA', 'Britannia Industries', 'FMCG', 5300, 128000, 55, 30, 55, 1.4, 0.5],
    ['INDUSINDBK', 'IndusInd Bank', 'Banking', 760, 59000, 9, 1, 8, 2.1, 1.5],
    ['DLF', 'DLF', 'Realty', 720, 178000, 45, 4, 7, 0.8, 1.6],
    ['GODREJPROP', 'Godrej Properties', 'Realty', 2200, 66000, 45, 3.6, 8, 0, 1.6]
  ],
  indices: [
    ['nifty50', 'NIFTY 50', 25900, 0.75],
    ['sensex', 'SENSEX', 84800, 0.75],
    ['niftybank', 'NIFTY BANK', 58900, 0.9],
    ['niftyit', 'NIFTY IT', 37500, 1.2],
    ['midcap', 'NIFTY MIDCAP 100', 60500, 1.0],
    ['vix', 'INDIA VIX', 11.2, 4]
  ],
  // Global cues & commodities: [name, value, change%, unit]
  global: [
    ['GIFT Nifty', 25950, 0.21, ''],
    ['Dow Jones', 47800, -0.18, ''],
    ['Nasdaq', 23400, 0.42, ''],
    ['Nikkei 225', 50600, 0.65, ''],
    ['Hang Seng', 25700, -0.52, ''],
    ['Brent crude', 63.4, -0.9, '$/bbl'],
    ['Gold', 129500, 0.35, '₹/10g'],
    ['Silver', 178000, 0.8, '₹/kg'],
    ['USD/INR', 89.9, 0.08, '₹']
  ],
  // Sample headlines, tagged by sector. Replace with a real feed.
  news: [
    ['Banking', 'Private lenders see steady buying as deposit growth catches up with credit'],
    ['IT', 'IT services stocks track US tech cues ahead of deal-win commentary'],
    ['Auto', 'Two-wheeler volumes in focus as rural demand indicators firm up'],
    ['Energy', 'Oil marketing names move with crude as Brent drifts lower'],
    ['Metals', 'Steel makers watch China output data and import duty talk'],
    ['Pharma', 'Pharma pack holds gains as US generic pricing pressure eases'],
    ['Market', 'FIIs turn net buyers in cash segment for third straight session'],
    ['Realty', 'Housing sales data keeps realty index volatile'],
    ['Consumer', 'Retail and quick-commerce names extend run on festive demand data']
  ]
};
