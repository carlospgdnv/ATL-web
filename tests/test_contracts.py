from __future__ import annotations
import io,json,struct,socket,threading,stat,os,time
from types import SimpleNamespace
import pytest
from app import catalog,modbus,store


def test_catalog_all_seven():
    assert len(catalog.SERVICES)==7
    assert catalog.SERVICES[3].alt_directory=='/home/SmartBridge2'

def test_names_and_command_contract():
    svc=catalog.SERVICES[0]
    assert catalog.command(svc,'start','ESM_CT2.xml')=='/home/MoxaApp/MoxaAppControl.sh start ESM_CT2'
    assert catalog.command(svc,'check','all').endswith('check all')
    for name in ('all.xml','a b.xml','../a.xml','bad.XML','x?.xml','-danger.xml'):
        assert not catalog.valid_name(name),name

def test_check_parser_on_one_line():
    states=catalog.parse_check('ESM_CT2 enable active ESM_CT1 enable inactive',['ESM_CT2.xml','ESM_CT1.xml'])
    assert states['ESM_CT2']['runtime']=='running'
    assert states['ESM_CT1']['runtime']=='stopped'

def test_check_parser_multiline():
    text='Checking all instance/s\nESM_CT2: enabled inactive\nESM_NCU2: enabled active\nComplete'
    states=catalog.parse_check(text,['ESM_CT2.xml','ESM_NCU2.xml'])
    assert states['ESM_CT2']=={'runtime':'stopped','startup':'enabled','warnings':[]}
    assert states['ESM_NCU2']['runtime']=='running'

def test_check_parser_not_active_contradiction_and_missing():
    a=catalog.parse_check('AA_1 enabled not active\nAA_10 disabled stopped',['AA_1.xml','AA_10.xml','Z.xml'])
    assert a['AA_1']['runtime']=='unknown'
    assert a['AA_10']['runtime']=='stopped'
    assert a['Z']['runtime']=='unknown'
    b=catalog.parse_check('ESM_CT2: enabled active inactive',['ESM_CT2.xml'])
    assert b['ESM_CT2']['runtime']=='unknown'

def test_check_parser_ansi_and_failed():
    result=catalog.parse_check('\x1b[31mTEST: disabled failed\x1b[0m',['TEST.xml'])
    assert result['TEST']['runtime']=='error' and result['TEST']['startup']=='disabled'

def test_remotelog():
    xml=b'<Configuration><xRemoteLog><ptcRemoteLogAddress>127.0.0.1</ptcRemoteLogAddress><uiRemoteLogPort>20002</uiRemoteLogPort></xRemoteLog></Configuration>'
    assert catalog.remote_log(xml)=={'available':True,'address':'127.0.0.1','port':20002}
    assert not catalog.remote_log('<Configuration/>')['available']
    assert not catalog.remote_log(xml.replace(b'20002',b'0'))['available']
    assert not catalog.remote_log(xml.replace(b'127.0.0.1',b'0.0.0.0'))['available']
    with pytest.raises(ValueError):catalog.remote_log('<!DOCTYPE foo><root/>')

