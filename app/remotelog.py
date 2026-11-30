"""Independent RemoteLog channels; browser navigation never owns capture lifetime."""
from __future__ import annotations
import asyncio
import logging
import re
import secrets
import shlex
import time
from typing import Any
from dataclasses import dataclass, field
from .logs import Capture
from .ssh import IndustrialError, Session, manager

log = logging.getLogger(__name__)
ACTIVE = {'Starting', 'Listening', 'Stopping', 'Uncertain'}

@dataclass
class Listener:
    id: str
    session: Session
    service: str
    filename: str
    directory: str
    address: str
    port: int
    state: str = 'Starting'
    message: str = 'Escucha solicitada; bind pendiente de verificar'
    pid: int | None = None
    channel: Any = None
    capture: Capture = field(init=False)
    task: asyncio.Task | None = None
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    def __post_init__(self): self.capture = Capture(self.session.id)
    def info(self):
        return {'id': self.id, 'session_id': self.session.id, 'host': self.session.host,
                'service': self.service, 'filename': self.filename, 'directory': self.directory,
                'address': self.address, 'port': self.port, 'state': self.state, 'message': self.message}

def bound(text: str, address: str, port: int, pid: int) -> bool:
    endpoint = re.compile(r'(?<![\w.:])' + re.escape(address) + ':' + str(port) + r'(?!\d)')
    process = re.compile(r'(?:pid=|(?<!\d))' + str(pid) + r'(?:,|/|\))')
    return any(endpoint.search(line) and process.search(line) for line in text.splitlines())

