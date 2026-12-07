import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { candle, SYMBOLS } from './analysis.mjs';
import { candleDigest } from './history-audit.mjs';
import { runStrategyLab } from './strategy-lab.mjs';

export async function replayStudy(report, original) {
  if (!report.structuralRules || !SYMBOLS.includes(report.symbol) || original.source !== 'https://demo-api.binance.com/api/v3/klines' ||
      original.interval !== '1m' || original.symbol !== report.symbol || original.start !== report.start ||
      original.end !== report.end || original.inputSha256 !== report.inputSha256 || !Array.isArray(original.rows)) {
    throw new Error('El informe estructural y las velas DEMO no corresponden al mismo estudio');
  }
  const bars = original.rows.map(row => candle(row, '1m'));
  if (await candleDigest(bars) !== report.inputSha256) {
    throw new Error('SHA-256 de las velas distinto al informe');
  }
  const reproduced = await runStrategyLab(report.symbol, { bars, evaluatedFrom: report.start, end: report.end },
    report.days, { archive: report.archive, previousCutoff: report.previousCutoff });
  if (JSON.stringify(report.segments) !== JSON.stringify(reproduced.segments) ||
      JSON.stringify(report.decisions) !== JSON.stringify(reproduced.decisions)) {
    throw new Error('Los resultados o decisiones no coinciden al reproducir el estudio');
  }
  return { symbol: report.symbol, inputSha256: report.inputSha256, segments: reproduced.segments.length,
    matched: true };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [reportPath, candlesPath] = process.argv.slice(2);
  try {
    if (!reportPath || !candlesPath) throw new Error('Uso: node src/replay-study.mjs informe.json velas-originales.json');
    const read = async path => JSON.parse(await readFile(path, 'utf8'));
    console.log(await replayStudy(await read(reportPath), await read(candlesPath)));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
