"""Prueba de interfaz con REST y WebSocket DEMO simulados. Requiere Playwright."""

import json
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

URL = os.environ.get("PUDOSKY_TEST_URL", "http://127.0.0.1:3000/index.html")
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"]
MINUTE = 60_000
PERIODS = {"1m": MINUTE, "5m": 5 * MINUTE, "15m": 15 * MINUTE, "1h": 60 * MINUTE}
ORIGIN = 1_800_000_000_000
STARTED = time.monotonic()


def clock():
    return ORIGIN + 10_000 + round((time.monotonic() - STARTED) * 1000)


def fixture(timestamp, period, base):
    index = (timestamp - ORIGIN) // MINUTE
    price = base + math.sin(index / 10) + math.sin(index / 800) * 4
    return [timestamp, str(price), str(price + .5), str(price - .4), str(price + .2),
            "20", timestamp + period - 1]


def intercept_rest(route):
    assert route.request.method == "GET"
    url = urlparse(route.request.url)
    query = parse_qs(url.query)
    if url.path == "/api/v3/time":
        data = {"serverTime": clock()}
    else:
        assert url.path == "/api/v3/klines"
        symbol = query["symbol"][0]
        period = PERIODS[query["interval"][0]]
        current = clock() // period * period
        limit = int(query.get("limit", ["1000"])[0])
        start = int(query["startTime"][0]) if "startTime" in query else current - (limit - 1) * period
        end = int(query["endTime"][0]) + 1 if "endTime" in query else current + period
        base = 100 + SYMBOLS.index(symbol) * 20
        data = [fixture(t, period, base) for t in range(start, min(end, start + limit * period), period)]
    route.fulfill(json=data, headers={"Access-Control-Allow-Origin": "*"})


def stream_updates(socket, bump=0):
    now = clock()
    for symbol in SYMBOLS:
        base = 100 + SYMBOLS.index(symbol) * 20
        for interval, period in PERIODS.items():
            opening = now // period * period
            t, o, h, low, c, v, end = fixture(opening, period, base)
            if bump:
                h = str(float(h) + bump)
                c = str(float(c) + bump)
                v = str(float(v) + bump)
            socket.send(json.dumps({
                "stream": symbol.lower() + "@kline_" + interval,
                "data": {"e": "kline", "s": symbol, "E": now,
                         "k": {"s": symbol, "i": interval, "t": t, "T": end, "o": o, "h": h,
                               "l": low, "c": c, "v": v, "x": False}},
            }))


