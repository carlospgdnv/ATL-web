"""ATL Web local-first API. Do not expose to untrusted networks."""
from __future__ import annotations
import asyncio,base64,codecs,csv,hashlib,io,json,os,posixpath,secrets,socketserver,threading,time,urllib.parse,logging
from pathlib import Path
from typing import Any
from contextlib import asynccontextmanager,suppress
from starlette.websockets import WebSocketState
from lxml import etree
from fastapi import FastAPI,HTTPException,Request,WebSocket,WebSocketDisconnect,UploadFile,File
from fastapi.responses import FileResponse,HTMLResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from . import store,catalog,modbus
from .ssh import manager,IndustrialError,paramiko
from .documents import documents,parse
from .remotelog import remote_logs
from .logs import Capture
from .gpm_routes import router as gpm_router
from .gpm_routes import shutdown as shutdown_gpm

APP_ROOT=Path(__file__).resolve().parent
log=logging.getLogger(__name__)
@asynccontextmanager
async def lifespan(app):
    yield
    await asyncio.to_thread(shutdown_gpm)
    await remote_logs.shutdown()
    for sid in list(manager.sessions):manager.disconnect(sid)
app=FastAPI(title='ATL Web',version='0.4.0',docs_url='/api/docs',openapi_url='/api/openapi.json',lifespan=lifespan)
app.mount('/static',StaticFiles(directory=APP_ROOT/'static'),name='static')
app.include_router(gpm_router)

@app.middleware('http')
async def local_guard(request:Request,call_next):
    # Development-only deployment; a centralized install MUST replace this with SSO + ACLs.
    from fastapi.responses import JSONResponse
    if request.url.path.startswith('/api/') and request.client and request.client.host not in ('127.0.0.1','::1','testclient'):
        return JSONResponse({'detail':'Esta versión solo admite localhost'},status_code=403)
    response=await call_next(request)
    if request.url.path in {'/static/app.js','/static/engineering.js','/static/terminal.js','/static/workspace.js','/static/styles.css','/static/gpm.js'}:
        response.headers['Cache-Control']='no-store'
    return response

@app.exception_handler(IndustrialError)
async def industrial_error(request:Request,exc:IndustrialError):
    from fastapi.responses import JSONResponse
    return JSONResponse({'detail':str(exc)},status_code=400)

async def io_error(request:Request,exc:Exception):
    from fastapi.responses import JSONResponse
    log.error('Fallo de E/S en %s',request.url.path,exc_info=(type(exc),exc,exc.__traceback__))
    remote=request.url.path.startswith(('/api/sftp/','/api/xml/','/api/services/','/api/ssh/','/api/remotelog/'))
    reason=str(exc) or type(exc).__name__
    if not remote:
        status=503;detail='No se pudo acceder al almacenamiento local. No se confirmó la operación: '+reason
    elif isinstance(exc,TimeoutError):
        status=504;detail='Tiempo de espera SSH/SFTP agotado. Reconecta la sesión. '+reason
    elif isinstance(exc,FileNotFoundError):
        status=404;detail='La ruta remota no existe: '+reason
    elif isinstance(exc,PermissionError):
        status=403;detail='Permiso denegado al acceder a la ruta remota: '+reason
    else:
        status=502;detail='Falló la comunicación SSH/SFTP. Reconecta la sesión. '+reason
    if remote and request.method!='GET':
        detail+=' Si había una escritura en curso, verifica el archivo remoto antes de repetirla.'
    return JSONResponse({'detail':detail},status_code=status)

for io_exception in (OSError,EOFError)+((paramiko.SSHException,paramiko.SFTPError) if paramiko is not None else ()):
    app.add_exception_handler(io_exception,io_error)

@app.exception_handler(modbus.ModbusError)
async def modbus_error(request:Request,exc:modbus.ModbusError):
    from fastapi.responses import JSONResponse
    return JSONResponse({'detail':str(exc)},status_code=400)

@app.exception_handler(etree.XMLSyntaxError)
async def xml_error(request:Request,exc:etree.XMLSyntaxError):
    from fastapi.responses import JSONResponse
    return JSONResponse({'detail':f'XML inválido: {exc}'},status_code=400)