def test_json_atomic(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA_PATH',tmp_path/'atl.json')
    x=store.add_device({'name':'UC1','host':'10.0.0.1','port':22,'username':'root','password':'secret'})
    obj=store.read()
    assert obj['devices'][0]['id']==x['id']
    assert 'password' not in json.dumps(obj)
    assert len(store.add_plant('Plant A')['id'])==32
    assert store.remove_device(x['id'])
    assert not store.read()['devices']

@pytest.mark.parametrize('persistent',[False,True])
def test_json_windows_replace_failure_is_bounded_and_preserves_data(tmp_path,monkeypatch,persistent):
    monkeypatch.setattr(store,'DATA_PATH',tmp_path/'workspace.json')
    store.add_plant('original')
    original=store.DATA_PATH.read_bytes()
    replace=os.replace
    attempts=[]
    pauses=[]
    def locked_replace(source,target):
        attempts.append(source)
        if persistent or len(attempts)<3:
            error=PermissionError('synthetic Windows file lock')
            error.winerror=5
            raise error
        replace(source,target)
    monkeypatch.setattr(store.os,'replace',locked_replace)
    monkeypatch.setattr(time,'sleep',pauses.append)
    if persistent:
        with pytest.raises(PermissionError):store.add_plant('new')
        assert store.DATA_PATH.read_bytes()==original
        assert len(attempts)==5 and len(pauses)==4
    else:
        store.add_plant('new')
        assert [item['name'] for item in store.read()['plants']]==['original','new']
        assert len(attempts)==3 and len(pauses)==2
    assert not list(tmp_path.glob('.atl-*.json'))

def test_crc_reference():
    # Well-known Modbus CRC for 01 03 00 00 00 0A -> CD C5
    assert modbus.crc16(bytes.fromhex('01 03 00 00 00 0A')).to_bytes(2,'little').hex()=='c5cd'

def test_decoder_types_precision():
    assert modbus.decode([0xffff],'INT16')==[-1]
    assert modbus.decode([0xffff,0xfffe],'INT32')==[-2]
    assert modbus.decode([0x3f80,0],'FLOAT32')==[1.0]
    assert modbus.decode([0,0x3f80],'FLOAT32','CDAB')==[1.0]
    assert modbus.decode([0xffff]*4,'UINT64')==['18446744073709551615']
    assert modbus.decode([0x4154,0x4c00],'STRING')=='ATL'
    assert modbus.decode([0x4154,0x4c00],'HEX')=='41 54 4C 00'

def fixture_server(mode='tcp',response_fc=3,exception=False,crc_error=False):
    server=socket.socket();server.bind(('127.0.0.1',0));server.listen(1)
    port=server.getsockname()[1]
    def serve():
        try:
            conn,_=server.accept();conn.settimeout(3)
            with conn:
                request=conn.recv(2048)
                if mode=='tcp':
                    tid=request[:2];unit=request[6];pdu=bytes([response_fc|0x80,2]) if exception else bytes([response_fc,4,0x3f,0x80,0,0]);payload=bytes([unit])+pdu
                    conn.sendall(tid+b'\x00\x00'+len(payload).to_bytes(2,'big')+payload)
                else:
                    unit=request[0];pdu=bytes([response_fc|0x80,2]) if exception else bytes([response_fc,4,0x3f,0x80,0,0]);bare=bytes([unit])+pdu
                    checksum=modbus.crc16(bare)^(1 if crc_error else 0)
                    conn.sendall(bare+struct.pack('<H',checksum))
        finally:server.close()
    thread=threading.Thread(target=serve);thread.start()
    return port,thread

@pytest.mark.parametrize('mode',['tcp','rtu-tcp'])
def test_real_socket_modbus_read(mode):
    port,t=fixture_server(mode)
    try:
        result=modbus.transact('127.0.0.1',port,mode,1,3,100,2)
        assert result['values']==[0x3f80,0]
        assert modbus.decode(result['values'],'FLOAT32')==[1.0]
        assert result['tx'] and result['rx']
    finally:t.join(timeout=4)

def test_modbus_exception_and_crc():
    port,t=fixture_server('tcp',exception=True)
    with pytest.raises(modbus.ModbusError,match='Illegal Data Address'):modbus.transact('127.0.0.1',port,'tcp',1,3,0,2)
    t.join(timeout=4)
    port,t=fixture_server('rtu-tcp',crc_error=True)
    with pytest.raises(modbus.ModbusError,match='CRC_ERROR'):modbus.transact('127.0.0.1',port,'rtu-tcp',1,3,0,2)
    t.join(timeout=4)

def test_invalid_modbus_requests_before_network():
    for fc,q in ((3,126),(1,2001)):
        with pytest.raises(modbus.ModbusError):modbus.transact('127.0.0.1',60000,'tcp',1,fc,0,q)

def test_process_matching_precise():
    from app.main import process_matches
    text='42 ./Moxa -c Configurations/MAR_BS.xml\n43 ./Moxa -c Configurations/OTHER.xml\n44 grep Moxa\n45 /home/MoxaApp/Moxa -c /home/MoxaApp/Configurations/MAR_BS.xml'
    assert process_matches(text,'Moxa','MAR_BS.xml')==[42,45]
