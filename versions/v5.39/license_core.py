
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
    created = datetime.now().strftime("%Y%m%d%H%M%S")
    payload = f"{exp}|{machine}|{rnd}|{created}"
    sig = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:16].upper()
    raw = base64.b32encode(payload.encode()).decode().rstrip("=")
    return f"{raw}-{sig}"
def verify_key(key):
    try:
        raw, sig = key.strip().split("-", 1)
        pad = "=" * ((8 - len(raw) % 8) % 8)
        payload = base64.b32decode(raw + pad).decode()
        good = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:16].upper()
        if not hmac.compare_digest(sig.upper(), good): return (False, "卡密无效", "")
        parts = payload.split("|"); exp, machine, rnd = parts[0], parts[1], parts[2]
        created = parts[3] if len(parts) > 3 else ""
        if machine != "ANY" and machine != machine_code(): return (False, "卡密与本机不匹配", "")
        expd = datetime.strptime(exp, "%Y%m%d")
        if datetime.now() > expd + timedelta(days=1): return (False, f"卡密已到期（{expd.strftime('%Y-%m-%d')}）")
        cs = ""
        if created:
            try: cs = datetime.strptime(created, "%Y%m%d%H%M%S").strftime("%Y年%m月%d日%H时%M分%S秒")
            except Exception: cs = ""
        return (True, expd.strftime("%Y-%m-%d"), cs)
    except Exception:
        return (False, "卡密格式不对", "")

def unbind_code(key):
    return hmac.new(_key(), ("UNBIND|" + key.strip()).encode(), hashlib.sha256).hexdigest()[:12].upper()

def verify_unbind(key, code):
    return hmac.compare_digest(unbind_code(key), (code or "").strip().upper())

def key_expiry(key):
    try:
        raw = key.strip().split("-")[0]
        payload = base64.b32decode(raw + "=" * ((8 - len(raw) % 8) % 8)).decode()
        return payload.split("|")[0]
    except Exception:
        return ""

def make_key_until(exp_yyyymmdd, machine="ANY"):
    rnd = hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:8].upper()
    created = datetime.now().strftime("%Y%m%d%H%M%S")
    payload = f"{exp_yyyymmdd}|{machine}|{rnd}|{created}"
    sig = hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:16].upper()
    raw = base64.b32encode(payload.encode()).decode().rstrip("=")
    return raw + "-" + sig