@app.get('/')
def index():return FileResponse(APP_ROOT/'static'/'index.html',headers={'Cache-Control':'no-store'})
@app.get('/api/health')
def health():return {'status':'ok','name':'ATLWeb','version':'0.4.0','mode':'LOCAL_DEVELOPMENT','api_contract':'xml-remotelog-v1','workspace_contract':'xml-workspace-v1'}
@app.get('/api/catalog')
def service_catalog():return [{'name':s.name,'script':s.script_path,'directory':s.directory} for s in catalog.SERVICES]
@app.get('/api/workspace')
def workspace():return store.read()

class PlantIn(BaseModel):name:str=Field(min_length=1,max_length=100)
class DeviceIn(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    host:str=Field(min_length=1,max_length=255)
    port:int=Field(default=22,ge=1,le=65535)
    username:str=Field(default='root',min_length=1,max_length=100)
    plant_id:str|None=None
    model:str=''
    environment:str='PRODUCTION'
    remote_path:str='/home/MoxaApp'

@app.post('/api/plants')
def plant_add(p:PlantIn):return store.add_plant(p.name)
@app.post('/api/devices')
def device_add(p:DeviceIn):return store.add_device(p.model_dump())
@app.delete('/api/devices/{id}')
def device_remove(id:str):return {'removed':store.remove_device(id)}
class AssignPlant(BaseModel):plant_id:str|None=None
@app.post('/api/devices/{id}/plant')
def device_plant(id:str,p:AssignPlant):
    try:return store.assign_device(id,p.plant_id)
    except ValueError as e:raise HTTPException(404,str(e))
@app.delete('/api/plants/{id}')
def plant_delete(id:str):return {'removed':store.delete_plant(id)}

class SSHInfo(BaseModel):host:str;port:int=Field(22,ge=1,le=65535)
class ConnectIn(SSHInfo):username:str;password:str;fingerprint:str

@app.post('/api/ssh/probe')
async def probe(p:SSHInfo):return await asyncio.to_thread(manager.probe,p.host,p.port)
@app.post('/api/ssh/connect')
async def connect(p:ConnectIn):
    s=await asyncio.to_thread(manager.connect,p.host,p.port,p.username,p.password,p.fingerprint)
    return {'session_id':s.id,'host':s.host,'port':s.port,'user':s.user,'editing':s.editing,'fingerprint':s.fingerprint}
@app.get('/api/ssh/sessions')
def sessions():
    return [{'session_id':s.id,'host':s.host,'user':s.user,'port':s.port,'editing':s.editing,'fingerprint':s.fingerprint,'uptime_seconds':int(time.time()-s.created)} for s in manager.sessions.values()]
class SessionReq(BaseModel):session_id:str
@app.post('/api/ssh/disconnect')
async def disconnect(p:SessionReq):
    await remote_logs.disconnect(p.session_id)
    documents.disconnect(p.session_id)
    for id,(server,sid,_) in list(manager.listeners.items()):
        if sid==p.session_id:
            manager.listeners.pop(id,None)
            server.shutdown();server.server_close()
    manager.disconnect(p.session_id)
    return {'closed':True}
class EditingReq(SessionReq):editing:bool
@app.post('/api/ssh/editing')
def editing(p:EditingReq):s=manager.get(p.session_id);s.editing=p.editing;return {'editing':s.editing}

class ExecReq(SessionReq):command:str=Field(min_length=1,max_length=2048)
@app.post('/api/ssh/exec')
async def exec_command(p:ExecReq):
    s=manager.get(p.session_id)
    if not s.editing:raise IndustrialError('Edición deshabilitada: no se permiten comandos arbitrarios')
    return await asyncio.to_thread(manager.exec,s,p.command)

class PathReq(SessionReq):path:str='/home/MoxaApp'
@app.post('/api/sftp/list')
async def sftp_list(p:PathReq):return {'items':await asyncio.to_thread(manager.listdir,manager.get(p.session_id),p.path),'path':p.path}
@app.post('/api/sftp/read')
async def sftp_read(p:PathReq):
    data=await asyncio.to_thread(manager.read_bytes,manager.get(p.session_id),p.path)
    if b'\0' in data:raise IndustrialError('Archivo binario; utiliza Descargar')
    try:txt=data.decode('utf-8-sig');encoding='utf-8'
    except UnicodeDecodeError:txt=data.decode('cp1252');encoding='cp1252'
    return {'path':p.path,'content':txt,'sha256':hashlib.sha256(data).hexdigest(),'encoding':encoding}
class FileChange(PathReq):
    content_base64:str|None=None
    new_path:str|None=None
    confirmed:bool=False
@app.post('/api/sftp/upload')
async def upload_file(p:FileChange):
    s=manager.get(p.session_id)
    if not s.editing or not p.confirmed:raise IndustrialError('Confirmación y Edición requeridas')
    if not p.content_base64:raise IndustrialError('Falta archivo')
    try:payload=base64.b64decode(p.content_base64,validate=True)
    except Exception:raise IndustrialError('Contenido Base64 inválido')
    if len(payload)>16*1024*1024:raise IndustrialError('Límite de subida: 16 MiB')
    import stat
    with s.lock:
        try:
            a=s.sftp.lstat(p.path)
            raise IndustrialError('El destino ya existe; utiliza guardado revisado para sobrescribir')
        except FileNotFoundError:pass
        with s.sftp.open(p.path,'xb') as out:out.write(payload)
    return {'uploaded':True,'bytes':len(payload)}
@app.post('/api/sftp/rename')
async def rename_file(p:FileChange):
    s=manager.get(p.session_id)
    if not s.editing or not p.confirmed or not p.new_path:raise IndustrialError('Falta confirmación o nueva ruta')
    with s.lock:
        try:s.sftp.lstat(p.new_path);raise IndustrialError('El destino ya existe')
        except FileNotFoundError:pass
        s.sftp.rename(p.path,p.new_path)
    return {'renamed':True}
@app.post('/api/sftp/delete-file')
async def delete_file(p:FileChange):
    s=manager.get(p.session_id)
    if not s.editing or not p.confirmed:raise IndustrialError('Confirmación y Edición requeridas')
    with s.lock:
        import stat
        attr=s.sftp.lstat(p.path)
        if not stat.S_ISREG(attr.st_mode):raise IndustrialError('Solo se permite eliminar archivos regulares')
        s.sftp.remove(p.path)
    return {'deleted':True}
class DocumentReq(SessionReq):document_id:str
class DocumentContent(DocumentReq):content:str=Field(max_length=4*1024*1024)
class ValidateDocument(DocumentContent):xsd:str|None=Field(default=None,max_length=4*1024*1024)
class WriteReq(DocumentContent):review_token:str;confirmed:bool=False
class RebaseReq(DocumentReq):remote_hash:str;confirmed:bool=False
class BackupReq(DocumentReq):path:str
@app.post('/api/xml/documents')
def xml_documents(p:SessionReq):
    manager.get(p.session_id)
    with documents.transaction_lock,documents.lock:
        return [documents.describe(doc) for doc in documents.items.values() if doc.session_id==p.session_id]
@app.post('/api/xml/open')
async def xml_open(p:PathReq):
    return await asyncio.to_thread(documents.open,manager.get(p.session_id),p.path)
@app.post('/api/xml/validate')
async def xml_validate(p:ValidateDocument):
    return await asyncio.to_thread(documents.validate,p.session_id,p.document_id,p.content,p.xsd)
@app.post('/api/xml/format')
async def xml_format(p:DocumentContent):
    _,doc=documents.get(p.session_id,p.document_id)
    root=parse(documents.encode(doc,p.content))
    if any(node.get('{http://www.w3.org/XML/1998/namespace}space')=='preserve' for node in root.iter() if isinstance(node.tag,str)):
        raise IndustrialError('Formateo automático omitido: xml:space="preserve" exige conservar espacios')
    etree.indent(root,space='  ')
    text=etree.tostring(root,encoding='unicode')
    import re
    declaration=re.match(r'^\s*(<\?xml[^?]*\?>)',p.content)
    if declaration:text=declaration[1]+'\n'+text
    return {'content':text}
@app.post('/api/xml/copy')
async def xml_copy(p:DocumentContent):
    from fastapi.responses import Response
    _,doc=documents.get(p.session_id,p.document_id)
    return Response(documents.encode_text(doc,p.content),media_type='application/octet-stream')
@app.post('/api/xml/review')
async def xml_review(p:DocumentContent):
    return await asyncio.to_thread(documents.review,p.session_id,p.document_id,p.content)
@app.post('/api/xml/close')
def xml_close(p:DocumentReq):
    documents.close(p.session_id,p.document_id)
    return {'closed':True}
@app.post('/api/xml/rebase')
async def xml_rebase(p:RebaseReq):
    if not p.confirmed:raise IndustrialError('Confirma la adopción de la base remota')
    return await asyncio.to_thread(documents.rebase,p.session_id,p.document_id,p.remote_hash)
@app.post('/api/xml/backup')
async def xml_backup(p:BackupReq):
    try:return await asyncio.to_thread(documents.backup,p.session_id,p.document_id,p.path)
    except (OSError,ValueError) as exc:raise IndustrialError('No se pudo recuperar el respaldo: '+str(exc)) from exc
@app.post('/api/sftp/save-xml')
async def sftp_save(p:WriteReq):
    if not p.confirmed:raise IndustrialError('Confirma la escritura y el respaldo')
    try:return await asyncio.to_thread(documents.save,p.session_id,p.document_id,p.content,p.review_token)
    except OSError as exc:raise IndustrialError('Guardado SFTP falló; revisa archivo y respaldo: '+str(exc)) from exc
@app.post('/api/sftp/download')
async def sftp_download(p:PathReq):
    data=await asyncio.to_thread(manager.read_bytes,manager.get(p.session_id),p.path,32*1024*1024)
    from fastapi.responses import Response
    filename=posixpath.basename(p.path).replace('"','_').replace('\r','').replace('\n','')
    return Response(data,headers={'Content-Disposition':f'attachment; filename="{filename}"'},media_type='application/octet-stream')

class DiscoverReq(SessionReq):pass
@app.post('/api/services/discover')
async def discover(p:DiscoverReq):
    s=manager.get(p.session_id)
    return {'services':await asyncio.to_thread(manager.discover,s)}
class ServiceReq(SessionReq):
    service:str
    directory:str|None=None
    filename:str='all'
    action:str='check'
    confirmed:bool=False

def validated_service(s,service_name,directory):
    found=next((a for a in catalog.SERVICES if a.name==service_name),None)
    if not found:raise IndustrialError('Servicio no permitido')
    valid={found.directory}
    if found.alt_directory:valid.add(found.alt_directory)
    directory=directory or found.directory
    if directory not in valid:raise IndustrialError('Directorio no pertenece al catálogo')
    return found,directory

async def fresh_inventory(s,service,directory):
    records=await asyncio.to_thread(manager.listdir,s,directory+'/Configurations')
    return [x['name'] for x in records if not x['directory'] and catalog.valid_name(x['name'])]

@app.post('/api/services/action')
async def service_action(p:ServiceReq):
    s=manager.get(p.session_id);item,directory=validated_service(s,p.service,p.directory)
    if p.action not in {'check','start','stop','enable','disable'}:raise IndustrialError('Acción no permitida')
    if p.action!='check' and not s.editing:raise IndustrialError('Edición deshabilitada')
    if p.action!='check' and not p.confirmed:raise IndustrialError('Confirma la operación')
    inv=await fresh_inventory(s,item,directory)
    if p.filename!='all' and p.filename not in inv:raise IndustrialError('Inventario cambió: actualiza configuraciones')
    if p.filename=='all' and p.action!='check' and not p.confirmed:raise IndustrialError('Confirmación global obligatoria')
    script=f'{directory}/{item.script}'
    target='all' if p.filename=='all' else catalog.instance(p.filename)
    cmd=f"{script} {p.action} {target}"
    result=await asyncio.to_thread(manager.exec,s,cmd)
    status={}
    if p.action!='check' and result['code']==0:
        check=await asyncio.to_thread(manager.exec,s,f'{script} check all')
        status=catalog.parse_check(check['stdout'],inv) if check['code']==0 else {}
    elif p.action=='check' and result['code']==0:status=catalog.parse_check(result['stdout'],inv)
    expected={'start':('runtime','running'),'stop':('runtime','stopped'),'enable':('startup','enabled'),'disable':('startup','disabled')}.get(p.action)
    targets=inv if p.filename=='all' else [p.filename]
    verified=bool(result['code']==0 and (not expected or all(status.get(catalog.instance(t),{}).get(expected[0])==expected[1] for t in targets)))
    capture=Capture(s.id)
    capture.feed((result['stdout']+result['stderr']).encode('utf-8'),final=True)
    return {'command':cmd,'result':result,'states':status,'verified':verified,'confirmation':'confirmed' if verified else 'unconfirmed','logs':capture.snapshot()}

class RestartReq(SessionReq):service:str;directory:str|None=None;filename:str;confirmed:bool=False
jobs={}
def process_matches(text:str,exe:str,filename:str)->list[int]:
    import re
    found=[]
    for line in text.splitlines():
        m=re.match(r'^\s*(\d+)\s+(.+)$',line)
        if not m:continue
        pid=int(m[1]);args=m[2]
        if pid<=1:continue
        if not re.search(r'(?:^|[\s/])'+re.escape(exe)+r'(?:\s|$)',args):continue
        if not re.search(r'(?:^|\s)-c\s+\S*Configurations/'+re.escape(filename)+r'(?:\s|$)',args):continue
        found.append(pid)
    return found

async def do_restart(id,p,s,item,directory):
    job=jobs[id];filename=p.filename;name=catalog.instance(filename);script=f'{directory}/{item.script}'
    try:
        job.update(phase='stopping')
        stop=await asyncio.to_thread(manager.exec,s,f'{script} stop {name}')
        if stop['code']!=0:raise IndustrialError('Stop devolvió error; Start no ejecutado')
        for step in range(2):
            job.update(phase='checking_processes')
            proc=await asyncio.to_thread(manager.exec,s,'ps -eo pid=,args=')
            if proc['code']!=0:raise IndustrialError('No se pudo comprobar procesos')
            pids=process_matches(proc['stdout'],item.executable,filename)
            if pids:raise IndustrialError('Quedan procesos coincidentes: '+', '.join(map(str,pids))+'; se abortó Start')
            if step==0:
                job.update(phase='waiting_30_seconds')
                start=time.monotonic()
                while time.monotonic()-start<30:
                    if job.get('cancel'):raise IndustrialError('Cancelado tras Stop; la configuración puede continuar detenida')
                    await asyncio.sleep(.25)
        if job.get('cancel') or not s.editing:raise IndustrialError('Cancelado o sin permiso de Edición')
        job.update(phase='starting')
        started=await asyncio.to_thread(manager.exec,s,f'{script} start {name}')
        if started['code']!=0:raise IndustrialError('Start devolvió error')
        check=await asyncio.to_thread(manager.exec,s,f'{script} check all')
        state=catalog.parse_check(check['stdout'],[filename]).get(name,{}) if check['code']==0 else {}
        job.update(phase='complete' if state.get('runtime')=='running' else 'unconfirmed',status=state)
    except Exception as exc:job.update(phase='aborted',error=str(exc))

@app.post('/api/services/restart')
async def restart(p:RestartReq):
    if not p.confirmed:raise IndustrialError('Restart requiere confirmación')
    s=manager.get(p.session_id)
    if not s.editing:raise IndustrialError('Edición deshabilitada')
    item,directory=validated_service(s,p.service,p.directory)
    if p.filename not in await fresh_inventory(s,item,directory):raise IndustrialError('Inventario obsoleto')
    id=secrets.token_urlsafe(12);jobs[id]={'phase':'queued','cancel':False,'session_id':s.id}
    asyncio.create_task(do_restart(id,p,s,item,directory))
    return {'job_id':id}
@app.get('/api/jobs/{id}')
def job_status(id:str):
    if id not in jobs:raise HTTPException(404,'Job inexistente')
    return jobs[id]
@app.post('/api/jobs/{id}/cancel')
def job_cancel(id:str):
    if id not in jobs:raise HTTPException(404,'Job inexistente')
    jobs[id]['cancel']=True;return {'cancel_requested':True}

class RLReq(SessionReq):service:str;directory:str|None=None;filename:str
@app.post('/api/remotelog/info')
async def rl_info(p:RLReq):
    s=manager.get(p.session_id);item,directory=validated_service(s,p.service,p.directory)
    if p.filename not in await fresh_inventory(s,item,directory):raise IndustrialError('Configuración no encontrada')
    raw=await asyncio.to_thread(manager.read_bytes,s,f'{directory}/Configurations/{p.filename}')
    try:return catalog.remote_log(raw)
    except ValueError as exc:raise IndustrialError(str(exc)) from exc
class StartRL(RLReq):confirmed:bool=False
@app.post('/api/remotelog/start')
async def rl_start(p:StartRL):
    if not p.confirmed:raise IndustrialError('Confirma el inicio del listener')
    s=manager.get(p.session_id);item,directory=validated_service(s,p.service,p.directory)
    if p.filename not in await fresh_inventory(s,item,directory):raise IndustrialError('Configuración no registrada')
    raw=await asyncio.to_thread(manager.read_bytes,s,f'{directory}/Configurations/{p.filename}')
    try:info=catalog.remote_log(raw)
    except ValueError as exc:raise IndustrialError(str(exc)) from exc
    return await remote_logs.start(s,item.name,p.filename,directory,info)
@app.get('/api/remotelog')
async def rl_list():return [item.info() for item in remote_logs.items.values()]
@app.get('/api/remotelog/{id}')
async def rl_get(id:str,after:int=0):
    if after<0:raise IndustrialError('Cursor inválido')
    item=remote_logs.get(id)
    return {**item.info(),**item.capture.snapshot(after)}
@app.post('/api/remotelog/{id}/stop')
async def rl_stop(id:str):return await remote_logs.stop(id)
@app.get('/api/remotelog/{id}/export')
async def rl_export(id:str):
    from fastapi.responses import Response
    item=remote_logs.get(id)
    return Response(''.join(item.capture.raw).encode('utf-8'),media_type='text/plain; charset=utf-8',
                    headers={'Content-Disposition':'attachment; filename="RemoteLog.txt"'})
@app.delete('/api/remotelog/{id}')
async def rl_release(id:str):
    item=remote_logs.get(id)
    if item.state not in {'Stopped','Error'}:raise IndustrialError('No se puede liberar una captura activa o incierta')
    remote_logs.items.pop(id)
    return {'released':True}

@app.websocket('/api/ws/terminal/{session_id}')
async def terminal(ws:WebSocket,session_id:str):
    if ws.client and ws.client.host not in ('127.0.0.1','::1'):await ws.close(code=1008);return
    await ws.accept();chan=None;task=None
    output_format=ws.query_params.get('format','text')
    decoder=codecs.getincrementaldecoder('utf-8')('replace')
    async def reader():
        try:
            while not chan.closed:
                if chan.recv_ready():
                    data=chan.recv(65536)
                    if not data:break
                    if output_format=='binary':await ws.send_bytes(data)
                    else:
                        text=decoder.decode(data)
                        if text:await ws.send_text(text)
                elif chan.exit_status_ready():break
                await asyncio.sleep(.02)
            if output_format=='text':
                remaining=decoder.decode(b'',final=True)
                if remaining:await ws.send_text(remaining)
        except WebSocketDisconnect:pass
        finally:
            if ws.application_state==WebSocketState.CONNECTED:
                with suppress(WebSocketDisconnect):await ws.close()
    try:
        if output_format not in {'text','binary'}:raise IndustrialError('Formato de terminal no admitido')
        s=manager.get(session_id);chan=s.client.invoke_shell(term='xterm',width=110,height=30)
        task=asyncio.create_task(reader())
        while True:
            msg=await ws.receive_json()
            if msg.get('type')=='resize':chan.resize_pty(width=max(20,min(400,int(msg.get('cols',110)))),height=max(4,min(200,int(msg.get('rows',30)))))
            elif msg.get('type')=='input':
                if not s.editing:await ws.send_text('\r\n[Edición deshabilitada]\r\n');continue
                chan.sendall(msg.get('text','')[:8192])
    except WebSocketDisconnect:pass
    except Exception as e:
        try:await ws.send_text('\r\n[Error: '+str(e)+']\r\n')
        except Exception:pass
    finally:
        if chan:chan.close()
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):await task
        if ws.application_state==WebSocketState.CONNECTED:
            with suppress(WebSocketDisconnect):await ws.close()

