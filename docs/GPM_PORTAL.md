# GPM Portal (solo lectura)

## Arquitectura

Se conserva FastAPI, JavaScript sin framework, el tema existente y el inventario
JSON. No se agregan dependencias.

- `app/gpm.py`: cliente HTTPS, validación del contrato, caché en memoria,
  revisiones de importación/vinculación y comprobaciones ICMP/TCP.
- `app/gpm_routes.py`: API local `/api/gpm`; protegida por el guard localhost
  existente. No recibe hosts ni puertos en la operación de comprobación.
- `app/store.py`: confirmación atómica de una revisión contra la versión del
  inventario. Los datos anteriores y claves desconocidas se conservan.
- `app/static/gpm.js`: sección independiente accesible desde Mis equipos y la
  navegación global. Reutiliza el formulario SSH y su verificación de huella.
- `start_atlweb.py`: entrada oculta de la clave y arranque local de Uvicorn.
  `iniciar-atlweb.ps1` e `iniciar-atlweb.bat` lo reutilizan tras preparar el entorno.
- `app/main.py`: registro del router, cierre del pool de comprobaciones y política
  sin caché para el nuevo JavaScript.
- `app/static/index.html`, `app/static/app.js`, `app/static/styles.css`: accesos de
  navegación, sección Portal y retorno a las vistas existentes.
- `tests/test_gpm.py`, `tests/test_start_atlweb.py`, `tests/test_workspace.py`:
  casos backend, lanzador y navegador.
- `README.md` y este documento: configuración, uso y limitaciones.

## Contrato contrastado

Referencia: `ApiKey.yaml`, Swagger 2.0 facilitado por el usuario. El acceso desde
la herramienta de consulta fue bloqueado porque el dominio resuelve a una IP
privada. **No se ha hecho una consulta autenticada real a Portal.**

| Operación HTTP documentada | Parámetros / respuesta |
|---|---|
| `GET /external/plant/getPlants` | Sin filtros ni paginación documentados. Objeto `plantPlus`: `plants[]`, con `PlantId` y `PlantName` (`arrayPlus`). |
| `GET /external/plant/getAllDataloggers` | Query `facilityId` (entero). Array `dataloggers`, con `facilityId`, `iddl`, `name`, `type`, `description`, `db`, `timezone`, `cards`. |
| `GET /external/datalogger/get` | Query `iddl` (entero). Array del mismo esquema `dataloggers`. Documentada, **no invocada**: no añade campos de red y evitar llamadas por cada datalogger. |

Autenticación: `Security_GPM_Portal`, tipo `apiKey`, **query `apikey`**. No es
Bearer ni `X-API-Key`. `getAllDatalogger` es un operationId, no una ruta.
El fragmento `#/Plant/getPlants` de Swagger tampoco es una ruta HTTP.

El YAML no declara `host`/`basePath`: las rutas se resuelven desde el origen
HTTPS del portal de referencia, configurable por entorno. No se usan HTTP,
redirecciones, scraping ni cookies del navegador. Se validan los certificados.

Los esquemas `dataloggers` y `cardsData` **no documentan IP VPN, IP local ni
puerto SSH**. La interfaz los marca como no documentados; no se extraen de
`description`, `db`, IDs ni campos desconocidos. No se puede afirmar que la API
real no tenga otra operación de red; esa operación sigue pendiente de contrato.
Tampoco se inventan parámetros de paginación.

Se distinguen 401, 403, 404, 429, fallos HTTP, JSON inválido y errores de red.
Se admiten hasta tres intentos solo de lectura ante fallos transitorios, con
timeout de 8 segundos por intento y espera breve acotada. Los resultados se
validan completos antes de sustituir la caché; nunca se aceptan lotes parciales.
Se rechazan respuestas superiores a 4 MiB explícitamente.

También se detecta `code: "FAILURE"` en JSON, aunque Portal devuelva HTTP 200 y
aunque el cuerpo contenga además `plants`. Se comprueba antes del esquema de
catálogo y no se reintenta como un error transitorio.

Para `errors.error: "No Plants"` se muestra:

> Portal devolvió "No Plants": no entregó un catálogo de plantas. Comprueba el
> usuario asociado a la API Key y su acceso a plantas.

