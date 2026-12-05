import { historicalDemo } from './feed.mjs';
import { historicalAudit } from './history-audit.mjs';
import { runStrategyLab } from './strategy-lab.mjs';
import { priorStudyCutoff, STUDY_WARMUP_DAYS } from './structure-study.mjs';
import { findHistoricalArchive, rangeFromReport, rangesFromText } from './historical-windows.mjs';

const audited = { from: Date.UTC(2026, 4, 14), until: Date.UTC(2026, 8, 1),
  source: 'BTC/USDT inspeccionado en auditoría V9.3.4, incluido calentamiento' };

const original = (history, report) => ({
  schema: 1, source: 'https://demo-api.binance.com/api/v3/klines', symbol: report.symbol, interval: '1m',
  start: report.start, end: report.end, warmupFrom: history.bars[0].openTime,
  inputSha256: report.inputSha256, rows: history.originalRows,
});

self.onmessage = async ({ data: { symbol, days, endDate, laboratory, structural, priorCutoffDate, archiveSearch } }) => {
  try {
    if (archiveSearch) {
      if (!archiveSearch.confirmed) throw new Error('Confirma que incluiste todos los periodos anteriores conocidos');
      const ranges = rangesFromText(archiveSearch.manual);
      for (const file of archiveSearch.files) {
        let report;
        try {
          report = JSON.parse(await file.text());
        } catch {
          throw new Error('No se pudo leer el JSON de ' + file.name);
        }
        ranges.push(rangeFromReport(report, file.name));
      }
      if (!ranges.length) throw new Error('Registra los periodos anteriores antes de buscar');
      ranges.push(audited);
      const { history, archive } = await findHistoricalArchive(symbol, days, ranges, {
        onProgress: progress => self.postMessage({ progress }),
      });
      const labReport = await runStrategyLab(symbol, history, days, { archive });
      self.postMessage({ labReport, candles: original(history, labReport) });
      return;
    }
    if (structural && ![30, 90].includes(days)) throw new Error('Selecciona 30 o 90 días para esta investigación');
    const previousCutoff = structural ? Math.max(priorStudyCutoff(priorCutoffDate), audited.until) : undefined;
    const history = await historicalDemo(symbol, days, {
      endDate, earliestEvaluation: previousCutoff, warmupDays: structural ? STUDY_WARMUP_DAYS : laboratory ? 5 : undefined,
      retainOriginal: true,
      onProgress: (downloaded, total) => self.postMessage({ progress: { downloaded, total } }),
    });
    if (laboratory) {
      const labReport = await runStrategyLab(symbol, history, days, { previousCutoff });
      self.postMessage({ labReport, candles: original(history, labReport) });
    } else {
      const report = await historicalAudit(symbol, history, days);
      self.postMessage({ report, candles: original(history, report) });
    }
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};
