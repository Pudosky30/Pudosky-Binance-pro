export const STAKE = 10;
export const FEE_RATE = 0.001;
export const SLIPPAGE = 0.0002;
export const STOP_ATR = 1.5;
export const TARGET_ATR = 3;
export const MAX_BARS = 20;
export const MIN_NET_REWARD_RISK = 2;

export function levels(open, side, atr) {
  const entry = open * (1 + side * SLIPPAGE);
  return { entry, stop: entry - side * STOP_ATR * atr, target: entry + side * TARGET_ATR * atr };
}

export function settlement(entry, exit, side, feeRate = FEE_RATE) {
  const quantity = STAKE / entry;
  const entryFee = STAKE * feeRate;
  const exitFee = quantity * exit * feeRate;
  const gross = quantity * (exit - entry) * side;
  const fee = entryFee + exitFee;
  return { quantity, entryFee, exitFee, gross, fee, net: gross - fee };
}

export const COST_STRESS = Object.freeze({ feeRate: FEE_RATE * 1.5, slippage: SLIPPAGE * 2 });

export function structuralEntry(open, plan) {
  const { stop, target } = plan;
  if (![open, stop, target].every(price => Number.isFinite(price) && price > 0) ||
      !(stop < open && open < target)) return null;
  const entry = open * (1 + SLIPPAGE);
  const stressedEntry = open * (1 + COST_STRESS.slippage);
  const targetNet = settlement(entry, target, 1).net;
  const stressedTargetNet = settlement(stressedEntry, target, 1, COST_STRESS.feeRate).net;
  const riskNet = -settlement(entry, stop * (1 - SLIPPAGE), 1).net;
  if (!(riskNet > 0)) return null;
  return {
    entry, stop, target, targetNet, stressedTargetNet, riskNet, netRewardRisk: targetNet / riskNet,
    expectedMoveBps: 10_000 * (target / open - 1),
    breakEvenMoveBps: 10_000 * ((1 + SLIPPAGE) * (1 + FEE_RATE) / (1 - FEE_RATE) - 1),
    stressedBreakEvenMoveBps: 10_000 * ((1 + COST_STRESS.slippage) *
      (1 + COST_STRESS.feeRate) / (1 - COST_STRESS.feeRate) - 1),
  };
}

export function reviewEntry(price, plan) {
  if (!Number.isFinite(plan?.confirmationPrice)) {
    return { allowed: false, reason: 'plan sin nivel de confirmación' };
  }
  const prices = structuralEntry(price, plan);
  if (!prices) return { allowed: false, reason: 'precio fuera del stop y objetivo' };
  if (price < plan.confirmationPrice || (plan.confirmationCeiling != null && price >= plan.confirmationCeiling)) {
    return { allowed: false, reason: 'nivel de confirmación perdido', prices };
  }
  if (prices.netRewardRisk < MIN_NET_REWARD_RISK - 1e-10) {
    return { allowed: false, reason: 'beneficio/riesgo neto inferior a 2:1', prices };
  }
  if (prices.stressedTargetNet <= 0) return { allowed: false, reason: 'objetivo insuficiente con costes elevados', prices };
  return { allowed: true, prices };
}

export function measureLongFill(position, referenceExit, exit, marketExit) {
  const fill = settlement(position.entry, exit, 1);
  const referenceGross = fill.quantity * (referenceExit - position.entryReference);
  const stressedEntry = position.entryReference * (1 + COST_STRESS.slippage);
  const stressedExit = marketExit ? referenceExit * (1 - COST_STRESS.slippage) : referenceExit;
  const stress = settlement(stressedEntry, stressedExit, 1, COST_STRESS.feeRate);
  return {
    referenceGross, slippageCost: referenceGross - fill.gross, stressNet: stress.net,
    stressFee: stress.fee, stressEntry: stressedEntry, stressExit: stressedExit,
  };
}

export function coversCosts(prices, side) {
  const { entry, stop, target } = prices;
  if (![entry, stop, target].every(price => Number.isFinite(price) && price > 0)) return false;
  const risk = -settlement(entry, stop * (1 - side * SLIPPAGE), side).net;
  const reward = settlement(entry, target, side).net;
  return risk > 0 && reward > 0;
}
