"""Synthetic Portal responses only; these tests never contact GPM or a UC."""
import asyncio
import copy
import io
import json
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import gpm, gpm_routes, store
from app.main import app

api = TestClient(app)
PLANTS = {'plants': [{'PlantId': 7, 'PlantName': 'Synthetic plant'}]}
LOGGERS = [{'facilityId': 7, 'iddl': 10, 'name': 'Synthetic UC A'},
           {'facilityId': 7, 'iddl': 11, 'name': 'Synthetic UC B'}]


@pytest.fixture
def portal(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA_PATH', tmp_path / 'workspace.json')
    client = gpm.Client('https://portal.example.test', 'synthetic-secret')
    calls = []

    def request(path, parameters=None):
        calls.append((path, parameters))
        return copy.deepcopy(PLANTS if path.endswith('getPlants') else LOGGERS)

    monkeypatch.setattr(client, 'request', request)
    instance = gpm.Portal(client, concurrency=2)
    monkeypatch.setattr(gpm_routes, 'portal', instance)
    instance.list_plants()
    instance.list_dataloggers(7)
    yield instance, calls
    instance.pool.shutdown(wait=True)


def configure(portal, ids=(10,), host='192.0.2.10', port=2222):
    preview = portal.preview(7, [{'datalogger_id': i, 'connection': {'host': host, 'port': port}}
                                for i in ids], 'configure', None, None)
    assert preview['can_commit']
    portal.commit(preview['review_token'])


def test_mapping_missing_network_fields_and_no_detail_fanout(portal):
    instance, calls = portal
    result = api.get('/api/gpm/plants/7/dataloggers').json()
    assert result['cached'] is True
    assert result['items'][0]['reported_addresses'] == {'vpn_ip': None, 'local_ip': None, 'ssh_port': None}
    assert result['items'][0]['connection'] is None
    assert calls == [('/external/plant/getPlants', None),
                     ('/external/plant/getAllDataloggers', {'facilityId': 7})]
    assert api.get('/api/gpm/plants').json()['items'] == [{'id': 7, 'name': 'Synthetic plant'}]
    assert api.get('/api/gpm/status').json()['network_fields_supported'] is False
    assert api.get('/api/gpm/plants/999/dataloggers').status_code == 400


@pytest.mark.parametrize('bad', [
    {'plants': [{'PlantId': '7', 'PlantName': 'wrong type'}]},
    {'plants': [{'PlantId': 7, 'PlantName': 'duplicate'}] * 2},
    {'plants': [{'PlantId': 7, 'PlantName': 'valid'}, {}]},
    [], {'error': 'synthetic failure'},
])
def test_invalid_plants_rejected_whole_response(portal, monkeypatch, bad):
    instance, _ = portal
    monkeypatch.setattr(instance.client, 'request', lambda *args: bad)
    response = api.post('/api/gpm/plants/refresh')
    assert response.status_code == 502
    assert instance.plants['items'] == [{'id': 7, 'name': 'Synthetic plant'}]


@pytest.mark.parametrize('bad', [[], LOGGERS + [{}],
                                         [{'facilityId': 8, 'iddl': 10, 'name': 'foreign'}]])
def test_dataloggers_empty_or_invalid_not_partial(portal, monkeypatch, bad):
    instance, _ = portal
    monkeypatch.setattr(instance.client, 'request', lambda *args: bad)
    response = api.post('/api/gpm/plants/7/dataloggers/refresh')
    if bad == []:
        assert response.status_code == 200 and response.json()['items'] == []
    else:
        assert response.status_code == 502
        assert len(instance.dataloggers[7]['items']) == 2


class Response(io.BytesIO):
    headers = {'Content-Type': 'application/json'}


@pytest.mark.parametrize('route', ['/api/gpm/plants/refresh', '/api/gpm/access'])
@pytest.mark.parametrize('errors', [
    {'error': 'No Plants'},
    {'error': 'synthetic-secret https://portal.example.test/?apikey=synthetic-secret'},
    {'error': {'unexpected': 'synthetic-secret'}},
    ['synthetic-secret'],
    None,
])
def test_http_200_functional_failure_preserves_cache_and_success_date(
        portal, monkeypatch, caplog, route, errors):
    instance, _ = portal
    before = copy.deepcopy(instance.plants)
    last_success = api.get('/api/gpm/status').json()['last_success']
    payload = {'code': 'FAILURE', 'errors': errors, 'plants': PLANTS['plants']}
    requests = []
    monkeypatch.setattr(instance.client, 'request', gpm.Client.request.__get__(instance.client))

    def reply(request, timeout):
        requests.append(request)
        return Response(json.dumps(payload).encode())

    monkeypatch.setattr(instance.client._opener, 'open', reply)
    response = api.post(route)
    assert response.status_code == 502
    if errors == {'error': 'No Plants'}:
        assert response.json()['detail'] == (
            'Portal devolvió "No Plants": no entregó un catálogo de plantas. '
            'Comprueba el usuario asociado a la API Key y su acceso a plantas.')
    else:
        assert 'error funcional' in response.json()['detail']
    assert 'synthetic-secret' not in response.text + caplog.text
    assert 'https://' not in response.text + caplog.text
    assert 'ok' not in response.json()
    assert len(requests) == 1
    assert instance.plants == before
    status = api.get('/api/gpm/status')
    assert status.json()['configured'] is True
    assert status.json()['last_success'] == last_success
    assert 'synthetic-secret' not in status.text
    cached = api.get('/api/gpm/plants').json()
    assert cached['cached'] is True and cached['queried_at'] == before['queried_at']
    assert cached['items'] == before['items']


def test_functional_failure_without_cached_catalog(portal, monkeypatch):
    instance, _ = portal
    instance.plants = None
    monkeypatch.setattr(instance.client, 'request', gpm.Client.request.__get__(instance.client))
    monkeypatch.setattr(instance.client._opener, 'open', lambda *args, **kwargs:
                        Response(b'{"code":"FAILURE","errors":{"error":"No Plants"}}'))
    response = api.post('/api/gpm/access')
    assert response.status_code == 502 and 'No Plants' in response.json()['detail']
    assert instance.plants is None
    assert api.get('/api/gpm/status').json()['last_success'] is None


def test_http_contract_and_query_auth(monkeypatch):
    client = gpm.Client('https://portal.example.test/', 'secret /?&')
    captured = []

    def open_request(request, timeout):
        captured.append((request, timeout))
        return Response(json.dumps(PLANTS).encode())

    monkeypatch.setattr(client._opener, 'open', open_request)
    assert client.list_plants() == [{'id': 7, 'name': 'Synthetic plant'}]
    request, timeout = captured[0]
    parsed = urllib.parse.urlsplit(request.full_url)
    assert parsed.path == '/external/plant/getPlants'
    assert urllib.parse.parse_qs(parsed.query) == {'apikey': ['secret /?&']}
    assert request.method == 'GET' and timeout == 8
    assert not request.has_header('Authorization')
    assert gpm.NoRedirect().redirect_request(None, None, 302, '', {}, 'http://elsewhere') is None


@pytest.mark.parametrize('code,attempts', [(401, 1), (403, 1), (429, 3), (500, 3), (503, 3)])
def test_http_errors_redacted_and_retries_bounded(portal, monkeypatch, caplog, code, attempts):
    instance, _ = portal
    calls = []
    monkeypatch.setattr(instance.client, 'request', gpm.Client.request.__get__(instance.client))
    monkeypatch.setattr(gpm.time, 'sleep', lambda delay: None)

    def fail(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, code, 'synthetic-secret', {},
                                     io.BytesIO(b'synthetic-secret'))

    monkeypatch.setattr(instance.client._opener, 'open', fail)
    response = api.post('/api/gpm/plants/refresh')
    assert response.status_code == (code if code in (401, 403, 429) else 502)
    assert len(calls) == attempts
    assert 'synthetic-secret' not in response.text + caplog.text
    assert len(instance.plants['items']) == 1


@pytest.mark.parametrize('error', [socket.timeout('synthetic-secret'),
                                 urllib.error.URLError('synthetic-secret')])
def test_network_timeout_redacted(portal, monkeypatch, caplog, error):
    instance, _ = portal
    monkeypatch.setattr(instance.client, 'request', gpm.Client.request.__get__(instance.client))
    monkeypatch.setattr(gpm.time, 'sleep', lambda delay: None)
    monkeypatch.setattr(instance.client._opener, 'open', lambda *args, **kwargs: (_ for _ in ()).throw(error))
    response = api.post('/api/gpm/plants/refresh')
    assert response.status_code == 504
    assert 'synthetic-secret' not in response.text + caplog.text


@pytest.mark.parametrize('payload,content_type', [(b'<html>login</html>', 'text/html'),
                                                (b'{invalid', 'application/json')])
def test_invalid_http_response(portal, monkeypatch, payload, content_type):
    instance, _ = portal
    monkeypatch.setattr(instance.client, 'request', gpm.Client.request.__get__(instance.client))

    def reply(*args, **kwargs):
        response = Response(payload)
        response.headers = {'Content-Type': content_type}
        return response

    monkeypatch.setattr(instance.client._opener, 'open', reply)
    assert api.post('/api/gpm/plants/refresh').status_code == 502


def test_failed_ping_can_have_accessible_ssh_port(monkeypatch):
    captured = []

    def run(args, **kwargs):
        captured.append((args, kwargs))
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(gpm.subprocess, 'run', run)
    monkeypatch.setattr(gpm.socket, 'create_connection', lambda *args, **kwargs: nullcontext())
    result = gpm.probe_destination({'host': '192.0.2.10', 'port': 2222})
    assert result['ping'] == 'no_response'
    assert result['tcp'] == 'accessible'
    assert result['ssh'] == 'not_authenticated'
    args, kwargs = captured[0]
    assert isinstance(args, list) and args[-1] == '192.0.2.10'
    assert kwargs['shell'] is False and kwargs['timeout'] == 3


def test_ping_timeout_and_tcp_failure_distinct(monkeypatch):
    monkeypatch.setattr(gpm.subprocess, 'run', lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired('ping', 3)))
    monkeypatch.setattr(gpm.socket, 'create_connection', lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError()))
    result = gpm.probe_destination({'host': '192.0.2.10', 'port': 22})
    assert result['ping'] == 'no_response' and result['tcp'] == 'not_accessible'


