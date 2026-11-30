import asyncio
import codecs
import io
import json
import stat
from collections import deque
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app import catalog
from app.documents import Documents, change_summary, decode, digest, parse
from app.main import app
from app.remotelog import RemoteLogs, bound
from app.ssh import IndustrialError, Session, manager

PATH = '/home/SmartBridge2/Configurations/TEST.xml'
XML = b'<?xml version="1.0" encoding="utf-8"?>\r\n<Configuration><value>1</value></Configuration>\r\n'
RL_XML = b'<Configuration><xRemoteLog><ptcRemoteLogAddress>127.0.0.1</ptcRemoteLogAddress><uiRemoteLogPort>20002</uiRemoteLogPort></xRemoteLog></Configuration>'

class MemoryFile(io.BytesIO):
    def __init__(self, sftp, path, mode):
        self.sftp, self.path, self.mode = sftp, path, mode
        if 'x' in mode and path in sftp.files: raise FileExistsError(path)
        super().__init__(sftp.files.get(path, b'') if 'r' in mode else b'')
    def close(self):
        if not self.closed and ('w' in self.mode or 'x' in self.mode):
            self.sftp.files[self.path] = self.getvalue()
        super().close()
    def write(self, raw):
        if self.sftp.fail_write and self.path.endswith('.tmp'): raise OSError('write failed')
        if self.sftp.fail_backup and '.atlweb-backup-' in self.path: raise OSError('backup failed')
        return super().write(raw)

class SFTP:
    def __init__(self, raw=XML):
        self.files = {PATH: raw}
        self.fail_backup = self.fail_write = self.fail_rename = self.bad_readback = False
        self.renamed = False
    def normalize(self, path): return path
    def stat(self, path):
        if path not in self.files: raise FileNotFoundError(path)
        return SimpleNamespace(st_mode=stat.S_IFREG|0o640, st_size=len(self.files[path]), st_uid=1000, st_gid=1000)
    lstat = stat
    def open(self, path, mode): return MemoryFile(self, path, mode)
    def chmod(self, path, mode): assert mode in (0o640,0o600)
    def chown(self, path, uid, gid): assert (uid,gid) == (1000,1000)
    def remove(self, path): self.files.pop(path)
    def posix_rename(self, source, destination):
        if self.fail_rename: raise OSError('POSIX rename unsupported')
        self.files[destination] = self.files.pop(source)
        self.renamed = True
        if self.bad_readback: self.files[destination] = b'<corrupted/>'
    def listdir_attr(self, path):
        return [SimpleNamespace(filename='TEST.xml',st_mode=stat.S_IFREG|0o640,st_size=len(self.files[PATH]))]

class Channel:
    def __init__(self, pid=101, error=False, uncertain=False):
        self.pid, self.error, self.uncertain = pid, error, uncertain
        self.pending = deque([f'__ATL_PID__{pid}\r\n'.encode(), b'Com Sta', b'tus: 255\r\n'])
        self.closed = self.done = False
        self.commands = []
    def get_pty(self, **kwargs): self.pty = kwargs
    def exec_command(self, command): self.commands.append(command)
    def recv_ready(self): return bool(self.pending)
    def recv(self, size): return self.pending.popleft()
    def recv_stderr_ready(self): return False
    def exit_status_ready(self): return self.done or self.error
    def recv_exit_status(self): return 1 if self.error else 0
    def send(self, data):
        assert data == '\x03'
        if not self.uncertain: self.done = True
    def close(self): self.closed = True

class Transport:
    def __init__(self, channels): self.channels, self.active = channels, True
    def is_active(self): return self.active
    def open_session(self, **kwargs): return self.channels.pop(0)

def session(sid='s', host='192.0.2.1', raw=XML, channels=None):
    transport = Transport(channels or [])
    client = SimpleNamespace(get_transport=lambda:transport, close=lambda:None)
    return Session(sid,host,22,'test',client,SFTP(raw),fingerprint='SHA256:test')

@pytest.fixture
def setup_docs(monkeypatch):
    s = session()
    monkeypatch.setattr(manager,'get',lambda sid:s if sid==s.id else (_ for _ in ()).throw(IndustrialError('Sesión incorrecta')))
    docs = Documents()
    d = docs.open(s,PATH)
    return s, docs, d

