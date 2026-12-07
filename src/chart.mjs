const label = new Intl.NumberFormat('es-CO', { maximumSignificantDigits: 8 });

export function drawChart(canvas, slot, live) {
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);
  ctx.font = '11px system-ui';
  const bars = slot.closed.slice(-60);
  if (live && slot.live) bars.push(slot.live);
  if (!bars.length) {
    ctx.fillStyle = '#a8b6c9';
    ctx.fillText('Esperando velas de Binance Spot DEMO', 17, 26);
    return;
  }
  const top = 18, bottom = height - 23, left = 13, right = width - 90;
  const low = Math.min(...bars.map(bar => bar.low));
  const high = Math.max(...bars.map(bar => bar.high));
  const range = high - low || high * .001;
  const y = price => bottom - (price - low) / range * (bottom - top);
  const step = (right - left) / bars.length;
  for (let index = 0; index < 5; index++) {
    const price = low + range * index / 4;
    ctx.fillStyle = '#27374a';
    ctx.fillRect(left, y(price), right - left, 1);
    ctx.fillStyle = '#a8b6c9';
    ctx.fillText(label.format(price), right + 8, y(price) + 4);
  }
  bars.forEach((bar, index) => {
    const x = left + (index + .5) * step;
    ctx.globalAlpha = bar === slot.live ? .58 : 1;
    ctx.fillStyle = bar.close >= bar.open ? '#5bedc8' : '#ff889a';
    ctx.fillRect(x, y(bar.high), 1, y(bar.low) - y(bar.high));
    ctx.fillRect(x - step * .29, Math.min(y(bar.open), y(bar.close)), Math.max(1, step * .58),
      Math.max(1, Math.abs(y(bar.open) - y(bar.close))));
  });
  ctx.globalAlpha = 1;
  ctx.fillStyle = '#a8b6c9';
  const time = new Intl.DateTimeFormat('es-CO', { timeZone: 'America/Bogota', hour: '2-digit', minute: '2-digit' });
  ctx.fillText(time.format(bars[0].openTime), left, height - 6);
  ctx.fillText(time.format(bars.at(-1).openTime) + ' COL', Math.max(left + 45, right - 55), height - 6);
}
