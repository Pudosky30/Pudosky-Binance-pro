# PUDOSKY BINANCE PRO V9.3.1

Monitor en español para Binance Spot DEMO. Admite BTC/USDT, ETH/USDT, SOL/USDT y BNB/USDT con velas de 1m, 5m, 15m y 1h. La conexión pública consulta solo `demo-api.binance.com` y `demo-stream.binance.com`, sin credenciales ni envío de órdenes. La ejecución automática de la simulación está desactivada en esta versión.

## Arranque y pruebas

### Windows 10 Enterprise LTSC 1809 (compilación 17763)

1. Extrae el ZIP completo en una carpeta local. Si ya tienes Python 3.10 o posterior, úsalo. Para una instalación nueva, Python 3.13 es una opción compatible con Windows 10. Usa el instalador de [Python para Windows](https://www.python.org/downloads/windows/) correspondiente a tu arquitectura, con el iniciador `py` o la opción de añadir Python al PATH.
2. Abre **Iniciar-Pudosky.cmd** con doble clic. Mantén abierta la ventana de comandos. El iniciador abre el monitor en `http://127.0.0.1:3000/index.html`; si el navegador predeterminado es antiguo, pega esa dirección en Microsoft Edge, Chrome o Firefox actualizado. No se necesitan permisos de administrador, Node.js ni paquetes de Python para usar la aplicación.
3. Abre **Diagnosticar-Pudosky.cmd** para ejecutar las comprobaciones, o usa el botón **Diagnóstico** del monitor. Mantén visible la pestaña hasta que termine. El diagnóstico espera hasta 70 segundos para observar un cierre de 1m por mercado. La prueba de reconexión realiza un cierre controlado de su propia sesión de lectura y exige recuperar los 16 canales.
4. Pulsa **Descargar informe JSON**. El informe identifica los pasos aprobados, fallidos y sin comprobar, e incluye la compilación del sistema, las versiones, el resultado HTTP y las métricas observadas. Repite solo el diagnóstico después de corregir un problema.

Para actualizar, extrae `Pudosky-V9.3.1-Windows.zip` en una carpeta nueva. Si el puerto 3000 ya está ocupado por PUDOSKY de otra versión o carpeta, pulsa **Ctrl+C** en la ventana del iniciador anterior y abre **Iniciar-Pudosky.cmd** desde la carpeta nueva. Comprueba que el encabezado diga **V9.3.1** y que el menú **Días** muestre **2, 3, 7, 30 y 90**. El iniciador solo reutiliza un servidor de la misma versión y carpeta.

Si el diagnóstico muestra un problema de certificados, comprueba el reloj, las actualizaciones de Windows y la configuración administrada de red con tu equipo de TI. Si falla el WebSocket, revisa que la red permita la conexión saliente segura a `demo-stream.binance.com:443`. Un **HTTP 451** indica una restricción de acceso del servicio para la conexión utilizada. El diagnóstico detiene las comprobaciones de red al reconocerlo. Consulta la disponibilidad oficial de Binance DEMO desde tu ubicación.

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

## Auditoría de estrategias

La versión anterior podía confirmar las tres estrategias con criterios distintos de tendencia y volumen. Estas son debilidades reproducibles de las reglas, con independencia de los resultados de una cuenta o un periodo:

| Estrategia | Debilidad anterior | Confirmación de la auditoría |
| --- | --- | --- |
| Ruptura | Un cruce mínimo del rango podía calificarse como señal pequeña sin confirmar los marcos superiores. El volumen igual a la media bastaba. | Tendencia en 5m y 15m, 1h sin oposición y cierre al menos 0,15 ATR previo fuera del rango. Cuerpo e histograma MACD a favor. Volumen mínimo de 1,2 veces la media previa. |
| Retroceso | Dos votos bastaban aunque 1h se opusiera. La EMA de la misma vela podía moverse hacia el precio y no había filtro de volumen. | Tendencia en 5m y 15m, 1h sin oposición y recuperación de la EMA rápida calculada antes de la vela. La vela anterior debe estar del lado de la tendencia y el extremo del retroceso debe respetar la estructura. Volumen al menos igual a la media previa. |
| Falsa ruptura | Una mecha que cruzara mínimamente el nivel podía generar señal con tendencia contraria o volumen escaso. | Tendencia en 15m y 5m/1h sin oposición. Barrido mínimo de 0,2 ATR previo, recuperación mínima de 0,1 ATR y cierre dentro del rango. Volumen mínimo de 1,15 veces la media previa. |

El volumen se compara con las 20 velas anteriores del marco de 1m. Los soportes y resistencias son los extremos de las 20 velas anteriores. Si el nivel superior más próximo en 5m, 15m o 1h queda antes del objetivo estimado, se descarta la entrada. Para confirmar una tendencia, la separación entre EMA 9 y EMA 21 debe alcanzar el 10 % del ATR del marco. Una señal grande requiere además que los tres marcos confirmen la dirección y que RSI, histograma MACD y volumen la respalden. Una señal pequeña debe superar los filtros de su estrategia.

El informe registra cuántas señales se confirmaron o rechazaron y por qué. Una señal rechazada puede fallar varios filtros. También registra señales bloqueadas por una posición existente o por la pausa tras pérdidas. Estas reglas quedaron fijadas por revisión de código, sin ajuste sobre el conjunto de validación.

### Evaluaciones de 30 y 90 días

- Se necesitan 30 o 90 días UTC completos de velas DEMO de 1m, más cinco días anteriores para calentar indicadores. Si hay huecos, duplicados o cobertura insuficiente, el evaluador devuelve un error.
- En 30 días se reservan 21 días para el tramo de ajuste y los 9 finales para validación. En 90 días se reservan 63 y 27. Cada tramo comienza con su propio registro, sin posiciones ni rachas heredadas. El historial anterior al tramo se usa para calcular indicadores.
- Los horizontes pueden compartir fechas si se usa el mismo corte. Sus resultados no son muestras independientes. Los periodos de 2, 3 y 7 días siguen disponibles como exploración.
- Puedes repetir un corte indicando en **Corte UTC opcional** la fecha excluida. El informe JSON documenta el rango, las reglas, las comisiones, cada operación y el SHA-256 de las velas normalizadas en el orden `[openTime, open, high, low, close, volume, closeTime]` con tiempos Unix en milisegundos. Las descargas son locales.

### Modelo de ejecución y costes

Cada estrategia simula 10 USDT fijos por entrada. La señal usa la vela de 1m ya cerrada y únicamente velas cerradas de los marcos superiores. La entrada se calcula sobre la apertura de la siguiente vela, con 0,02 % de deslizamiento adverso. Para los stops y salidas por tiempo también se aplica deslizamiento de mercado. El objetivo se modela como una orden límite al precio objetivo, sin mejora de precio si la apertura lo supera. Si una vela toca stop y objetivo sin resolver el orden por la apertura, se aplica primero el stop y se registra la ambigüedad.

La cantidad es `10 / precio ejecutado de entrada`. Se cobra 0,1 % sobre el valor de cada lado. El neto es el resultado bruto menos ambas comisiones. La simulación exige que el objetivo previsto conserve ganancia neta tras costes, al confirmar la señal y de nuevo en la apertura de entrada. Usa un stop de 1,5 veces el ATR anterior a la señal, un objetivo de 3 veces ese ATR y un máximo de 20 velas. Las ventas siguen siendo virtuales. Tras tres pérdidas consecutivas se bloquean nuevas entradas. Una posición abierta al corte queda informada por separado y no se suma al resultado realizado. Una prueba histórica no demuestra rentabilidad futura.

La apertura siguiente es una referencia de simulación. El WebSocket puede entregar el cierre anterior después de esa apertura y las velas no indican profundidad ni orden exacto de las transacciones. El informe no mide precios ejecutables en vivo ni consulta la tarifa de una cuenta.

## Historial del repositorio

V9.3 se desarrolló a partir de V6 (`fb56cee`). El historial accesible también contiene V4 (`77c0cab`). Para cotejar V9.2, se necesita el `index.html` original de esa versión o el commit donde se publicó, junto con los módulos locales que importe si se distribuyó en varios archivos.
