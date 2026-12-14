import hashlib, json, os, platform, urllib.request, urllib.error, uuid
from pathlib import Path

def machine_code():
    raw = (platform.node() + str(uuid.getnode())).encode()
    return hashlib.sha256(raw).hexdigest()[:12].upper()

def server_url():
    env = os.environ.get("LICENSE_SERVER_URL", "").strip()
    if env: return env.rstrip("/")
    try:
        cfg = json.loads((Path(__file__).resolve().parent / "license_config.json").read_text(encoding="utf-8"))
        return str(cfg.get("server_url", "http://127.0.0.1:8787")).rstrip("/")
    except Exception:
        return "http://127.0.0.1:8787"

def _post(path, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(server_url() + path, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            out = json.loads(r.read().decode("utf-8"))
    except Exception:
        return (False, "连接不上授权服务器，请检查网络和服务器地址")
    if out.get("ok"): return (True, out)
    return (False, out.get("error") or "卡密验证失败")

def activate_key(key, machine=None):
    return _post("/activate", {"key": (key or "").strip(), "machine": machine or machine_code()})

def check_key(key, machine=None):
    return _post("/check", {"key": (key or "").strip(), "machine": machine or machine_code()})

def unbind_key(key, machine=None):
    return _post("/unbind", {"key": (key or "").strip(), "machine": machine or machine_code()})
