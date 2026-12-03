"""Client-only bridge to BAM Control API 0.5.0.

No shell execution and no direct access to PulseAudio/PipeWire.
"""
import json
import os
from pathlib import Path
import socket

MAX_RESPONSE = 1024 * 1024


class BAMError(Exception):
    """Connection error or rejected control operation."""


def socket_path():
    override = os.environ.get('BAM_CONTROL_SOCKET')
    if override:
        return Path(override).expanduser()
    runtime = os.environ.get('XDG_RUNTIME_DIR')
    if runtime:
        return Path(runtime) / 'bam-mixer-v0938' / 'control.sock'
    # A session's runtime directory can be absent from an external launcher.
    # Use the standard user runtime path, NEVER the socket of the retired Rust daemon.
    return Path(f'/run/user/{os.getuid()}') / 'bam-mixer-v0938' / 'control.sock'


def request(operation, **fields):
    data = {'op': operation, **fields}
    try:
        payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n'
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(7)
            conn.connect(str(socket_path()))
            conn.sendall(payload)
            output = bytearray()
            while b'\n' not in output:
                part = conn.recv(16384)
                if not part:
                    raise BAMError('A API encerrou a conexão sem responder.')
                output.extend(part)
                if len(output) > MAX_RESPONSE:
                    raise BAMError('A resposta da API excedeu o limite permitido.')
        reply = json.loads(bytes(output).split(b'\n', 1)[0].decode('utf-8'))
        if not isinstance(reply, dict) or type(reply.get('ok')) is not bool:
            raise BAMError('Resposta inválida da API.')
        if not reply['ok']:
            raise BAMError(str(reply.get('error') or 'Operação recusada pela API.'))
        return reply.get('data')
    except (OSError, UnicodeError, ValueError) as exc:
        raise BAMError('API local indisponível: ' + str(exc)) from exc


def snapshot():
    data = request('status')
    if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('channels'), list):
        raise BAMError('Versão de estado incompatível com a UI (esperado schema 1).')
    return data


def discover():
    data = request('discover')
    if not isinstance(data, dict):
        raise BAMError('Formato inesperado da descoberta de aplicativos.')
    return data
