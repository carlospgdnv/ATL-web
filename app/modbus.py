"""Bounded Modbus TCP + RTU-over-TCP, FC01-06,16; no automatic write retry."""
from __future__ import annotations
import socket,struct,time,math

class ModbusError(Exception):pass
EXCEPTIONS={1:'Illegal Function',2:'Illegal Data Address',3:'Illegal Data Value',4:'Server Device Failure',5:'Acknowledge',6:'Server Device Busy',8:'Memory Parity Error',10:'Gateway Path Unavailable',11:'Gateway Target Failed to Respond'}

def crc16(data:bytes)->int:
    crc=0xffff
    for b in data:
        crc^=b
        for _ in range(8):crc=(crc>>1)^(0xA001 if crc&1 else 0)
    return crc

def read_exact(sock,n):
    parts=[]
    while n>0:
        part=sock.recv(n)
        if not part:raise ModbusError('CONNECTION_CLOSED: trama incompleta')
        parts.append(part);n-=len(part)
    return b''.join(parts)

def transact(host:str,port:int,mode:str,unit:int,fc:int,address:int,quantity:int,timeout:float=3,values:list[int]|None=None)->dict:
    if mode not in ('tcp','rtu-tcp'):raise ModbusError('Modo Modbus desconocido')
    if not 1<=unit<=247 or not 1<=port<=65535 or not 0<=address<=65535:raise ModbusError('Parámetros fuera de rango')
    if fc not in (1,2,3,4,5,6,16):raise ModbusError('Función no soportada')
    if fc in (1,2) and not 1<=quantity<=2000:raise ModbusError('Cantidad de bits inválida')
    if fc in (3,4) and not 1<=quantity<=125:raise ModbusError('Cantidad de registros inválida')
    if fc==16 and not 1<=len(values or [])<=123:raise ModbusError('Cantidad de escritura inválida')
    if address+max(quantity,len(values or []),1)-1>65535:raise ModbusError('Rango supera 65535')
    if not .05<=timeout<=60:raise ModbusError('Timeout fuera de rango')
    if fc in (1,2,3,4):pdu=struct.pack('>BHH',fc,address,quantity)
    elif fc in (5,6):
        if not values or len(values)!=1:raise ModbusError('Un valor requerido')
        v=values[0]
        if fc==5:v=0xff00 if bool(v) else 0x0000
        elif not 0<=v<=65535:raise ModbusError('UINT16 inválido')
        pdu=struct.pack('>BHH',fc,address,v)
    else:
        if any(not 0<=v<=65535 for v in values):raise ModbusError('UINT16 inválido')
        pdu=struct.pack('>BHHB',16,address,len(values),len(values)*2)+struct.pack('>'+('H'*len(values)),*values)
    started=time.monotonic()
    if mode=='tcp':request=struct.pack('>HHHB',0x1243,0,len(pdu)+1,unit)+pdu
    else:
        bare=bytes([unit])+pdu;request=bare+struct.pack('<H',crc16(bare))
    try:
        with socket.create_connection((host,port),timeout=timeout) as sock:
            sock.settimeout(timeout);sock.sendall(request)
            if mode=='tcp':
                header=read_exact(sock,7);tid,proto,size,runit=struct.unpack('>HHHB',header)
                if tid!=0x1243 or proto!=0 or runit!=unit or not 2<=size<=254:raise ModbusError('INVALID_RESPONSE: cabecera MBAP')
                body=read_exact(sock,size-1);response=header+body
            else:
                head=read_exact(sock,2)
                if head[0]!=unit:raise ModbusError('INVALID_RESPONSE: Unit ID')
                if head[1]&0x80:tail=read_exact(sock,3)
                elif fc in (1,2,3,4):tail=read_exact(sock,1);tail+=read_exact(sock,tail[0]+2)
                else:tail=read_exact(sock,6)
                response=head+tail
                if crc16(response[:-2])!=int.from_bytes(response[-2:],'little'):raise ModbusError('CRC_ERROR')
                body=response[1:-2]
    except socket.timeout as e:raise ModbusError('TIMEOUT') from e
    except OSError as e:raise ModbusError(f'TRANSPORT_ERROR: {e}') from e
    if body[0]==(fc|0x80):
        code=body[1] if len(body)>1 else -1
        raise ModbusError(f'MODBUS_EXCEPTION {code:02X}: {EXCEPTIONS.get(code,"Unknown exception")}')
    if body[0]!=fc:raise ModbusError('INVALID_RESPONSE: función')
    if fc in (1,2,3,4):
        count=body[1];payload=body[2:]
        if len(payload)!=count:raise ModbusError('INCOMPLETE_FRAME: longitud de respuesta')
        if fc in (1,2):
            if count<(quantity+7)//8:raise ModbusError('INCOMPLETE_FRAME')
            result=[(payload[i//8]>>(i%8))&1 for i in range(quantity)]
        else:
            if count!=quantity*2:raise ModbusError('INVALID_RESPONSE: registros incompletos')
            result=list(struct.unpack('>'+('H'*quantity),payload))
    else:
        if len(body)<5 or int.from_bytes(body[1:3],'big')!=address:raise ModbusError('INVALID_RESPONSE: ACK incorrecto')
        echoed=int.from_bytes(body[3:5],'big')
        expected=len(values) if fc==16 else (0xff00 if fc==5 and values[0] else (0 if fc==5 else values[0]))
        if echoed!=expected:raise ModbusError('INVALID_RESPONSE: eco de escritura incorrecto')
        result=[]
    return {'values':result,'latency_ms':round((time.monotonic()-started)*1000,1),'tx':request.hex(' ').upper(),'rx':response.hex(' ').upper(),'function':fc,'unit':unit,'wrote':fc in (5,6,16)}

def decode(registers:list[int],kind:str='UINT16',order:str='ABCD'):
    if kind in ('HEX','ASCII','STRING'):
        raw=b''.join(x.to_bytes(2,'big') for x in registers)
        return raw.hex(' ').upper() if kind=='HEX' else raw.rstrip(b'\0').decode('ascii' if kind=='ASCII' else 'utf-8','replace')
    count={'UINT16':1,'INT16':1,'UINT32':2,'INT32':2,'FLOAT32':2,'UINT64':4,'INT64':4,'FLOAT64':4}.get(kind)
    if count is None:raise ModbusError('Tipo de dato desconocido')
    values=[]
    for start in range(0,len(registers),count):
        words=registers[start:start+count]
        if len(words)!=count:break
        b=b''.join(x.to_bytes(2,'big') for x in words)
        if order=='CDAB': b=b[2:4]+b[:2] if count==2 else b''.join(b[i:i+2] for i in range(len(b)-2,-1,-2))
        elif order=='BADC': b=b''.join(b[i:i+2][::-1] for i in range(0,len(b),2))
        elif order=='DCBA': b=b[::-1]
        elif order!='ABCD':raise ModbusError('Orden de bytes inválido')
        if kind.startswith('FLOAT'): val=struct.unpack('>f' if count==2 else '>d',b)[0]
        else:val=int.from_bytes(b,'big',signed=kind.startswith('INT'))
        if isinstance(val,float) and not math.isfinite(val):val=None
        if isinstance(val,int) and abs(val)>9007199254740991:val=str(val)
        values.append(val)
    return values
