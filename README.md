# ATLWeb — Engineering Operations

**ATLWeb 0.4.0 para desarrollo local**. Proyecto web independiente (todavía no utiliza código de ATL Desktop). Interfaz oscura, tipografía discreta y acento verde; conexión SSH directa sin exigir planta.

> **IMPORTANTE:** No es una versión certificada para producción industrial ni para desplegar directamente en un servidor empresarial. Lee [SEGURIDAD.md](docs/SEGURIDAD.md) antes de usarla.

## 1. Requisitos (Windows 11)

- Python **3.11 o superior** instalado y accesible desde `py -3`.
- Visual Studio Code y extensión **Python** de Microsoft.
- Chrome o Edge actualizado.
- VPN empresarial activa **para acceder a UC remotas**.
- Acceso inicial a PyPI para instalar dependencias (incluyendo lxml) y al registro npm para descargar Monaco Editor 0.52.2, xterm 5.5.0 y addon-fit 0.10.0. Los paquetes declarados en `package.json` se sirven localmente; no se necesitan Node.js, React ni un CDN durante las operaciones.

## 2. Abrirlo en VS Code

1. Descomprime `ATLWeb.zip`.
2. Abre la carpeta **ATLWeb** en VS Code: `Archivo → Abrir carpeta`.
3. Abre `Terminal → Nuevo terminal` (PowerShell).
4. Ejecuta los siguientes comandos **en la raíz del proyecto**:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\preparar-editor.ps1
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

5. Abre **http://127.0.0.1:8765**. La terminal deberá permanecer abierta mientras uses ATLWeb.
6. Detén el servidor con **Ctrl+C**.

No inicies una segunda instancia en 8765: `WinError 10048` indica que el puerto ya está ocupado. Antes de reiniciar o recargar, conserva los XML modificados y exporta las capturas necesarias; no cierres procesos ajenos.

**Alternativa con GPM Portal:** haz doble clic en `iniciar-atlweb.bat` o ejecuta `.\iniciar-atlweb.ps1`. Ambos preparan dependencias y Monaco y delegan el arranque en `start_atlweb.py`, que solicita la API Key con entrada oculta. Después de arrancar, abre el navegador en **http://127.0.0.1:8765**. El comando Uvicorn anterior sigue disponible para usar ATLWeb sin configurar Portal.

**Depuración:** la configuración `.vscode/launch.json` incluye `ATLWeb FastAPI` (requiere la extensión Python / debugpy). VS Code puede iniciar el proceso con F5.

### GPM Portal (integración de solo lectura)

La sección **GPM Portal** consulta plantas y dataloggers sin sustituir el catálogo
local. Permite configurar accesos confirmados, comprobar ICMP/TCP e importar o
vincular equipos con revisión. El Swagger facilitado no documenta IP VPN, IP
local ni puerto SSH: no se inventan ni se obtienen mediante scraping.
Para arrancar con una clave sin pegarla en comandos ni archivos, ejecuta en una
**terminal interactiva de PowerShell**:

```powershell
Set-Location 'C:\Users\JUAPAL\Downloads\ATLWeb\ATLWeb'
.\.venv\Scripts\python.exe .\start_atlweb.py
```

El lanzador está en
`C:\Users\JUAPAL\Downloads\ATLWeb\ATLWeb\start_atlweb.py`, junto a `app`.
La terminal preguntará:

```text
Pega tu API Key de GPM Portal y pulsa Enter (entrada oculta):
```

**Ejecuta el comando. Cuando la terminal solicite la API Key, pega únicamente
su valor y pulsa Enter. No verás caracteres. No cambies nombres de variables
ni pegues la clave en archivos.**

La clave se introduce **en esa pregunta de la terminal**, no en el código ni en
el navegador. No sustituyas el nombre `GPM_PORTAL_API_KEY`: el lanzador establece
esa variable solo en el entorno de su proceso Python. Siempre solicita una clave
nueva y rechaza entradas vacías. Si no puede garantizar entrada oculta, cancela
sin continuar con entrada visible; usa la terminal integrada, no el panel Salida
de VS Code ni una tubería. Ctrl+C cancela o detiene el servidor.

