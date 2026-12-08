# PUDOSKY TRADING PRO INTELIGENTE | Piloto Windows

**Simulación exploratoria en Freqtrade.** Compra y vende solamente en la cartera virtual local. Consulta Binance Spot DEMO por HTTPS con un transporte limitado a GET de mercado. La rotación congelada conserva el ranking de 28 días, el momentum de siete días y los filtros de BTC. El estado de la estrategia aprobada permanece en efectivo.

## Arranque

1. Instala Python 3.12 para Windows de 64 bits con el lanzador `py`. Usa el instalador oficial de Python.
2. Extrae el ZIP en una carpeta local escribible y abre **Iniciar-Piloto-DEMO.cmd**. La primera vez crea `.venv` y descarga desde PyPI las dependencias de versiones fijas. No pide credenciales de Binance.
3. El panel de terminal muestra el estado del motor y del enlace DEMO, el saldo libre, el patrimonio virtual estimado, la última decisión, las posiciones y las últimas cinco ventas. Ctrl+C detiene el motor. Mantén Windows encendido y sin suspensión mientras quieras que trabaje.

La ventana de compra semanal comienza el lunes a las 00:00 UTC. En Bogotá empieza el domingo a las 19:00. Dura 15 minutos y el piloto liquida la posición anterior antes de intentar otra compra. Si la estrategia no encuentra un activo elegible, el dinero sigue en la cartera virtual. La simulación usa hasta 10 USDT por compra, incluida comisión, con una sola posición y sin apalancamiento o Martingala.

## Qué muestra el panel

El panel se refresca cada dos segundos y el motor actualiza la valoración aproximadamente cada cinco segundos cuando tiene datos. El P&L abierto estima la liquidación al mejor bid menos la comisión simulada. El P&L cerrado y las comisiones se leen del libro local de Freqtrade. Si falta una cotización vigente o el motor se queda sin pulso, el valor abierto aparece como no disponible. Los importes son exploratorios.

El motor sondea Binance Spot DEMO por REST y reintenta con espera progresiva si termina por un fallo recuperable. Un HTTP 451 detiene el piloto. No se cambia de endpoint. Las velas o cotizaciones faltantes pueden impedir que se complete un rebalanceo. La política de admisión de PUDOSKY y los estudios anteriores conservan sus archivos.

## Memoria, diagnóstico y controles

Toda la actividad de este piloto queda en `estado-rotacion-exploratoria/`. Sus dos bases SQLite guardan operaciones y decisiones. Esta carpeta es independiente de los datos históricos, de las reservas protegidas y de la memoria del monitor anterior. Al actualizar, cierra el programa y conserva la carpeta completa.

Desde CMD, en el directorio extraído:

```text
Iniciar-Piloto-DEMO.cmd estado
Iniciar-Piloto-DEMO.cmd pausar
Iniciar-Piloto-DEMO.cmd reanudar
```

La pausa bloquea nuevas compras. El piloto sigue gestionando las salidas existentes. El archivo `estado-rotacion-exploratoria\piloto-motor.log` contiene el diagnóstico y los detalles del motor. Si falta una DLL al importar los paquetes, revisa el error mostrado por el instalador y la instalación del redistribuible de Visual C++ para x64.

La preparación apunta a Windows 10 Enterprise LTSC 1809 con Python 3.12 x64. Se comprobó la resolución de las ruedas para Windows y el funcionamiento del motor con datos controlados en la nube. La conexión desde tu Windows y la ejecución prolongada en ese equipo quedan por comprobar. Desde la nube Binance DEMO devolvió HTTP 451.

[Instalador oficial de Python 3.12 para Windows](https://www.python.org/downloads/release/python-31210/)