def test_document_requires_review_exact_buffer_and_verified_backup(setup_docs):
    s, docs, opened = setup_docs
    changed = opened['content'].replace('>1<','>2<')
    did = opened['document_id']
    with pytest.raises(IndustrialError,match='Revisión'):docs.save(s.id,did,changed,'not-reviewed')
    reviewed = docs.review(s.id,did,changed)
    assert '-<Configuration>' in reviewed['diff']
    result = docs.save(s.id,did,changed,reviewed['review_token'])
    assert result['backup'] == reviewed['backup']
    assert result['verified'] and s.sftp.files[PATH] == changed.encode()
    assert s.sftp.files[result['backup']] == XML
    metadata = json.loads(s.sftp.files[result['backup']+'.json'])
    assert metadata['path'] == PATH and metadata['sha256'] == digest(XML)
    assert 'password' not in metadata
    with pytest.raises(IndustrialError,match='Revisión'):docs.save(s.id,did,changed,reviewed['review_token'])
    recovered = docs.backup(s.id,did,result['backup'])
    assert recovered['content'].encode() == XML

def test_review_cannot_authorize_changed_buffer_or_disabled_editing(setup_docs):
    s, docs, opened = setup_docs
    did, text = opened['document_id'], opened['content']
    token = docs.review(s.id,did,text)['review_token']
    with pytest.raises(IndustrialError,match='buffer'):docs.save(s.id,did,text.replace('>1<','>2<'),token)
    token = docs.review(s.id,did,text)['review_token']
    s.editing = False
    with pytest.raises(IndustrialError,match='Edición'):docs.save(s.id,did,text,token)
    assert s.sftp.files[PATH] == XML

@pytest.mark.parametrize('before,after,expected',[
    ('a\nb\nc\n','a\nB\nc\n',(0,0,1,1)),
    ('a\nb\nc\nd\ne\n','a\nB\nextra\nc\nd\n',(1,1,1,2)),
    ('a\nb\n','a\nb\n',(0,0,0,0)),
])
def test_review_line_summary_does_not_double_count_replacements(before,after,expected):
    summary=change_summary(before,after)
    assert tuple(summary[key] for key in ('added','removed','modified','change_blocks')) == expected

def test_line_endings_only_are_explicit_in_summary():
    summary=change_summary('a\r\nb\r\n','a\nb\n')
    assert summary['only_line_endings'] and summary['modified']==0

def test_remote_conflict_two_tabs_and_rebase_preserves_local(setup_docs):
    s, docs, first = setup_docs
    second = docs.open(s,PATH)
    local = first['content'].replace('>1<','>2<')
    review = docs.review(s.id,first['document_id'],local)
    docs.save(s.id,first['document_id'],local,review['review_token'])
    conflict = docs.review(s.id,second['document_id'],second['content'].replace('>1<','>3<'))
    assert conflict['conflict'] and '>3<' in conflict['local'] and '>2<' in conflict['remote']
    rebased = docs.rebase(s.id,second['document_id'],conflict['remote_hash'])
    assert '>2<' in rebased['content']
    assert '>3<' in conflict['local']
    assert docs.review(s.id,second['document_id'],conflict['local'])['conflict'] is False

def test_remote_change_after_review_is_not_overwritten(setup_docs):
    s, docs, d = setup_docs
    review = docs.review(s.id,d['document_id'],d['content'].replace('>1<','>2<'))
    s.sftp.files[PATH] = b'<external/>'
    with pytest.raises(IndustrialError,match='Conflicto'):docs.save(s.id,d['document_id'],d['content'].replace('>1<','>2<'),review['review_token'])
    assert s.sftp.files[PATH] == b'<external/>' and not s.sftp.renamed

@pytest.mark.parametrize('failure',['fail_backup','fail_write','fail_rename','bad_readback'])
def test_save_failure_is_explicit_and_not_success(setup_docs,failure):
    s, docs, d = setup_docs
    text = d['content'].replace('>1<','>2<')
    review = docs.review(s.id,d['document_id'],text)
    setattr(s.sftp,failure,True)
    with pytest.raises((IndustrialError,OSError)):docs.save(s.id,d['document_id'],text,review['review_token'])
    if failure != 'bad_readback': assert s.sftp.files[PATH] == XML
    assert not any(name.endswith('.tmp') for name in s.sftp.files)