El servidor usa **127.0.0.1:8765**, un proceso y sin recarga automática. Respeta
`GPM_PORTAL_URL` si contiene un origen HTTPS válido y conserva la validación de
concurrencia. No cierra otros procesos si el puerto está ocupado.

Después abre **http://127.0.0.1:8765** y prueba
**GPM Portal → Probar acceso a Portal**.
«Backend configurado» solo indica configuración y clave no vacía, no aceptación
de credenciales por Portal.

Si Portal devuelve HTTP 200 con `code: "FAILURE"` y `errors.error: "No Plants"`,
ATLWeb muestra el error funcional, sin sustituir el catálogo ni su fecha por una
consulta exitosa. **El 502 local es una decisión de ATLWeb ante una respuesta no
utilizable; no es el HTTP que devolvió Portal.** No se ha confirmado la causa de
«No Plants»: el lanzador no puede resolverlo; habrá que revisar la cuenta, sus
asignaciones o el servicio. Este patch tampoco obtiene direcciones VPN.

Consulta [configuración, contrato verificado, pruebas y límites](docs/GPM_PORTAL.md).

## 3. Primer uso (sin planta obligatoria)

1. Introduce **Host/IP**, puerto SSH (22 por defecto), usuario y contraseña.
2. ATLWeb consulta la huella SHA256 del servidor SSH. **Comprueba dicha huella por un canal de confianza diferente** antes de aprobarla. No basta con compararla consigo misma en la pantalla.
3. Conecta y entra directamente al área de trabajo del equipo. La edición queda habilitada al autenticar, como pediste.
4. Si lo deseas, marca **Guardar equipo**. Solo se guarda IP, usuario, puerto y metadatos; jamás la contraseña.
5. Dentro de la sesión puedes usar: **Servicios, Archivos SFTP, Editor XML, Terminal, Modbus y Túneles**.

**Mis equipos** es opcional. Puedes añadir una planta y clasificar equipos más tarde en **Organizar plantas y equipos**.

### Workspace compacto (0.4.0)

- Una cabecera de 44 px reúne equipo, conexión, edición, actualización y desconexión. El desplegable junto al equipo contiene usuario, puerto y ruta. Los indicadores SSH/SFTP describen la sesión y la última operación, no certifican conectividad continua.
- La barra lateral global abre conexiones, equipos guardados y organización. **Volver a sesiones** regresa sin conectar otra vez.
- Cinco pestañas centrales: **Servicios, Archivos, Editor XML, Modbus y Túneles**. Archivos reutiliza el explorador SFTP; no crea otro árbol.
- **Terminal, RemoteLog y Logs** abren el panel auxiliar derecho, cerrado por defecto. Cuando está abierto se usan sus propias pestañas, sin duplicar los accesos centrales.
- Arrastra el divisor para ajustar anchura. También admite flechas de teclado. **Panel → ··· → Mover panel abajo / Panel derecho** cambia su ubicación sin recrear xterm, WebSocket ni modelos XML. El mismo menú permite limitar la anchura al 40/55/70%; se reservan 320 px centrales cuando hay espacio.
- **×** oculta; el botón de maximizar alterna maximizar/restaurar. Ocultar o mover no equivale a Stop Listening ni a cerrar el canal. Mostrar una terminal cerrada no la reconecta: usa **Abrir terminal** explícitamente.
- El explorador se oculta automáticamente si falta anchura central; en ventanas pequeñas el panel derecho se superpone. El editor tiene altura flexible, estado XML y posición del cursor en el pie.
- Cada UC conserva en memoria su selección de servicio, filtros, formularios, resultados/tramas/monitoreo Modbus, destino de túneles, terminal y selección/pausa de logs. RemoteLog y Logs tienen filtros y pausas separados. Las respuestas pendientes y confirmaciones mantienen su destino original.
- Solo las preferencias visuales se guardan automáticamente en el navegador. XML, resultados, filtros y formularios operativos no se persisten por esta función. Los borradores XML siguen requiriendo consentimiento explícito.

