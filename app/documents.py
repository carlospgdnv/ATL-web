"""Session-bound XML buffers and one-use reviewed SFTP transactions."""
from __future__ import annotations
import codecs
import difflib
import hashlib
import json
import logging
import posixpath
import re
import secrets
import stat
import threading
import time
from dataclasses import dataclass
from lxml import etree
from .ssh import IndustrialError, Session, manager

LIMIT = 4 * 1024 * 1024
log = logging.getLogger(__name__)

def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def change_summary(original: str, content: str) -> dict:
    added = removed = modified = blocks = 0
    for tag, a, b, c, d in difflib.SequenceMatcher(None, original.splitlines(), content.splitlines()).get_opcodes():
        if tag == 'equal': continue
        blocks += 1
        replacements = min(b - a, d - c) if tag == 'replace' else 0
        modified += replacements
        removed += b - a - replacements
        added += d - c - replacements
    return {'added': added, 'removed': removed, 'modified': modified, 'change_blocks': blocks,
            'only_line_endings': original != content and original.splitlines() == content.splitlines()}

def decode(raw: bytes) -> tuple[str, str, bytes]:
    bom = b''
    encoding = 'utf-8'
    for marker, name in ((codecs.BOM_UTF32_LE, 'utf-32-le'), (codecs.BOM_UTF32_BE, 'utf-32-be'),
                         (codecs.BOM_UTF8, 'utf-8'), (codecs.BOM_UTF16_LE, 'utf-16-le'),
                         (codecs.BOM_UTF16_BE, 'utf-16-be')):
        if raw.startswith(marker):
            bom, encoding = marker, name
            break
    else:
        if raw.startswith(b'<\x00?\x00'): encoding = 'utf-16-le'
        elif raw.startswith(b'\x00<\x00?'): encoding = 'utf-16-be'
        else:
            declaration = re.match(br'\s*<\?xml[^?]*encoding\s*=\s*["\']([^"\']+)["\']', raw[:512], re.I)
            if declaration:
                try: encoding = codecs.lookup(declaration[1].decode('ascii')).name
                except (LookupError, UnicodeError) as exc: raise IndustrialError('Codificación XML no admitida') from exc
    try:
        text = raw[len(bom):].decode(encoding)
        if bom + text.encode(encoding) != raw: raise IndustrialError('Codificación no reversible')
        if '\0' in text: raise IndustrialError('Archivo binario; utiliza Descargar')
        return text, encoding, bom
    except (UnicodeError, LookupError) as exc:
        raise IndustrialError('No se puede decodificar sin pérdida; declara la codificación XML') from exc

class NoResources(etree.Resolver):
    def resolve(self, url, public_id, context):
        raise IndustrialError('Referencias externas XML/XSD no permitidas')

def parse(raw: bytes):
    if len(raw) > LIMIT: raise IndustrialError('XML demasiado grande')
    text, _, _ = decode(raw)
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', text, re.I):
        raise IndustrialError('DOCTYPE/entidades no admitidas')
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    parser.resolvers.add(NoResources())
    return etree.fromstring(raw, parser)

@dataclass
class Document:
    id: str
    session_id: str
    path: str
    original: bytes
    encoding: str
    bom: bytes
    review: tuple | None = None