with sync_playwright() as playwright:
    binary = os.environ.get("PUDOSKY_CHROMIUM")
    browser = playwright.chromium.launch(headless=True, **({"executable_path": binary} if binary else {}))
    context = browser.new_context()
    context.route("https://demo-api.binance.com/**", intercept_rest)
    sockets = []

    def intercept_socket(socket):
        assert socket.url.startswith("wss://demo-stream.binance.com/stream?")
        assert socket.url.count("@kline_") == 16
        sockets.append(socket)
        stream_updates(socket)

    context.route_web_socket(re.compile(r"^wss://demo-stream\.binance\.com/stream"), intercept_socket)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    assert page.goto(URL).status == 200
    expect(page.locator("header small")).to_have_text("V9.3.5")
    assert page.locator("#days option").all_text_contents() == ["2", "3", "7", "30", "90"]
    expect(page.locator("#execution")).to_have_text("Ejecución automática desactivada")
    expect(page.locator("#status")).to_have_text("Desconectado")
    assert not sockets
    page.locator("#connect").click()
    expect(page.locator("#quality")).to_have_text("4 intervalos verificados")
    expect(page.locator("#price")).to_contain_text("USDT")
    expect(page.locator("#entry-decision")).to_contain_text("4h")
    with page.expect_download() as live_download:
        page.locator("#export-live-candles").click()
    live = json.loads(live_download.value.path().read_text())
    assert not live["automatic"] and live["records"]
    assert len(live["records"][-1]["candles"]["1h"]) >= 480
    assert live["records"][-1]["candles"]["1h"][0]["transport"] == "rest"
    previous = page.locator("#price").inner_text()
    stream_updates(sockets[-1], bump=1)
    expect(page.locator("#price")).not_to_have_text(previous)
    expect(page.locator("#countdown")).to_have_text(re.compile(r"^\d\d:\d\d$"))
    expect(page.locator("#delay")).to_contain_text("ms")
    expect(page.locator("#indicators tr")).to_have_count(4)
    page.locator("#symbol").select_option("ETHUSDT")
    page.locator("#interval").select_option("15m")
    expect(page.locator("#pair")).to_have_text("ETH/USDT")
    expect(page.locator("#chart")).to_have_attribute("aria-label", re.compile("ETH/USDT · 15m"))
    original_socket = sockets[-1]
    original_socket.close(code=1011, reason="interrupción de prueba")
    expect(page.locator("#status")).to_contain_text("reintento")
    expect(page.locator("#quality")).to_have_text("4 intervalos verificados")
    assert len(sockets) == 2
    page.locator("#days").select_option("2")
    page.locator("#backtest").click()
    expect(page.locator("#historical-status")).to_contain_text("2880 velas", timeout=15000)
    expect(page.locator("#historical tr")).to_have_count(3)
    page.locator("#historical-details summary").click()
    with page.expect_download() as history_download:
        page.locator("#export-history").click()
    history = history_download.value.path().read_text()
    assert history.startswith("cierre_utc,mercado,estrategia")
    assert "entrada_ejecutada" in history.splitlines()[0]
    with page.expect_download() as audit_download:
        page.locator("#export-audit").click()
    audit = json.loads(audit_download.value.path().read_text())
    assert audit["source"] == "https://demo-api.binance.com/api/v3/klines"
    assert audit["tuned"] is False
    assert len(audit["inputSha256"]) == 64
    assert [segment["id"] for segment in audit["segments"]] == ["exploración"]
    with page.expect_download() as download:
        page.locator("#export").click()
    export = download.value.path().read_text()
    assert export.startswith("cierre_utc,mercado,estrategia")
    assert len(export.splitlines()) == 1
    expect(page.locator("#quality")).to_have_text("Sin verificar", timeout=12000)
    expect(page.locator("#price")).to_have_text("—")
    expect(page.locator("#entry-decision")).to_contain_text("datos sin verificar o atrasados")
    stream_updates(sockets[-1], bump=2)
    expect(page.locator("#quality")).to_have_text("4 intervalos verificados")
    page.locator("#emergency").click()
    expect(page.locator("#execution")).to_have_text("Parada de emergencia activa")
    expect(page.locator("#connect")).to_be_disabled()
    expect(page.locator("#backtest")).to_be_disabled()
    page.reload()
    expect(page.locator("#execution")).to_have_text("Parada de emergencia activa")
    assert len(sockets) == 2
    page.locator("#emergency").click()
    expect(page.locator("#connect")).to_be_enabled()
    expect(page.locator("#execution")).to_have_text("Ejecución automática desactivada")
    page.locator("#days").select_option("30")
    page.locator("#backtest").click()
    expect(page.locator("#historical-status")).to_contain_text("43200 evaluadas", timeout=30000)
    expect(page.locator("#historical tr")).to_have_count(6)
    expect(page.locator("#historical tr").first).to_contain_text("ajuste")
    expect(page.locator("#historical tr").last).to_contain_text("validación")
    page.locator("#days").select_option("90")
    expect(page.locator("#days")).to_have_value("90")
    page.locator("#backtest").click()
    expect(page.locator("#historical-status")).to_contain_text("129600 evaluadas", timeout=60000)
    expect(page.locator("#historical tr")).to_have_count(6)
    page.locator("#days").select_option("30")
    page.locator("#lab-run").click()
    expect(page.locator("#historical-status")).to_contain_text("Laboratorio DEMO · 43200 velas evaluadas", timeout=60000)
    expect(page.locator("#lab-panel")).to_be_visible()
    expect(page.locator("#lab-rows tr")).to_have_count(20)
    expect(page.locator("#lab-rows")).to_contain_text("Comprar y mantener")
    page.locator("#lab-side").select_option("venta-hipotética")
    expect(page.locator("#lab-rows tr")).to_have_count(18)
    expect(page.locator("#lab-rows").first).to_contain_text("fuera de Spot")
    with page.expect_download() as lab_download:
        page.locator("#export-lab").click()
    lab = json.loads(lab_download.value.path().read_text())
    assert lab["model"]["researchLossPause"] is False and lab["model"]["liveLossPause"] == 3
    assert [part["id"] for part in lab["segments"]] == ["historial completo", "desarrollo", "validación 1", "validación 2"]
    assert len(lab["segments"][0]["runs"]) == 36
    today = datetime.fromtimestamp(clock() / 1000, timezone.utc).date()
    page.locator("#research-prior").fill((today - timedelta(days=29)).isoformat())
    page.locator("#research-run").click()
    expect(page.locator("#historical-status")).to_contain_text("después del corte anterior")
    page.locator("#research-prior").fill((today - timedelta(days=30)).isoformat())
    page.locator("#research-run").click()
    expect(page.locator("#historical-status")).to_contain_text("Investigación 15m y 1h · 43200 velas", timeout=60000)
    expect(page.locator("#lab-rows tr")).to_have_count(8)
    expect(page.locator("#lab-stress")).to_be_visible()
    expect(page.locator("#lab-side")).to_be_disabled()
    page.locator("#lab-regime").select_option("bajista")
    expect(page.locator("#lab-rows tr")).to_have_count(6)
    expect(page.locator("#lab-range")).to_contain_text("min en bajista")
    with page.expect_download() as study_download:
        page.locator("#export-lab").click()
    study = json.loads(study_download.value.path().read_text())
    assert study["start"] == study["previousCutoff"]
    assert study["capital"] == 100 and study["model"]["stake"] == 10
    assert [part["evaluated"] for part in study["segments"]] == [43200, 21600, 21600]
    assert {model["interval"] for model in study["models"]} == {"15m", "1h"}
    expect(page.locator("#execution")).to_have_text("Ejecución automática desactivada")
    page.get_by_text("Buscar historial anterior al 5 de septiembre de 2026", exact=True).click()
    archive_start = int(datetime(2026, 7, 1, tzinfo=timezone.utc).timestamp() * 1000)
    archive_end = int(datetime(2026, 8, 15, tzinfo=timezone.utc).timestamp() * 1000)
    previous = {"source": "https://demo-api.binance.com/api/v3/klines", "symbol": "BTCUSDT",
                "lab": "estructura-demospot-1", "start": archive_start, "end": archive_end, "warmupDays": 5}
    page.locator("#archive-files").set_input_files({
        "name": "anterior.json", "mimeType": "application/json", "buffer": json.dumps(previous).encode(),
    })
    page.locator("#archive-run").click()
    expect(page.locator("#historical-status")).to_contain_text("Confirma que incluiste")
    page.locator("#archive-complete").check()
    page.locator("#archive-run").click()
    expect(page.locator("#historical-status")).to_contain_text("Archivo DEMO · 43200 velas", timeout=60000)
    expect(page.locator("#lab-rows tr")).to_have_count(16)
    expect(page.locator("#lab-rows")).to_contain_text("Ruptura directa")
    with page.expect_download() as archive_download:
        page.locator("#export-lab").click()
    archive = json.loads(archive_download.value.path().read_text())
    audited_from = int(datetime(2026, 5, 14, tzinfo=timezone.utc).timestamp() * 1000)
    assert archive["archive"]["selected"]["until"] == audited_from
    assert len(archive["models"]) == 14
    assert archive["archive"]["declaredRanges"][0]["source"] == "anterior.json"
    assert archive["minimumNetRewardRisk"] == 2
    with page.expect_download() as candles_download:
        page.locator("#export-candles").click()
    candles = json.loads(candles_download.value.path().read_text())
    assert candles["inputSha256"] == archive["inputSha256"]
    assert candles["rows"][0][0] == candles["warmupFrom"]
    assert len(candles["rows"]) == 50 * 1440
    expect(page.locator("#horizon-panel")).to_be_visible()
    expect(page.locator("#execution")).to_have_text("Ejecución automática desactivada")
    page.get_by_text("Buscar historial anterior al 5 de septiembre de 2026", exact=True).click()
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    assert not errors, errors
    browser.close()
    print("Chromium: DEMO simulado, 16 canales, precio cambiante, reconexión, historial, CSV, emergencia y móvil.")