Cambiar de UC o abrir conexiones no detiene su monitoreo Modbus: **Detener** actúa sobre la UC seleccionada; desconectarla detiene su temporizador. Recargar/cerrar el navegador pierde ese estado de frontend y sus PTYs, aunque las capturas RemoteLog del backend pueden continuar. La pausa conserva en memoria una instantánea del buffer limitado; no recupera eventos descartados antes de pausar.

## 4. Módulos incluidos

| Función | Disponible en esta entrega | Límites / validación pendiente |
|---|---|---|
| Conexión rápida | Sí. Host, puerto, usuario y contraseña; huella SHA256 fijada durante el intento | Requiere pruebas con UC físicas |
| Organización | Guardado JSON, plantas opcionales, asignación de equipos | Sin SQL ni sincronización multiusuario |
| Sesiones simultáneas | Sesiones SSH separadas, pestañas por equipo | Modelo local: no autenticación de ingenieros |
| SSH/terminal | xterm local, teclado directo, pegado, ANSI, UTF-8 incremental y ajuste de tamaño por WebSocket/PTY | Validación física con versiones de firmware pendiente; solo inspección bloquea entrada |
| SFTP | Listar, navegar, abrir texto, descargar, subir nuevo archivo, renombrar y eliminar archivos con revisión | Subida limitada a 16 MiB; no transferencias resumibles |
| Editor XML | Monaco local, pestañas por sesión, sintaxis, plegado, búsqueda/reemplazo, marcadores, diff, borradores y guardado revisado con readback | 4 MiB/documento, 32 documentos/backend; XML válido no certifica la configuración industrial |
| Servicios industriales | Detecta scripts de los siete servicios; inventario `/Configurations`; Check, Start, Stop, Enable/Disable y Restart controlado | No se ha verificado contra scripts reales de los siete servicios |
| RemoteLog | Listeners SSH/PTY independientes, Stop Listening, pausa, filtros, búsqueda, exportación y alertas agrupadas | Bind requiere evidencia de ss/netstat y PID; sin código de salida se conserva estado Uncertain |
| Restart | Stop → `ps` → espera >=30 s → `ps` → Start → Check | **Aborta si quedan PIDs**; SIGTERM dirigida no implementada |
| Túneles SSH | Redirección TCP local en el backend hacia destinos desde la UC | Inter-UC gestionado como nueva conexión guiada pendiente; no se expone localhost del navegador |
| Modbus | TCP y RTU over TCP, FC01/02/03/04; escritura FC05/06/16 con doble confirmación; tipos de datos 16/32/64 y FLOAT | No lectura en bloques optimizada, ni toda la profundidad de Modbus Poll |
| Gráfica y exportación | Monitoreo cada 2 s, gráfica y CSV/XLSX; valores en memoria | Polling configurable, calidad avanzada y mapas de 5000 señales pendientes |
| Actualización corporativa | Código estructurado para GitHub privado | CI/CD, SSO, HTTPS y despliegue central pendientes |

### Servicios detectados

- `/home/MoxaApp/MoxaAppControl.sh`
- `/home/SmartBridge2/SmartBridge2Control.sh`
- `/home/PPCGpm/PPCGpmControl.sh`
- `/home/RTUDelivery/RTUDeliveryControl.sh` (alternativa `/home/SmartBridge2/RTUDeliveryControl.sh`)
- `/home/RTUSMB2/RTUSmartBridge2Control.sh`
- `/home/PPCSmartDispatcher/PPCSmartDispatcherControl.sh`
- `/home/RTUSmartBridgeConsolidate/RTUSmartBridgeConsolidateControl.sh`

Solo muestra configuraciones cuyo nombre sea apto para el contrato del script, con extensión exactamente `.xml`. La detección es pasiva; no instala ni crea scripts.

### Estados y acciones