class RemoteLogs:
    def __init__(self):
        self.items: dict[str, Listener] = {}
        self.lock = asyncio.Lock()

    def get(self, id: str) -> Listener:
        item = self.items.get(id)
        if not item: raise IndustrialError('Listener inexistente')
        return item

    async def start(self, s: Session, service: str, filename: str, directory: str, info: dict) -> dict:
        if not s.editing: raise IndustrialError('Edición deshabilitada')
        if not info['available']: raise IndustrialError(info.get('reason', 'RemoteLog Unavailable'))
        async with self.lock:
            if len(self.items) >= 16: raise IndustrialError('Máximo 16 capturas; libera las finalizadas')
            for item in self.items.values():
                if item.state in ACTIVE and (item.session.peer_host or item.session.host, item.session.port, item.address, item.port) == (s.peer_host or s.host, s.port, info['address'], info['port']):
                    raise IndustrialError('Endpoint reservado por otro listener; incluida terminación incierta')
            capabilities = await asyncio.to_thread(manager.exec, s, 'command -v nc && nc -h 2>&1', 10)
            help_text = capabilities['stdout'] + capabilities['stderr']
            if not all(re.search(r'(?<!\w)-'+flag+r'\b', help_text) for flag in ('l', 's', 'p')):
                raise IndustrialError('Netcat no existe o no confirma soporte -l, -s, -p; no se inició escucha')
            item = Listener(secrets.token_urlsafe(18), s, service, filename, directory, info['address'], info['port'])
            self.items[item.id] = item
            item.task = asyncio.create_task(self.run(item))
            return item.info()

    async def run(self, item: Listener):
        ch = None
        preamble = b''
        try:
            ch = await asyncio.to_thread(item.session.client.get_transport().open_session, timeout=10)
            item.channel = ch
            item.session.channels[item.id] = ch
            await asyncio.wait_for(asyncio.to_thread(ch.get_pty, term='xterm'),10)
            command = 'printf "__ATL_PID__%s\\n" "$$"; exec nc -l -s ' + shlex.quote(item.address) + ' -p ' + str(item.port)
            await asyncio.wait_for(asyncio.to_thread(ch.exec_command, command),10)
            deadline = time.monotonic() + 7200
            last_check = 0
            while time.monotonic() < deadline:
                if item.cancel.is_set(): break
                if not item.session.client.get_transport().is_active(): raise IndustrialError('SSH desconectado; terminación remota incierta')
                if ch.recv_ready():
                    data = ch.recv(16384)
                    if item.pid is None:
                        preamble += data
                        match = re.search(br'__ATL_PID__(\d+)\r?\n', preamble)
                        if match:
                            item.pid = int(match[1])
                            item.capture.feed(preamble[:match.start()] + preamble[match.end():])
                            preamble = b''
                        elif len(preamble) > 65536: raise IndustrialError('No se pudo identificar el proceso Netcat')
                    else: item.capture.feed(data)
                if ch.recv_stderr_ready(): item.capture.feed(ch.recv_stderr(16384))
                if ch.exit_status_ready() and not ch.recv_ready():
                    code = ch.recv_exit_status()
                    item.state = 'Uncertain' if code < 0 else 'Stopped' if code == 0 else 'Error'
                    item.message = 'Canal cerrado sin código de salida; terminación remota no confirmada' if code < 0 else f'Netcat finalizó con código {code}'
                    return
                if item.pid and item.state == 'Starting' and time.monotonic() - last_check > 2:
                    last_check = time.monotonic()
                    sockets = await asyncio.to_thread(manager.exec, item.session, 'ss -H -ltnp 2>/dev/null || netstat -ltnp 2>/dev/null', 5)
                    if bound(sockets['stdout'], item.address, item.port, item.pid):
                        item.state, item.message = 'Listening', 'Bind verificado para el PID de este listener'
                    else: item.message = 'Netcat activo; bind no confirmado (ss/netstat sin evidencia)'
                await asyncio.sleep(.03)
            if not item.cancel.is_set():
                item.message = 'Límite de captura de 2 horas alcanzado'
                item.cancel.set()
            await self.terminate(item)
        except asyncio.CancelledError:
            item.state, item.message = 'Uncertain', 'Tarea cancelada; terminación remota no confirmada'
            raise
        except Exception as exc:
            log.exception('RemoteLog %s falló', item.id)
            item.state, item.message = 'Uncertain' if ch else 'Error', str(exc)
        finally:
            if preamble: item.capture.feed(preamble)
            item.capture.feed(b'', final=True)
            if ch: ch.close()
            item.session.channels.pop(item.id, None)

    async def terminate(self, item: Listener):
        ch = item.channel
        item.state = 'Stopping'
        if ch and not ch.closed:
            try: ch.send('\x03')
            except OSError: log.exception('No se pudo enviar Ctrl+C a %s', item.id)
            until = time.monotonic() + 3
            while time.monotonic() < until:
                if ch.recv_ready(): item.capture.feed(ch.recv(16384))
                if ch.exit_status_ready() and not ch.recv_ready():
                    code = ch.recv_exit_status()
                    item.state = 'Stopped' if code >= 0 else 'Uncertain'
                    item.message = f'Finalización del proceso confirmada (código {code})' if code >= 0 else 'Canal cerrado sin código de salida; endpoint reservado'
                    ch.close()
                    return
                await asyncio.sleep(.05)
            ch.close()
        # Closing a channel is not proof of process termination.
        item.state, item.message = 'Uncertain', 'Canal cerrado; finalización remota no confirmada. Endpoint reservado.'

    async def stop(self, id: str) -> dict:
        item = self.get(id)
        if item.state not in ACTIVE: return item.info()
        if item.state == 'Uncertain': return item.info()
        item.state, item.message = 'Stopping', 'Cancelación solicitada solo para este listener'
        item.cancel.set()
        if item.task:
            try: await asyncio.wait_for(asyncio.shield(item.task), 6)
            except asyncio.TimeoutError:
                item.state, item.message = 'Uncertain', 'Cancelación no terminó en el plazo previsto'
        return item.info()

    async def disconnect(self, sid: str):
        for item in list(self.items.values()):
            if item.session.id == sid:
                await self.stop(item.id)

    async def shutdown(self):
        for item in list(self.items.values()): await self.stop(item.id)

remote_logs = RemoteLogs()
