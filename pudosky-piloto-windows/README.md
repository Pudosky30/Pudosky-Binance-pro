# PUDOSKY TRADING PRO INTELIGENTE | Freqtrade DEMO

Integración de terminal con **Freqtrade 2026.11** y CCXT 4.5.96. El motor consulta exclusivamente precios de Binance Spot DEMO. Freqtrade simula las órdenes en una base SQLite local. Las compras reales, las credenciales, el apalancamiento, el ajuste de posiciones y la API de control externa quedan fuera del iniciador. El transporte solo admite solicitudes GET de mercado a la lista de rutas de Binance Spot DEMO. No se usa el navegador.

La política inicial contiene **cero estrategias aprobadas** y el saldo virtual inicial es de 100 USDT. La observación puede funcionar con la cartera en efectivo. El presupuesto por compra admitida es de 10 USDT, incluida la comisión de entrada de 0,10 %, sujeto al redondeo del mercado. Las fuentes públicas Spot se usan solamente en el laboratorio offline.

## Windows

1. Instale Python 3.12 de 64 bits. Extraiga el ZIP y ejecute `Instalar-DEMO.cmd` una vez.
2. Ejecute `Pudosky-DEMO.cmd diagnostico` en una terminal. El diagnóstico verifica el reloj, los mercados y una vela de 15m. Muestra el estado HTTP, la latencia y el desfase de reloj cuando hay respuesta válida.
3. Ejecute `Pudosky-DEMO.cmd iniciar`. En otra terminal, ejecute `Pudosky-DEMO.cmd estado` para consultar entradas, salidas, comisiones, saldo virtual y motivos de las decisiones. Las ganancias/pérdidas realizadas proceden del libro nativo de Freqtrade. El saldo contable y la última lectura de la cartera se distinguen.
4. `Pudosky-DEMO.cmd pausar` bloquea compras nuevas y solicita cancelar compras pendientes durante el siguiente ciclo. La gestión de las posiciones existentes continúa. `Pudosky-DEMO.cmd reanudar` retira solo la pausa manual. Ctrl+C detiene el proceso.

El estado persistente está en `estado-demo/`. Mantenga esa carpeta al cambiar la instalación. Todos los comandos aceptan `--estado RUTA` para usar otro almacenamiento local. El motor toma un bloqueo de archivo para evitar dos procesos con la misma base. El valor HTTP 451 bloquea el arranque y se registra. La entrega se probó en Linux con Freqtrade oficial y transporte de prueba. El iniciador Windows y la conexión desde su PC requieren comprobación en ese equipo.

## Linux y reproducción

Con Python 3.12, dentro de esta carpeta:

```text
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python pudosky.py diagnostico
.venv/bin/python -m unittest discover -s tests -v
```

El laboratorio puede descargar y reproducir el estudio por separado:

```text
python laboratorio/descarga.py --datos laboratorio/datos
python laboratorio/estudio.py --datos laboratorio/datos --salida laboratorio/resultados
```

El laboratorio escribe su sello, resultados y operaciones. Sus archivos nunca se leen como configuración activa. No usa el estado vivo, las bases anteriores ni las fechas reservadas. Si la observación en vivo coincide con una fecha reservada, los eventos se quedan en el estado de este motor y se etiquetan. Las reservas anteriores permanecen en sus propios sistemas.

## Política de admisión

`aprobacion.json` se lee al arrancar. Una revisión futura requeriría evidencia independiente del **modelo ejecutable** de Freqtrade con su revalidación, stop y costes, y revisión local explícita. Como mínimo, el archivo de evidencia debe contener el identificador exacto de la estrategia implementada, intervalo independiente, huellas de los archivos de política y ejecución, operaciones, PF, neto base/estrés, referencia pasiva, p ajustada y límite inferior de ventaja neta bajo estrés. Un manifiesto de revisión referencia esa evidencia mediante su SHA-256. El laboratorio de esta entrega solo mide hipótesis de investigación con salidas temporales y no crea un certificado de aprobación.

La estrategia candidata en el adaptador es la compresión diaria. El régimen de 4h y los patrones de 1h/15m sirven para explicar lo que se observa, sin agregar filtros retrospectivos. Las protecciones incluyen precio y libro revalidados, datos atrasados, límite de dos posiciones, pausa de 24h por tres pérdidas consecutivas, stop basado en volatilidad acotado entre 2 % y 5 %, y salida temporal. Los stops virtuales dependen de datos disponibles en el motor. Para evaluar otra hipótesis contra la política ejecutable se necesita su adaptador y un nuevo período independiente.

## Evidencia

- [Informe de investigación y verificación](INFORME.md)
- [Protocolo cronológico](laboratorio/protocolo.md)
- [Resultados nuevos completos](laboratorio/evidencia/resultado.json)
- [Catálogo de versiones, auditorías e insumos](conocimiento/catalogo.json)