- El estado `Running`, `Stopped`, `Error` o `Unknown` procede de `check all`. `Enabled`/`Disabled` describe arranque automático, no ejecución.
- Cada fila tiene **Start, Stop, RL y Más**. En **Más** están Check, Restart y enable/disable. Los resultados se verifican con `check all`.
- Se muestra `Unconfirmed` si el comando salió con error o la consulta posterior no verifica el estado esperado.
- Restart es una tarea asíncrona con comprobación de procesos exactos, espera mínima monotónica de 30 segundos y abandono seguro cuando no se confirma la parada; no ejecuta `killall`.
- RemoteLog solo se considera **Available** si el XML remoto contiene un endpoint IPv4 y puerto admisibles. La dirección se usa en el **MOXA remoto**, no en el PC del usuario. Abrir escucha no arranca el servicio.

### Seguridad XML

La escritura remota valida sintaxis y codificación, compara la versión original con el remoto y presenta un diff antes de confirmar. Una revisión de un solo uso, ligada al buffer, expira a los 5 minutos. El guardado crea un respaldo exclusivo de los bytes originales y metadatos verificados, escribe a un temporal exclusivo, conserva propietario/grupo/permisos, utiliza `posix_rename` y verifica los bytes instalados y SHA-256. Si algo falla no se usa sobrescritura insegura. Guardar no inicia ni reinicia servicios.

Se conservan la codificación declarada, BOM y CRLF/LF; una codificación no reversible se rechaza. Los saltos mixtos se conservan sin editar; Monaco los normaliza al editar y esto se avisa en el editor y la revisión. La copia local conserva la codificación/BOM y puede exportar un XML todavía inválido. No se admiten DTD ni entidades externas. **Más → Validar con XSD** permite un esquema autocontenido, sin referencias externas; formatear no modifica documentos con `xml:space="preserve"`.

En un conflicto se comparan original/local/remoto. Adoptar el remoto como base conserva el buffer local y no escribe: después exige otra revisión y confirmación. **Más → Recuperar respaldo** carga la versión al buffer, verifica contexto/hash y tampoco restaura directamente en la UC.

Por defecto, los buffers modificados existen **solo en memoria**. **Más → Borradores locales → Autorizar recuperación local** pide consentimiento explícito antes de almacenar XML sin cifrar en este perfil, separado por equipo, huella, usuario y ruta. No se almacenan contraseñas SSH. Desactivar y eliminar borradores purga estas copias sin descartar los buffers abiertos. Los borradores antiguos no se leen sin autorización ni se eliminan al habilitar la política; autoriza y reabre el XML para recuperar uno. Si hay una copia anterior no recuperada, se conserva y se avisa antes de reemplazarla; el buffer actual permanece en memoria. Tras recargar se recuperan sesiones/documentos del backend y, solo con autorización, se ofrece recuperar un borrador; XML y borradores pueden contener secretos propios de la configuración.

### RemoteLog y diagnóstico

RemoteLog relee el XML guardado mediante SFTP antes de iniciar; nunca usa el buffer sin guardar. Comprueba soporte Netcat `-l`, `-s`, `-p`; cada listener tiene su propio canal con PTY, PID, endpoint, parser, buffer y cancelación. Se impiden duplicados por destino SSH real y endpoint, incluso entre sesiones.

**Stop Listening** envía Ctrl+C, espera de forma acotada y cierra únicamente su canal. Un código de salida recibido confirma terminación; canal cerrado sin código (`-1`) **no** la confirma. `Uncertain` conserva la reserva: inspecciona la UC en laboratorio y no reinicies el backend para liberar reservas sin comprobar antes el proceso remoto. Un listener puede permanecer `Starting` si Netcat está activo pero ss/netstat no permite verificar su bind.

Ocultar o cambiar el panel auxiliar mantiene la captura; **Stop Listening** es la parada explícita. Recargar/cerrar el navegador o perder su conexión **no detiene la captura del backend**; se conserva hasta Stop Listening, desconexión SSH, cierre del backend o límite de 2 horas. No requiere la terminal interactiva y no modifica servicios/XML.

El parser incremental reconstruye UTF-8, CR/LF y ANSI; conserva el texto original y aplica prioridad ERROR → WARNING → SUCCESS → INFO, incluyendo Com Status antes del factor. Los bytes UTF-8 inválidos se representan con el carácter de reemplazo. Filtros/pausa/clear afectan solo la presentación; las alertas no se resuelven por un OK posterior.

