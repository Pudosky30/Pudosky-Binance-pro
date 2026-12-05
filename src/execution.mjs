export const STAKE = 10;
export const FEE_RATE = 0.001;
export const SLIPPAGE = 0.0002;
export const STOP_ATR = 1.5;
export const TARGET_ATR = 3;
export const MAX_BARS = 20;

export function levels(open, side, atr) {
  const entry = open * (1 + side * SLIPPAGE);
  return { entry, stop: entry - side * STOP_ATR * atr, target: entry + side * TARGET_ATR * atr };
}

export function settlement(entry, exit, side) {
  const quantity = STAKE / entry;
  const entryFee = STAKE * FEE_RATE;
  const exitFee = quantity * exit * FEE_RATE;
  const gross = quantity * (exit - entry) * side;
  const fee = entryFee + exitFee;
  return { quantity, entryFee, exitFee, gross, fee, net: gross - fee };
}

export function coversCosts(prices, side) {
  const { entry, stop, target } = prices;
  if (![entry, stop, target].every(price => Number.isFinite(price) && price > 0)) return false;
  const risk = -settlement(entry, stop * (1 - side * SLIPPAGE), side).net;
  const reward = settlement(entry, target, side).net;
  return risk > 0 && reward > 0;
}
