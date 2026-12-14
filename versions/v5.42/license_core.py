import base64, hashlib, json, os, platform, socket, time, uuid
from pathlib import Path

def machine_code():
    raw = ""
    try:
        if os.name == "nt":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
                raw = str(winreg.QueryValueEx(k, "MachineGuid")[0])
    except Exception:
        raw = ""
    if not raw:
        raw = str(uuid.getnode()) + platform.node()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16].upper()

def _pub():
    return json.loads((Path(__file__).resolve().parent / "public_key.json").read_text(encoding="utf-8"))

def _b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def _verify(payload, sig):
    pub = _pub(); n = int(pub["n"]); e = int(pub["e"])
    k = (n.bit_length() + 7) // 8
    m = pow(int.from_bytes(sig, "big"), e, n).to_bytes(k, "big")
    digest = hashlib.sha256(payload).digest()
    prefix = bytes.fromhex("3031300d060960864801650304020105000420")
    expected_tail = prefix + digest
    if not m.startswith(b"\x00\x01") or not m.endswith(expected_tail): return False
    sep = m.find(b"\x00", 2)
    return sep > 2 and all(b == 0xFF for b in m[2:sep])

def _state_file():
    return Path(__file__).resolve().parent / "license_state.json"

def _load_state():
    try: return json.loads(_state_file().read_text(encoding="utf-8"))
    except Exception: return {}

def _save_state(st):
    _state_file().write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")

def _parse(key):
    parts = (key or "").strip().split(".")
    if len(parts) != 3 or parts[0] != "LIC1": return None
    try:
        payload = _b64d(parts[1]); sig = _b64d(parts[2])
        if not _verify(payload, sig): return None
        return json.loads(payload.decode("utf-8"))
    except Exception:
        return None

def _fmt(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))

def activate_key(key):
    data = _parse(key)
    if not data: return False, {"error": "卡密无效"}
    if data.get("machine") != machine_code(): return False, {"error": "卡密与本机机器码不匹配"}
    st = _load_state(); kid = data.get("id", "")
    if st.get("id") != kid:
        st = {"id": kid, "activated": int(time.time()), "unbind_count": 0, "unbind_month": time.strftime("%Y-%m")}
        _save_state(st)
    return check_key(key)

def check_key(key):
    data = _parse(key)
    if not data: return False, {"error": "卡密无效"}
    if data.get("machine") != machine_code(): return False, {"error": "卡密与本机机器码不匹配"}
    st = _load_state()
    if st.get("id") != data.get("id"):
        return False, {"error": "卡密未激活"}
    activated = int(st.get("activated", 0)); days = int(data.get("days", 0))
    deduct = int(st.get("unbind_count", 0)) * 3600
    expires = activated + days * 86400 - deduct
    if time.time() > expires: return False, {"error": "卡密已过期"}
    return True, {"created": _fmt(int(data.get("issued", activated))), "activated": _fmt(activated), "expires": _fmt(expires), "unbind_count": int(st.get("unbind_count", 0))}

def unbind_key(key):
    data = _parse(key)
    if not data: return False, {"error": "卡密无效"}
    st = _load_state(); month = time.strftime("%Y-%m")
    if st.get("unbind_month") != month: st["unbind_count"] = 0; st["unbind_month"] = month
    if int(st.get("unbind_count", 0)) >= 10: return False, {"error": "本月解绑次数已达上限"}
    code = hashlib.sha256((str(data.get("id", "")) + machine_code() + str(int(time.time()))).encode()).hexdigest()[:12].upper()
    st["unbind_count"] = int(st.get("unbind_count", 0)) + 1
    st["id"] = ""; st["activated"] = 0
    _save_state(st)
    return True, {"unbind_count": st["unbind_count"], "unbind_code": code}
