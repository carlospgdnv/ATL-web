"""Read-only GPM adapter. Portal credentials never enter the local inventory."""
from __future__ import annotations

import asyncio
import copy
import errno
import http.client
import ipaddress
import json
import logging
import os
import secrets
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import store

log = logging.getLogger(__name__)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class GPMError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    """Contract: ApiKey.yaml supplied by the user; no guessed network fields."""

    def __init__(self, base_url: str, api_key: str):
        try:
            parsed = urllib.parse.urlsplit(base_url)
        except ValueError:
            raise GPMError('GPM_PORTAL_URL no es un origen HTTPS válido.', 503) from None
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username
                or parsed.password or parsed.path not in ('', '/')
                or parsed.query or parsed.fragment):
            raise GPMError('GPM_PORTAL_URL debe ser un origen HTTPS sin credenciales, ruta ni query.', 503)
        try:
            parsed.port
        except ValueError:
            raise GPMError('Puerto de GPM_PORTAL_URL inválido.', 503) from None
        self.instance = urllib.parse.urlunsplit(('https', parsed.netloc.lower(), '', '', ''))
        self._key = api_key
        self._opener = urllib.request.build_opener(
            NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def request(self, path: str, parameters: dict | None = None):
        if not self._key.strip():
            raise GPMError('Configura GPM_PORTAL_API_KEY en el entorno del backend.', 503)
        query = urllib.parse.urlencode({**(parameters or {}), 'apikey': self._key})
        request = urllib.request.Request(
            self.instance + path + '?' + query,
            headers={'Accept': 'application/json'}, method='GET')
        for attempt in range(3):
            try:
                with self._opener.open(request, timeout=8) as response:
                    payload = response.read(4 * 1024 * 1024 + 1)
                    if len(payload) > 4 * 1024 * 1024:
                        raise GPMError('Respuesta de Portal demasiado grande; no se aceptaron datos parciales.')
                    if 'json' not in response.headers.get('Content-Type', '').lower():
                        raise GPMError('Portal no devolvió JSON; comprueba el acceso y la configuración.')
                    try:
                        data = json.loads(payload)
                    except (ValueError, UnicodeError):
                        raise GPMError('Respuesta JSON inválida de Portal.') from None
                    if isinstance(data, dict) and data.get('code') == 'FAILURE':
                        errors = data.get('errors')
                        if isinstance(errors, dict) and errors.get('error') == 'No Plants':
                            raise GPMError(
                                'Portal devolvió "No Plants": no entregó un catálogo de plantas. '
                                'Comprueba el usuario asociado a la API Key y su acceso a plantas.')
                        raise GPMError('Portal devolvió un error funcional y no entregó datos utilizables.')
                    return data
            except urllib.error.HTTPError as error:
                code = error.code
                error.close()
                if code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(.25 * (2 ** attempt))
                    continue
                messages = {
                    401: 'Portal rechazó la autenticación.',
                    403: 'Sin permisos para consultar este recurso de Portal.',
                    429: 'Portal limitó las consultas. Inténtalo más tarde.',
                    404: 'Operación o recurso no disponible en Portal.',
                }
                raise GPMError(messages.get(code, 'Error HTTP al consultar Portal.'),
                               code if code in (401, 403, 404, 429) else 502) from None
            except (TimeoutError, urllib.error.URLError, OSError, http.client.HTTPException) as error:
                certificate_error = isinstance(error, ssl.SSLError) or (
                    isinstance(error, urllib.error.URLError) and isinstance(error.reason, ssl.SSLError))
                if not certificate_error and attempt < 2:
                    time.sleep(.25 * (2 ** attempt))
                    continue
                message = ('No se pudo validar el certificado HTTPS de Portal.' if certificate_error
                           else 'Tiempo de espera o fallo de red al consultar Portal.')
                raise GPMError(message, 502 if certificate_error else 504) from None

    def list_plants(self) -> list[dict]:
        data = self.request('/external/plant/getPlants')
        if not isinstance(data, dict) or not isinstance(data.get('plants'), list):
            raise GPMError('Formato de plantas incompatible con plantPlus.plants.')
        result = []
        seen = set()
        for item in data['plants']:
            if (not isinstance(item, dict) or type(item.get('PlantId')) is not int
                    or not isinstance(item.get('PlantName'), str) or item['PlantId'] in seen):
                raise GPMError('Plantas incompletas o duplicadas; consulta descartada en su totalidad.')
            seen.add(item['PlantId'])
            result.append({'id': item['PlantId'], 'name': item['PlantName']})
        return result

    def list_dataloggers(self, plant_id: int) -> list[dict]:
        data = self.request('/external/plant/getAllDataloggers', {'facilityId': plant_id})
        if not isinstance(data, list):
            raise GPMError('Formato de dataloggers incompatible: se esperaba un array.')
        result = []
        seen = set()
        for item in data:
            if (not isinstance(item, dict) or type(item.get('iddl')) is not int
                    or type(item.get('facilityId')) is not int or item['facilityId'] != plant_id
                    or not isinstance(item.get('name'), str) or item['iddl'] in seen):
                raise GPMError('Dataloggers incompletos o duplicados; consulta descartada en su totalidad.')
            seen.add(item['iddl'])
            result.append({
                'id': item['iddl'], 'name': item['name'], 'plant_id': plant_id,
                'reported_addresses': {'vpn_ip': None, 'local_ip': None, 'ssh_port': None},
            })
        return result


def connection(host: str, port: int) -> dict:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise GPMError('Configura una dirección IP literal confirmada, no una URL ni un comando.', 400) from None
    if address.is_unspecified or address.is_multicast or host == '255.255.255.255':
        raise GPMError('La dirección no es un destino unicast válido.', 400)
    if type(port) is not int or not 1 <= port <= 65535:
        raise GPMError('Puerto SSH inválido.', 400)
    return {'host': str(address), 'port': port, 'origin': 'local'}


def probe_destination(target: dict) -> dict:
    host, port = target['host'], target['port']
    if os.name == 'nt':
        executable = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'PING.EXE')
        args = [executable, '-n', '1', '-w', '1500', host]
    else:
        args = ['ping', '-n', '-c', '1', '-W', '2', host]
    try:
        process = subprocess.run(args, shell=False, timeout=3, capture_output=True)
        ping = 'responds' if process.returncode == 0 else 'no_response' if process.returncode == 1 else 'error'
    except subprocess.TimeoutExpired:
        ping = 'no_response'
    except OSError:
        log.warning('No se pudo ejecutar la comprobación ICMP de GPM.')
        ping = 'error'
    try:
        with socket.create_connection((host, port), timeout=2):
            tcp = 'accessible'
    except OSError as error:
        expected = isinstance(error, (TimeoutError, ConnectionError)) or error.errno in (
            errno.ECONNREFUSED, errno.ETIMEDOUT, errno.EHOSTUNREACH, errno.ENETUNREACH,
            errno.ECONNRESET, errno.EACCES)
        tcp = 'not_accessible' if expected else 'error'
        if not expected:
            log.warning('No se pudo completar la comprobación TCP de GPM.')
    return {'host': host, 'port': port, 'ping': ping, 'tcp': tcp,
            'ssh': 'not_authenticated', 'checked_at': now()}


