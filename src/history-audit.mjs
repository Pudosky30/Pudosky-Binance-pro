import { AUDIT_RULESET, FILTERS, MINUTE } from './analysis.mjs';
import { DAY } from './feed.mjs';
import { FEE_RATE, MAX_BARS, SLIPPAGE, STAKE, STOP_ATR, TARGET_ATR } from './execution.mjs';
import { backtest, summarize } from './simulation.mjs';

export function historicalWindows({ evaluatedFrom, end }, days) {
  if (days < 30) return [{ id: 'exploración', from: evaluatedFrom, until: end }];
  const cut = evaluatedFrom + Math.floor(days * 7 / 10) * DAY;
  return [
    { id: 'ajuste', from: evaluatedFrom, until: cut },
    { id: 'validación', from: cut, until: end },
  ];
}

export async function historicalAudit(symbol, history, days) {
  const { bars, evaluatedFrom, end } = history;
  if (end - evaluatedFrom !== days * DAY || bars.at(-1)?.closeTime !== end - 1 ||
      bars[0]?.openTime !== evaluatedFrom - (days >= 30 ? 5 * DAY : 0)) {
    throw new Error('El historial disponible no cubre el periodo solicitado ni su calentamiento');
  }
  const segments = historicalWindows(history, days).map(window => {
    const { ledgers, audit, evaluated } = backtest(symbol, bars, window);
    if (days >= 30 && evaluated !== (window.until - window.from) / MINUTE) {
      throw new Error('Historial DEMO insuficiente para evaluar todo el tramo');
    }
    const stats = Object.fromEntries(Object.entries(ledgers).map(([strategy, ledger]) => [
      strategy, {
        ...summarize(ledger.trades), ...audit[strategy], entries: ledger.entries, entryRejected: ledger.entryRejected,
        unsettled: ledger.open[symbol] ?? null, halt: ledger.halt,
      },
    ]));
    const trades = Object.values(ledgers).flatMap(ledger => ledger.trades).sort((a, b) => a.closed - b.closed);
    return { ...window, evaluated, stats, trades };
  });
  const sha256 = await candleDigest(bars);
  return {
    schema: 1, rules: AUDIT_RULESET, source: 'https://demo-api.binance.com/api/v3/klines', symbol, days,
    bars: (end - evaluatedFrom) / MINUTE, warmupBars: (evaluatedFrom - bars[0].openTime) / MINUTE,
    start: evaluatedFrom, end, inputSha256: sha256, filters: FILTERS,
    execution: { stake: STAKE, feeRate: FEE_RATE, slippage: SLIPPAGE, stopATR: STOP_ATR, targetATR: TARGET_ATR,
      maxBars: MAX_BARS, requirePositiveNetTarget: true, maxConsecutiveLosses: 3 },
    tuned: false, segments,
  };
}

export async function candleDigest(bars) {
  const sourceRows = bars.map(bar =>
    [bar.openTime, bar.open, bar.high, bar.low, bar.close, bar.volume, bar.closeTime]);
  const canonical = new TextEncoder().encode(JSON.stringify(sourceRows));
  const digest = await crypto.subtle.digest('SHA-256', canonical);
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}
