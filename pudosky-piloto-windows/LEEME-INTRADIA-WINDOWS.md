# PUDOSKY TRADING PRO INTELIGENTE | Auditoría y ensayo intradía

## Qué cambió

Reutilicé Freqtrade 2026.11, CCXT 4.5.96, las guardas Spot DEMO, el supervisor de terminal y la memoria SQLite. El piloto semanal sigue siendo una referencia exploratoria. Comprobé byte a byte el núcleo de rotación, la clase semanal y el archivo de aprobación previo. Las bases de usuario y las reservas protegidas quedan fuera del paquete. El nuevo lanzador usa exclusivamente su carpeta estado-intradia-demo, con cartera virtual inicial de 100 USDT.

| Observación de la auditoría | Cambio comprobable |
| --- | --- |
| La rotación solo considera cuatro pares y una ventana semanal. | Freqtrade ordena hasta 12 pares Spot/USDT activos por volumen cotizado de 24 horas, con mínimo de 10 millones USDT y refresco de lista cada 15 minutos. Excluye una lista de pares estables y tokens apalancados. El ensayo histórico usa ocho pares predefinidos y el filtro causal de volumen. |
| Un pulso de Freqtrade no indica que haya una oportunidad válida. | El panel registra cada ciclo de cinco minutos, regímenes, OHLCV, espera, cuenta regresiva de confirmación y motivos de rechazo. Entre señales elegibles usa volumen relativo, con desempate estable. |
| La rotación usa un stop de −99 %. | En el experimento intradía, el stop se fija bajo el mínimo del patrón con 0,15 ATR de margen, al menos 0,6 ATR de distancia y un máximo de 2,5 ATR o 3 %. Ese 3 % es un límite del precio del stop simulado. Un salto de precio o una interrupción pueden producir una ejecución peor. La configuración semanal se conserva como referencia de aquel ensayo. |
| Las señales y ejecuciones necesitan trazabilidad. | SQLite registra un identificador por señal. En modo de prueba se reserva el identificador de forma atómica antes de una compra y se guarda el plan para recuperarlo después de reiniciar. Los asientos nativos de Freqtrade se consultan por mercado y hora de Bogotá. |

El motor consulta únicamente Binance Spot DEMO por HTTPS de solo lectura. El supervisor reintenta fallos recuperables y detiene el flujo ante HTTP 451. El importe virtual se puede configurar entre 1 y 10 USDT, con 10 como valor inicial. Los mínimos y la precisión del mercado aún pueden hacer inviable un importe. Una pausa manual deja las salidas a cargo del motor. La política intradía incluye una sola posición, 2 USDT de pérdidas realizadas diarias, pausa después de tres pérdidas consecutivas y una reserva de capital de 90 USDT como umbral de entrada. En el motor la racha puede cruzar medianoche y bloquea el resto del día de Bogotá de la tercera pérdida. El ensayo congelado evalúa la racha dentro de cada sesión y no incluye el nuevo umbral de reserva. Ambas diferencias de seguridad son conservadoras y necesitan validación conjunta antes de aprobar compras. Los ejemplos técnicos de compra y cierre fueron aislados y simulados.

### Cómo usé los estudios anteriores

- **QUANT PRO y cribado de liquidez** documentaron la fricción y mercados líquidos. Conservé un filtro causal de volumen y dos condiciones de coste, sin usar rentabilidad posterior para elegir los ocho pares. El universo de ejecución es dinámico y el de investigación es fijo, diferencia que requiere otra comprobación.
- **Estudio anterior de rotación** encontró 265 operaciones en 164 semanas distintas, con +63,68 USDT sumados bajo estrés y una serie mensual comparable inferior a comprar y mantener. Conservé la rotación para contraste y mantuve una puerta de admisión de evidencia.
- **Patrones, horizontes, estudios de falsas rupturas y retrocesos** permanecen archivados. La primera hipótesis combina retroceso, dirección horaria, volumen, volatilidad, filtro de mecha y distancia a resistencia. RSI, MACD, ADX, VWAP y el trailing quedaron como hipótesis separadas. El experimento evalúa el conjunto completo. No aísla qué indicador aporta valor.
- **Auditoría del piloto de rotación en Windows** permitió reutilizar la pausa y distinguir un proceso activo de una evaluación. La conexión histórica de ese equipo no verifica el nuevo piloto conectado.

## Ensayo histórico reproducido

