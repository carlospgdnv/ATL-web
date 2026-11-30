"""Launcher tests use synthetic keys and never start a real server."""
import getpass
import os

import pytest

import start_atlweb


@pytest.fixture(autouse=True)
def isolate_launcher(monkeypatch):
    for name in ('GPM_PORTAL_API_KEY', 'GPM_PORTAL_URL', 'GPM_PORTAL_CHECK_CONCURRENCY'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(start_atlweb.gpm_routes, 'portal', None)
    monkeypatch.setattr(start_atlweb.uvicorn, 'run', lambda *args, **kwargs:
                        pytest.fail('A real server must not start in this test'))
    yield
    start_atlweb.gpm_routes.shutdown()


@pytest.mark.parametrize('key', ['', ' \t '])
def test_empty_key_never_starts_even_with_inherited_key(monkeypatch, capsys, key):
    monkeypatch.setenv('GPM_PORTAL_API_KEY', 'synthetic-inherited-secret')
    prompts = []
    monkeypatch.setattr(getpass, 'getpass', lambda prompt: prompts.append(prompt) or key)
    assert start_atlweb.main() == 1
    assert prompts == ['Pega tu API Key de GPM Portal y pulsa Enter (entrada oculta): ']
    output = capsys.readouterr()
    assert 'no puede estar vacia' in output.err
    assert 'synthetic-inherited-secret' not in output.out + output.err
    assert start_atlweb.gpm_routes.portal is None


@pytest.mark.parametrize('error,expected', [
    (KeyboardInterrupt(), 130),
    (EOFError('synthetic-secret'), 1),
    (OSError('synthetic-secret'), 1),
])
def test_input_cancelled_or_unavailable_is_controlled(monkeypatch, capsys, error, expected):
    def read(prompt):
        raise error

    monkeypatch.setattr(getpass, 'getpass', read)
    assert start_atlweb.main() == expected
    output = capsys.readouterr()
    assert output.err
    assert 'synthetic-secret' not in output.out + output.err
    assert 'Traceback' not in output.err
    assert 'GPM_PORTAL_API_KEY' not in os.environ


def test_getpass_visible_fallback_aborts_before_reading(monkeypatch, capsys):
    monkeypatch.setattr(getpass, 'getpass', getpass.fallback_getpass)
    monkeypatch.setattr(getpass, '_raw_input', lambda *args, **kwargs:
                        pytest.fail('Visible input fallback must never be reached'))
    assert start_atlweb.main() == 1
    output = capsys.readouterr()
    assert 'No se puede garantizar una entrada oculta' in output.err
    assert 'terminal interactiva' in output.err
    assert start_atlweb.gpm_routes.portal is None


@pytest.mark.parametrize('base_url', [None, 'https://portal.example.test:8443'])
def test_hidden_key_configures_single_local_server(monkeypatch, capsys, base_url):
    monkeypatch.setenv('GPM_PORTAL_API_KEY', 'synthetic-inherited-secret')
    if base_url:
        monkeypatch.setenv('GPM_PORTAL_URL', base_url)
    prompts, calls = [], []

    def read(prompt):
        prompts.append(prompt)
        return 'synthetic-hidden-secret'

    def run(*args, **kwargs):
        calls.append((args, kwargs))
        assert os.environ['GPM_PORTAL_API_KEY'] == 'synthetic-hidden-secret'
        portal = start_atlweb.gpm_routes.get_portal()
        assert portal.client._key == 'synthetic-hidden-secret'
        assert portal.client.instance == (base_url or 'https://gpmportal.greenpowermonitor.com')

    monkeypatch.setattr(getpass, 'getpass', read)
    monkeypatch.setattr(start_atlweb.uvicorn, 'run', run)
    assert start_atlweb.main() == 0
    assert len(prompts) == 1
    assert calls == [(('app.main:app',), {'host': '127.0.0.1', 'port': 8765, 'reload': False, 'workers': 1})]
    assert os.environ['GPM_PORTAL_URL'] == (base_url or 'https://gpmportal.greenpowermonitor.com')
    output = capsys.readouterr()
    assert 'synthetic-hidden-secret' not in output.out + output.err + repr(calls)
    assert start_atlweb.gpm_routes.portal is None


@pytest.mark.parametrize('variable,value', [
    ('GPM_PORTAL_URL', 'http://portal.example.test'),
    ('GPM_PORTAL_URL', 'https://portal.example.test/?apikey=synthetic-hidden-secret'),
    ('GPM_PORTAL_CHECK_CONCURRENCY', '0'),
    ('GPM_PORTAL_CHECK_CONCURRENCY', 'invalid'),
])
def test_launcher_retains_configuration_validation(monkeypatch, capsys, variable, value):
    monkeypatch.setenv(variable, value)
    monkeypatch.setattr(getpass, 'getpass', lambda prompt: 'synthetic-hidden-secret')
    assert start_atlweb.main() == 1
    output = capsys.readouterr()
    assert variable in output.err
    assert 'synthetic-hidden-secret' not in output.out + output.err


@pytest.mark.parametrize('error', [KeyboardInterrupt(), SystemExit(1)])
def test_server_cancellation_or_bind_failure_cleans_up_without_retry(monkeypatch, capsys, error):
    monkeypatch.setattr(getpass, 'getpass', lambda prompt: 'synthetic-hidden-secret')
    calls = []

    def run(*args, **kwargs):
        calls.append(1)
        raise error

    monkeypatch.setattr(start_atlweb.uvicorn, 'run', run)
    if isinstance(error, SystemExit):
        with pytest.raises(SystemExit) as stopped:
            start_atlweb.main()
        assert stopped.value.code == 1
    else:
        assert start_atlweb.main() == 130
    assert calls == [1]
    assert start_atlweb.gpm_routes.portal is None
    output = capsys.readouterr()
    assert 'synthetic-hidden-secret' not in output.out + output.err