Este cuerpo real fue facilitado por el usuario; **su causa no está confirmada**.
No demuestra por sí solo ausencia de plantas ni denegación de permisos. Otros
errores funcionales, incluso con estructuras inesperadas en `errors`, producen
un mensaje fijo sin volcar datos externos. ATLWeb responde **502 local** porque
no recibió un catálogo utilizable: esto no atribuye HTTP 502 al servidor Portal,
que en el caso observado respondió HTTP 200.

Un error funcional conserva la caché y la fecha anterior; no se interpreta como
catálogo vacío ni devuelve `ok` desde `/api/gpm/access`. `/api/gpm/status` nunca
devuelve la clave. Su indicador `configured` solo verifica configuración y una
clave no vacía, no aceptación de credenciales. La fecha es la última consulta de
plantas completada correctamente, no una prueba continua de acceso.

## Configuración sin secretos en archivos

En una terminal **interactiva** de PowerShell:

```powershell
Set-Location 'C:\Users\JUAPAL\Downloads\ATLWeb\ATLWeb'
.\.venv\Scripts\python.exe .\start_atlweb.py
```

El lanzador siempre solicita:

```text
Pega tu API Key de GPM Portal y pulsa Enter (entrada oculta):
```

Ejecuta el comando. Cuando la terminal solicite la API Key, pega únicamente
su valor y pulsa Enter. No verás caracteres. No cambies nombres de variables
ni pegues la clave en archivos.

La clave se asigna a `os.environ["GPM_PORTAL_API_KEY"]` dentro del proceso Python;
no se transmite como argumento de línea de comandos ni se guarda deliberadamente
en archivos, inventario, `.env`, HTML o localStorage. Permanece disponible durante
la ejecución del cliente; **no se promete borrado seguro de memoria**.

Una entrada vacía, Ctrl+C o fin de entrada cancela el arranque. Los avisos de
fallback de `getpass` se convierten en error antes de leer con eco visible.
Si esto sucede, usa la terminal integrada de VS Code o una consola PowerShell;
no el panel Salida ni entrada redirigida.

El origen predeterminado es `https://gpmportal.greenpowermonitor.com`. Un
`GPM_PORTAL_URL` ya configurado debe ser un origen HTTPS válido y se conserva.
`GPM_PORTAL_CHECK_CONCURRENCY` mantiene su intervalo de 1 a 10, por defecto 5.
La URL y concurrencia se validan antes de iniciar Uvicorn, sin consultar Portal.
Uvicorn arranca en `127.0.0.1:8765`, con un worker y `reload=False`. Si el puerto
está ocupado, informa del error sin cerrar el proceso que lo ocupa.

Después abre **http://127.0.0.1:8765** y selecciona
**GPM Portal → Probar acceso a Portal**. Si continúa «No Plants», el lanzador no
lo resuelve: revisa la cuenta, sus asignaciones o el servicio.
Antes de reiniciar, comprueba que no haya sesiones SSH o capturas activas.

La clave debe viajar en query porque así lo exige el contrato. El cliente no
registra URLs, cuerpos ni excepciones HTTP originales, y no devuelve la clave.
Los proxies de la organización deben redactar también `apikey` en sus registros.
Para una CA corporativa configura su confianza en Python; no desactives TLS.

## Uso y límites

1. Abre **GPM Portal** y prueba el acceso o actualiza las plantas. La búsqueda
   filtra por nombre/ID en el catálogo consultado.
2. Selecciona una planta para cargar sus dataloggers bajo demanda. La caché se
   conserva en memoria hasta reiniciar; se identifica con su fecha de consulta.
   Actualizar dataloggers es explícito. Una consulta fallida muestra el error y
   conserva los datos anteriores, sin interpretarla como eliminación.
3. Como el contrato no proporciona red, usa **Acceso** para confirmar una IP
   literal y puerto efectivos, o **Vincular** para elegir un equipo local.
   No se supone el puerto 22 ni se utiliza automáticamente una IP local.
   Para nombres DNS en equipos antiguos configura un override con IP confirmada.
4. Si necesitas un salto, crea explícitamente el túnel mediante **Túneles** en
   una sesión SSH existente, y configura aquí su extremo local. ATLWeb no
   deduce puertos, jump hosts ni VPN por ID.
