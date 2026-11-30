"""Bounded incremental log parsing; original text never receives styling."""
from __future__ import annotations
import codecs
import re
import time
from collections import deque
from decimal import Decimal

ANSI = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))')
STATUS_NAME = r'Com\s*s?\s*Status'
STATUS = re.compile(r'\b(?:'+STATUS_NAME+r')\b\s*[:=]\s*([^\s,;]+)', re.I)
STATUS_PARAMETER = re.compile(r'\bparameter\s*[:=]\s*["\']?('+STATUS_NAME+r')\b', re.I)
REFERENCE = re.compile(
    r'\bparameter\s+(?P<parameter>.+?)\s*(?:\([^)]*\)\s*)?\(ID\s*=\s*\d+\)\s+'
    r'from\s+(?P<device>.+?)\s*\(ID\s*=\s*\d+\)', re.I)
BEFORE_FACTOR = re.compile(r'(?<![\w.])([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*\(before factor\)', re.I)
ERROR = re.compile(
    r'\b(?:Unable to (?:get|set) parameters?|Failed to (?:read parameters?|connect|open)|'
    r'Timeout|(?:Read|Receive) Time Out|CRC Error|Checksum error|Bad CRC|'
    r'Connection (?:refused|reset|closed)|Broken pipe|No route to host|Exception\s+0?[1-4]|'
    r'Cannot open (?:serial port|socket)|Resource temporarily unavailable|'
    r'Max retries reached|Exceeded retries|ERROR|FATAL|CRITICAL)\b', re.I)
WARNING = re.compile(r'\b(?:Retry|Retrying|Reconnecting|Packet dropped|Mismatch|'
                     r'Frame too short|Garbage data|WARNING|WARN|Exception\s+0?[56])\b', re.I)
SUCCESS = re.compile(r'\b(?:Connected successfully|Listening on port|SUCCESS|OK)\b', re.I)
DEVICE = re.compile(r'\bdevice\s*[:=]\s*["\']?([\w.-]+)', re.I)
PARAMETER = re.compile(r'\bparameter\s*[:=]\s*["\']?([\w.-]+)', re.I)

def classify(original: str, context_status: str | None = None) -> dict:
    text = ANSI.sub('', original)
    levels = []
    status_matches = list(STATUS.finditer(text))
    values = [match[1] for match in status_matches] + ([context_status] if context_status is not None else [])
    reference = REFERENCE.search(text)
    parameter_name = reference['parameter'].strip() if reference else ''
    status_parameter = bool(re.fullmatch(STATUS_NAME, parameter_name, re.I))
    if status_parameter:
        reading = BEFORE_FACTOR.search(text, reference.end())
        if reading: values.append(reading[1])
    for raw in values:
        value = raw.upper()
        if value in ('KO', 'FAIL'): levels.append('error')
        elif value == 'OK': levels.append('success')
        elif re.fullmatch(r'[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?', value):
            number = Decimal(value)
            levels.append('error' if number in (255,128) else 'success' if number == 0 else 'warning')
        else: levels.append('info')
    # Unknown status values are not generic success words (e.g. Com Status: OKAY).
    generic = REFERENCE.sub('parameter', STATUS.sub('', text))
    generic = re.sub(r'\b(?:device|parameter)\s*[:=]\s*(?:"[^"]*"|\'[^\']*\')', '', generic, flags=re.I)
    generic = DEVICE.sub('', PARAMETER.sub('', generic))
    error = ERROR.search(generic)
    warning = WARNING.search(generic)
    if error: levels.append('error')
    if warning: levels.append('warning')
    if SUCCESS.search(generic): levels.append('success')
    severity = next((level for level in ('error', 'warning', 'success') if level in levels), 'info')
    device, parameter = DEVICE.search(text), PARAMETER.search(text)
    reason = error[0].lower() if error else ('com status' if values else warning[0].lower() if warning else '')
    return {'original': original, 'text': text.rstrip('\r\n'), 'severity': severity,
            'device': reference['device'].strip() if reference else device[1] if device else '',
            'parameter': 'Com Status' if status_parameter or STATUS_PARAMETER.search(text) else parameter_name if reference else parameter[1] if parameter else '',
            'reason': reason}