def test_checks_require_catalog_not_arbitrary_targets(portal, monkeypatch):
    instance, _ = portal
    forbidden = lambda *args: pytest.fail('must not probe a destination')
    monkeypatch.setattr(gpm, 'probe_destination', forbidden)
    assert api.post('/api/gpm/check', json={'plant_id': 7, 'datalogger_ids': [999]}).status_code == 400
    assert api.post('/api/gpm/check', json={'plant_id': 7, 'datalogger_ids': [10], 'host': '192.0.2.99'}).status_code == 422
    result = api.post('/api/gpm/check', json={'plant_id': 7, 'datalogger_ids': [10]}).json()
    assert result['items'][0]['ping'] == 'no_address'


def test_same_ip_keeps_distinct_records(portal):
    instance, _ = portal
    configure(instance, (10, 11))
    preview = instance.preview(7, [{'datalogger_id': 10}, {'datalogger_id': 11}], 'import', None, 'Synthetic local')
    instance.commit(preview['review_token'])
    data = store.read()
    assert len(data['devices']) == 2
    assert data['devices'][0]['id'] != data['devices'][1]['id']
    assert {d['port'] for d in data['devices']} == {2222}
    result = instance.list_dataloggers(7)
    assert all(item['shared_address'] for item in result['items'])


