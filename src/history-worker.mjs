import { historicalDemo } from './feed.mjs';
import { historicalAudit } from './history-audit.mjs';

self.onmessage = async ({ data: { symbol, days, endDate } }) => {
  try {
    const history = await historicalDemo(symbol, days, {
      endDate, onProgress: (downloaded, total) => self.postMessage({ progress: { downloaded, total } }),
    });
    self.postMessage({ report: await historicalAudit(symbol, history, days) });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};
