"""Kleiner WebSocket-Client (RFC 6455), gerade genug für Geräte im Heimnetz."""
import base64
import hashlib
import os
import socket
import struct
import time

_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_NACHRICHT = 4_000_000


class WebSocket:
    def __init__(self, host, port=80, pfad="/", timeout=6):
        self.s = socket.create_connection((host, port), timeout)
        self._puffer, self._teile = bytearray(), bytearray()
        try:
            self._oeffne(host, port, pfad, timeout)
        except BaseException:
            self.s.close()
            raise

    def _oeffne(self, host, port, pfad, timeout):
        schluessel = base64.b64encode(os.urandom(16))
        self.s.sendall(f"GET {pfad} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                       f"Connection: Upgrade\r\nSec-WebSocket-Key: {schluessel.decode()}\r\n"
                       "Sec-WebSocket-Version: 13\r\n\r\n".encode())
        ende = time.monotonic() + timeout
        while b"\r\n\r\n" not in self._puffer:
            if len(self._puffer) > 16_000 or not self._nachladen(ende):
                raise ConnectionError("kein WebSocket")
        kopf, _, rest = bytes(self._puffer).partition(b"\r\n\r\n")
        self._puffer = bytearray(rest)
        erwartet = base64.b64encode(hashlib.sha1(schluessel + _GUID).digest())
        zeilen = kopf.split(b"\r\n")
        felder = {k.strip().lower(): v.strip() for k, _, v in (z.partition(b":") for z in zeilen[1:])}
        if b" 101" not in zeilen[0] or felder.get(b"sec-websocket-accept") != erwartet:
            raise ConnectionError("kein WebSocket")

    def _nachladen(self, ende):
        """Liest, was da ist. False, wenn bis zum Ende der Wartezeit nichts kommt."""
        rest = ende - time.monotonic()
        if rest <= 0:
            return False
        self.s.settimeout(rest)
        try:
            daten = self.s.recv(65536)
        except TimeoutError:
            return False
        if not daten:
            raise ConnectionError("Verbindung beendet")
        self._puffer += daten
        self.gehoert = time.monotonic()  # auch ein Pong ist ein Lebenszeichen
        return True

    def _rahmen(self):
        """Nimmt einen vollständigen Rahmen aus dem Puffer: (letzter, art, inhalt) oder None."""
        p = self._puffer
        if len(p) < 2:
            return None
        n, ab = p[1] & 127, 2
        if n == 126:
            if len(p) < 4:
                return None
            n, ab = struct.unpack_from(">H", p, 2)[0], 4
        elif n == 127:
            if len(p) < 10:
                return None
            n, ab = struct.unpack_from(">Q", p, 2)[0], 10
        if p[1] & 128 or n > MAX_NACHRICHT:  # Server dürfen nicht maskieren
            raise ConnectionError("unverständliche Antwort")
        if len(p) < ab + n:
            return None
        inhalt = bytes(p[ab:ab + n])
        letzter, art = bool(p[0] & 128), p[0] & 15
        del p[:ab + n]
        return letzter, art, inhalt

    def _schicke(self, art, inhalt):
        maske = os.urandom(4)
        n = len(inhalt)
        kopf = bytes([128 | art])
        kopf += bytes([128 | n]) if n < 126 else bytes([254]) + struct.pack(">H", n) if n < 65536 else bytes([255]) + struct.pack(">Q", n)
        self.s.settimeout(6)
        self.s.sendall(kopf + maske + bytes(b ^ maske[i % 4] for i, b in enumerate(inhalt)))

    def sende(self, text):
        self._schicke(1, text.encode())

    def ping(self):
        self._schicke(9, b"")

    def empfange(self, timeout):
        """Nächste Nachricht als Text, None nach Ablauf der Zeit. Bricht keine Nachricht ab."""
        ende = time.monotonic() + timeout
        while True:
            r = self._rahmen()
            if r is None:
                if not self._nachladen(ende):
                    return None
                continue
            letzter, art, inhalt = r
            if art == 8:
                raise ConnectionError("Verbindung beendet")
            if art == 9:
                self._schicke(10, inhalt)
            if art in (9, 10):
                continue
            self._teile += inhalt
            if len(self._teile) > MAX_NACHRICHT:
                raise ConnectionError("unverständliche Antwort")
            if letzter:
                text, self._teile = self._teile.decode("utf-8", "replace"), bytearray()
                return text

    def schliesse(self):
        try:
            self._schicke(8, b"\x03\xe8")
        except OSError:
            pass
        self.s.close()