class TunnelReq(SessionReq):local_port:int=Field(ge=1,le=65535);remote_host:str;remote_port:int=Field(ge=1,le=65535)
class TunnelServer(socketserver.ThreadingTCPServer):allow_reuse_address=False;daemon_threads=True
@app.post('/api/tunnels')
def create_tunnel(p:TunnelReq):
    s=manager.get(p.session_id)
    if not s.editing:raise IndustrialError('Edición deshabilitada')
    transport=s.client.get_transport()
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            import select
            try:
                chan=transport.open_channel('direct-tcpip',(p.remote_host,p.remote_port),self.client_address,timeout=5)
                if not chan:return
                while True:
                    r,_,_=select.select([self.request,chan],[],[],1)
                    if self.request in r:
                        data=self.request.recv(16384)
                        if not data:break
                        chan.sendall(data)
                    if chan in r:
                        data=chan.recv(16384)
                        if not data:break
                        self.request.sendall(data)
            except Exception:pass
            finally:
                try:chan.close()
                except Exception:pass
    try:server=TunnelServer(('127.0.0.1',p.local_port),Handler)
    except OSError as e:raise IndustrialError('Puerto local ocupado o inaccesible: '+str(e))
    key=secrets.token_urlsafe(9);manager.listeners[key]=(server,p.session_id,p.model_dump())
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return {'id':key,'bind':'127.0.0.1','local_port':p.local_port,'state':'LISTENING (destino no comprobado)'}
@app.get('/api/tunnels')
def tunnels():return [{'id':key,**spec} for key,(_,_,spec) in manager.listeners.items()]
@app.delete('/api/tunnels/{id}')
def tunnel_delete(id:str):
    record=manager.listeners.pop(id,None)
    if not record:raise HTTPException(404,'Túnel inexistente')
    record[0].shutdown();record[0].server_close();return {'closed':True}