class Portal:
    def __init__(self, client: Client, concurrency: int = 5):
        self.client = client
        self.lock = threading.RLock()
        self.refresh_lock = threading.Lock()
        self.plants: dict | None = None
        self.dataloggers: dict[int, dict] = {}
        self.checks: dict[int, dict] = {}
        self.previews: dict[str, dict] = {}
        self.pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix='gpm-check')

    def list_plants(self, refresh: bool = False) -> dict:
        with self.refresh_lock:
            with self.lock:
                cached = copy.deepcopy(self.plants)
            if cached is not None and not refresh:
                return {**cached, 'cached': True}
            items = self.client.list_plants()
            result = {'items': items, 'queried_at': now()}
            with self.lock:
                self.plants = result
            return {**copy.deepcopy(result), 'cached': False}

    def require_plant(self, plant_id: int):
        if self.plants is None or not any(p['id'] == plant_id for p in self.plants['items']):
            raise GPMError('Actualiza las plantas y selecciona una planta autorizada.', 400)

    def list_dataloggers(self, plant_id: int, refresh: bool = False) -> dict:
        with self.refresh_lock:
            with self.lock:
                self.require_plant(plant_id)
                cached = copy.deepcopy(self.dataloggers.get(plant_id))
            if cached is None or refresh:
                result = {'items': self.client.list_dataloggers(plant_id), 'queried_at': now()}
                with self.lock:
                    self.dataloggers[plant_id] = result
                cached = copy.deepcopy(result)
                is_cached = False
            else:
                is_cached = True
        workspace = store.read()
        for item in cached['items']:
            self.enrich(item, workspace, cached['queried_at'])
        with self.lock:
            authorized = {plant['id'] for plant in self.plants['items']}
            known = [self.enrich(copy.deepcopy(item), workspace, data['queried_at'])
                     for identifier, data in self.dataloggers.items() if identifier in authorized
                     for item in data['items']]
        hosts = [item['connection']['host'] for item in known if item['connection']]
        for item in cached['items']:
            item['shared_address'] = bool(item['connection'] and hosts.count(item['connection']['host']) > 1)
        return {**cached, 'cached': is_cached}

    def find_link(self, data: dict, identifier: int):
        return next((entry for entry in data.get('gpm_links', [])
                     if entry['source_instance'] == self.client.instance
                     and entry['external_datalogger_id'] == identifier), None)

    def enrich(self, item: dict, workspace: dict, queried_at: str):
        link = self.find_link(workspace, item['id'])
        item.update({'source': 'gpm_portal', 'source_instance': self.client.instance,
                     'queried_at': queried_at, 'local_equipment_id': None,
                     'connection': None, 'check': None})
        if link:
            item['local_equipment_id'] = link.get('local_equipment_id')
            local = next((d for d in workspace['devices'] if d['id'] == item['local_equipment_id']), None)
            override = link.get('override')
            if override:
                item['connection'] = copy.deepcopy(override)
            elif local:
                item['connection'] = {'host': local['host'], 'port': local['port'], 'origin': 'local_equipment'}
            checked = self.checks.get(item['id'])
            if checked and item['connection'] and all(checked[k] == item['connection'][k] for k in ('host', 'port')):
                item['check'] = copy.deepcopy(checked)
        return item

    def selected(self, plant_id: int, ids: list[int]) -> list[dict]:
        with self.lock:
            self.require_plant(plant_id)
            cached = self.dataloggers.get(plant_id)
            if cached is None:
                raise GPMError('Consulta los dataloggers de la planta antes de continuar.', 400)
            by_id = {item['id']: item for item in cached['items']}
            if len(set(ids)) != len(ids) or any(identifier not in by_id for identifier in ids):
                raise GPMError('Selección duplicada o ajena al catálogo consultado.', 400)
            workspace = store.read()
            return [self.enrich(copy.deepcopy(by_id[i]), workspace, cached['queried_at']) for i in ids]

    async def check(self, plant_id: int, ids: list[int]) -> dict:
        items = self.selected(plant_id, ids)
        loop = asyncio.get_running_loop()

        async def run(item):
            target = item['connection']
            if target is None:
                return {'id': item['id'], 'ping': 'no_address', 'tcp': 'no_address',
                        'ssh': 'not_authenticated', 'checked_at': now()}
            validated = connection(target['host'], target['port'])
            result = await loop.run_in_executor(self.pool, probe_destination, validated)
            with self.lock:
                self.checks[item['id']] = result
            return {'id': item['id'], **result}

        return {'items': await asyncio.gather(*(run(item) for item in items))}

    def preview(self, plant_id: int, selections: list[dict], mode: str,
                local_plant_id: str | None, new_plant_name: str | None) -> dict:
        items = self.selected(plant_id, [selection['datalogger_id'] for selection in selections])
        before = store.read()
        after = copy.deepcopy(before)
        if local_plant_id and new_plant_name:
            raise GPMError('Selecciona planta local existente o nueva, no ambas.', 400)
        if local_plant_id and not any(p['id'] == local_plant_id for p in before['plants']):
            raise GPMError('La planta local seleccionada ya no existe.', 409)
        if mode != 'import' and (local_plant_id or new_plant_name):
            raise GPMError('La asignación de planta local solo corresponde a una importación nueva.', 400)
        plant_id_local = local_plant_id
        if new_plant_name:
            plant_id_local = secrets.token_hex(16)
            after['plants'].append({'id': plant_id_local, 'name': new_plant_name})
        rows = []
        conflict = False
        for item, selection in zip(items, selections):
            entry = self.find_link(after, item['id'])
            if entry is None:
                entry = {'source': 'gpm_portal', 'source_instance': self.client.instance,
                         'external_datalogger_id': item['id'], 'local_equipment_id': None}
                after.setdefault('gpm_links', []).append(entry)
            entry.update({'external_plant_id': plant_id, 'reported_addresses': item['reported_addresses'],
                          'queried_at': item['queried_at']})
            previous = next((d for d in after['devices'] if d['id'] == entry['local_equipment_id']), None)
            requested = selection.get('connection')
            action, reason = 'Cambios propuestos', ''
            if requested:
                entry['override'] = connection(requested['host'], requested['port'])
            effective = entry.get('override') or (
                {'host': previous['host'], 'port': previous['port']} if previous else None)
            if mode == 'link':
                target_id = selection.get('local_equipment_id')
                target = next((d for d in after['devices'] if d['id'] == target_id), None)
                if target is None:
                    reason = 'Selecciona un equipo local existente.'
                elif previous and previous['id'] != target_id:
                    reason = 'El datalogger ya está vinculado a otro equipo; no se reasignó.'
                elif any(e is not entry and e.get('local_equipment_id') == target_id
                         for e in after.get('gpm_links', [])):
                    reason = 'Ese equipo ya representa otro datalogger; no se fusionarán.'
                else:
                    connection(target['host'], target['port'])
                    entry['local_equipment_id'] = target_id
                    effective = entry.get('override') or {'host': target['host'], 'port': target['port']}
                    action = 'Ya vinculado' if previous else 'Vincular'
            elif mode == 'import':
                if previous:
                    action = 'Ya vinculado'
                    if local_plant_id or new_plant_name:
                        reason = 'No se cambiará la planta de un equipo existente desde la importación.'
                elif effective is None:
                    reason = 'Sin dirección: configura antes un acceso local confirmado.'
                else:
                    effective = connection(effective['host'], effective['port'])
                    device = {'id': secrets.token_hex(16), 'name': item['name'][:100] or str(item['id']),
                              'host': effective['host'], 'port': effective['port'], 'username': 'root',
                              'plant_id': plant_id_local, 'model': '', 'environment': 'PRODUCTION',
                              'remote_path': '/home/MoxaApp', 'source': 'gpm_portal',
                              'source_instance': self.client.instance,
                              'external_plant_id': plant_id, 'external_datalogger_id': item['id']}
                    after['devices'].append(device)
                    entry['local_equipment_id'] = device['id']
                    entry.pop('override', None)
                    action = 'Nuevo'
            elif effective is None:
                reason = 'Introduce una IP y un puerto confirmados.'
            if reason:
                conflict = True
                action = 'Conflicto'
            rows.append({'id': item['id'], 'name': item['name'], 'action': action, 'reason': reason,
                         'connection': effective, 'previous_connection': item['connection'],
                         'local_equipment_id': entry.get('local_equipment_id')})
        preview = {'rows': rows, 'can_commit': not conflict, 'review_token': None,
                   'local_plant': new_plant_name or local_plant_id,
                   'notice': 'No modifica Portal ni archivos remotos. Conserva los ajustes de equipos existentes.'}
        if not conflict:
            with self.lock:
                self.previews = {k: v for k, v in self.previews.items() if v['expires'] > time.monotonic()}
                if len(self.previews) >= 32:
                    raise GPMError('Hay demasiadas revisiones pendientes. Espera su caducidad (5 minutos).', 429)
                token = secrets.token_urlsafe(32)
                self.previews[token] = {'expires': time.monotonic() + 300,
                                        'before': store.workspace_revision(before), 'after': after}
                preview['review_token'] = token
        return preview

    def commit(self, token: str) -> dict:
        with self.lock:
            preview = self.previews.pop(token, None)
        if preview is None or preview['expires'] <= time.monotonic():
            raise GPMError('La revisión no existe, ya se utilizó o caducó. Solicita otra.', 409)
        try:
            store.gpm_commit(preview['before'], preview['after'])
        except ValueError:
            raise GPMError('El catálogo local cambió después de la revisión. Revisa de nuevo.', 409) from None
        return {'saved': True}


def create_portal() -> Portal:
    concurrency = os.environ.get('GPM_PORTAL_CHECK_CONCURRENCY', '5')
    if not concurrency.isdecimal() or not 1 <= int(concurrency) <= 10:
        raise GPMError('GPM_PORTAL_CHECK_CONCURRENCY debe estar entre 1 y 10.', 503)
    return Portal(Client(os.environ.get('GPM_PORTAL_URL', 'https://gpmportal.greenpowermonitor.com'),
                         os.environ.get('GPM_PORTAL_API_KEY', '')), int(concurrency))