class Documents:
    def __init__(self):
        self.items: dict[str, Document] = {}
        self.lock = threading.RLock()
        self.transaction_lock = threading.RLock()

    def open(self, s: Session, path: str) -> dict:
        if not posixpath.isabs(path): raise IndustrialError('Se requiere ruta remota absoluta')
        with s.lock:
            path = s.sftp.normalize(path)
            if not stat.S_ISREG(s.sftp.lstat(path).st_mode): raise IndustrialError('Solo archivos regulares')
            raw = manager.read_bytes(s, path)
        text, encoding, bom = decode(raw)
        with self.lock:
            if len(self.items) >= 32: raise IndustrialError('Máximo 32 documentos; cierra documentos antes de abrir más')
            doc = Document(secrets.token_urlsafe(24), s.id, path, raw, encoding, bom)
            self.items[doc.id] = doc
        return self.describe(doc)

    def describe(self, doc: Document) -> dict:
        s = manager.get(doc.session_id)
        with self.transaction_lock:
            original, encoding = doc.original, doc.encoding
        text = decode(original)[0]
        return {'document_id': doc.id, 'session_id': s.id, 'path': doc.path, 'content': text,
                'sha256': digest(original), 'encoding': encoding, 'eol': 'CRLF' if '\r\n' in text else 'LF',
                'mixed_eol': '\r\n' in text and '\n' in text.replace('\r\n', ''),
                'device': f'{s.host}:{s.port}', 'fingerprint': s.fingerprint}

    def get(self, sid: str, did: str) -> tuple[Session, Document]:
        s = manager.get(sid)
        with self.lock: doc = self.items.get(did)
        if not doc or doc.session_id != sid: raise IndustrialError('Documento no pertenece a esta sesión')
        return s, doc

    def encode_text(self, doc: Document, content: str) -> bytes:
        try: raw = doc.bom + content.encode(doc.encoding)
        except UnicodeError as exc: raise IndustrialError('Contenido no representable en codificación original') from exc
        if len(raw) > LIMIT: raise IndustrialError('Documento demasiado grande')
        return raw

    def encode(self, doc: Document, content: str) -> bytes:
        raw = self.encode_text(doc, content)
        parse(raw)
        return raw

    def validate(self, sid: str, did: str, content: str, xsd: str | None = None) -> dict:
        _, doc = self.get(sid, did)
        try:
            raw = self.encode(doc, content)
            root = parse(raw)
            if xsd is not None:
                schema_root = parse(xsd.encode('utf-8'))
                for node in schema_root.iter():
                    if isinstance(node.tag, str) and node.tag in {
                            '{http://www.w3.org/2001/XMLSchema}include',
                            '{http://www.w3.org/2001/XMLSchema}import',
                            '{http://www.w3.org/2001/XMLSchema}redefine'} and node.get('schemaLocation'):
                        raise IndustrialError('Referencias externas XSD no permitidas; utiliza un esquema autocontenido')
                schema = etree.XMLSchema(schema_root)
                schema.assertValid(root)
            return {'valid': True, 'message': 'XML bien formado; no certifica la configuración industrial'}
        except (etree.XMLSyntaxError, etree.DocumentInvalid, etree.XMLSchemaParseError) as exc:
            entry = exc.error_log.last_error
            return {'valid': False, 'message': str(exc), 'line': entry.line if entry else 1,
                    'column': max(1, entry.column) if entry else 1}

    def review(self, sid: str, did: str, content: str) -> dict:
        s, doc = self.get(sid, did)
        if not s.editing: raise IndustrialError('Edición deshabilitada')
        raw = self.encode(doc, content)
        with self.transaction_lock, s.lock:
            remote = manager.read_bytes(s, doc.path)
            original = decode(doc.original)[0]
            if remote != doc.original:
                doc.review = None
                return {'conflict': True, 'original': original, 'remote': decode(remote)[0],
                        'local': content, 'remote_hash': digest(remote)}
            token = secrets.token_urlsafe(32)
            operation = f'{int(time.time())}-{secrets.token_hex(8)}'
            doc.review = (token, digest(raw), time.monotonic() + 300, operation)
            diff = ''.join(difflib.unified_diff(original.splitlines(True), content.splitlines(True),
                                               fromfile='Original remoto', tofile='Buffer local'))
            return {'conflict': False, 'review_token': token, 'diff': diff,
                    'bytes': len(raw), 'sha256': digest(raw), 'summary': change_summary(original, content),
                    'backup': f'{doc.path}.atlweb-backup-{operation}', 'valid': True}

    def save(self, sid: str, did: str, content: str, token: str) -> dict:
        s, doc = self.get(sid, did)
        raw = self.encode(doc, content)
        with self.transaction_lock, s.lock:
            review = doc.review
            doc.review = None
            if not s.editing: raise IndustrialError('Edición deshabilitada')
            if not review or not secrets.compare_digest(review[0], token) or review[1] != digest(raw) or review[2] < time.monotonic():
                raise IndustrialError('Revisión expirada o buffer cambiado; revisa nuevamente')
            if manager.get(sid) is not s: raise IndustrialError('Contexto SSH cambió')
            if s.sftp.normalize(doc.path) != doc.path: raise IndustrialError('Ruta remota cambió')
            attr = s.sftp.lstat(doc.path)
            if not stat.S_ISREG(attr.st_mode): raise IndustrialError('El destino ya no es un archivo regular')
            current = manager.read_bytes(s, doc.path)
            if current != doc.original: raise IndustrialError('Conflicto remoto; buffer local conservado')
            operation = review[3]
            backup = f'{doc.path}.atlweb-backup-{operation}'
            temporary = posixpath.join(posixpath.dirname(doc.path), f'.atlweb-{operation}.tmp')
            with s.sftp.open(backup, 'wx') as out:
                s.sftp.chmod(backup, 0o600)
                out.write(current)
            if manager.read_bytes(s, backup) != current: raise IndustrialError('Respaldo no verificado; escritura abortada')
            metadata = {'device': f'{s.host}:{s.port}', 'fingerprint': s.fingerprint, 'path': doc.path,
                        'timestamp': time.time(), 'sha256': digest(current), 'operation': operation}
            metadata_bytes = json.dumps(metadata).encode('utf-8')
            with s.sftp.open(backup + '.json', 'wx') as out:
                s.sftp.chmod(backup + '.json', 0o600)
                out.write(metadata_bytes)
            if manager.read_bytes(s, backup + '.json', 16384) != metadata_bytes:
                raise IndustrialError('Metadatos del respaldo no verificados; escritura abortada')
            created = False
            try:
                with s.sftp.open(temporary, 'wx') as out:
                    created = True
                    s.sftp.chmod(temporary, 0o600)
                    out.write(raw)
                if attr.st_uid is None or attr.st_gid is None:
                    raise IndustrialError('El servidor no informa propietario/grupo; instalación segura abortada')
                s.sftp.chown(temporary, attr.st_uid, attr.st_gid)
                s.sftp.chmod(temporary, attr.st_mode & 0o777)
                # Recheck immediately before install; external writers still require a shared locking protocol.
                if manager.read_bytes(s, doc.path) != current: raise IndustrialError('Conflicto antes de instalar')
                if not s.editing: raise IndustrialError('Edición deshabilitada antes de instalar')
                permissions = s.sftp.lstat(doc.path)
                if (permissions.st_mode, permissions.st_uid, permissions.st_gid) != (attr.st_mode, attr.st_uid, attr.st_gid):
                    raise IndustrialError('Permisos o propietario remoto cambiaron antes de instalar')
                try: s.sftp.posix_rename(temporary, doc.path)
                except OSError as exc: raise IndustrialError('Sustitución POSIX segura falló; no se sobrescribió como alternativa') from exc
                created = False
                saved = manager.read_bytes(s, doc.path)
                if saved != raw: raise IndustrialError('Instalado pero readback falló; estado incierto, conserva buffer y respaldo')
                doc.original = saved
                return {'backup': backup, 'sha256': digest(saved), 'verified': True}
            finally:
                if created:
                    try: s.sftp.remove(temporary)
                    except OSError: log.exception('No se pudo limpiar temporal SFTP %s', temporary)

    def close(self, sid: str, did: str):
        with self.transaction_lock, self.lock:
            doc = self.items.get(did)
            if not doc or doc.session_id != sid: raise IndustrialError('Documento no pertenece a esta sesión')
            self.items.pop(did)

    def rebase(self, sid: str, did: str, remote_hash: str) -> dict:
        s, doc = self.get(sid, did)
        with self.transaction_lock, s.lock:
            raw = manager.read_bytes(s, doc.path)
            if digest(raw) != remote_hash: raise IndustrialError('El remoto cambió otra vez; compara nuevamente')
            text, encoding, bom = decode(raw)
            doc.original, doc.encoding, doc.bom, doc.review = raw, encoding, bom, None
            return {'content': text, 'sha256': digest(raw), 'encoding': encoding}

    def backup(self, sid: str, did: str, path: str) -> dict:
        s, doc = self.get(sid, did)
        if not path.startswith(doc.path + '.atlweb-backup-') or posixpath.dirname(path) != posixpath.dirname(doc.path):
            raise IndustrialError('El respaldo no pertenece a la ruta del documento')
        with s.lock:
            metadata = json.loads(manager.read_bytes(s, path + '.json', 16384))
            raw = manager.read_bytes(s, path)
        if (metadata.get('path'), metadata.get('device'), metadata.get('fingerprint'), metadata.get('sha256')) != (
                doc.path, f'{s.host}:{s.port}', s.fingerprint, digest(raw)):
            raise IndustrialError('Contexto o hash del respaldo no coincide')
        return {'content': decode(raw)[0], 'metadata': metadata}

    def disconnect(self, sid: str):
        with self.transaction_lock, self.lock:
            self.items = {key: doc for key, doc in self.items.items() if doc.session_id != sid}

documents = Documents()