5. **Comprobar** o **Comprobar seleccionados** ejecuta ICMP y apertura TCP desde
   el backend, con timeouts de 3 y 2 segundos respectivamente. Hay un máximo
   global de 5 destinos simultáneos por defecto (configurable entre 1 y 10),
   hasta 100 por solicitud. No se comprueba todo automáticamente.
6. **Importar** permite elegir una planta local existente, crear otra o dejar
   sin clasificar. La vista previa muestra nuevos, ya vinculados, cambios y
   conflictos. Confirma para persistir; con cualquier conflicto no se aplica
   ningún cambio del lote.
7. **Conectar** rellena el formulario habitual, pide contraseña y mantiene la
   verificación de huella antes de autenticar. TCP accesible no es una sesión
   SSH autenticada.

Las identidades externas son `(source_instance, external_datalogger_id)`.
`gpm_links` almacena `source`, `source_instance`, IDs externos, equipo local
vinculado, direcciones reportadas (nulas con este contrato), fecha de consulta y
override local opcional. Los equipos importados reciben IDs locales aleatorios.
No se fusionan por nombre o IP. Se avisa de IP compartida entre dataloggers del
catálogo ya consultado; no se recorren todas las plantas para descubrir otras.

Al importar un acceso configurado se copia al equipo nuevo; desde entonces
sus ajustes locales son la referencia. Un override posterior en **Acceso**
afecta al acceso desde Portal, sin sobrescribir el registro de Mis equipos.
Vincular no modifica sus ajustes. Una segunda importación conserva el equipo
vinculado sin duplicarlo. Si se intenta cambiar su planta desde una importación,
se muestra un conflicto: usa la organización local existente.

Las revisiones caducan a los cinco minutos, son de un solo uso y se invalidan si
cambia el inventario local antes de confirmar. Eliminar una planta local no
elimina equipos. Que un registro desaparezca de Portal no borra el equipo local.

Un ping fallido no demuestra apagado, un TCP abierto no prueba autenticación, y
una IP VPN importada no crea conectividad VPN. Ninguna consulta/importación/
comprobación modifica Portal, servicios industriales, XML remotos ni Modbus.
Se conserva el bind localhost; no se abre CORS global.

## Validación reproducible

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_gpm.py tests\test_start_atlweb.py tests\test_workspace.py -q
```

Todos los datos Portal y UC utilizados en las pruebas son **sintéticos**.
Incluyen errores, timeouts, redacción de secretos, IP ausente/compartida,
concurrencia, importación idempotente, conflictos y preservación de ajustes.
Las pruebas de navegador cubren revisión/cancelación, escape de textos, estados
de caché, retorno a SSH y conservación de documentos/sesiones. Los casos de error
funcional incluyen HTTP 200 con `FAILURE`, conservación de fecha/caché y ausencia
de mensajes de éxito. Las pruebas del lanzador simulan entrada oculta, fallback
visible rechazado, clave vacía, cancelación, validación de configuración y
arranque local; no solicitan claves reales ni inician Uvicorn.

Resultado del patch de errores funcionales y lanzador (24 de noviembre de 2026):
**251 pruebas aprobadas** al ejecutar `python -m pytest -q` (139,21 segundos),
con un aviso de deprecación Starlette/httpx. Las pruebas enfocadas dieron
60 aprobadas de backend/lanzador y 5 de navegador.

Una ejecución completa anterior dio 250 aprobadas y un fallo en la prueba de
filtros/pausa de logs (`one-remote` ausente). El fallo se reprodujo aisladamente
y luego la misma prueba, sin cambios en el código de logs, pasó al repetirla;
la repetición completa también pasó. Se registra esta intermitencia sin
presentarla como un problema corregido por este patch. Pylance no encontró
errores de sintaxis en `start_atlweb.py` ni en `app/gpm.py`.

Pendiente: consulta autenticada desde la intranet con una clave configurada
localmente; confirmar las respuestas reales contra el YAML y obtener, si existe,
el contrato de las operaciones que expongan direcciones de red. No se debe
presentar la conectividad automática por VPN como una función verificada.
