# PUDOSKY BINANCE PRO V9.3

Monitor en español para Binance Spot DEMO. Admite BTC/USDT, ETH/USDT, SOL/USDT y BNB/USDT con velas de 1m, 5m, 15m y 1h. La conexión pública consulta solo `demo-api.binance.com` y `demo-stream.binance.com`, sin credenciales ni envío de órdenes. La ejecución automática de la simulación está desactivada en esta versión.

## Arranque y pruebas

### Windows 10 Enterprise LTSC 1809 (compilación 17763)

1. Extrae el ZIP completo en una carpeta local. Si ya tienes Python 3.10 o posterior, úsalo. Para una instalación nueva, Python 3.13 es una opción compatible con Windows 10. Usa el instalador de [Python para Windows](https://www.python.org/downloads/windows/) correspondiente a tu arquitectura, con el iniciador `py` o la opción de añadir Python al PATH.
2. Abre **Iniciar-Pudosky.cmd** con doble clic. Mantén abierta la ventana de comandos. El iniciador abre el monitor en `http://127.0.0.1:3000/index.html`; si el navegador predeterminado es antiguo, pega esa dirección en Microsoft Edge, Chrome o Firefox actualizado. No se necesitan permisos de administrador, Node.js ni paquetes de Python para usar la aplicación.
3. Abre **Diagnosticar-Pudosky.cmd** para ejecutar las comprobaciones, o usa el botón **Diagnóstico** del monitor. Mantén visible la pestaña hasta que termine. El diagnóstico espera hasta 70 segundos para observar un cierre de 1m por mercado. La prueba de reconexión realiza un cierre controlado de su propia sesión de lectura y exige recuperar los 16 canales.
4. Pulsa **Descargar informe JSON**. El informe identifica los pasos aprobados, fallidos y sin comprobar, e incluye la compilación del sistema, las versiones, el resultado HTTP y las métricas observadas. Repite solo el diagnóstico después de corregir un problema.

Si el puerto 3000 ya lo usa otro programa, el iniciador lo informa. Cierra ese programa y vuelve a ejecutar el iniciador. Si el diagnóstico muestra un problema de certificados, comprueba el reloj, las actualizaciones de Windows y la configuración administrada de red con tu equipo de TI. Si falla únicamente el WebSocket, revisa que la red permita la conexión saliente segura a `demo-stream.binance.com:443`. Un **HTTP 451** indica una restricción de acceso del servicio para la conexión utilizada. El diagnóstico detiene las comprobaciones de red al reconocerlo. Consulta la disponibilidad oficial de Binance DEMO desde tu ubicación.

El sondeo local de REST permite registrar un estado HTTP aunque el navegador solo muestre un error genérico. El informe se descarga en el equipo y no se envía a terceros. La aplicación usa consultas públicas de solo lectura.

### Linux o macOS

Desde el checkout, con Python 3 y un navegador reciente:

```sh
python3 -m http.server 3000 --bind 127.0.0.1
```

Abre `/index.html` en ese servidor y pulsa **Conectar datos DEMO**. La edad del evento usa el reloj estimado de Binance y aumenta si no llegan actualizaciones. La ida y vuelta REST indica el tiempo de la consulta de sincronización. Las cotizaciones y las prealertas se muestran cuando los cuatro intervalos del mercado están verificados. Las señales utilizan velas cerradas y la vela en formación se muestra con menor opacidad. **Parada de emergencia** desconecta el flujo, cancela la evaluación en curso y bloquea nuevas conexiones hasta restablecer el monitor.

Ejecuta las pruebas automatizadas con Node.js 22 o posterior:

```sh
node --test
```

Las pruebas usan datos sintéticos. Una verificación en vivo requiere que Binance permita conexiones DEMO desde la ubicación del navegador.

Comprueba el iniciador sin red externa con `python3 -B -m unittest discover -s tests -p 'test_*.py'`.

Con el servidor local activo y Playwright para Python instalado, `python3 tests/browser.py` verifica el flujo en Chromium con REST y WebSocket simulados. Usa `PUDOSKY_CHROMIUM` para seleccionar un Chromium del sistema si Playwright no tiene uno instalado.

## Evaluación y registro

Selecciona el mercado y entre 2 y 7 días de historial de 1 minuto. El evaluador agrupa velas completas para los otros tres intervalos y requiere 40 velas cerradas de 1 hora antes de evaluar señales. Cada estrategia tiene su propio registro, riesgo y racha de pérdidas. Puedes consultar las últimas 100 operaciones del resultado y exportarlas todas a CSV.

- **Ruptura** evalúa el cierre fuera del rango con impulso y volumen.
- **Retroceso** evalúa el retorno sobre la EMA rápida en la dirección de la tendencia.
- **Falsa ruptura** evalúa una mecha fuera del rango seguida por un cierre de vuelta dentro.

La simulación usa 10 USDT fijos por entrada y nunca aumenta el importe tras una pérdida. Entra en la apertura posterior a la señal y aplica 0,1 % de comisión y 0,02 % de deslizamiento por lado. Usa un stop de 1,5 ATR, un objetivo de 3 ATR y un máximo de 20 velas. Si una misma vela toca ambos límites, el stop tiene prioridad. Las ventas simulan dirección bajista. Tras tres pérdidas seguidas se pausan nuevas entradas. Una posición que sigue abierta al final del historial se informa por separado. Los resultados históricos no prueban rentabilidad ni una ejecución de mercado.

## Historial del repositorio

V9.3 se desarrolló a partir de V6 (`fb56cee`). El historial accesible también contiene V4 (`77c0cab`). Para cotejar V9.2, se necesita el `index.html` original de esa versión o el commit donde se publicó, junto con los módulos locales que importe si se distribuyó en varios archivos.