class Capture:
    def __init__(self, session_id: str, max_lines=5000, max_bytes=2*1024*1024, max_line=65536):
        self.session_id = session_id
        self.max_lines, self.max_bytes, self.max_line = max_lines, max_bytes, max_line
        self.decoder = codecs.getincrementaldecoder('utf-8')('replace')
        self.pending = ''
        self.overflow = False
        self.events = deque()
        self.raw = deque()
        self.raw_bytes = self.event_bytes = self.sequence = self.dropped = 0
        self.alerts: dict[tuple, dict] = {}
        self.finished = False
        self.context_device = self.context_parameter = ''

    def append(self, original: str, incomplete=False):
        cleaned = ANSI.sub('', original)
        device, parameter = DEVICE.search(cleaned), PARAMETER.search(cleaned)
        if device: self.context_device = device[1]
        if parameter:
            status_field = STATUS_PARAMETER.search(cleaned)
            self.context_parameter = 'Com Status' if status_field else parameter[1]
        raw_status = None
        if self.context_parameter == 'Com Status':
            raw_value = re.match(r'^\s*(?:Value\s*[:=]\s*)?([+-]?\d+(?:\.\d+)?)(?:\s+\(before factor\)|\s*$)', cleaned, re.I)
            if raw_value: raw_status = raw_value[1]
        event = classify(original, raw_status)
        if event['device']: self.context_device = event['device']
        if event['parameter']: self.context_parameter = event['parameter']
        event['device'] = event['device'] or self.context_device
        event['parameter'] = event['parameter'] or self.context_parameter
        self.sequence += 1
        event.update(id=self.sequence, timestamp=time.time(), session_id=self.session_id, incomplete=incomplete)
        if incomplete: event['severity'] = 'info'
        self.events.append(event)
        self.event_bytes += len(original.encode('utf-8')) * 2
        while len(self.events) > self.max_lines or self.event_bytes > self.max_bytes:
            old = self.events.popleft()
            self.event_bytes -= len(old['original'].encode('utf-8')) * 2
            self.dropped += 1
        if event['severity'] in ('error', 'warning') and not incomplete:
            key = (event['device'], event['parameter'], event['reason'] or event['text'])
            alert = self.alerts.get(key)
            if alert:
                alert['count'] += 1
                alert['last'] = event['timestamp']
                if event['severity'] == 'error': alert['severity'] = 'error'
            else:
                if len(self.alerts) >= 500: self.alerts.pop(next(iter(self.alerts)))
                self.alerts[key] = {**event, 'count': 1, 'first': event['timestamp'], 'last': event['timestamp']}

    def feed(self, fragment: bytes, final=False):
        if self.finished: return
        text = self.decoder.decode(fragment, final=final)
        if text:
            self.raw.append(text)
            self.raw_bytes += len(text.encode('utf-8'))
            while self.raw_bytes > self.max_bytes and self.raw:
                removed = self.raw.popleft().encode('utf-8')
                self.raw_bytes -= len(removed)
                excess = len(removed) - (self.max_bytes - self.raw_bytes)
                if excess < len(removed):
                    tail = removed[max(0,excess):].decode('utf-8','ignore')
                    self.raw.appendleft(tail)
                    self.raw_bytes += len(tail.encode('utf-8'))
                self.dropped += 1
            self.pending += text
        # A trailing CR may be half of CRLF; retain it until the next packet.
        while True:
            match = re.search(r'\r\n|\n|\r(?!$)', self.pending)
            if not match: break
            line, self.pending = self.pending[:match.end()], self.pending[match.end():]
            if len(line) > self.max_line or self.overflow:
                for start in range(0,len(line),self.max_line): self.append(line[start:start+self.max_line],incomplete=True)
            else: self.append(line)
            self.overflow = False
        while len(self.pending) > self.max_line:
            self.append(self.pending[:self.max_line], incomplete=True)
            self.pending = self.pending[self.max_line:]
            self.overflow = True
        if final:
            if self.pending:
                self.append(self.pending, self.overflow)
                self.pending = ''
            self.finished = True

    def snapshot(self, after=0) -> dict:
        events = [event for event in self.events if event['id'] > after][:300]
        return {'events': events, 'cursor': events[-1]['id'] if events else after,
                'dropped': self.dropped, 'oldest': self.events[0]['id'] if self.events else self.sequence,
                'alerts': list(self.alerts.values())}