def test_repeated_import_preserves_manual_settings_and_old_data(portal):
    instance, _ = portal
    local_plant = store.add_plant('Existing local plant')
    configure(instance)
    preview = instance.preview(7, [{'datalogger_id': 10}], 'import', local_plant['id'], None)
    instance.commit(preview['review_token'])
    identifier = store.read()['devices'][0]['id']

    def manual(data):
        data['settings']['custom'] = 'kept'
        device = data['devices'][0]
        device.update({'name': 'Manual name', 'username': 'engineer', 'remote_path': '/manual',
                       'port': 2022, 'host': '192.0.2.88'})

    store.update(manual)
    before = copy.deepcopy(store.read()['devices'][0])
    preview = instance.preview(7, [{'datalogger_id': 10}], 'import', None, None)
    assert preview['rows'][0]['action'] == 'Ya vinculado'
    instance.commit(preview['review_token'])
    assert store.read()['devices'] == [before]
    assert store.read()['settings']['custom'] == 'kept'
    assert store.read()['gpm_links'][0]['local_equipment_id'] == identifier
    assert instance.selected(7, [10])[0]['connection']['host'] == '192.0.2.88'
    assert instance.selected(7, [10])[0]['connection']['port'] == 2022
    assert 'synthetic-secret' not in store.DATA_PATH.read_text()