Límites por listener: 5.000 eventos, 2 MiB de texto y 2 MiB de eventos, líneas de 65.536 caracteres y 500 alertas agrupadas. Los segmentos excesivos se marcan incompletos, sin generar alertas definitivas. La API entrega hasta 300 eventos/consulta y la vista virtualiza filas. Máximo 16 capturas (incluidas finalizadas): exporta y usa **Liberar captura** para eliminar una finalizada; los buffers son circulares, no archivos de auditoría completos.

Las respuestas de Check y acciones de servicio usan el mismo parser y aparecen en **Logs**, separadas de las capturas de **RemoteLog**. SmartBridge2 conserva `/home/SmartBridge2/SmartBridge2Control.sh` y sus configuraciones propias; no se sustituye por MoxaApp ni se cambia su contrato industrial.

### Modbus

- Modbus TCP: trama MBAP. RTU over TCP: PDU RTU y CRC16, sin MBAP.
- Para lectura usa FC01, FC02, FC03, FC04. Las escrituras FC05, FC06 y FC16 necesitan marcar **Habilitar escrituras** y confirmar el diálogo específico. Las escrituras no se reintentan.
- El direccionamiento es **offset base 0**. Los tipos incluyen UINT/INT 16/32/64, FLOAT32/64, HEX y STRING; valores de 64 bits que exceden el entero seguro JS se transmiten como texto decimal.
- Las gráficas y valores existen solo durante la sesión; el usuario puede exportar CSV/XLSX.
- Para consultar por túnel, la redirección `127.0.0.1:puerto` pertenece a **la máquina donde está ejecutándose FastAPI**. Durante desarrollo local coincide con tu PC.