@pytest.mark.parametrize('encoding,bom',[('utf-8',codecs.BOM_UTF8),('utf-16-le',codecs.BOM_UTF16_LE),
                                       ('utf-16-be',codecs.BOM_UTF16_BE),('windows-1252',b'')])
def test_encoding_bom_and_crlf_preserved(monkeypatch,encoding,bom):
    declaration = 'UTF-16' if encoding.startswith('utf-16') else encoding
    text = f'<?xml version="1.0" encoding="{declaration}"?>\r\n<root>á</root>\r\n'
    raw = bom+text.encode(encoding)
    s=session(raw=raw);docs=Documents();monkeypatch.setattr(manager,'get',lambda sid:s)
    opened=docs.open(s,PATH);changed=opened['content'].replace('á','é')
    assert opened['content'] == text
    review=docs.review(s.id,opened['document_id'],changed)
    docs.save(s.id,opened['document_id'],changed,review['review_token'])
    assert s.sftp.files[PATH] == bom+changed.encode(encoding)

@pytest.mark.parametrize('xml',['<root><a></root>','<root a=1/>','<!DOCTYPE root SYSTEM "file:///secret"><root/>',
                               '<root>&unknown;</root>'])
def test_invalid_xml_does_not_write(setup_docs,xml):
    s,docs,d=setup_docs
    with pytest.raises(Exception):docs.review(s.id,d['document_id'],xml)
    assert s.sftp.files[PATH] == XML

def test_xsd_external_access_refused_and_validation_positions(setup_docs):
    s,docs,d=setup_docs
    result=docs.validate(s.id,d['document_id'],'<root>\n<a></root>')
    assert not result['valid'] and result['line'] == 2
    schema='<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:include schemaLocation="file:///secret"/></xs:schema>'
    with pytest.raises(IndustrialError,match='externas'):docs.validate(s.id,d['document_id'],'<root/>',schema)

def test_same_name_other_device_never_mixes_sessions(monkeypatch):
    one,two=session('one'),session('two','192.0.2.2',b'<two/>')
    monkeypatch.setattr(manager,'get',lambda sid:{'one':one,'two':two}[sid])
    docs=Documents();a,b=docs.open(one,PATH),docs.open(two,PATH)
    assert a['document_id'] != b['document_id'] and a['device'] != b['device']
    with pytest.raises(IndustrialError,match='pertenece'):docs.review('two',a['document_id'],'<changed/>')

def test_smartbridge_catalog_and_service_contract(monkeypatch):
    svc=catalog.SERVICES[1]
    assert svc.name=='SmartBridge2'
    assert catalog.command(svc,'start','TEST.xml')=='/home/SmartBridge2/SmartBridge2Control.sh start TEST'
    s=session();monkeypatch.setattr(manager,'get',lambda sid:s)
    commands=[]
    def execute(s,command,*args):
        commands.append(command)
        return {'code':0,'stdout':'TEST enable active','stderr':''}
    monkeypatch.setattr(manager,'exec',execute)
    client=TestClient(app)
    response=client.post('/api/services/action',json={'session_id':s.id,'service':'SmartBridge2','filename':'TEST.xml','action':'start','confirmed':True})
    assert response.json()['verified']
    assert commands==['/home/SmartBridge2/SmartBridge2Control.sh start TEST','/home/SmartBridge2/SmartBridge2Control.sh check all']
    assert client.post('/api/services/action',json={'session_id':s.id,'service':'SmartBridge2','directory':'/home/MoxaApp'}).status_code==400

def test_endpoint_encoded_xml_invalid_and_duplicates():
    text=RL_XML.decode()
    assert catalog.remote_log(codecs.BOM_UTF16_LE+text.encode('utf-16-le'))['available']
    assert not catalog.remote_log('<invalid')['available']
    assert not catalog.remote_log(text.replace('</Configuration>',text+'</Configuration>'))['available']
    assert not catalog.remote_log(text.replace('20002','65536'))['available']
    assert bound('LISTEN 0 1 127.0.0.1:20002 users:(("nc",pid=101,fd=3))','127.0.0.1',20002,101)
    assert not bound('LISTEN 0 1 127.0.0.1:200020 users:(("nc",pid=101,fd=3))','127.0.0.1',20002,101)

