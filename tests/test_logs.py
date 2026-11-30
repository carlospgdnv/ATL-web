import pytest
from app.logs import Capture, classify

ERRORS = [
    'Com Status: 255', 'Com Status: 128', 'Com Status: KO', 'Com Status: FAIL',
    'Unable to get parameter', 'Unable to get parameters', 'Unable to set parameter',
    'Failed to read parameters', 'Failed to connect', 'Failed to open', 'Timeout',
    'Read Time Out', 'Receive Time Out', 'CRC Error', 'Checksum error', 'Bad CRC',
    'Connection refused', 'Connection reset', 'Connection closed', 'Broken pipe',
    'No route to host', 'Exception 01', 'Exception 02', 'Exception 03', 'Exception 04',
    'Cannot open serial port', 'Cannot open socket', 'Resource temporarily unavailable',
    'Max retries reached', 'Exceeded retries', 'ERROR', 'FATAL', 'CRITICAL',
    'Warning: Unable to set parameter', 'ERROR SUCCESS OK', 'Failed to connect OK',
    'Com Status: 255 (before factor) - 0 (after factor)', 'ComsStatus = 128'
]
WARNINGS = ['Com Status: 5', 'Retry', 'Retrying', 'Reconnecting', 'Packet dropped',
            'Mismatch', 'Mismatch in parameter count', 'Frame too short', 'Garbage data',
            'WARNING', 'WARN', 'Exception 05', 'Exception 06']
SUCCESS = ['Com Status: 0', 'Com Status: OK', 'Connected successfully', 'Listening on port', 'SUCCESS', 'OK']

@pytest.mark.parametrize('text', ERRORS)
def test_errors_case_insensitive_and_lossless(text):
    original = '\x1b[31m' + text.swapcase() + '\x1b[0m\r\n'
    result = classify(original)
    assert result['severity'] == 'error'
    assert result['original'] == original
    assert '\x1b' not in result['text']

@pytest.mark.parametrize('text', WARNINGS)
def test_warnings(text):
    assert classify(text)['severity'] == 'warning'

@pytest.mark.parametrize('text', SUCCESS)
def test_success(text):
    assert classify(text)['severity'] == 'success'

@pytest.mark.parametrize('text', ['parameter=255', 'book', 'token', 'errorCounter=0', 'retryCount=0',
                                'Com Status: unknown', 'Com Status: OKAY', 'Exception 020', 'Exceptions 02',
                                'Parameter: Timeout', 'Device: ERROR', 'Parameter: Retry'])
def test_no_accidental_substrings(text):
    assert classify(text)['severity'] == 'info'

def test_fragmented_utf8_ansi_crlf_alerts_and_original():
    capture = Capture('session')
    raw = '\x1b[31mDevice: UC1 Parameter: Comms Unable to get parameter á\x1b[0m\r\n'.encode()
    for byte in raw[:-1]:
        capture.feed(bytes([byte]))
    assert not capture.events
    capture.feed(raw[-1:])
    assert capture.events[0]['severity'] == 'error'
    assert capture.events[0]['original'].encode() == raw
    capture.feed(raw)
    capture.feed(b'OK\n', final=True)
    alert = list(capture.alerts.values())[0]
    assert alert['device'] == 'UC1' and alert['parameter'] == 'Comms' and alert['count'] == 2
    assert len(capture.alerts) == 1
    assert ''.join(capture.raw).encode() == raw*2+b'OK\n'

def test_empty_and_bounded_streams_and_cursor():
    capture = Capture('s', max_lines=3, max_bytes=200, max_line=8)
    capture.feed(b'', final=True)
    assert capture.snapshot()['events'] == []
    capture = Capture('s', max_lines=3, max_bytes=200, max_line=8)
    for _ in range(20): capture.feed(b'OK\n')
    assert len(capture.events) == 3 and capture.dropped > 0
    assert len(capture.snapshot(after=19)['events']) == 1
    capture.feed(b'ERROR is an unfinished long line')
    assert len(capture.pending) <= 8
    assert capture.events[-1]['incomplete'] and capture.events[-1]['severity'] == 'info'
    capture.feed(b'\n', final=True)
    assert capture.raw_bytes <= 200 and capture.event_bytes <= 200

def test_context_status_before_factor_not_universal_255():
    capture=Capture('s')
    capture.feed(b'Device: UC1 Parameter: Com Status\n255 (before factor) - 0 (after factor)\nParameter: voltage\n255\n',final=True)
    events=list(capture.events)
    assert events[1]['severity']=='error' and events[1]['parameter']=='Com Status'
    assert events[-1]['severity']=='info'
    assert events[1]['original']=='255 (before factor) - 0 (after factor)\n'

@pytest.mark.parametrize('parameter,before,after,severity',[
    ('COMS STATUS','255.000000','0.000000','error'),
    ('COMS STATUS','128.000000','0.000000','error'),
    ('COMS STATUS','0.000000','255.000000','success'),
    ('DI STATUS BIT 13','255.000000','255.000000','info'),
])
def test_real_uc_parameter_reading_uses_status_before_factor(parameter,before,after,severity):
    original=f'{{2030-01-01 00:00:00}} - [TEST-MODBUS_GENERIC_v2] : parameter {parameter} () (ID=2)  from UC TEST 2 (ID=247) 00 00 {before} (before factor) - {after} (after factor)\r\n'
    result=classify(original)
    assert result['severity']==severity
    assert result['device']=='UC TEST 2'
    assert result['parameter']==('Com Status' if parameter=='COMS STATUS' else parameter)
    assert result['original']==original

def test_fragmented_real_uc_error_keeps_alert_context_and_raw():
    capture=Capture('fixture')
    raw=(
        'Device: OLD Parameter: voltage\n'
        '{2030-01-01 00:00:00} - Warning [TEST-MODBUS_GENERIC_v2] : Unable to get parameter SENSOR IRRADIANCE (ID=20) from WS-TEST (ID=2)\r\n'
        '{2030-01-01 00:00:00} - [TEST-MODBUS_GENERIC_v2] : parameter COMS STATUS () (ID=2) from WS-TEST (ID=2) 00 00 255.000000 (before factor) - 0.000000 (after factor)\r\n'
        '{2030-01-01 00:00:00} - [TEST-MODBUS_GENERIC_v2] : parameter COMS STATUS () (ID=2) from WS-TEST (ID=2) 00 00 0.000000 (before factor) - 0.000000 (after factor)\r\n'
    ).encode()
    for start in range(0,len(raw),7):capture.feed(raw[start:start+7])
    capture.feed(b'',final=True)
    events=list(capture.events)
    assert [event['severity'] for event in events]==['info','error','error','success']
    assert events[1]['device']=='WS-TEST' and events[1]['parameter']=='SENSOR IRRADIANCE'
    assert events[2]['device']=='WS-TEST' and events[2]['parameter']=='Com Status'
    assert len(capture.alerts)==2
    assert ''.join(capture.raw).encode()==raw

def test_large_packet_retains_latest_raw_text_and_bounds_line_size():
    capture=Capture('s',max_bytes=200,max_line=8)
    capture.feed(b'x'*1000+b'\n',final=True)
    assert len(''.join(capture.raw).encode())==200
    assert ''.join(capture.raw).endswith('x\n')
    assert all(len(event['original'])<=8 and event['incomplete'] for event in capture.events)