## 5. Pruebas

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest -q
```

El conjunto cubre catálogo, nombres, parsing de Check (incluyendo `enable active` en una sola línea), RemoteLog, JSON, Modbus TCP/RTU con sockets simulados, CRC, decodificación, rutas de API y confirmaciones de escritura.

**Resultado de 0.4.0 en Windows:** 186 pruebas aprobadas (148 backend + 38 navegador), conservando las 171 del baseline previo. Se verificaron ventanas 1920×1080, 1600×900, 1366×768, 1024×700 y 600×600, además de zoom CSS 125%, sin desbordamiento horizontal ni pie fuera de pantalla. Las pruebas cubren cambio derecha/abajo y tamaño PTY sin reconexión, undo XML, navegación global, filtros/pausa por UC y modo, respuestas Modbus/SFTP/túneles retrasadas y confirmaciones de servicio/escritura ligadas al destino original. Se conservan las regresiones de parser RemoteLog, guardado seguro, Netcat y protocolos industriales. `compileall` correcto; permanece un aviso de deprecación Starlette/httpx. Todas las UC/API/PTY de estas pruebas son simuladas: no se ejecutaron operaciones en producción.

## 6. Archivos relevantes

```text
ATLWeb/
├── app/
│   ├── main.py             # REST API, WebSockets, flujo de servicios, túneles
│   ├── catalog.py          # Catálogo de 7 servicios, validación y Check/RemoteLog
│   ├── ssh.py              # SSH, SFTP, pin de huella y sesiones
│   ├── documents.py        # XML, revisión, respaldo y guardado seguro
│   ├── logs.py             # Parser incremental y buffers de diagnóstico
│   ├── remotelog.py        # Listeners SSH/PTY independientes
│   ├── modbus.py           # Modbus TCP y RTU sobre TCP
│   ├── store.py            # Datos locales JSON con reemplazo atómico
│   └── static/
│       ├── index.html      # UI de conexión rápida y área operativa
│       ├── styles.css      # Tema oscuro y verde suave
│       ├── app.js          # Interacciones y WebSockets del navegador
│       ├── engineering.js  # Monaco, documentos y visor de diagnóstico
│       ├── workspace.js    # Paneles redimensionables y estado por equipo
│       ├── terminal.js     # xterm y teclado directo asociado a la sesión
│       └── leaf.svg
├── data/workspace.json     # Inventario no sensible
├── tests/                  # Pruebas automatizadas
├── docs/
├── .vscode/
├── requirements.txt
└── iniciar-atlweb.bat
```

## 7. Visión siguiente

Orden acordado: primero este rediseño conservando los módulos existentes; después, paridad con ATL Desktop por bloques auditados y verificados. Se identificó la fuente facilitada de View Console, pero **no se han migrado aún** Analyzer, transferencias gestionadas, perfiles/scanner Modbus ni las demás ampliaciones Desktop. GPM Portal y OPC UA siguen excluidos; no se añadieron botones Journal/Debug sin contratos implementados.

1. Validar Monaco y xterm con configuraciones y sesiones representativas de más firmwares industriales.
2. Agregar autorización corporativa, sesiones de ingeniero, control de concurrencia por UC, acceso restrictivo a redes/destinos y HTTPS.
3. Pruebas industriales de servicios y Netcat, test de compatibilidad SFTP `posix_rename`, logs y alerta estructurada.
4. Túneles Inter-UC con sesiones hijas y dependencias; mapas Modbus extensos, funciones y diagnósticos avanzados.
5. Migración gradual de JSON a PostgreSQL conservando API y modelos, GitHub privado y pipeline de despliegue.

**Cambio respecto a la arquitectura propuesta originalmente:** esta versión lista para probar utiliza **HTML/CSS/JavaScript sin build** en lugar de React/TypeScript. Es una decisión temporal explícita para permitir iniciar ATLWeb con Python y un solo comando. El backend FastAPI es independiente del frontend.

## 8. Archivos de esta actualización

- Nuevos: `app/documents.py` (XML seguro), `app/logs.py` (parser), `app/remotelog.py` (listeners), `app/static/engineering.js` (editor y diagnóstico), `preparar-editor.ps1` y las pruebas `tests/test_engineering.py`, `tests/test_logs.py`.
- Modificados: `app/main.py`, `app/ssh.py`, `app/catalog.py`, `app/static/app.js`, `app/static/index.html`, `app/static/styles.css`, `requirements.txt`, ambos iniciadores y la documentación README/VALIDACION/SEGURIDAD.
- Dependencias: lxml para XML/XSD; Monaco 0.52.2, xterm 5.5.0 y addon-fit 0.10.0 bajo `app/static/vendor`, con licencias. `package.json` fija las versiones y `preparar-editor.ps1` descarga/verifica los paquetes sin exigir Node.js. Se instalaron pytest/httpx del manifiesto de desarrollo para ejecutar las pruebas.
- Respaldo previo: se creó un ZIP del código, pruebas y documentación fuera del proyecto en la carpeta de esta sesión de Copilot. No incluye inventario ni credenciales.

## 9. 404 después de actualizar y escritura directa en terminal

Si `/api/sftp/list` funciona pero `/api/xml/open` o `/api/remotelog` devuelve 404, el servidor que responde no tiene las rutas nuevas: suele ser Uvicorn todavía ejecutando el código anterior o una copia diferente del proyecto. Python no recarga sus módulos automáticamente en el arranque normal. El frontend verifica el contrato de `/api/health`; con una API antigua avisa y suspende las consultas incompatibles en lugar de repetir 404.

Antes de reiniciar, conserva los cambios locales y revisa operaciones en curso. **Ctrl+C en la consola donde ejecutaste Uvicorn**, no en la terminal SSH del navegador: reiniciar el backend cierra las conexiones/listeners.

```powershell
Set-Location 'C:\Users\JUAPAL\Downloads\ATLWeb\ATLWeb'
.\iniciar-atlweb.ps1
```

Abre `http://127.0.0.1:8765` y pulsa **Ctrl+F5** para eliminar el HTML antiguo que el navegador ya hubiera cacheado. `/api/health` debe mostrar versión **0.3.2**, contrato **xml-remotelog-v1** y `workspace_contract: xml-workspace-v1`. La página y los scripts/CSS propios ahora utilizan `Cache-Control: no-store`; sus URLs también identifican la versión para evitar mezclas.

