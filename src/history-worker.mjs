import { historicalDemo } from './feed.mjs';
import { historicalAudit } from './history-audit.mjs';
import { runStrategyLab } from './strategy-lab.mjs';
import { priorStudyCutoff, STUDY_WARMUP_DAYS } from './structure-study.mjs';

self.onmessage = async ({ data: { symbol, days, endDate, laboratory, structural, priorCutoffDate } }) => {
  try {
    if (structural && ![30, 90].includes(days)) throw new Error('Selecciona 30 o 90 días para esta investigación');
    const previousCutoff = structural ? priorStudyCutoff(priorCutoffDate) : undefined;
    const history = await historicalDemo(symbol, days, {
      endDate, earliestEvaluation: previousCutoff, warmupDays: structural ? STUDY_WARMUP_DAYS : laboratory ? 5 : undefined,
      onProgress: (downloaded, total) => self.postMessage({ progress: { downloaded, total } }),
    });
    if (laboratory) self.postMessage({ labReport: await runStrategyLab(symbol, history, days, { previousCutoff }) });
    else self.postMessage({ report: await historicalAudit(symbol, history, days) });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};
