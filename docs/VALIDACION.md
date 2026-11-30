# Matriz de validación

| Componente | Verificación realizada | Pendiente |
|---|---|---|
| HTML/CSS/JS | Navegador integrado en Windows, diseño conservado, Monaco y RemoteLog con APIs simuladas, sin errores al finalizar | Prueba con API/SSH de laboratorio completa |
| Backend /api | Smoke tests de FastAPI con TestClient | Despliegue y control de identidades |
| JSON | Escritura atómica, crear/asignar/quitar inventario | Bloqueo entre procesos/backend distribuidos |
| Servicios | 7 entradas, parser multilinea/ANSI/ambiguo; Start/Check de SmartBridge2 con contrato exacto en fixture | Scripts reales de versiones MOXA |
| Restart | Matching de PIDs y lógica de espera controlada | Integración SSH, cancelación y reinicio real con laboratorios |
| RemoteLog | Endpoint, dos listeners, conflictos, Netcat ausente/error, salida vacía/fragmentada, Stop independiente, SSH conservado, cancelación y estado incierto | Variantes Netcat, ss/netstat y señales PTY en UC reales |
| SSH/SFTP | Sesiones ligadas a documentos; respaldo/readback, temporal exclusivo, conflictos y fallos simulados; no se invocan scripts al guardar XML | Servidor real, propietario/grupo/permisos y extensión POSIX rename |
| XML | Codificación UTF-8/BOM, UTF-16 LE/BE, Windows-1252, CRLF y EOL mixtos; entidades/DTD bloqueadas, XSD autocontenido, caducidad de revisión, recuperación y copia local | XML grandes industriales representativos; esquema funcional de cada servicio |
| Parser | Patrones parametrizados, prioridad, ANSI, UTF-8 fragmentado, Com Status antes/después del factor, contexto de dispositivo/parámetro y falsos positivos | Formatos adicionales de logs de cada firmware |
| Rendimiento | Buffers/colas limitadas; 5.000 líneas con 32 filas DOM en el navegador | Pruebas prolongadas con tasas reales y VPN inestable |
| Modbus TCP | Socket fixture, FC03 y excepción | Más tipos de dispositivos y tiempos de respuesta |
| RTU over TCP | Fixture con CRC y CRC incorrecto | Gateways reales NPort/convertidores |
| Escrituras Modbus | Validación de confirmaciones sin enviar operaciones reales | Pruebas controladas FC05/06/16 con simuladores y readback manual |
| CSV/XLSX | Descargas de API probadas | Formatos corporativos específicos |

No equivaler estas pruebas a una certificación de SCADA o seguridad de planta.

## Workspace compacto (0.4.0)

Antes de editar: auditoría de los componentes existentes y **171 pruebas aprobadas**. Se creó y comprobó un ZIP previo de código/pruebas/documentación, sin inventario, credenciales ni dependencias. El rediseño reutiliza Monaco, xterm, el explorador y los contratos actuales; no se modificaron motores SSH/SFTP, Netcat, parser RemoteLog, Modbus, túneles ni guardado XML. El cambio Python se limita a la versión anunciada.

Resultado: **186 pruebas aprobadas (148 backend + 38 navegador)** en Windows, `compileall` correcto y Pylance sin errores de sintaxis en los archivos Python modificados. Permanece el aviso Starlette/httpx ya existente.

