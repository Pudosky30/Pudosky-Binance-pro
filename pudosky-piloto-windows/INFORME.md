# PUDOSKY TRADING PRO INTELIGENTE | Entrega verificable

**8 de diciembre de 2026. Sin hipótesis aprobadas para comprar.** El cambio es una integración de Freqtrade, memoria y admisión controlada de estrategias. La cartera operativa comienza en efectivo. El nuevo laboratorio encontró dos balances positivos en un bloque alcista, pero ambos perdieron frente a la exposición pasiva equivalente con costes elevados y sus muestras fueron pequeñas.

## Qué se recuperó y qué decisiones produjo

Se inventariaron 15 commits accesibles del repositorio y los ZIP de las versiones 9.3, 9.3.6, 9.3.7, 9.3.8 y 9.3.9. Se verificaron las estructuras de los ZIP. El catálogo contiene huellas de informes y CSV revisados. La rama anterior y sus cambios locales quedaron intactos durante la incorporación del módulo.

| Evidencia anterior | Resultado aplicado |
| --- | --- |
| V9.3.4, auditoría de operaciones | 626 cierres agregados, con −1,258964 USDT brutos y −15,929797 USDT netos. Se exige ventaja sobre efectivo después de costes. |
| V9.3.5, auditoría de entradas | 52 operaciones, 43 pérdidas y −2,270770 USDT. La confirmación 2:1 no aportó ventaja direccional demostrada y se prioriza rendimiento OOS sobre indicadores adicionales. |
| Cuatro mercados y retroceso 60m a 4h | En SOL hubo 11 entradas y resultado medio bajo estrés positivo. Al retirar las dos mejores, la media se volvió negativa. El grupo sigue como evidencia de investigación. |
| Observación V9.3.7 y laboratorio V9.3.9 | No se acreditó continuidad de 24h y parte de los resultados pertenece a reservas. El proceso actual funciona en terminal y persiste telemetría en SQLite, fuera del navegador y del estado de la reserva. |
| QUANT PRO, 240 variantes | 240 de 240 perdedoras en base y estrés. Se conserva la matriz de resultados y ninguna se activa. |
| Estudio de 21 meses, 36 variantes | 36 de 36 perdedoras tras costes y 34 sin movimiento bruto positivo. Se conserva la matriz y se investigan menor rotación y asignación transversal. |

La memoria registra cierres por mercado, régimen, patrones, esperas, rechazos, saldos y operaciones. Freqtrade conserva las entradas, salidas y comisiones en su base de operaciones. La admisión consulta un manifiesto local vacío por defecto, exige revisión explícita y huellas de la versión ejecutable, y rechaza certificados con muestra insuficiente, cruce de reservas o rendimiento deficiente. La base del laboratorio es independiente y no cambia la política.

## Experimento nuevo

Se capturaron **43.772 velas de 1h en 44 respuestas públicas de Binance Spot**, para BTC, ETH, SOL y BNB, desde diciembre de 2022 para calentamiento. Se verificaron integridad, tiempos y OHLC. El dato crudo contiene la interrupción del 24 de marzo de 2023. Binance omitió la barra de las 13:00 UTC y devolvió la de las 12:00 con cierre anticipado. Se excluyeron ambas del cálculo diario cuando correspondía. Se rehusó iniciar simulaciones sin apertura disponible y se usó el último precio previo solo para marcar el patrimonio durante el hueco. Las salidas programadas sobre un hueco usan la primera apertura disponible. No se rellenaron señales ni velas.

El desarrollo cubrió enero a octubre de 2023. La prueba final usó **1 de noviembre de 2023 a 1 de marzo de 2024 UTC, fin exclusivo**, fuera de las ventanas conocidas de los estudios y reservas previas. El sello de desarrollo se escribió antes de evaluar el tramo final. Las dos estrategias tenían reglas congeladas y se compararon con efectivo y compra y mantenimiento a exposición equivalente, con **32 pb base y 68 pb bajo estrés** estimados. Las comisiones, spread y deslizamiento son hipótesis históricas.

| Hipótesis | Operaciones OOS | Neto base | PF base | Neto con costes elevados | Comprar/mantener con costes elevados | Diferencia bajo estrés |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Rotación semanal por fuerza relativa | 11 | +11,3845 | 5,736 | +10,9483 | +11,2769 | −0,3286 |
| Rompimiento tras compresión diaria | 18 | +4,9363 | 6,865 | +4,2717 | +45,1077 | −40,8360 |

Importes en USDT. Efectivo obtuvo 0. La rotación mantuvo como máximo 10 USDT expuestos y la compresión podía invertir hasta 40. Las referencias reflejan esas exposiciones, por lo que se comparan dentro de cada fila. La rotación tampoco superó su referencia en desarrollo (8,5819 frente a 10,6725 USDT bajo estrés). La compresión quedó por debajo en desarrollo (2,9967 frente a 42,6900 USDT). Con corrección por las dos comparaciones, **p ajustada = 1,00** para ambas. La muestra de 11 y 18 operaciones queda por debajo del mínimo de 200. Tasas de aciertos y PF altos en esta muestra no establecen ventaja sostenible.

El diagnóstico económico distingue los casos. La rotación capturó +11,7336 USDT brutos bajo estrés. Los costes redujeron ese movimiento en unos 0,7853 USDT y la estrategia quedó por debajo de la referencia. La compresión quedó muy por debajo de la referencia incluso antes de costes. La prueba de compresión con salida temporal no equivale al adaptador ejecutable con revalidación, límite de posiciones y stop; cualquier aprobación futura debe probar el conjunto exacto.

## Verificación de infraestructura

- Freqtrade 2026.11 y CCXT 4.5.96 se instalaron y se ejecutaron en Linux.
- La prueba de integración usó el motor oficial con un transporte de ensayo aislado. Acreditó observación, rechazo por política vacía y una compra y salida virtual de control que se conservaron en SQLite con comisiones y pérdida. Esta compra de control solo se habilitó dentro de la prueba automatizada.
- Las pruebas comprobaron separación temporal, deduplicación, presupuesto, pausa, lista de rutas y prohibición de transporte privado.
- La preprueba real de Binance Spot DEMO devolvió **451** en reloj, metadatos y velas desde la nube. El iniciador registró el motivo y bloqueó el arranque. Quedó pendiente la prueba de red en el equipo Windows.
- El repositorio original conserva sus versiones previas. La integración nueva está aislada en `pudosky-autonomo/` y no publicó una versión externa.

Fuentes. [Freqtrade oficial](https://www.freqtrade.io/en/stable/) · [Binance Spot Market Data](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints#klinecandlestick-data)
