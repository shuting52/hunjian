
import hashlib, base64, time, uuid, platform
from datetime import datetime
_Q = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _Q - 2, _Q)) % _Q
_I = pow(2, (_Q - 1) // 4, _Q)

def _inv(x):
    return pow(x % _Q, _Q - 2, _Q)

def _xrecover(y):
    xx = (y * y - 1) * _inv(_D * y * y + 1) % _Q
    x = pow(xx, (_Q + 3) // 8, _Q)
    if (x * x - xx) % _Q != 0:
        x = (x * _I) % _Q
    if (x * x - xx) % _Q != 0:
        raise ValueError('bad point')
    if x & 1:
        x = _Q - x
    return x

_By = (4 * _inv(5)) % _Q
_B = (_xrecover(_By), _By)

def _edwards(P, Q):
    x1, y1 = P
    x2, y2 = Q
    t = _D * x1 * x2 * y1 * y2 % _Q
    return ((x1 * y2 + x2 * y1) * _inv(1 + t) % _Q, (y1 * y2 + x1 * x2) * _inv(1 - t) % _Q)

def _to_ext(P):
    x, y = P
    return (x, y, 1, x * y % _Q)

def _from_ext(P):
    X, Y, Z, T = P
    zi = _inv(Z)
    return (X * zi % _Q, Y * zi % _Q)

def _add_ext(P, Q):
    X1, Y1, Z1, T1 = P
    X2, Y2, Z2, T2 = Q
    A = (Y1 - X1) * (Y2 - X2) % _Q
    B = (Y1 + X1) * (Y2 + X2) % _Q
    C = 2 * _D * T1 * T2 % _Q
    D = 2 * Z1 * Z2 % _Q
    E = B - A
    F = D - C
    G = D + C
    H = B + A
    return (E * F % _Q, G * H % _Q, F * G % _Q, E * H % _Q)

def _double_ext(P):
    X1, Y1, Z1, T1 = P
    A = X1 * X1 % _Q
    B = Y1 * Y1 % _Q
    C = 2 * Z1 * Z1 % _Q
    D = -A % _Q
    E = ((X1 + Y1) * (X1 + Y1) - A - B) % _Q
    G = D + B
    F = G - C
    H = D - B
    return (E * F % _Q, G * H % _Q, F * G % _Q, E * H % _Q)

def _scalarmult(P, e):
    Q = (0, 1, 1, 0)
    R = _to_ext(P)
    while e:
        if e & 1:
            Q = _add_ext(Q, R)
        R = _double_ext(R)
        e >>= 1
    return _from_ext(Q)

def _encodepoint(P):
    x, y = P
    return (y | ((x & 1) << 255)).to_bytes(32, 'little')

def _decodepoint(s):
    if len(s) != 32:
        raise ValueError('bad point')
    v = int.from_bytes(s, 'little')
    y = v & ((1 << 255) - 1)
    sign = (v >> 255) & 1
    if y >= _Q:
        raise ValueError('bad point')
    x = _xrecover(y)
    if (x & 1) != sign:
        x = _Q - x
    if (-x * x + y * y - 1 - _D * x * x * y * y) % _Q != 0:
        raise ValueError('bad point')
    return (x, y)

def _verify(pub, msg, sig):
    try:
        if len(pub) != 32 or len(sig) != 64:
            return False
        R = _decodepoint(sig[:32])
        A = _decodepoint(pub)
        S = int.from_bytes(sig[32:], 'little')
        if S >= _L:
            return False
        h = int.from_bytes(hashlib.sha512(sig[:32] + pub + msg).digest(), 'little') % _L
        return _scalarmult(_B, S) == _edwards(R, _scalarmult(A, h))
    except Exception:
        return False

def _b32e(b):
    return base64.b32encode(b).decode().rstrip('=')

def _b32d(s):
    return base64.b32decode(s + '=' * ((8 - len(s) % 8) % 8))

def machine_code():
    raw = (platform.node() + str(uuid.getnode())).encode()
    return hashlib.sha256(raw).hexdigest()[:12].upper()

def _fmt(ts):
    return datetime.fromtimestamp(ts).strftime('%Y年%m月%d日%H时%M分%S秒')

def verify_key(key):
    try:
        raw, sig_s = key.strip().upper().rsplit('-', 1)
        payload = _b32d(raw)
        sig = _b32d(sig_s)
        if not _verify(bytes.fromhex(_PUBLIC_KEY_HEX), payload, sig):
            return (False, '卡密无效', '')
        if len(payload) != 22 or payload[0] != 2:
            return (False, '卡密无效', '')
        created = int.from_bytes(payload[1:5], 'big')
        expiry = int.from_bytes(payload[5:9], 'big')
        bound = payload[9]
        machine = payload[10:16].hex().upper()
        if bound not in (0, 1):
            return (False, '卡密无效', '')
        if bound == 1 and machine != machine_code():
            return (False, '卡密与本机机器码不匹配', _fmt(created))
        if int(time.time()) > expiry:
            return (False, f'卡密已过期（{_fmt(expiry)}）', _fmt(created))
        return (True, _fmt(expiry), _fmt(created))
    except Exception:
        return (False, '卡密无效', '')

_PUBLIC_KEY_HEX = 'e07b07792f0b05a9f5b8146c138daf2b9f14ca6c0d5f5bceb1560d94a21dd940'