- Cabecera de 44 px, cinco herramientas centrales, panel derecho cerrado por defecto y XML con al menos 65% de la altura del workspace en las ventanas probadas.
- 1920×1080, 1600×900, 1366×768, 1024×700, 600×600 y zoom CSS 125%: sin desbordamiento horizontal de página ni pie fuera del viewport. El espacio insuficiente oculta el explorador y usa panel superpuesto en ventanas estrechas.
- Arrastre y teclado de divisores, maximizar/restaurar, derecha/abajo, ocultar/mostrar: misma instancia xterm y WebSocket, salida conservada y mensajes resize PTY. Terminal cerrada solo reconecta mediante la acción explícita.
- XML conserva modelo y undo al mover paneles y al reutilizar el explorador como herramienta Archivos. Las regresiones anteriores conservan cursor, scroll, plegado, revisión y consentimiento.
- Dos UC y canales adicionales independientes; regreso desde equipos guardados sin nueva conexión SSH ni pérdida de formularios.
- RemoteLog/Logs con selección, búsqueda, filtro y pausa independientes por UC y modo. La instantánea pausada se conserva también si un nuevo diagnóstico reemplaza su buffer; se reprodujo y corrigió este caso antes de cerrar la entrega. Se verifica la captura actualizada durante pausa y su visualización al reanudar, sin alterar la clasificación backend. Las pruebas anteriores conservan Stop individual y exportación.
- Resultados y temporizadores Modbus por UC; respuestas tardías se guardan en la original. El monitoreo oculto usa los parámetros de esa UC; detenerlo no detiene el de otra.
- Confirmaciones Start y Modbus ligadas al destino capturado, incluso al cambiar de UC. Se comprueba una única escritura simulada, sin reintentos, y ACK/trama solo en su UC.
- Listado de túneles tardío no sustituye el de otra UC ni crea/elimina recursos. Estado y filtros de servicio conservados; los scripts no confirmados aparecen como errores de detección, no como servicios instalados.

Las pruebas sirven assets en puertos efímeros con API/WebSocket sustituidos antes de cargar la página. No consultan inventario/credenciales ni realizan operaciones sobre UC físicas. Las preferencias persistentes contienen solo geometría/disposición; los datos operativos siguen en memoria y los borradores XML requieren autorización.

La paridad con ATL Desktop se entrega después por bloques, según el orden aprobado; no está incluida ni se declara implementada en 0.4.0. GPM Portal/OPC UA quedan excluidos. Reiniciar o recargar requiere conservar XML y exportar capturas; no se debe iniciar otra instancia en el puerto ocupado.

Activación posterior con consentimiento explícito: se detuvo únicamente la instancia anterior y se inició 0.4.0 en `127.0.0.1:8765`. Health confirmó versión y contratos sin cambios; la página respondió HTTP 200 con assets 0.4.0. La comprobación visual integrada usó otro servidor efímero con UC simuladas: a 1366×768, editor de 519 px dentro de un workspace de 630 px y panel derecho de 420 px. Se detuvo ese servidor de pruebas al terminar.

## Regresión RemoteLog de UC (0.3.2)

Se observó una captura existente cuyo evento COMS STATUS 255.000000 (before factor) se había clasificado como información. La corrección reconoce los metadatos `parameter ... (ID=...) from ... (ID=...)` y aplica únicamente a Com Status el valor anterior al factor. Se verificaron además sobre snapshots HTTP existentes tres líneas reales: una pasó de info a error y dos de info a success, conservando exactamente el original. No se iniciaron/detuvieron listeners ni se ejecutaron comandos SSH durante estas comprobaciones.

Las regresiones cubren 255/128, prioridad before/after factor, otro parámetro con 255, contexto de dispositivos con espacios, paquetes fragmentados, alertas que sobreviven a OK y representación real en el navegador al filtrar/buscar después de desplazarse. El motor de captura, comandos Netcat, filtros y CSS permanecen sin cambios.

Resultado: **171 pruebas aprobadas (148 de backend y 23 de navegador)** y compilación Python correcta. Pylance verificó la sintaxis del clasificador. Permanece el aviso de deprecación Starlette/httpx del entorno existente.

## Regresiones de errores (0.3.1)

Se reprodujeron antes de corregir 14 fallos: errores SFTP sin JSON, timeouts ocultos en descubrimiento, ausencia de bloqueo de sesión, cierre XML dependiente de SSH, sourcemap ausente, reemplazo temporal Windows y mensajes de servicio engañosos. Los 14 aprobaron tras la corrección. Se añadió además el caso de timeout al leer Configurations, que debe devolver 504 y no un inventario vacío.