def test_two_listeners_independent_stop_and_fragmented_output(monkeypatch):
    commands=[];channels=[Channel(101),Channel(102)]
    s=session(raw=RL_XML,channels=channels.copy())
    def execute(sess,command,*args):
        commands.append(command)
        if 'nc -h' in command:return {'code':1,'stdout':'nc -l -s addr -p port','stderr':''}
        return {'code':0,'stdout':'LISTEN 0 1 127.0.0.1:20002 users:(("nc",pid=101,fd=3))\nLISTEN 0 1 127.0.0.1:20003 users:(("nc",pid=102,fd=3))','stderr':''}
    monkeypatch.setattr(manager,'exec',execute)
    async def exercise():
        logs=RemoteLogs()
        first=await logs.start(s,'SmartBridge2','TEST.xml','/home/SmartBridge2',{'available':True,'address':'127.0.0.1','port':20002})
        with pytest.raises(IndustrialError,match='reservado'):
            await logs.start(s,'MoxaApp','OTHER.xml','/home/MoxaApp',{'available':True,'address':'127.0.0.1','port':20002})
        second=await logs.start(s,'SmartBridge2','OTHER.xml','/home/SmartBridge2',{'available':True,'address':'127.0.0.1','port':20003})
        await asyncio.sleep(.15)
        assert logs.get(first['id']).state=='Listening'
        assert logs.get(first['id']).capture.events[0]['severity']=='error'
        result=await logs.stop(first['id'])
        assert result['state']=='Stopped'
        assert logs.get(second['id']).state=='Listening' and not channels[1].closed
        assert s.client.get_transport().is_active()
        assert not any('Control.sh' in command or 'kill' in command for command in commands)
        await logs.disconnect(s.id)
        assert logs.get(second['id']).state=='Stopped'
    asyncio.run(exercise())

def test_nc_missing_error_and_uncertain_stop(monkeypatch):
    async def exercise():
        logs=RemoteLogs();s=session(channels=[Channel(uncertain=True)])
        monkeypatch.setattr(manager,'exec',lambda *args:{'code':127,'stdout':'','stderr':'nc: not found'})
        with pytest.raises(IndustrialError,match='Netcat'):await logs.start(s,'SmartBridge2','TEST.xml','/home/SmartBridge2',{'available':True,'address':'127.0.0.1','port':20002})
        assert not logs.items
        monkeypatch.setattr(manager,'exec',lambda *args:{'code':0,'stdout':'nc -l -s address -p port','stderr':''})
        item=await logs.start(s,'SmartBridge2','TEST.xml','/home/SmartBridge2',{'available':True,'address':'127.0.0.1','port':20002})
        await asyncio.sleep(.1)
        result=await logs.stop(item['id'])
        assert result['state']=='Uncertain' and logs.get(item['id']).channel.closed
        with pytest.raises(IndustrialError,match='reservado'):await logs.start(s,'SmartBridge2','TEST.xml','/home/SmartBridge2',{'available':True,'address':'127.0.0.1','port':20002})
    asyncio.run(exercise())

def test_nc_exit_error_and_empty_stream(monkeypatch):
    async def exercise():
        channel=Channel(error=True);channel.pending=deque([b'__ATL_PID__101\r\n'])
        s=session(channels=[channel]);logs=RemoteLogs()
        monkeypatch.setattr(manager,'exec',lambda *args:{'code':0,'stdout':'nc -l -s address -p port','stderr':''})
        item=await logs.start(s,'SmartBridge2','TEST.xml','/home/SmartBridge2',{'available':True,'address':'127.0.0.1','port':20002})
        await asyncio.sleep(.1)
        assert logs.get(item['id']).state=='Error'
        assert not logs.get(item['id']).capture.events
    asyncio.run(exercise())

def test_api_xml_save_does_not_start_service(monkeypatch):
    import app.main as main
    s=session();docs=Documents()
    monkeypatch.setattr(main,'documents',docs)
    monkeypatch.setattr(manager,'get',lambda sid:s)
    monkeypatch.setattr(manager,'exec',lambda *args:pytest.fail('XML save must not execute SSH commands'))
    client=TestClient(app)
    opened=client.post('/api/xml/open',json={'session_id':s.id,'path':PATH}).json()
    assert client.post('/api/xml/copy',json={'session_id':s.id,'document_id':opened['document_id'],'content':opened['content']}).content==XML
    payload={'session_id':s.id,'document_id':opened['document_id'],'content':opened['content'].replace('>1<','>2<')}
    review=client.post('/api/xml/review',json=payload).json()
    assert client.post('/api/sftp/save-xml',json={**payload,'review_token':review['review_token']}).status_code==400
    assert client.post('/api/sftp/save-xml',json={**payload,'review_token':review['review_token'],'confirmed':True}).json()['verified']

