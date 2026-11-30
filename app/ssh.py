"""SSH/SFTP sessions for local development. Never persists passwords."""
from __future__ import annotations
import base64,hashlib,io,os,posixpath,secrets,socket,stat,threading,time
from dataclasses import dataclass,field
from typing import Any

try: import paramiko
except ImportError: paramiko=None

class IndustrialError(Exception):pass

@dataclass
class Session:
    id:str
    host:str
    port:int
    user:str
    client:Any
    sftp:Any
    editing:bool=True
    created:float=field(default_factory=time.time)
    lock:Any=field(default_factory=threading.RLock)
    channels:dict=field(default_factory=dict)
    fingerprint:str=''
    peer_host:str=''
    def close(self):
        for ch in list(self.channels.values()):
            try: ch.close()
            except Exception:pass
        try:self.sftp.close()
        except Exception:pass
        self.client.close()

class Manager:
    def __init__(self):self.sessions:dict[str,Session]={};self.lock=threading.RLock();self.fingerprints={};self.listeners={}
    def probe(self,host:str,port:int=22)->dict:
        if paramiko is None:raise IndustrialError('Falta Paramiko; instala requirements.txt')
        sock=socket.create_connection((host,port),timeout=8)
        trans=paramiko.Transport(sock)
        try:
            trans.start_client(timeout=8)
            key=trans.get_remote_server_key()
            digest=base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')
            return {'algorithm':key.get_name(),'fingerprint':'SHA256:'+digest,'key_hex':key.get_base64()}
        finally:trans.close()
    def connect(self,host:str,port:int,user:str,password:str,expected:str)->Session:
        if paramiko is None:raise IndustrialError('Falta Paramiko; instala requirements.txt')
        if not expected.startswith('SHA256:'):raise IndustrialError('Debes aprobar una huella SHA256 antes de conectar')
        # Paramiko policy checks the key before sending the password.
        class Pinned(paramiko.MissingHostKeyPolicy):
            def missing_host_key(self,client,hostname,key):
                fp='SHA256:'+base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')
                if fp!=expected:raise IndustrialError('La huella SSH cambió entre la inspección y la conexión; no se enviaron credenciales')
        client=paramiko.SSHClient();client.set_missing_host_key_policy(Pinned())
        try:
            client.connect(hostname=host,port=port,username=user,password=password,look_for_keys=False,allow_agent=False,timeout=10,auth_timeout=10,banner_timeout=10)
            trans=client.get_transport()
            if not trans:raise IndustrialError('Conexión SSH sin transporte')
            trans.set_keepalive(15)
            sftp=client.open_sftp()
            sftp.get_channel().settimeout(15)
        except Exception:
            client.close();raise
        sid=secrets.token_urlsafe(24);sess=Session(sid,host,port,user,client,sftp,fingerprint=expected,peer_host=trans.getpeername()[0])
        with self.lock:self.sessions[sid]=sess
        return sess
    def get(self,sid:str)->Session:
        with self.lock:s=self.sessions.get(sid)
        if not s:raise IndustrialError('Sesión SSH inexistente o cerrada')
        if not s.client.get_transport() or not s.client.get_transport().is_active():raise IndustrialError('Sesión SSH sin conexión')
        return s
    def disconnect(self,sid:str):
        with self.lock:s=self.sessions.pop(sid,None)
        if s:s.close()
    def exec(self,s:Session,cmd:str,timeout:int=30)->dict:
        with s.lock:
            _,out,err=s.client.exec_command(cmd,timeout=timeout)
            channel=out.channel
            deadline=time.monotonic()+timeout;stdout=bytearray();stderr=bytearray()
            while not channel.exit_status_ready() or channel.recv_ready() or channel.recv_stderr_ready():
                if time.monotonic()>deadline:channel.close();raise IndustrialError('Timeout SSH. El efecto remoto puede ser incierto')
                if channel.recv_ready():stdout.extend(channel.recv(32768))
                if channel.recv_stderr_ready():stderr.extend(channel.recv_stderr(32768))
                if len(stdout)+len(stderr)>1024*1024:channel.close();raise IndustrialError('Salida de comando excede 1 MiB')
                time.sleep(.015)
            code=channel.recv_exit_status();channel.close()
            return {'code':code,'stdout':stdout.decode('utf-8','replace'),'stderr':stderr.decode('utf-8','replace')}
    def listdir(self,s:Session,path:str)->list[dict]:
        with s.lock:
            return [{'name':x.filename,'directory':stat.S_ISDIR(x.st_mode),'size':x.st_size,'path':posixpath.join(path,x.filename)} for x in s.sftp.listdir_attr(path)]
    def discover(self,s:Session)->list[dict]:
        from .catalog import discover
        with s.lock:
            return discover(s.sftp)
    def read_bytes(self,s:Session,path:str,max_bytes:int=4*1024*1024)->bytes:
        with s.lock:
            attr=s.sftp.stat(path)
            if attr.st_size>max_bytes:raise IndustrialError('Archivo demasiado grande para el editor')
            with s.sftp.open(path,'rb') as f:content=f.read(max_bytes+1)
            if len(content)>max_bytes:raise IndustrialError('Archivo demasiado grande')
            return content
    def open_shell(self,s:Session,cols=110,rows=30):
        transport=s.client.get_transport()
        return transport.open_session(timeout=10)

manager=Manager()