En **Terminal**, haz clic dentro del área oscura y escribe directamente. Enter, Tab, flechas, retroceso y Ctrl+C llegan a la PTY; el campo inferior sigue siendo opcional. No se hace eco local inventado: lo mostrado procede del servidor SSH. El pegado se divide sin perder caracteres UTF-16 en el cliente y el backend usa `sendall`; la salida UTF-8/ANSI llega como bytes a xterm. Solo inspección bloquea la entrada tanto en cliente como en servidor.

El cliente nuevo solicita explícitamente `?format=binary` en el WebSocket. Los clientes anteriores conservan el protocolo de texto, ahora con decodificación UTF-8 incremental. Esta compatibilidad se verificó volviendo a ejecutar las nueve pruebas de API después de la validación completa anterior.

## Clasificación del formato RemoteLog de UC (0.3.2)

Se reconoce también el formato `parameter COMS STATUS () (ID=2) from UC TEST (ID=247) ... 255.000000 (before factor) - 0.000000 (after factor)`. Para Com Status se utiliza el valor **before factor**: 255/128 indican error, 0 indica éxito y otros valores numéricos indican advertencia. No se colorea un 255 de otros parámetros como error de comunicaciones.

Los nombres de dispositivo/parámetro de estas líneas se conservan para búsqueda y alertas agrupadas; un OK posterior no elimina alertas anteriores. El texto original, captura SSH/Netcat, Stop Listening, filtros y diseño no cambian. Las capturas ya clasificadas por un backend anterior no se reclasifican automáticamente; exporta su texto antes de reiniciar.

## Errores SFTP y detección de servicios (0.3.1)

- Descubrimiento y exploración utilizan el mismo bloqueo por sesión: no leen simultáneamente el canal SFTP compartido.
- Un timeout devuelve HTTP 504 con instrucciones de reconexión; canal interrumpido devuelve 502, ruta inexistente 404 y permiso denegado 403. El diagnóstico conserva el traceback en el servidor. No se reintentan automáticamente escrituras remotas.
- El detector revisa los siete servicios del catálogo, no solo SmartBridge2. Una carpeta existente no basta: debe existir su script de control en la ruta catalogada. No se buscan ni ejecutan scripts arbitrarios.
- Los errores al inspeccionar scripts o leer configuraciones se muestran en el servicio correspondiente; no se presentan como «Sin configuraciones» ni permiten Check automático. Un timeout invalida la detección, en lugar de devolver un inventario vacío como éxito.
- Cerrar un documento propio no requiere transporte SSH activo; se conserva la comprobación de pertenencia y la confirmación de cambios pendientes. Validar/guardar remotamente mantiene sus controles de sesión.
- El instalador de assets incluye los sourcemaps oficiales de Monaco y repara instalaciones incompletas. Ejecuta `.\preparar-editor.ps1` si actualizas otra copia existente.
- Un bloqueo temporal de archivos Windows al reemplazar el inventario admite hasta cuatro reintentos breves. Si persiste, la operación falla explícitamente y el archivo anterior permanece intacto.

Estos cambios no corrigen caídas reales de VPN, permisos del equipo ni scripts ausentes. Antes de activar el nuevo backend, conserva los buffers y revisa operaciones en curso; después reinicia Uvicorn, recarga con Ctrl+F5 y reconecta SSH.

## 10. Workspace XML integrado (0.3.0)

