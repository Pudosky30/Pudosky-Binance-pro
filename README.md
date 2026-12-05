# PUDOSKY BINANCE PRO V9.3.5

Monitor en español para Binance Spot DEMO. Admite BTC/USDT, ETH/USDT, SOL/USDT y BNB/USDT con velas de 1m, 5m, 15m y 1h. La conexión pública consulta solo `demo-api.binance.com` y `demo-stream.binance.com`, sin credenciales ni envío de órdenes. La ejecución automática de la simulación está desactivada en esta versión.

## Arranque y pruebas

### Windows 10 Enterprise LTSC 1809 (compilación 17763)

1. Extrae el ZIP completo en una carpeta local. Si ya tienes Python 3.10 o posterior, úsalo. Para una instalación nueva, Python 3.13 es una opción compatible con Windows 10. Usa el instalador de [Python para Windows](https://www.python.org/downloads/windows/) correspondiente a tu arquitectura, con el iniciador `py` o la opción de añadir Python al PATH.
2. Abre **Iniciar-Pudosky.cmd** con doble clic. Mantén abierta la ventana de comandos. El iniciador abre el monitor en `http://127.0.0.1:3000/index.html`; si el navegador predeterminado es antiguo, pega esa dirección en Microsoft Edge, Chrome o Firefox actualizado. No se necesitan permisos de administrador, Node.js ni paquetes de Python para usar la aplicación.
3. Abre **Diagnosticar-Pudosky.cmd** para ejecutar las comprobaciones, o usa el botón **Diagnóstico** del monitor. Mantén visible la pestaña hasta que termine. El diagnóstico espera hasta 70 segundos para observar un cierre de 1m por mercado. La prueba de reconexión realiza un cierre controlado de su propia sesión de lectura y exige recuperar los 16 canales.
4. Pulsa **Descargar informe JSON**. El informe identifica los pasos aprobados, fallidos y sin comprobar, e incluye la compilación del sistema, las versiones, el resultado HTTP y las métricas observadas. Repite solo el diagnóstico después de corregir un problema.

Para actualizar, extrae `Pudosky-V9.3.5-Windows.zip` en una carpeta nueva. Si el puerto 3000 ya está ocupado por PUDOSKY de otra versión o carpeta, pulsa **Ctrl+C** en la ventana del iniciador anterior y abre **Iniciar-Pudosky.cmd** desde la carpeta nueva. Comprueba que el encabezado diga **V9.3.5** y que el menú **Días** muestre **2, 3, 7, 30 y 90**. El iniciador solo reutiliza un servidor de la misma versión y carpeta.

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

## Laboratorio de estrategias DEMO

Selecciona símbolo, días y corte en **Evaluación histórica** y pulsa **Ejecutar laboratorio**. La evaluación histórica anterior sigue disponible para reproducir el protocolo de V9.3.1. Ese protocolo continuaba leyendo velas tras una racha perdedora, pero dejaba de admitir nuevas entradas en el registro afectado. El laboratorio admite oportunidades después de cualquier racha. La función de ejecución conserva la pausa tras tres pérdidas.

- **Universo fijado antes de validar.** Tendencia por cambio de estado de las EMA, recuperación de EMA, ruptura de rango, falsa ruptura e impulso confirmado por volumen. Cada regla se evalúa en 1m, 5m y 15m con contexto de 5m, 15m y 1h, respectivamente. También se reproducen las tres señales de V9.3.1 a 1m, sin la pausa estadística. El régimen al generar una señal usa la tendencia de 1h y el ATR de 1h relativo al precio, con umbral de volatilidad del 0,5 %.
- **Dos registros por variante.** Spot simula compras desde efectivo y ventas para cerrar el inventario adquirido. Las ventas de apertura son hipótesis bajistas en otro registro. La compatibilidad direccional con Spot sigue siendo una simulación de 10 USDT, sin comprobar saldo, precisión de lote, importe mínimo ni liquidez de una cuenta.
- **Referencias y costes.** Efectivo rinde cero. Comprar y mantener invierte los mismos 10 USDT al abrir el tramo y liquida al corte, aplicando los mismos costes. El laboratorio usa las comisiones y el deslizamiento documentados, ejecuta señales en la apertura de 1m siguiente y permite hasta 20 velas del marco de la señal. Los stops y objetivos se evalúan con velas de 1m. Una posición abierta se liquida al cierre del corte predefinido y el motivo se registra.
- **Métricas.** El factor de beneficio divide las ganancias netas acumuladas por las pérdidas netas absolutas. El informe distingue ausencia de pérdidas de ausencia de operaciones. La efectividad divide ganancias por operaciones cerradas, incluidos empates. Se informa la peor pérdida de una operación y la caída máxima desde un pico de valor de liquidación estimado al cierre de cada minuto. La rentabilidad divide el neto por los 10 USDT de referencia. Son estadísticas por importe fijo, sin capitalización ni restricciones de solvencia, así que una pérdida acumulada puede superar ese importe. Los grupos por régimen muestran métricas de operaciones y no reconstruyen la curva de liquidación.
- **Validación.** Se ejecuta un historial completo descriptivo y, para 30 y 90 días, tres tramos cronológicos sin arrastre de posiciones. Los cortes se fijan en los días 15 y 22 de 30, o 45 y 67 de 90, con cinco días previos para los indicadores. Las dos validaciones de calendario no se solapan. Para superar el cribado Spot se necesitan al menos 20 cierres y cinco bloques completos de tres días en cada validación, neto positivo sobre ambas referencias en ambos tramos y una prueba unilateral de signos contra ambas referencias con ajuste de Holm sobre la familia Spot completa. Los bloques son una aproximación y pueden seguir correlacionados. El informe muestra el dictamen y la evidencia faltante, sin seleccionar automáticamente una variante para operar. Los periodos cortos son exploratorios.

El JSON incluye tasas, parámetros, huella SHA-256 de velas, operaciones, métricas, referencias, desglose por régimen y resultados por tramo. Para auditar operaciones concretas de otro informe se necesita su CSV o JSON y el corte utilizado. El porcentaje de acierto, por sí solo, no determina el neto.

## Investigación estructural de 15m y 1h

En **Evaluación histórica**, selecciona **30** o **90 días**. En **Corte anterior UTC**, introduce la fecha final excluida del JSON anterior, en su campo `end` expresado en UTC. Pulsa **Investigar 15m y 1h**. El corte nuevo puede fijarse en **Corte UTC opcional**. El estudio exige que todos los días evaluados queden desde el corte anterior inclusive. Si todavía no hay suficientes días nuevos, se detiene antes de descargar velas. Los 20 días de calentamiento pueden preceder ese corte y solo inicializan indicadores. Los únicos datos de mercado provienen de Binance Spot DEMO.

- **Seis variantes prefijadas, solo de compra Spot.** Falsa ruptura recuperada, retroceso de tendencia y rebote sin pérdida del soporte, cada una en 15m y 1h. Los soportes y resistencias usan las 20 velas cerradas anteriores de cada marco. El contexto se calcula únicamente con velas cerradas de 4h. El informe compara condiciones alcistas, bajistas y laterales y muestra cuántos minutos se observaron en cada régimen.
- **Plan y costes.** El stop queda bajo la estructura y el objetivo se limita por la resistencia previa más próxima sobre la señal o tres ATR previos. Se comprueba la apertura siguiente. Si queda fuera del plan o el objetivo deja de cubrir el escenario elevado de costes, la entrada se rechaza. Las tasas base son 0,10 % de comisión y 0,02 % de deslizamiento adverso de mercado por lado. El escenario elevado usa 0,15 % y 0,04 %. Las salidas límite conservan el precio objetivo. Para el estrés de los resultados realizados se mantienen las referencias de ejecución y se recalculan precio y cantidad con las tasas elevadas.
- **Calidad y capital.** Cada variante comienza con 100 USDT virtuales y compromete como máximo una compra de 10 USDT más comisión a la vez. Se controla efectivo disponible sin aumentar el importe ni reponer capital. El JSON muestra apertura de referencia, precios ejecutados, distancia al objetivo, movimiento necesario para cubrir costes, riesgo, motivo de salida y excursiones favorable y adversa netas. Las excursiones excluyen la vela de salida para evitar suponer el orden intravela. Los resultados reconcilian movimiento bruto de referencia menos deslizamiento menos ambas comisiones. El bruto calculado sobre precios ejecutados ya incorpora el deslizamiento.
- **Validación y dictamen.** Se fijan dos mitades cronológicas nuevas, de 15 o 45 días cada una, sin arrastrar posiciones entre tramos y sin ajustar parámetros con sus resultados. Se mantiene el mínimo muestral, la comparación con efectivo y comprar y mantener y la corrección de Holm. Para superar el cribado, el neto con costes elevados también debe ser positivo en ambas mitades. Los grupos por régimen son descriptivos. Un periodo aislado con ganancias no basta.

## Archivo DEMO anterior al 5 de septiembre de 2026

En **Evaluación histórica**, elige el símbolo y un horizonte de **30** o **90 días**. Abre **Buscar historial anterior al 5 de septiembre de 2026**, carga los JSON anteriores y registra cualquier otro intervalo utilizado. Para una declaración manual, usa una línea por intervalo `AAAA-MM-DD,AAAA-MM-DD` en UTC, con el fin excluido. Incluye los días de calentamiento cuando los conozcas. Confirma que el registro de periodos usados está completo y pulsa **Buscar y comparar**. Los archivos se leen localmente. Binance solo recibe consultas públicas de símbolo, periodo y fechas.

El buscador excluye cualquier día UTC que toque uno de los intervalos declarados, incluidos los calentamientos registrados y los informes de otros mercados. Busca la ventana continua más reciente anterior al corte fijo del **5 de septiembre de 2026 a las 00:00 UTC**, con 20 días adicionales para calentamiento dentro del mismo hueco libre. Consulta la primera vela disponible a partir de 2017 y verifica cada minuto del intervalo. Ante un hueco, retrocede al inicio UTC de ese día. La búsqueda se limita a 20 candidatos y se detiene ante un error de acceso como HTTP 451. La disponibilidad del archivo se decide por fechas y continuidad de velas, sin usar los retornos. Los periodos ajenos a los registros aportados no se pueden identificar como ya utilizados.

El informe contiene la ventana seleccionada, intentos descartados, huella SHA-256 de las velas, dos mitades cronológicas sin posiciones compartidas y la comparación de costes. Conserva falsas rupturas, retrocesos y soportes, y añade ruptura directa con volumen, inicio de tendencia, rebote sobre resistencia superada e impulso con volumen en 15m y 1h. Los objetivos siguen acotados por resistencias y se prueban con comisiones y deslizamiento base y elevados. Las 14 variantes Spot se fijan antes de buscar datos. Se mantienen las referencias y el cribado de ambas mitades. Dos mitades no solapadas no garantizan independencia estadística.

## Revisión de entradas V9.3.5

El monitor conserva sus señales de cierre y alertas. Para el mercado seleccionado, **Decisión de entrada** evalúa además planes en 15m y 1h con contexto de 4h, construido con horas cerradas. Se consideran tendencias, cambios de dirección del contexto, rupturas directas y falsas, retrocesos, soportes, resistencias y volumen. Una señal solo puede evaluarse con el precio de la vela 1m en curso, durante el minuto posterior al cierre de la señal. El precio es la última transacción recibida por el flujo DEMO. El monitor bloquea el plan si faltan datos alineados, el evento tiene más de ocho segundos, el precio pierde la confirmación o el riesgo lo impide. La ejecución automática sigue desactivada.

En la investigación estructural y de archivo, el simulador revalida la apertura siguiente contra el nivel confirmado, el stop y el objetivo. Usa un stop bajo la estructura con margen de 0,15 ATR y distancia mínima de 0,75 ATR respecto al cierre de señal. El objetivo se acota por resistencia y por el límite de ATR. El filtro experimental exige **beneficio/riesgo neto de al menos 2:1** con la comisión y el deslizamiento base. También exige que el objetivo cubra los costes elevados. El objetivo y el stop quedan fijos al decidir. Los saltos de precio pueden ampliar una pérdida respecto al riesgo previsto. Las evaluaciones de referencia anteriores conservan su protocolo para comparación.

El estudio incluye dos réplicas por entrada aceptada, con límites de 60 y 240 minutos. Ambas usan el mismo importe de 10 USDT, entrada, stop, objetivo y costes. Se excluye el par si el tramo no tiene 240 minutos completos a partir de la apertura. Se informa el neto y el neto con costes elevados para cada alternativa, sin convertirlos en dos carteras nuevas. El archivo excluye automáticamente los datos BTC/USDT inspeccionados en la auditoría del 14 de mayo al 1 de septiembre de 2026, fin excluido. Declara también todos los demás informes y periodos usados. En la modalidad posterior, el inicio debe ser posterior o igual al corte declarado y al fin del intervalo auditado. El resultado sigue condicionado por la cobertura de Binance DEMO y por la exhaustividad del historial declarado.

- **Exportar velas y decisiones en vivo** guarda hasta cinco cierres recientes del mercado seleccionado y hasta 40 revisiones por cierre. Conserva los mensajes DEMO usados, los planes, el régimen y la cotización cuando está disponible.
- **Descargar velas originales del estudio** guarda las filas tal como llegaron de REST, con rango, calentamiento y huella SHA-256 de los campos utilizados. Descarga también el informe para reproducir el estudio estructural con `node src/replay-study.mjs informe.json velas-originales.json`. El comando verifica la huella y contrasta los resultados y decisiones con el informe.

## Historial del repositorio

V9.3 se desarrolló a partir de V6 (`fb56cee`). El historial accesible también contiene V4 (`77c0cab`). Para cotejar V9.2, se necesita el `index.html` original de esa versión o el commit donde se publicó, junto con los módulos locales que importe si se distribuyó en varios archivos.