Los casos utilizan sesiones sintéticas, SFTP en memoria y respuestas HTTP simuladas. Se comprueba pertenencia al cerrar XML, bloqueo compartido durante descubrimiento, códigos/detalles de error y traceback registrado, Check deshabilitado para servicios con error, reintentos Windows limitados y conservación del inventario ante fallo persistente. El sourcemap probado procede del paquete oficial de Monaco, instalado con verificación SHA-512.

Resultado final: **165 pruebas aprobadas (143 de backend y 22 de navegador)**; `compileall` correcto. El instalador se repitió y reconoció los assets completos sin descargarlos otra vez. Persiste únicamente el aviso de deprecación Starlette/httpx del entorno existente.

## Ejecución de esta actualización

150 pruebas aprobadas en Windows; `python -m compileall -q app tests` sin errores. Pylance verificó la sintaxis de los módulos de documentos/API. Persiste un aviso de deprecación de Starlette/httpx en el entorno existente; no impide las pruebas.

La API se arrancó para comprobación en `127.0.0.1:18765`, sin ocupar el puerto normal del usuario. Las comprobaciones de UI utilizaron sesiones/direcciones sintéticas y respuestas simuladas: no se introdujeron credenciales reales ni se ejecutaron Start/Stop/Restart/Modbus/SFTP contra producción.

Se observó y corrigió una cancelación no manejada del resaltador de ocurrencias de Monaco al cambiar modelos: las ocurrencias automáticas de palabras quedan desactivadas; el resaltado de etiquetas coincidentes utiliza la capa propia. Se comprobó nuevamente cambio de documentos sin errores. También se ajustó el scroll de los diálogos para ventanas de poca altura.

Pendiente obligatorio antes de operar: verificar la huella por canal externo, contratos/versiones de scripts, opciones de Netcat y bind real, comportamiento Ctrl+C/exit-status, SFTP POSIX rename/chown/chmod/readback, tamaños/codificaciones reales y recuperación de respaldo en laboratorio autorizado.

## Corrección de compatibilidad y terminal (0.2.0)

- Se observó en el navegador HTML cacheado que aún declaraba el visor `pre` anterior y omitía el nuevo script de terminal. El HTML y los scripts/CSS propios ya no se cachean; las referencias de UI llevan versión.
- Se simuló `/api/health` de 0.1.0: después de 1,9 segundos solo se habían solicitado health/workspace/sessions, sin peticiones repetidas a RemoteLog. Abrir XML se bloqueó con instrucciones de reinicio, sin emitir una petición a la ruta incompatible.
- xterm se cargó por AMD junto a Monaco, sin colisión de módulos. Teclado real del navegador: `abc`, retroceso, flecha izquierda, Tab, Ctrl+C y Enter produjeron exactamente los códigos PTY esperados.
- Se verificó pegado con emoji en el límite de un paquete: 18.193 unidades UTF-16 se transmitieron completas en bloques de 8.191, 8.192 y 1.810, sin cortar el par sustituto.
- La salida binaria ANSI/UTF-8 fragmentada mostró `café` correctamente. El modo inspección impidió enviar teclas. Las pruebas FastAPI cubren salida binaria, `sendall`, resize, bloqueo por permiso y cierre del WebSocket al finalizar el canal remoto.
- Instalación de assets repetida correctamente, sin descargas nuevas cuando ya están presentes.
- Compatibilidad del WebSocket: xterm solicita `format=binary`; los clientes anteriores siguen recibiendo texto UTF-8 sin caracteres rotos entre paquetes. Las nueve pruebas de API aprobaron después de incorporar este caso adicional a la suite previamente validada.
- Servidor recién iniciado en puerto local de pruebas: health anunció 0.2.0 y `xml-remotelog-v1`; RemoteLog respondió 200 y XML con sesión inexistente respondió 400, no 404. Página, JS y CSS propios devolvieron `no-store`. En navegador nuevo se confirmó terminal inicializada y contrato compatible, sin conectar a ninguna UC.