def test_review_expiry_and_originals_can_be_restored(setup_docs,monkeypatch):
    import app.main as main
    s,docs,d=setup_docs
    content=d['content'].replace('>1<','>2<')
    review=docs.review(s.id,d['document_id'],content)
    stored=docs.items[d['document_id']]
    stored.review=(stored.review[0],stored.review[1],0)
    with pytest.raises(IndustrialError,match='expirada'):
        docs.save(s.id,d['document_id'],content,review['review_token'])
    monkeypatch.setattr(main,'documents',docs)
    response=TestClient(app).post('/api/xml/documents',json={'session_id':s.id})
    assert response.json()[0]['document_id']==d['document_id']
    assert response.json()[0]['content'].encode()==XML

def test_mixed_line_endings_preserved_without_modification(setup_docs):
    s,docs,d=setup_docs
    mixed=b'<root>\r\n<a/>\n</root>\r\n'
    s.sftp.files[PATH]=mixed
    opened=docs.open(s,PATH)
    assert opened['mixed_eol']
    review=docs.review(s.id,opened['document_id'],opened['content'])
    docs.save(s.id,opened['document_id'],opened['content'],review['review_token'])
    assert s.sftp.files[PATH]==mixed

def test_listener_api_status_export_stop_and_release(monkeypatch):
    import time
    import app.main as main
    s=session(raw=RL_XML,channels=[Channel()])
    logs=RemoteLogs()
    monkeypatch.setattr(main,'remote_logs',logs)
    monkeypatch.setattr(manager,'get',lambda sid:s)
    commands=[]
    def execute(sess,command,*args):
        commands.append(command)
        return {'code':0,'stdout':'nc -l -s addr -p port' if 'nc -h' in command else
                'LISTEN 0 1 127.0.0.1:20002 users:(("nc",pid=101,fd=3))','stderr':''}
    monkeypatch.setattr(manager,'exec',execute)
    with TestClient(app) as client:
        payload={'session_id':s.id,'service':'SmartBridge2','filename':'TEST.xml'}
        assert client.post('/api/remotelog/start',json=payload).status_code==400
        started=client.post('/api/remotelog/start',json={**payload,'confirmed':True}).json()
        id=started['id']
        time.sleep(.15)
        snapshot=client.get('/api/remotelog/'+id).json()
        assert snapshot['state']=='Listening' and snapshot['events'][0]['severity']=='error'
        assert client.get('/api/remotelog/'+id+'/export').content==b'Com Status: 255\r\n'
        assert client.delete('/api/remotelog/'+id).status_code==400
        assert client.post('/api/remotelog/'+id+'/stop',json={}).json()['state']=='Stopped'
        assert s.client.get_transport().is_active()
        assert client.delete('/api/remotelog/'+id).json()['released']
        assert client.get('/api/remotelog/'+id).status_code==400
    assert not any('Control.sh' in command for command in commands)

def test_closed_ssh_channel_without_exit_status_is_not_termination_proof(monkeypatch):
    async def exercise():
        channel=Channel()
        channel.pending=deque([b'__ATL_PID__101\r\n'])
        channel.exit_status_ready=lambda:True
        channel.recv_exit_status=lambda:-1
        s=session(channels=[channel]);logs=RemoteLogs()
        monkeypatch.setattr(manager,'exec',lambda *args:{'code':0,'stdout':'nc -l -s address -p port','stderr':''})
        item=await logs.start(s,'SmartBridge2','TEST.xml','/home/SmartBridge2',{'available':True,'address':'127.0.0.1','port':20002})
        await asyncio.sleep(.1)
        assert logs.get(item['id']).state=='Uncertain'
        with pytest.raises(IndustrialError,match='reservado'):
            await logs.start(s,'SmartBridge2','TEST.xml','/home/SmartBridge2',{'available':True,'address':'127.0.0.1','port':20002})
    asyncio.run(exercise())
