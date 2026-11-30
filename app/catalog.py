"""Independent industrial service catalog and conservative parsing."""
from __future__ import annotations
import re,stat,shlex,xml.etree.ElementTree as ET,ipaddress,logging
from dataclasses import dataclass
from typing import Any

log=logging.getLogger(__name__)

@dataclass(frozen=True)
class Service:
    name:str
    directory:str
    script:str
    executable:str
    alt_directory:str=''
    @property
    def script_path(self):return f'{self.directory}/{self.script}'
    @property
    def configs_path(self):return f'{self.directory}/Configurations'

SERVICES=(
 Service('MoxaApp','/home/MoxaApp','MoxaAppControl.sh','Moxa'),
 Service('SmartBridge2','/home/SmartBridge2','SmartBridge2Control.sh','SmartBridge2'),
 Service('PPCGpm','/home/PPCGpm','PPCGpmControl.sh','PPCGpm'),
 Service('RTUDelivery','/home/RTUDelivery','RTUDeliveryControl.sh','RTUDelivery','/home/SmartBridge2'),
 Service('RTUSMB2','/home/RTUSMB2','RTUSmartBridge2Control.sh','RTUSMB2'),
 Service('PPCSmartDispatcher','/home/PPCSmartDispatcher','PPCSmartDispatcherControl.sh','PPCSmartDispatcher'),
 Service('RTUSmartBridgeConsolidate','/home/RTUSmartBridgeConsolidate','RTUSmartBridgeConsolidateControl.sh','RTUSmartBridgeConsolidate'),
)
NAME=re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.-]*$')
ANSI=re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')

def valid_name(filename:str)->bool:
    if not filename.endswith('.xml'):return False
    name=filename[:-4]
    return bool(NAME.fullmatch(name)) and name.lower() not in {'all','.','..'}

def instance(filename:str)->str:
    if not valid_name(filename):raise ValueError('Nombre de configuración no admitido')
    return filename[:-4]

def command(service:Service, action:str, filename:str='') -> str:
    if action not in {'check','start','stop','enable','disable'}:raise ValueError('Acción no admitida')
    if filename=='all':
        if action not in {'check','start','stop','enable','disable'}:raise ValueError('Acción global inválida')
        target='all'
    else:target=instance(filename)
    return f'{shlex.quote(service.script_path)} {action} {shlex.quote(target)}'

def parse_check(text:str,inventory:list[str])->dict[str,dict]:
    """Conservative matching; contradictory/negated runtime becomes unknown."""
    cleaned=ANSI.sub('',text)
    result={instance(n):{'runtime':'unknown','startup':'unknown','warnings':[]} for n in inventory if valid_name(n)}
    for name in result:
        names=re.findall(r'(?<![\w.])'+re.escape(name)+r'(?:\.xml)?(?![\w.])',cleaned)
        lines=cleaned.splitlines()
        hits=[]
        # Some firmware emits all instances on ONE line; split at inventory name
        # boundaries before interpreting the state of each individual instance.
        allnames=list(result)
        pattern=re.compile(r'(?<![\w.])(?:'+ '|'.join(re.escape(n) for n in sorted(allnames,key=len,reverse=True)) +r')(?:\.xml)?(?![\w.])') if allnames else None
        for ix,line in enumerate(lines):
            matches=list(pattern.finditer(line)) if pattern else []
            for j,match in enumerate(matches):
                matched=match.group().removesuffix('.xml')
                if matched!=name:continue
                end=matches[j+1].start() if j+1<len(matches) else len(line)
                block=line[match.start():end]
                if re.match(r'^\s*(?:Configuration|Config)\s*[:=]',line,re.I):
                    block+='\n'+'\n'.join(lines[ix+1:ix+4])
                hits.append(block)
        if not hits:continue
        runtime=set();startup=set();warnings=[]
        for line in hits:
            low=line.lower()
            for status in ('active','inactive','started','stopped','failed','error'):
                if re.search(r'\b'+status+r'\b',low):
                    if re.search(r'\b(?:not|never)\s+'+status+r'\b',low):warnings.append('Estado negado')
                    elif status in ('active','started'):runtime.add('running')
                    elif status in ('inactive','stopped'):runtime.add('stopped')
                    else:runtime.add('error')
            for status in ('enabled','disabled','enable','disable'):
                if re.search(r'\b'+status+r'\b',low): startup.add('enabled' if status in ('enabled','enable') else 'disabled')
        result[name]={'runtime':next(iter(runtime)) if len(runtime)==1 and not warnings else 'unknown',
                      'startup':next(iter(startup)) if len(startup)==1 else 'unknown',
                      'warnings':warnings+(['Estado contradictorio'] if len(runtime)>1 or len(startup)>1 else [])}
    return result