# Run the diagnostic against the same local launcher that Windows starts.
with sync_playwright() as playwright:
    binary = os.environ.get("PUDOSKY_CHROMIUM")
    browser = playwright.chromium.launch(headless=True, **({"executable_path": binary} if binary else {}))
    diagnostic_url = URL.rsplit("/", 1)[0] + "/diagnostico.html?auto=1"
    context = browser.new_context()
    context.route("**/local/rest-probe", lambda route: route.fulfill(
        json={"status": 451, "reason": "http", "elapsedMs": 24}))
    network = []
    context.on("request", lambda request: network.append(request.url) if "binance.com" in urlparse(request.url).netloc else None)
    page = context.new_page()
    sockets = []
    page.on("websocket", lambda websocket: sockets.append(websocket.url))
    page.goto(diagnostic_url)
    expect(page.locator("#download")).to_be_enabled(timeout=10000)
    expect(page.locator("#checks")).to_contain_text("HTTP 451")
    assert not network and not sockets
    with page.expect_download() as download:
        page.locator("#download").click()
    report = json.loads(download.value.path().read_text())
    assert report["version"] == "9.3.5"
    assert report["execution"] == "disabled"
    assert report["checks"]["native"]["state"] == "blocked"
    assert report["checks"]["socket"]["state"] == "skipped"
    context.close()

    context = browser.new_context()
    context.route("**/local/rest-probe", lambda route: route.fulfill(
        json={"status": 200, "reason": "ok", "elapsedMs": 21}))
    context.route("https://demo-api.binance.com/**", intercept_rest)
    sockets = []

    def diagnostic_socket(socket):
        sockets.append(socket)
        stream_updates(socket)

    context.route_web_socket(re.compile(r"^wss://demo-stream\.binance\.com/stream"), diagnostic_socket)
    # Start just before a minute boundary so an actual close can be tested quickly.
    STARTED = time.monotonic() - 45.5
    page = context.new_page()
    page.goto(diagnostic_url)
    expect(page.locator("#checks")).to_contain_text("Los 16 canales tienen historial continuo")
    closing_minute = ORIGIN + MINUTE
    while clock() < closing_minute:
        stream_updates(sockets[-1])
        page.wait_for_timeout(100)
    socket = sockets[-1]
    for index, symbol in enumerate(SYMBOLS):
        t, o, h, low, c, v, end = fixture(ORIGIN, MINUTE, 100 + index * 20)
        socket.send(json.dumps({
            "stream": symbol.lower() + "@kline_1m",
            "data": {"e": "kline", "s": symbol, "E": clock(),
                     "k": {"s": symbol, "i": "1m", "t": t, "T": end, "o": o, "h": h,
                           "l": low, "c": c, "v": v, "x": True}},
        }))
    expect(page.locator("#download")).to_be_enabled(timeout=15000)
    with page.expect_download() as download:
        page.locator("#download").click()
    report = json.loads(download.value.path().read_text())
    assert all(check["state"] == "passed" for check in report["checks"].values()), report
    assert report["checks"]["quality"]["metrics"]["channels"] == 16
    assert len(report["checks"]["quality"]["metrics"]["minuteCloses"]) == 4
    assert report["checks"]["latency"]["metrics"]["events"] >= 16
    assert report["checks"]["retry"]["metrics"]["opened"] == 1
    assert len(sockets) == 2
    browser.close()
    print("Chromium: informe JSON, REST, WebSocket, cierres, latencia, reconexión y bloqueo HTTP 451 sin consultas posteriores.")
