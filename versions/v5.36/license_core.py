
import hashlib, hmac, base64, time, uuid, platform
from datetime import datetime, timedelta
_P = ["34bc2ad7", "46996181", "348c770f", "eec2c560"]
def _key(): return "".join(_P).encode()
def machine_code():
    raw = (platform.node() + str(uuid.getnode())).encode()
    return hashlib.sha256(raw).hexdigest()[:12].upper()
def make_key(days, machine="ANY"):
    exp = (datetime.now() + timedelta(days=int(days))).strftime("%Y%m%d")
    rnd = hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:6].upper()
    payload = f"{exp}|{machine}|{rnd}"
    sig = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:16].upper()
    raw = base64.b32encode(payload.encode()).decode().rstrip("=")
    return f"{raw}-{sig}"
def verify_key(key):
    try:
        raw, sig = key.strip().split("-", 1)
        pad = "=" * ((8 - len(raw) % 8) % 8)
        payload = base64.b32decode(raw + pad).decode()
        good = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:16].upper()
        if not hmac.compare_digest(sig.upper(), good): return (False, "卡密无效")
        exp, machine, rnd = payload.split("|")
        if machine != "ANY" and machine != machine_code(): return (False, "卡密与本机不匹配")
        expd = datetime.strptime(exp, "%Y%m%d")
        if datetime.now() > expd + timedelta(days=1): return (False, f"卡密已到期（{expd.strftime('%Y-%m-%d')}）")
        return (True, expd.strftime("%Y-%m-%d"))
    except Exception:
        return (False, "卡密格式不对")
