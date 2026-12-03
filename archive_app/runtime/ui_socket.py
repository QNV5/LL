"""Same-origin, server-push WebSocket for local UI version notifications."""
import base64
import hashlib
import json
import select
import struct

from archive_app.common import Error


_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def _send(handler, opcode, payload):
    size = len(payload)
    length = bytes([size]) if size < 126 else b'\x7e' + struct.pack('!H', size)
    handler.wfile.write(bytes([0x80 | opcode]) + length + payload)


def _control(handler):
    """Accept control frames only; clients subscribe by opening the socket."""
    first = handler.rfile.read(2)
    if len(first) != 2:
        return False
    opcode, length = first[0] & 15, first[1] & 127
    if first[0] & 0xf0 != 0x80 or not first[1] & 128 or length > 125 or opcode not in (8, 9, 10):
        _send(handler, 8, struct.pack('!H', 1002))
        return False
    data = handler.rfile.read(4 + length)
    if len(data) != 4 + length:
        return False
    payload = bytes(b ^ data[i % 4] for i, b in enumerate(data[4:]))
    if opcode == 8:
        _send(handler, 8, struct.pack('!H', 1000))
        return False
    if opcode == 9:
        _send(handler, 10, payload)
    return True


def subscribe(handler):
    headers = handler.headers
    if headers.get('Origin') != 'http://' + headers['Host']:
        raise Error(403, 'WebSocket origin rejected')
    tokens = headers.get('Connection', '').lower().replace(' ', '').split(',')
    key = headers.get('Sec-WebSocket-Key', '')
    if (handler.command != 'GET' or handler.request_version != 'HTTP/1.1' or
            headers.get('Upgrade', '').lower() != 'websocket' or 'upgrade' not in tokens or
            headers.get('Sec-WebSocket-Version') != '13' or len(base64.b64decode(key, validate=True)) != 16):
        raise Error(400, 'Invalid WebSocket handshake')
    accept = hashlib.sha1((key + _GUID).encode('ascii')).digest()
    handler.protocol_version = 'HTTP/1.1'
    handler.close_connection = True
    handler.send_response(101)
    handler.send_header('Upgrade', 'websocket')
    handler.send_header('Connection', 'Upgrade')
    handler.send_header('Sec-WebSocket-Accept', base64.b64encode(accept).decode('ascii'))
    handler.end_headers()
    handler.connection.settimeout(2)
    previous = None
    try:
        while not handler.server.update_stop.is_set():
            version = handler.server.ui_version
            if version != previous:
                kind = 'update' if previous else 'snapshot'
                message = {'type': kind, 'payload': version}
                _send(handler, 1, json.dumps(message).encode('utf-8'))
                previous = version
            if select.select([handler.connection], [], [], 0.5)[0] and not _control(handler):
                return
        _send(handler, 8, struct.pack('!H', 1001))
    except OSError:
        pass  # Peer closed or stopped reading.