**389.376 velas de 5 minutos**, en 392 respuestas oficiales de Binance Spot público. Cada respuesta queda en formato comprimido con huella SHA-256, URL y rango. Se comprobaron continuidad, OHLCV y cierre. Mercado ejecutado en el ensayo únicamente virtual. Desarrollo del 1 de julio al 1 de septiembre de 2026. Corte cronológico de evaluación del 1 de septiembre al 1 de diciembre de 2026, fines exclusivos. El período de evaluación coincide parcialmente con otros estudios y con un cribado descriptivo. Se mantuvo separado para esta regla intradía y no implica que esas fechas sean nuevas para todo PUDOSKY. No se emplearon fechas de las reservas protegidas.

Fuera de muestra, sobre 100 USDT virtuales iniciales:

| Método | Costes | Operaciones | Ganadas | PF | Neto USDT | Caída máxima USDT |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Inmediata | Base | 45 | 5 | 0,262 | −1,6979 | 1,6979 |
| Confirmación de 5 min | Base | 7 | 0 | 0,000 | −0,3803 | 0,3803 |
| Inmediata | Estrés | 9 | 0 | 0,000 | −0,8964 | 0,8964 |
| Confirmación de 5 min | Estrés | 1 | 0 | 0,000 | −0,1199 | 0,1199 |
| Comprar y mantener cesta de 10 USDT | Estrés | 1 cesta | — | — | −2,6718 | — |
| Efectivo | — | 0 | — | — | 0,0000 | 0,0000 |

Esperar confirmación redujo las pérdidas acumuladas porque redujo la exposición y la muestra. Las siete compras confirmadas de coste base perdieron. Entre las señales consideradas para la confirmación fuera de muestra a coste base hubo 150 confirmaciones fallidas, 65 entradas desplazadas y 45 rechazos por resistencia antes del objetivo. El resultado no demuestra mejoras en la calidad de la entrada. El filtro de 2:1 se aplica al plan después de costes y es una condición de admisión, no una probabilidad de ganar.

Con costes de estrés, la variante confirmada solo tuvo actividad en una semana. El contraste de signos emparejados dio p=1,000 frente a efectivo y p=0,3953 frente a la cesta. Ninguna variante alcanzó 200 operaciones siquiera antes de considerar dependencia temporal y entre activos. En la confirmada bajo estrés no hay ganancias cuya concentración explique el resultado. Los CSV y el JSON entregan estabilidad mensual, régimen de cartera, operaciones por activo y hora de Bogotá, y sensibilidad al retirar las cinco mejores operaciones o el activo con mayor contribución positiva. Los costes son hipótesis de 32 y 68 puntos básicos aproximados por vuelta, sin libro histórico. La semilla de EMA en vivo usa 624 velas de arranque. El histórico usa el calentamiento de todo el tramo. La paridad de esta aproximación y el universo dinámico requieren prueba prospectiva.

**Decisión: piloto intradía en observación.** La cartera puede escanear y registrar señales, pero el paquete bloquea compras intradía por falta de evidencia. Continuar una evaluación prospectiva verificable implica completar conexión DEMO en un equipo desde el que Binance la permita y reunir muestras independientes. Efectivo sigue siendo la referencia de protección.

## Instalación

Extrae el ZIP. Instala Python 3.12 de 64 bits y ejecuta **Iniciar-Intradia-DEMO.cmd**. El iniciador previo de rotación sigue disponible. Mantén el equipo encendido y conectado, sin suspensión, para que la supervisión pueda seguir operando. Primera instalación necesita acceso a PyPI para las ruedas congeladas salvo la incluida en vendor.

Desde CMD puedes usar **Iniciar-Intradia-DEMO.cmd importe 8**, **estado**, **pausar** o **reanudar**. El cambio de importe se aplica al reiniciar el motor. Extrae en una carpeta escribible. Al actualizar, conserva la carpeta estado-intradia-demo de ese equipo. Las bases de rotación anteriores se guardan en su propia carpeta.

Para reproducir el ensayo con los datos incluidos, desde Python del entorno virtual ejecuta el script laboratorio/intradia/estudio.py, pasando evidencia-intradia/datos y una carpeta de salida nueva. Sello y protocolo se incluyen. Toda actividad que solape la reserva está marcada en la memoria de observación y queda excluida de una eventual evaluación prospectiva. El marcador nunca lee ni modifica el archivo de reservas.

[Binance Spot Market Data](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints#klinecandlestick-data) · [Freqtrade](https://www.freqtrade.io/en/stable/)