def remote_log(xml:bytes|str)->dict:
    from .documents import parse
    from .ssh import IndustrialError
    from lxml import etree
    try: root=parse(xml if isinstance(xml,bytes) else xml.encode('utf-8'))
    except IndustrialError as exc: raise ValueError(str(exc)) from exc
    except etree.XMLSyntaxError as exc:return {'available':False,'reason':'XML remoto inválido: '+str(exc)}
    local=lambda tag:tag.rsplit('}',1)[-1].rsplit(':',1)[-1]
    blocks=[node for node in root.iter() if isinstance(node.tag,str) and local(node.tag)=='xRemoteLog']
    if not blocks:return {'available':False,'reason':'Sin xRemoteLog'}
    if len(blocks)!=1:return {'available':False,'reason':'Bloques duplicados'}
    address=[(n.text or '').strip() for n in blocks[0] if isinstance(n.tag,str) and local(n.tag)=='ptcRemoteLogAddress']
    ports=[(n.text or '').strip() for n in blocks[0] if isinstance(n.tag,str) and local(n.tag)=='uiRemoteLogPort']
    if len(address)!=1 or len(ports)!=1:return {'available':False,'reason':'Campos incompletos o duplicados'}
    try:
        ip=ipaddress.IPv4Address(address[0]);port=ports[0]
        if ip.is_unspecified or ip.is_multicast or str(ip)=='255.255.255.255':raise ValueError()
        if not re.fullmatch(r'[0-9]+',port) or not 1<=int(port)<=65535:raise ValueError()
    except ValueError:return {'available':False,'reason':'Dirección o puerto no válido'}
    return {'available':True,'address':str(ip),'port':int(port)}

def discover(sftp)->list[dict]:
    output=[]
    for item in SERVICES:
        chosen=None;warning=None;error=None
        for directory in [item.directory]+([item.alt_directory] if item.alt_directory else []):
            script=f'{directory}/{item.script}'
            try:
                attr=sftp.stat(script)
                if not stat.S_ISREG(attr.st_mode):continue
                if chosen is None: chosen=directory
                else:warning='Script detectado en ubicaciones alternativas'
            except FileNotFoundError:continue
            except TimeoutError as exc:
                raise TimeoutError(f'Tiempo de espera consultando {script}') from exc
            except OSError as exc:
                if exc.errno==20:continue
                log.exception('No se pudo inspeccionar el script %s',script)
                error=f'No se pudo inspeccionar {script}: {exc}'
                break
        if error:
            output.append({'name':item.name,'error':error,'directory':directory,'configurations':[],'detected':False})
            continue
        if chosen is None:continue
        try: files=[a.filename for a in sftp.listdir_attr(f'{chosen}/Configurations') if stat.S_ISREG(a.st_mode) and valid_name(a.filename)]
        except TimeoutError as exc:
            raise TimeoutError(f'Tiempo de espera leyendo {chosen}/Configurations') from exc
        except OSError as exc:
            log.exception('No se pudieron leer las configuraciones de %s',item.name)
            output.append({'name':item.name,'error':f'No se pudieron leer {chosen}/Configurations: {exc}','directory':chosen,'configurations':[],'detected':True})
            continue
        output.append({'name':item.name,'directory':chosen,'script':f'{chosen}/{item.script}','executable':item.executable,'configurations':sorted(files),'warning':warning,'detected':True})
    return output
