"""A Postgres server that speaks just enough of the protocol for psycopg to
connect, for the reply deadline's tests (test_db_reply_deadline.py).

    python fake_pg_server.py      prints its port, then one line per event

A simple query with `delay=N` in its text is answered after N seconds (one
row, the integer 1); BEGIN, COMMIT and ROLLBACK at once; any other query is
never answered, as the reply lost on 2026-12-03. It runs in its own process:
with libpq < 17 psycopg's cancel holds the GIL, and a server in the test's
process would stall with it. Only 127.0.0.1, nothing else is touched.
"""
from __future__ import annotations

import socket
import struct
import threading
import time

SSL_REQUEST, GSS_REQUEST, CANCEL_REQUEST = 80877103, 80877104, 80877102


def _read(conn: socket.socket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = conn.recv(n - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


def _msg(kind: bytes, body: bytes) -> bytes:
    return kind + struct.pack("!I", 4 + len(body)) + body


def _one_row(status: bytes) -> bytes:
    field = b"one\0" + struct.pack("!IhIhih", 0, 0, 23, 4, -1, 0)
    return (_msg(b"T", struct.pack("!h", 1) + field) + _msg(b"D", struct.pack("!hI", 1, 1) + b"1")
            + _msg(b"C", b"SELECT 1\0") + _msg(b"Z", status))


def _handle(conn: socket.socket, note) -> None:
    try:
        while True:
            length, code = struct.unpack("!II", _read(conn, 8))
            if code in (SSL_REQUEST, GSS_REQUEST):
                conn.sendall(b"N")
                continue
            _read(conn, length - 8)
            if code == CANCEL_REQUEST:
                note("cancel-request")
                conn.close()
                return
            break  # the startup message
        out = _msg(b"R", struct.pack("!I", 0))
        for key, value in ((b"server_version", b"15.8"), (b"client_encoding", b"UTF8"),
                           (b"standard_conforming_strings", b"on"), (b"integer_datetimes", b"on"),
                           (b"DateStyle", b"ISO, MDY"), (b"TimeZone", b"UTC")):
            out += _msg(b"S", key + b"\0" + value + b"\0")
        conn.sendall(out + _msg(b"K", struct.pack("!II", 4242, 9999)) + _msg(b"Z", b"I"))
        note("session")
        status = b"I"
        while True:
            kind = _read(conn, 1)
            (length,) = struct.unpack("!I", _read(conn, 4))
            body = _read(conn, length - 4)
            if kind == b"X":
                note("terminate")
                conn.close()
                return
            if kind != b"Q":
                note(f"message-{kind.decode(errors='replace')}-ignored")
                continue
            text = body[:-1].decode().strip()
            word = text.split()[0].upper() if text else ""
            if word in ("BEGIN", "COMMIT", "ROLLBACK"):
                status = b"T" if word == "BEGIN" else b"I"
                conn.sendall(_msg(b"C", word.encode() + b"\0") + _msg(b"Z", status))
            elif "delay=" in text:
                delay = float(text.split("delay=")[1].split()[0])
                time.sleep(delay)
                conn.sendall(_one_row(status))
                note(f"answered-after-{delay:g}s")
            else:
                note("query-never-answered")
    except (ConnectionError, OSError, struct.error):
        note("client-socket-closed")


def serve() -> None:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(16)
    print(sock.getsockname()[1], flush=True)
    lock = threading.Lock()

    def note(what: str) -> None:
        with lock:
            print(what, flush=True)

    while True:
        conn, _ = sock.accept()
        threading.Thread(target=_handle, args=(conn, note), daemon=True).start()


if __name__ == "__main__":
    serve()
