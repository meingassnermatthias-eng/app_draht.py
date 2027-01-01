"""Nachgebauter Wattpilot zum Testen: gleiche Anmeldung, gleiche Nachrichten, signierte Befehle."""
import base64
import functools
import hashlib
import hmac
import json
import secrets
import socketserver
import struct
import threading

from kern.wattpilot import schluessel_aus


_schluessel = functools.cache(schluessel_aus)  # dauert, und die Tests verbinden sich oft


class Wattpilot:
    def __init__(self, ip="127.0.0.1", port=0, passwort="geheim", seriennr="12345678", typ="wattpilot_V2", **werte):
        self.passwort, self.seriennr, self.typ = passwort, seriennr, typ
        self.art = "bcrypt" if typ == "wattpilot_flex" else "pbkdf2"
        self.werte = {"car": 1, "amp": 16, "ama": 16, "lmo": 3, "frc": 0, "wh": 0, "eto": 1076098, "fna": "Carport",
                      "nrg": [232, 231, 233, 1] + [0] * 12, "modelStatus": 15, "fup": True, "err": 0,
                      "wak": "WLAN-Passwort", "cak": "Cloud-Schluessel", **werte}
        self.befehle, self.verbindungen, self.schloss = [], [], threading.Lock()
        self.anmeldungen, self.stumm = 0, False
        nachbau = self

        class H(socketserver.BaseRequestHandler):
            def handle(self):
                nachbau._bediene(self.request)

        class S(socketserver.ThreadingTCPServer):
            allow_reuse_address = daemon_threads = True

            def handle_error(self, *_):  # abgebrochene Verbindungen gehören zum Test
                pass
        self.server = S((ip, port), H)
        self.ip, self.port = ip, self.server.server_address[1]
        self.adresse = f"http://{ip}:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def beende(self):
        self.server.shutdown()
        self.server.server_close()
        self.trenne()

    def trenne(self):
        for s in list(self.verbindungen):
            try:
                s.shutdown(2)
            except OSError:
                pass

    def aendere(self, **werte):
        """Wie am echten Gerät: Änderungen gehen sofort an alle, die zuhören."""
        self.werte.update(werte)
        for s in list(self.verbindungen):
            try:
                self._sende(s, {"type": "deltaStatus", "status": werte})
            except OSError:
                pass

    # --- Protokoll ---
    def _sende(self, s, daten, stueckeln=False):
        b = json.dumps(daten).encode()
        teile = [b[:50], b[50:]] if stueckeln and len(b) > 50 else [b]
        with self.schloss:
            for i, t in enumerate(teile):
                kopf = bytes([(128 if i == len(teile) - 1 else 0) | (0 if i else 1)])
                kopf += bytes([len(t)]) if len(t) < 126 else bytes([126]) + struct.pack(">H", len(t))
                s.sendall(kopf + t)

    @staticmethod
    def _lies(s):
        def n(anzahl):
            b = b""
            while len(b) < anzahl:
                t = s.recv(anzahl - len(b))
                if not t:
                    raise ConnectionError
                b += t
            return b
        a, l = n(2)
        assert l & 128, "Clients müssen maskieren"
        l &= 127
        if l == 126:
            l = struct.unpack(">H", n(2))[0]
        maske, inhalt = n(4), n(l)
        return a & 15, bytes(b ^ maske[i % 4] for i, b in enumerate(inhalt))

    def _bediene(self, s):
        kopf = b""
        while b"\r\n\r\n" not in kopf:
            t = s.recv(4096)
            if not t:
                return
            kopf += t
        if not kopf.startswith(b"GET /ws ") or b"websocket" not in kopf.lower():
            s.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
            return
        k = next(z.split(b":", 1)[1].strip() for z in kopf.split(b"\r\n") if z.lower().startswith(b"sec-websocket-key"))
        ok = base64.b64encode(hashlib.sha1(k + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        s.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + ok + b"\r\n\r\n")
        self._sende(s, {"type": "hello", "serial": self.seriennr, "hostname": "Wattpilot_" + self.seriennr, "friendly_name": self.werte["fna"],
                        "manufacturer": "fronius", "devicetype": self.typ, "version": "40.7", "protocol": 2, "secured": True})
        t1, t2 = secrets.token_hex(16), secrets.token_hex(16)
        self._sende(s, {"type": "authRequired", "token1": t1, "token2": t2} | ({"hash": "bcrypt"} if self.art == "bcrypt" else {}))
        geheim, drin = _schluessel(self.passwort, self.seriennr, self.art), False
        while True:
            art, inhalt = self._lies(s)
            if art == 8:
                return
            if self.stumm:
                continue
            if art == 9:
                with self.schloss:
                    s.sendall(bytes([138, len(inhalt)]) + inhalt)
                continue
            n = json.loads(inhalt)
            if n["type"] == "auth":
                h1 = hashlib.sha256((t1 + geheim).encode()).hexdigest()
                if n["hash"] != hashlib.sha256((n["token3"] + t2 + h1).encode()).hexdigest():
                    self._sende(s, {"type": "authError", "message": "Wrong password"})
                    return
                drin = True
                self.anmeldungen += 1
                self._sende(s, {"type": "authSuccess", "token3": n["token3"]})
                self.verbindungen.append(s)  # vor dem Stand: sonst ginge eine Änderung dazwischen verloren
                alle = list(self.werte.items())
                self._sende(s, {"type": "fullStatus", "partial": True, "status": dict(alle[:6])}, stueckeln=True)
                self._sende(s, {"type": "fullStatus", "partial": False, "status": dict(alle[6:])})
            elif n["type"] == "securedMsg" and drin:
                richtig = hmac.new(geheim.encode(), n["data"].encode(), hashlib.sha256).hexdigest()
                b = json.loads(n["data"])
                if n["hmac"] != richtig:
                    self._sende(s, {"type": "response", "requestId": n["requestId"], "success": False, "message": "hmac"})
                    continue
                self.befehle.append((b["key"], b["value"]))
                self.aendere(**{b["key"]: b["value"]})
                self._sende(s, {"type": "response", "requestId": n["requestId"], "success": True, "status": {b["key"]: b["value"]}})