class ReadReq(BaseModel):
    host:str;port:int=Field(default=502,ge=1,le=65535);mode:str='tcp';unit:int=1
    fc:int=3;address:int=0;quantity:int=2;timeout:float=3.0
    kind:str='UINT16';order:str='ABCD'
@app.post('/api/modbus/read')
async def modbus_read(p:ReadReq):
    r=await asyncio.to_thread(modbus.transact,p.host,p.port,p.mode,p.unit,p.fc,p.address,p.quantity,p.timeout)
    r['decoded']=modbus.decode(r['values'],p.kind,p.order) if p.fc in (3,4) else r['values']
    return r
class WriteMB(ReadReq):values:list[int];confirmed:bool=False;write_enabled:bool=False
@app.post('/api/modbus/write')
async def modbus_write(p:WriteMB):
    if not p.confirmed or not p.write_enabled:raise IndustrialError('La escritura exige Enable Writes y confirmación')
    if p.fc not in (5,6,16):raise IndustrialError('Función de escritura no permitida')
    return await asyncio.to_thread(modbus.transact,p.host,p.port,p.mode,p.unit,p.fc,p.address,len(p.values),p.timeout,p.values)

class ExportReq(BaseModel):rows:list[dict];format:str='csv'
@app.post('/api/export')
def export(p:ExportReq):
    if p.format not in ('csv','xlsx'):raise IndustrialError('Formato inválido')
    if len(p.rows)>50000:raise IndustrialError('Demasiados registros para exportar')
    columns=['timestamp','host','register','value','quality','latency_ms']
    if p.format=='csv':
        output=io.StringIO();writer=csv.DictWriter(output,fieldnames=columns,extrasaction='ignore');writer.writeheader();writer.writerows(p.rows)
        data=output.getvalue().encode('utf-8-sig');mime='text/csv'
    else:
        from openpyxl import Workbook
        wb=Workbook();ws=wb.active;ws.title='Lecturas';ws.append(columns)
        for row in p.rows:ws.append([str(row.get(k,'')) for k in columns])
        output=io.BytesIO();wb.save(output);data=output.getvalue();mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return StreamingResponse(io.BytesIO(data),media_type=mime,headers={'Content-Disposition':f'attachment; filename="ATL_Modbus.{p.format}"'})
