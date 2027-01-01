"""bcrypt in reinem Python. Nur der Wattpilot Flex braucht es, und nur einmal beim Verbinden.

Die Startwerte von Blowfish sind die Nachkommastellen von Pi, daher werden sie gerechnet
statt als Tabelle mit 1042 Zahlen abgelegt.
"""
import struct
from functools import cache

_ALPHABET = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


@cache
def _pi_worte():
    bits = 1042 * 32 + 64

    def arctan_kehrwert(n):
        summe = glied = (1 << bits) // n
        k, quadrat = 1, n * n
        while glied:
            glied //= quadrat
            k += 2
            summe += -(glied // k) if k % 4 == 3 else glied // k
        return summe

    pi = 4 * (4 * arctan_kehrwert(5) - arctan_kehrwert(239))
    nachkomma = (pi & ((1 << bits) - 1)) >> 64
    return struct.unpack(">1042I", nachkomma.to_bytes(1042 * 4, "big"))


def _mische(p, s, schluessel, salz):
    """Ein Durchgang ExpandKey: Schlüssel einrechnen, dann P und S neu verschlüsseln."""
    for i in range(18):
        p[i] ^= schluessel[i]
    s0, s1, s2, s3 = s
    a = b = n = 0
    for feld in (p, s0, s1, s2, s3):
        for i in range(0, len(feld), 2):
            a ^= salz[n]
            b ^= salz[n + 1]
            n = (n + 2) & 3
            a ^= p[0]
            for r in range(1, 17, 2):
                b ^= ((((s0[a >> 24] + s1[a >> 16 & 255]) ^ s2[a >> 8 & 255]) + s3[a & 255]) & 0xffffffff) ^ p[r]
                a ^= ((((s0[b >> 24] + s1[b >> 16 & 255]) ^ s2[b >> 8 & 255]) + s3[b & 255]) & 0xffffffff) ^ p[r + 1]
            a, b = b ^ p[17], a
            feld[i], feld[i + 1] = a, b


def _base64(roh):
    bits = int.from_bytes(roh, "big")
    zeichen = -(-len(roh) * 8 // 6)
    bits <<= zeichen * 6 - len(roh) * 8
    return "".join(_ALPHABET[bits >> 6 * (zeichen - 1 - i) & 63] for i in range(zeichen))


def bcrypt(passwort, salz, stufe):
    """-> die 31 Zeichen hinter dem Salz. passwort: höchstens 72 Bytes, salz: 16 Bytes."""
    schluessel = (passwort + b"\0") * 72
    schluessel = struct.unpack(">18I", schluessel[:72])
    salz_w = struct.unpack(">4I", salz)
    salz_s = (salz_w * 5)[:18]
    worte = _pi_worte()
    p = list(worte[:18])
    s = [list(worte[18 + 256 * i:274 + 256 * i]) for i in range(4)]
    _mische(p, s, schluessel, salz_w)
    null = (0, 0, 0, 0)
    for _ in range(1 << stufe):
        _mische(p, s, schluessel, null)
        _mische(p, s, salz_s, null)
    text = list(struct.unpack(">6I", b"OrpheanBeholderScryDoubt"))
    s0, s1, s2, s3 = s
    for i in (0, 2, 4):
        a, b = text[i], text[i + 1]
        for _ in range(64):
            a ^= p[0]
            for r in range(1, 17, 2):
                b ^= ((((s0[a >> 24] + s1[a >> 16 & 255]) ^ s2[a >> 8 & 255]) + s3[a & 255]) & 0xffffffff) ^ p[r]
                a ^= ((((s0[b >> 24] + s1[b >> 16 & 255]) ^ s2[b >> 8 & 255]) + s3[b & 255]) & 0xffffffff) ^ p[r + 1]
            a, b = b ^ p[17], a
        text[i], text[i + 1] = a, b
    return _base64(struct.pack(">6I", *text)[:23])