def test_link_existing_does_not_change_equipment_or_merge(portal):
    instance, _ = portal
    local = store.add_device({'name': 'Manual', 'host': '192.0.2.2', 'port': 22, 'username': 'operator'})
    before = copy.deepcopy(store.read()['devices'])
    selection = {'datalogger_id': 10, 'local_equipment_id': local['id']}
    preview = instance.preview(7, [selection], 'link', None, None)
    instance.commit(preview['review_token'])
    assert store.read()['devices'] == before
    assert instance.selected(7, [10])[0]['connection']['host'] == '192.0.2.2'
    preview = instance.preview(7, [{**selection, 'datalogger_id': 11}], 'link', None, None)
    assert preview['can_commit'] is False
    assert preview['rows'][0]['action'] == 'Conflicto'


def test_review_single_use_expiry_and_concurrent_workspace_change(portal):
    instance, _ = portal
    selection = [{'datalogger_id': 10, 'connection': {'host': '192.0.2.1', 'port': 22}}]
    preview = instance.preview(7, selection, 'configure', None, None)
    store.add_plant('Concurrent change')
    with pytest.raises(gpm.GPMError, match='cambió'):
        instance.commit(preview['review_token'])
    assert 'gpm_links' not in store.read()
    preview = instance.preview(7, selection, 'configure', None, None)
    instance.previews[preview['review_token']]['expires'] = 0
    with pytest.raises(gpm.GPMError, match='caducó'):
        instance.commit(preview['review_token'])
    configure(instance)
    with pytest.raises(gpm.GPMError):
        instance.commit(preview['review_token'])


@pytest.mark.parametrize('host,port', [('192.0.2.1 & whoami', 22), ('https://portal.test', 22),
                                      ('0.0.0.0', 22), ('224.0.0.1', 22), ('192.0.2.1', 0)])
def test_invalid_targets_rejected(host, port):
    with pytest.raises(gpm.GPMError):
        gpm.connection(host, port)


def test_probe_concurrency_bounded(portal, monkeypatch):
    instance, _ = portal
    ids = list(range(20, 28))
    instance.dataloggers[7]['items'] = [{'id': i, 'name': str(i), 'plant_id': 7,
                                        'reported_addresses': {}} for i in ids]
    configure(instance, ids)
    lock = threading.Lock()
    running = maximum = 0

    def probe(target):
        nonlocal running, maximum
        with lock:
            running += 1
            maximum = max(maximum, running)
        time.sleep(.02)
        with lock:
            running -= 1
        return {**target, 'ping': 'no_response', 'tcp': 'accessible', 'checked_at': gpm.now()}

    monkeypatch.setattr(gpm, 'probe_destination', probe)
    assert len(asyncio.run(instance.check(7, ids))['items']) == 8
    assert maximum == 2


def test_missing_key_and_invalid_https_configuration(monkeypatch):
    monkeypatch.setenv('GPM_PORTAL_API_KEY', '')
    monkeypatch.setenv('GPM_PORTAL_URL', 'https://portal.example.test')
    client = gpm.create_portal()
    try:
        with pytest.raises(gpm.GPMError, match='GPM_PORTAL_API_KEY'):
            client.list_plants()
    finally:
        client.pool.shutdown()
    for url in ('http://portal.test', 'https://secret@portal.test', 'https://portal.test/?apikey=secret'):
        with pytest.raises(gpm.GPMError):
            gpm.Client(url, '')


def test_whitespace_key_is_not_configured(portal):
    instance, _ = portal
    instance.client._key = ' \t '
    assert api.get('/api/gpm/status').json()['configured'] is False
    with pytest.raises(gpm.GPMError, match='GPM_PORTAL_API_KEY'):
        gpm.Client.request(instance.client, '/external/plant/getPlants')


def test_api_review_requires_explicit_confirmation(portal):
    payload = {'plant_id': 7, 'mode': 'configure',
               'selections': [{'datalogger_id': 10, 'connection': {'host': '192.0.2.1', 'port': 22}}]}
    assert api.post('/api/gpm/preview', json=payload).status_code == 422
    payload['selections'][0]['connection']['confirmed'] = True
    preview = api.post('/api/gpm/preview', json=payload).json()
    assert preview['can_commit']
    assert api.post('/api/gpm/commit', json={'review_token': preview['review_token']}).status_code == 422
    assert api.post('/api/gpm/commit', json={'review_token': preview['review_token'], 'confirmed': True}).status_code == 200
    assert api.post('/api/gpm/commit', json={'review_token': preview['review_token'], 'confirmed': True}).status_code == 409