## Workspace integrado (0.3.0)

Auditoría inicial: Monaco 0.52.2, xterm 5.5.0, explorador `loadFiles`, documentos por sesión y respaldo en la misma carpeta remota (`XML.atlweb-backup-*` más JSON). Se reutilizaron estos componentes. La base antes de modificar fue **125 pruebas aprobadas**.

Resultado completo: **150 pruebas aprobadas (129 de backend y 21 de navegador)**, un aviso de deprecación existente y `compileall` correcto. Las comprobaciones focalizadas posteriores cubren revisión/consentimiento/paginación y ciclo de vida PTY. Pylance verificó sintaxis Python; VS Code no informó errores en los JS/CSS modificados.

- Plegado mediante teclas reales Alt+0–8, XML sin sangría, anidación hasta nivel 9, varios `item`, comentarios/CDATA y XML incompleto. Los buffers permanecen idénticos al plegar. Se corrigió que Monaco plegara un padre al recibir la línea de un elemento no plegable de una sola línea.
- Búsqueda literal, regex, caso, palabra completa, cero coincidencias y regex inválidas. Ctrl+F/H/G y F3/Shift+F3 se probaron sobre controles nativos Monaco. Reemplazo individual/global en buffers y undo; una sesión de solo lectura impide reemplazos parciales.
- 252 coincidencias distribuidas entre documentos: solo 200 botones de resultados por página; anterior/siguiente alcanza todos los equipos y permite cambiar de página sin perder resultados.
- Dirty, undo/redo, regreso al original, documentos con igual nombre en equipos diferentes, cursor/scroll/plegado conservados entre pestañas/equipos, cierre cancelado y revisión de cambios pendientes en su sesión original.
- Revisión de solo lectura, contador de líneas sin doble contabilización de sustituciones, respaldo previsto igual al creado, foco inicial Cancelar, guardado confirmado, cancelación y contexto/buffer cambiado (incluso tras deshacer). Las pruebas previas cubren conflicto remoto, expiración, respaldo obligatorio y errores de escritura/readback.
- Arrastre real de divisores, ocultar/mostrar explorador y panel, maximizar/restaurar, dimensiones por sesión y ventana de 600 px sin desbordamiento horizontal. Una respuesta SFTP retrasada no cambia el árbol de otro equipo.
- PTYs simuladas por sesión, teclado real, UTF-8 binario fragmentado, inspección, salida durante ocultación, canal adicional y cierre solo de ese canal. No se creó una conexión SSH al abrir paneles. Se espera a la inicialización pública de xterm antes de disponer una instancia recién creada, corrigiendo una carrera de viewport sin modificar el código del proveedor.
- XML en memoria por defecto, autorización explícita de borradores, revocación/purga sin perder buffers y protección frente a otro buffer limpio con la misma clave de recuperación.
- Servidor local de comprobación en 18765: versión 0.3.0, contrato de workspace presente y HTML/workspace.js con `no-store`. No se modificaron los motores SSH/SFTP ni los contratos industriales.

Para repetir:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest -q
```

Las pruebas de navegador sirven los assets en un puerto efímero local y sustituyen API/WebSocket **antes** de cargar la UI, sin consultar inventario ni credenciales reales. No se realizaron operaciones en UC físicas.

Limitaciones: plegado independiente requiere varias líneas; regex usa semántica JavaScript; el árbol avisa a 64 niveles; historial/canales de terminal no se restauran tras recargar el navegador; no hay módulo de transferencias gestionadas ni bloqueo distribuido SFTP. La recuperación local tiene una clave por equipo/huella/usuario/ruta: dos buffers modificados del mismo destino comparten esa copia; usa copia local para conservar variantes separadas. Continúan pendientes firmware, VPN y carga industrial real.
