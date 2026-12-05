import { historicalDemo } from './feed.mjs';
import { backtest, summarize } from './simulation.mjs';

self.onmessage = async ({ data: { symbol, days } }) => {
  try {
    const bars = await historicalDemo(symbol, days);
    const { ledgers, evaluated } = backtest(symbol, bars);
    const stats = Object.fromEntries(Object.entries(ledgers).map(([strategy, ledger]) => [strategy, {
      ...summarize(ledger.trades), open: Boolean(ledger.open[symbol]), halt: ledger.halt,
    }]));
    const trades = Object.values(ledgers).flatMap(ledger => ledger.trades).sort((a, b) => a.closed - b.closed);
    self.postMessage({ stats, trades, evaluated, bars: bars.length, start: bars[0].openTime, end: bars.at(-1).closeTime });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};
