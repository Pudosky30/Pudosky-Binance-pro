import { historicalDemo } from './feed.mjs';
import { historicalAudit } from './history-audit.mjs';
import { runStrategyLab } from './strategy-lab.mjs';

self.onmessage = async ({ data: { symbol, days, endDate, laboratory } }) => {
  try {
    const history = await historicalDemo(symbol, days, {
      endDate, warmupDays: laboratory ? 5 : undefined, onProgress: (downloaded, total) => self.postMessage({ progress: { downloaded, total } }),
    });
    if (laboratory) self.postMessage({ labReport: await runStrategyLab(symbol, history, days) });
    else self.postMessage({ report: await historicalAudit(symbol, history, days) });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};
