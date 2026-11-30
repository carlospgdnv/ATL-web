from fastapi.testclient import TestClient
from app.main import app
from app import store
from collections import deque
from types import SimpleNamespace
from starlette.websockets import WebSocketDisconnect
import pytest
import errno
import stat
from paramiko import SSHException
from app.ssh import Session, manager
from app.documents import documents

client=TestClient(app)

def test_health_and_static():
    assert client.get('/api/health').json()['status']=='ok'
    page=client.get('/')
    assert page.status_code==200 and 'ATL' in page.text
    assert page.headers['cache-control']=='no-store'
    style=client.get('/static/styles.css')
    assert style.status_code==200 and style.headers['cache-control']=='no-store'
    assert client.get('/api/catalog').status_code==200
    assert len(client.get('/api/catalog').json())==7

def test_devices_and_plants_json(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA_PATH',tmp_path/'workspace.json')
    plant=client.post('/api/plants',json={'name':'Planta Sintética'}).json()
    assert plant['id']
    payload={'name':'UC Prueba','host':'192.0.2.12','port':22,'username':'root'}
    res=client.post('/api/devices',json=payload)
    assert res.status_code==200
    did=res.json()['id']
    assert client.post(f'/api/devices/{did}/plant',json={'plant_id':plant['id']}).json()['plant_id']==plant['id']
    assert '192.0.2.12' in client.get('/api/workspace').text
    assert client.delete(f'/api/devices/{did}').json()['removed']

def test_no_actions_without_ssh_session():
    assert client.post('/api/services/action',json={'session_id':'missing','service':'MoxaApp'}).status_code==400
    assert client.post('/api/sftp/list',json={'session_id':'missing','path':'/'}).status_code==400
    assert client.post('/api/xml/open',json={'session_id':'missing','path':'/config.xml'}).status_code==400
    assert client.get('/api/remotelog').status_code==200

@pytest.mark.parametrize('route',['/api/sftp/list','/api/services/discover'])
@pytest.mark.parametrize('error,status,message',[
    (TimeoutError('synthetic timeout'),504,'Tiempo de espera'),
    (SSHException('synthetic closed channel'),502,'Reconecta'),
    (EOFError('synthetic EOF'),502,'Reconecta'),
])
def test_remote_failures_return_explicit_json(monkeypatch,caplog,route,error,status,message):
    class BrokenSFTP:
        def stat(self,path):raise error
        def listdir_attr(self,path):raise error
    s=Session('fixture','192.0.2.1',22,'test',SimpleNamespace(get_transport=lambda:SimpleNamespace(is_active=lambda:True)),BrokenSFTP())
    monkeypatch.setattr(manager,'sessions',{s.id:s})
    response=client.post(route,json={'session_id':s.id,'path':'/synthetic'})
    assert response.status_code==status
    assert message in response.json()['detail']
    assert route in caplog.text

@pytest.mark.parametrize('error,status',[
    (FileNotFoundError(errno.ENOENT,'synthetic missing path'),404),
    (PermissionError(errno.EACCES,'synthetic denied'),403),
])
def test_sftp_path_errors_are_not_internal_errors(monkeypatch,error,status):
    s=Session('fixture','192.0.2.1',22,'test',None,SimpleNamespace(listdir_attr=lambda path:(_ for _ in ()).throw(error)))
    monkeypatch.setattr(manager,'get',lambda sid:s)
    response=client.post('/api/sftp/list',json={'session_id':s.id,'path':'/synthetic'})
    assert response.status_code==status
    assert response.json()['detail']

def test_discovery_uses_session_lock_and_reports_service_errors(monkeypatch):
    class Remote:
        def stat(self,path):
            assert s.lock._is_owned()
            if path=='/home/MoxaApp/MoxaAppControl.sh':raise PermissionError(errno.EACCES,'synthetic denied')
            if path=='/home/SmartBridge2/SmartBridge2Control.sh':return SimpleNamespace(st_mode=stat.S_IFREG|0o755)
            raise FileNotFoundError(errno.ENOENT,'synthetic missing')
        def listdir_attr(self,path):
            assert s.lock._is_owned()
            raise PermissionError(errno.EACCES,'synthetic denied configurations')
    s=Session('fixture','192.0.2.1',22,'test',None,Remote())
    monkeypatch.setattr(manager,'get',lambda sid:s)
    response=client.post('/api/services/discover',json={'session_id':s.id})
    assert response.status_code==200
    services=response.json()['services']
    assert [item['name'] for item in services]==['MoxaApp','SmartBridge2']
    assert all(item['error'] for item in services)
    assert services[0]['detected'] is False
    assert services[1]['detected'] is True

def test_discovery_configuration_timeout_is_not_empty_success(monkeypatch):
    class Remote:
        def stat(self,path):
            if path=='/home/MoxaApp/MoxaAppControl.sh':return SimpleNamespace(st_mode=stat.S_IFREG|0o755)
            raise FileNotFoundError(errno.ENOENT,'synthetic missing')
        def listdir_attr(self,path):raise TimeoutError()
    s=Session('fixture','192.0.2.1',22,'test',None,Remote())
    monkeypatch.setattr(manager,'get',lambda sid:s)
    response=client.post('/api/services/discover',json={'session_id':s.id})
    assert response.status_code==504
    assert '/home/MoxaApp/Configurations' in response.json()['detail']

def test_close_document_without_live_transport_preserves_ownership(monkeypatch):
    monkeypatch.setattr(documents,'items',{'owned':SimpleNamespace(session_id='fixture'),'foreign':SimpleNamespace(session_id='other')})
    monkeypatch.setattr(manager,'get',lambda sid:(_ for _ in ()).throw(RuntimeError('closing must not use SSH')))
    rejected=client.post('/api/xml/close',json={'session_id':'fixture','document_id':'foreign'})
    assert rejected.status_code==400 and 'foreign' in documents.items
    closed=client.post('/api/xml/close',json={'session_id':'fixture','document_id':'owned'})
    assert closed.status_code==200 and closed.json()=={'closed':True}
    assert 'owned' not in documents.items and 'foreign' in documents.items

def test_monaco_worker_sourcemap_is_available():
    response=client.get('/static/vendor/min-maps/vs/base/worker/workerMain.js.map')
    assert response.status_code==200
    assert response.json()['version']==3

def test_modbus_invalid_payload_rejected():
    payload={'host':'127.0.0.1','port':502,'mode':'tcp','unit':1,'fc':3,'address':65535,'quantity':2}
    res=client.post('/api/modbus/read',json=payload)
    assert res.status_code==400

def test_writes_require_explicit_double_confirmation():
    payload={'host':'127.0.0.1','port':502,'mode':'tcp','unit':1,'fc':6,'address':0,'quantity':1,'values':[1]}
    assert client.post('/api/modbus/write',json=payload).status_code==400
    assert client.post('/api/modbus/write',json={**payload,'confirmed':True}).status_code==400

def test_export_csv_xlsx():
    data={'rows':[{'timestamp':'2030-01-01T00:00:00Z','host':'192.0.2.1','register':40001,'value':123,'quality':'GOOD','latency_ms':10}]}
    csv=client.post('/api/export',json={**data,'format':'csv'})
    assert csv.status_code==200 and b'123' in csv.content
    xlsx=client.post('/api/export',json={**data,'format':'xlsx'})
    assert xlsx.status_code==200 and xlsx.content[:2]==b'PK'

class Shell:
    def __init__(self, output=()):
        self.output=deque(output)
        self.sent=[]
        self.sizes=[]
        self.closed=False
        self.finished=False
    def recv_ready(self):return bool(self.output)
    def recv(self,size):return self.output.popleft()
    def exit_status_ready(self):return self.finished
    def sendall(self,text):
        self.sent.append(text)
        self.output.append(text.encode('utf-8'))
    def resize_pty(self,**size):self.sizes.append(size)
    def close(self):self.closed=True

def test_terminal_preserves_binary_utf8_sends_keys_and_respects_editing(monkeypatch):
    from app.ssh import manager
    shell=Shell([b'\x1b[32mcaf\xc3',b'\xa9\x1b[0m\r\n'])
    session=SimpleNamespace(editing=True,client=SimpleNamespace(invoke_shell=lambda **kwargs:shell))
    monkeypatch.setattr(manager,'get',lambda sid:session)
    with TestClient(app,client=('127.0.0.1',50000)) as local:
        with local.websocket_connect('/api/ws/terminal/fixture?format=binary') as ws:
            assert ws.receive_bytes()+ws.receive_bytes()==b'\x1b[32mcaf\xc3\xa9\x1b[0m\r\n'
            ws.send_json({'type':'resize','cols':120,'rows':32})
            text='á\t\x1b[D\x7f\x03\r'
            ws.send_json({'type':'input','text':text})
            assert ws.receive_bytes()==text.encode('utf-8')
            assert shell.sent==[text]
            assert shell.sizes==[{'width':120,'height':32}]
            session.editing=False
            ws.send_json({'type':'input','text':'blocked\r'})
            assert 'Edición deshabilitada' in ws.receive_text()
            assert shell.sent==[text]
    assert shell.closed

def test_terminal_remote_exit_closes_browser_connection(monkeypatch):
    from app.ssh import manager
    shell=Shell()
    shell.finished=True
    session=SimpleNamespace(editing=True,client=SimpleNamespace(invoke_shell=lambda **kwargs:shell))
    monkeypatch.setattr(manager,'get',lambda sid:session)
    with TestClient(app,client=('127.0.0.1',50000)) as local:
        with local.websocket_connect('/api/ws/terminal/fixture') as ws:
            with pytest.raises(WebSocketDisconnect):ws.receive_bytes()
    assert shell.closed

def test_legacy_terminal_text_protocol_keeps_fragmented_utf8(monkeypatch):
    from app.ssh import manager
    shell=Shell([b'caf\xc3',b'\xa9\r\n'])
    session=SimpleNamespace(editing=True,client=SimpleNamespace(invoke_shell=lambda **kwargs:shell))
    monkeypatch.setattr(manager,'get',lambda sid:session)
    with TestClient(app,client=('127.0.0.1',50000)) as local:
        with local.websocket_connect('/api/ws/terminal/fixture') as ws:
            assert ws.receive_text()+ws.receive_text()=='café\r\n'
    assert shell.closed
