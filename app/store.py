"""Versioned, atomic JSON persistence. NEVER stores credentials."""
from __future__ import annotations
import json, os, threading, tempfile, uuid, time, logging
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = Path(os.environ.get('ATLWEB_DATA_FILE',str(ROOT/'data'/'workspace.json')))
_lock = threading.RLock()
log = logging.getLogger(__name__)
DEFAULT = {'version':1,'plants':[],'devices':[],'profiles':[],'settings':{'theme':'dark'}}

def _load() -> dict:
    if not DATA_PATH.exists(): return json.loads(json.dumps(DEFAULT))
    data=json.loads(DATA_PATH.read_text(encoding='utf-8'))
    for key,val in DEFAULT.items(): data.setdefault(key,json.loads(json.dumps(val)))
    return data

def read() -> dict:
    with _lock: return _load()

def update(fn):
    with _lock:
        data=_load(); result=fn(data)
        DATA_PATH.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(prefix='.atl-',suffix='.json',dir=DATA_PATH.parent)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as f:
                json.dump(data,f,ensure_ascii=False,indent=2); f.flush();os.fsync(f.fileno())
            for attempt in range(5):
                try:
                    os.replace(tmp,DATA_PATH)
                    break
                except PermissionError as exc:
                    if getattr(exc,'winerror',None) not in (5,32,33) or attempt==4:raise
                    log.warning('Archivo de inventario temporalmente bloqueado; reintento %s/4',attempt+1)
                    time.sleep(.05*(2**attempt))
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
        return result

def add_device(payload:dict)->dict:
    def work(data):
        p={k:payload.get(k) for k in ('name','host','port','username','plant_id','model','environment','remote_path')}
        p['id']=uuid.uuid4().hex;data['devices'].append(p);return p
    return update(work)

def add_plant(name:str)->dict:
    def work(data):
        p={'id':uuid.uuid4().hex,'name':name};data['plants'].append(p);return p
    return update(work)

def remove_device(identifier:str):
    def work(data):
        n=len(data['devices']);data['devices']=[d for d in data['devices'] if d['id']!=identifier]
        return n!=len(data['devices'])
    return update(work)


def assign_device(device_id:str,plant_id:str|None):
    def work(data):
        if plant_id and not any(p['id']==plant_id for p in data['plants']):raise ValueError('Planta inexistente')
        for d in data['devices']:
            if d['id']==device_id:
                d['plant_id']=plant_id;return d
        raise ValueError('Equipo inexistente')
    return update(work)

def delete_plant(plant_id:str):
    def work(data):
        data['plants']=[p for p in data['plants'] if p['id']!=plant_id]
        for d in data['devices']:
            if d.get('plant_id')==plant_id:d['plant_id']=None
        return True
    return update(work)


def workspace_revision(data:dict)->str:
    import hashlib
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=True).encode()).hexdigest()


def gpm_commit(expected_revision:str, reviewed:dict):
    def work(data):
        if workspace_revision(data)!=expected_revision:raise ValueError('El catálogo cambió')
        data.clear();data.update(reviewed)
    return update(work)
