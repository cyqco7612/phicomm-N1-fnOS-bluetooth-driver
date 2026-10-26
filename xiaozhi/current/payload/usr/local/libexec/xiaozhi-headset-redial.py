"""Forward only OpenRun's HFP redial gesture, never audio or arbitrary commands."""
import fcntl
import ctypes
import grp
import json
import os
from pathlib import Path
import select
import socket
import struct
import time

ADDRESS = bytes.fromhex('5ef1351184b8')
SOCKET_PATH = '/run/xiaozhi-headset/gesture.sock'


def redial_frame(payload):
    if len(payload) < 4 or not payload[0] & 1:
        return False
    # RFCOMM UIH data on a nonzero DLCI (not its multiplexer control channel).
    if payload[0] >> 2 == 0 or payload[1] not in (0xef, 0xff):
        return False
    offset = 3
    size = payload[2] >> 1
    if not payload[2] & 1:
        if len(payload) < 5:
            return False
        size |= payload[3] << 7
        offset = 4
    if len(payload) != offset + size + 1:  # also require the trailing FCS byte
        return False
    return payload[offset:offset + size].strip(b'\r\n') == b'AT+BLDN'


class RedialDecoder:
    def __init__(self):
        self.pending = None

    def feed(self, packet, handle, now):
        if len(packet) < 10:
            return False
        opcode, index, size = struct.unpack_from('<HHH', packet)
        if opcode != 5 or index != 0 or size != len(packet) - 6:
            return False  # HCI monitor ACL RX only; SCO audio is ignored here.
        flags, length = struct.unpack_from('<HH', packet, 6)
        if flags & 0xfff != handle or length != len(packet) - 10:
            return False
        boundary = flags >> 12 & 3
        data = packet[10:]
        if boundary in (0, 2):
            self.pending = (handle, now, data)
        elif boundary == 1 and self.pending:
            old_handle, started, previous = self.pending
            if old_handle != handle or now - started > 1:
                self.pending = None
                return False
            self.pending = (handle, started, previous + data)
        else:
            self.pending = None
            return False
        data = self.pending[2]
        if len(data) > 4096:
            self.pending = None
            return False
        if len(data) < 4:
            return False
        length, cid = struct.unpack_from('<HH', data)
        if len(data) < length + 4:
            return False
        self.pending = None
        return cid >= 0x40 and len(data) == length + 4 and redial_frame(data[4:])


def connection_handle(control):
    request = bytearray(ADDRESS + bytes([1, 0]) + bytes(16))
    try:
        fcntl.ioctl(control.fileno(), 0x800448d5, request, True)
        if request[10:16] != ADDRESS or request[16] != 1:
            return None
        return struct.unpack_from('<H', request, 8)[0]
    except OSError:
        return None


def main():
    path = Path(SOCKET_PATH)
    if path.exists():
        path.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(SOCKET_PATH)
    os.chown(SOCKET_PATH, 0, grp.getgrnam('xiaozhi-button').gr_gid)
    os.chmod(SOCKET_PATH, 0o660)
    server.listen(2)
    server.setblocking(False)
    control = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI)
    control.bind((0,))
    monitor = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI)
    # Python 3.11 exposes only the legacy one-field HCI bind tuple. Use the kernel
    # sockaddr_hci layout to select HCI_CHANNEL_MONITOR instead of a user channel.
    address = ctypes.create_string_buffer(struct.pack('HHH', socket.AF_BLUETOOTH, 0xffff, 2))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.bind.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint]
    libc.bind.restype = ctypes.c_int
    if libc.bind(monitor.fileno(), address, 6) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    monitor.setblocking(False)
    clients = []
    decoder = RedialDecoder()
    handle = None
    refresh = 0
    last_event = float('-inf')
    print('OpenRun HFP redial observer ready', flush=True)
    while True:
        now = time.monotonic()
        if now >= refresh:
            current = connection_handle(control)
            if current != handle:
                decoder.pending = None
            handle, refresh = current, now + .5
        ready, _, _ = select.select([server, monitor] + clients, [], [], .5)
        for connection in ready:
            if connection is server:
                client, _ = server.accept()
                # Only the assistant's account can subscribe, even within the group.
                _, uid, _ = struct.unpack('3i', client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if uid != 1000 or len(clients) >= 2:
                    client.close()
                    continue
                client.setblocking(False)
                clients.append(client)
            elif connection is monitor:
                packet = monitor.recv(65541)
                if handle is None or not decoder.feed(packet, handle, time.monotonic()):
                    continue
                now = time.monotonic()
                if now - last_event < 1:
                    continue
                last_event = now
                message = json.dumps({'gesture': 'hfp_redial', 'monotonic': now}).encode() + b'\n'
                for client in clients[:]:
                    try:
                        client.sendall(message)
                    except OSError:
                        clients.remove(client)
                        client.close()
                print('OpenRun HFP double-click received', flush=True)
            else:
                # No commands are accepted from clients; a closed client is removed.
                try:
                    data = connection.recv(256)
                except OSError:
                    data = b''
                if not data:
                    clients.remove(connection)
                    connection.close()


if __name__ == '__main__':
    main()
