import hashlib, json, os, platform, time, urllib.request, urllib.error, uuid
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

def _servers():
    try:
        cfg = json.loads((Path(__file__).resolve().parent / "cloud_config.json").read_text(encoding="utf-8"))
        out = []
        for v in [cfg.get("server", "")] + list(cfg.get("backup_servers", []) or []):
            v = str(v).strip().rstrip("/")
            if v and v not in out: out.append(v)
        return out
    except Exception:
        return []

def _post(path, payload):
    servers = _servers()
    if not servers: return {"ok": False, "error": "未配置云验证地址"}
    data = json.dumps(payload).encode("utf-8")
    last = {"ok": False, "error": "连接不上云验证服务器，请检查网络"}
    for server in servers:
        req = urllib.request.Request(server + path, data=data, headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                out = json.loads(r.read().decode("utf-8"))
                # 双服过渡：主服说卡密无效时试备用服（老卡可能还在旧服）
                if not out.get("ok") and out.get("error") == "卡密无效" and server != servers[-1]:
                    last = out; continue
                return out
        except urllib.error.HTTPError as e:
            try: return json.loads(e.read().decode("utf-8"))
            except Exception: last = {"ok": False, "error": f"云验证服务器返回错误（状态码 {e.code}）"}
        except Exception:
            continue
    return last

def _call(path, key):
    out = _post(path, {"key": key, "machine": machine_code()})
    if out.get("ok"): return True, out
    return False, {"error": out.get("error", "验证失败")}

def activate_key(key):
    return _call("/activate", key)

def check_key(key):
    return _call("/check", key)

def unbind_key(key):
    return _call("/unbind", key)