- **Explorador izquierdo:** es el mismo componente SFTP, ahora permanente por equipo y con carpetas expandibles cargadas bajo demanda. Una respuesta tardía de una UC nunca cambia el árbol de otra. Archivos SFTP/Explorador vuelve a mostrarlo; × lo oculta. La raíz se cambia con el campo de ruta; el árbol avisa al alcanzar 64 niveles.
- **Divisores:** arrastra el margen vertical para ajustar anchura y el horizontal para ajustar altura del panel inferior. También admiten flechas con foco de teclado. Las medidas se limitan al espacio disponible al redimensionar la ventana; solo anchura, altura y visibilidad del explorador se guardan como preferencias visuales.
- **Panel inferior:** Terminal, Logs y RemoteLog abren las vistas existentes sin reemplazar el editor central. Ocultar/maximizar/restaurar no cierra canales, borra historial ni modifica XML. Logs muestra los diagnósticos de Check/acciones; RemoteLog muestra capturas. No hay un módulo de transferencias gestionadas; las operaciones SFTP existentes siguen en el explorador.
- **Terminales:** cada workspace conserva su xterm y PTY, incluso al seleccionar otro equipo. ＋ abre un canal adicional mediante el WebSocket de la sesión SSH existente. Cerrar canal/Reconectar pide confirmación; puede terminar procesos ligados a esa PTY, pero no desconecta SSH/SFTP ni los listeners independientes. Recargar/cerrar el navegador sí cierra sus WebSockets de terminal; el historial xterm no persiste entre recargas.
- **Plegado estructural:** un escáner empareja etiquetas por profundidad, ignorando el contenido de comentarios, CDATA, instrucciones y declaraciones. Reconoce etiquetas multilínea y atributos entre comillas; no depende de la sangría. Un XML incompleto conserva el buffer y no produce nodos ficticios dentro de comentarios abiertos. Comentarios/CDATA multilínea pueden plegarse en el margen. Nodos de una sola línea no generan controles independientes.

| Atajo (editor enfocado) | Acción |
|---|---|
| Alt+1 … Alt+8 | Expandir primero y contraer los elementos plegables de esa profundidad |
| Alt+3 | Contraer `item` bajo secciones de `Configuration`, conservando encabezados |
| Alt+0 | Expandir todo |
| Ctrl+F / Ctrl+H | Buscar / reemplazar del propio Monaco, con contador, regex, caso y palabra completa |
| F3 / Shift+F3 | Coincidencia siguiente / anterior |
| Ctrl+Shift+F | Buscar en todos los XML abiertos, mostrando equipo y ruta |
| Ctrl+G | Ir a línea |
| Ctrl+S | Validar y revisar Guardar con respaldo |
| Esc | Cerrar la búsqueda o cancelar una revisión |

El menú **Plegado** incluye todo/expandir/niveles 1–5 sin llenar la barra de botones. Los atajos Alt solo se capturan en el editor, no en la terminal ni fuera del workspace.

La búsqueda entre documentos admite texto, regex JavaScript, caso y palabra completa, cuenta todas las coincidencias y pagina resultados de 200 en 200 para acotar el DOM. Siguiente/anterior recorren todas las coincidencias, también en otros equipos y fuera de la página actual. Reemplazar todas procesa todas las coincidencias, no solo las 200 visibles; precomprueba permiso de edición de los equipos afectados. Ningún reemplazo guarda remotamente y cada documento conserva undo/redo.

Las pestañas se marcan **●** y **Modificado** comparando el buffer con la base original; deshacer hasta la base elimina el indicador. Cambiar de documento/equipo/vista conserva buffers, documento activo, cursor, scroll y plegado. Cerrar un documento modificado o desconectar mantiene la revisión de cambios pendientes.

**Comparar** muestra original/local de solo lectura sin escribir ni afirmar que el remoto esté actualizado. **Guardar con respaldo** valida, relee el remoto y presenta equipo/IP/planta/sesión/servicio/ruta, respaldo previsto y un resumen real de `difflib.SequenceMatcher`: sustituciones cuentan como modificadas, y solo sus sobrantes como añadidas/eliminadas. Los bloques son grupos de cambios de texto contiguos, no una estimación de nodos industriales. El Diff Monaco muestra las líneas y valores antes/después. Cancelar tiene el foco inicial; Volver a editar conserva el buffer. Un cambio de documento, versión del buffer, sesión o permiso invalida la confirmación.

Se mantienen las protecciones SFTP anteriores. El nombre del respaldo se determina en la revisión y se utiliza al guardar; no se crea ni escribe durante la comparación. La verificación con equipos físicos y el bloqueo distribuido entre escritores externos siguen pendientes.
