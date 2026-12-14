# 更新检测：启动时异步拉取仓库里的 update.json 清单，有新版弹窗提示。
# 纯标准库实现，不依赖 Qt，方便单独测试；界面弹窗在 gui.py 里。
import json
import os
import re
import time
import urllib.request
from pathlib import Path

from version import APP_VERSION

# 清单地址多路兜底（国内 GitHub 直连不稳），依次尝试，任一成功即用。
# 可用环境变量 HUNJIAN_UPDATE_URLS（逗号分隔）整体覆盖，方便测试/换源。
UPDATE_URLS = [
    "https://raw.githubusercontent.com/shuting52/hunjian/main/update.json",
    "https://cdn.jsdelivr.net/gh/shuting52/hunjian@main/update.json",
    "https://ghproxy.net/https://raw.githubusercontent.com/shuting52/hunjian/main/update.json",
]

TIMEOUT = 3  # 每路超时秒数；全部失败静默跳过，绝不阻塞启动


def _urls():
    env = os.environ.get("HUNJIAN_UPDATE_URLS", "").strip()
    if env:
        return [u.strip() for u in env.split(",") if u.strip()]
    return list(UPDATE_URLS)


def parse_version(v):
    """'5.75c' -> (5, 75)，'v5.100' -> (5, 100)；忽略字母后缀。"""
    parts = []
    for seg in str(v or "").strip().lstrip("vV").split("."):
        m = re.match(r"\d+", seg)
        parts.append(int(m.group()) if m else 0)
    return tuple(parts) if parts else (0,)


def compare_version(a, b):
    """a<b 返回 -1，相等 0，a>b 返回 1。数字段比较：5.75 < 5.76 < 5.100。"""
    pa, pb = parse_version(a), parse_version(b)
    n = max(len(pa), len(pb))
    pa += (0,) * (n - len(pa))
    pb += (0,) * (n - len(pb))
    return (pa > pb) - (pa < pb)


def fetch_manifest(urls=None, timeout=TIMEOUT):
    """依次尝试各地址拉清单，成功返回 dict，全部失败返回 None。"""
    for url in (urls if urls is not None else _urls()):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": f"hunjian/{APP_VERSION} update-check"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("latest_version"):
                return data
        except Exception:
            continue
    return None


def evaluate(manifest, current=APP_VERSION):
    """判断是否有新版、是否强制更新。manifest 为 None 时返回 None。"""
    if not manifest:
        return None
    latest = str(manifest.get("latest_version", "")).strip()
    if not latest:
        return None
    has_update = compare_version(latest, current) > 0
    min_supported = str(manifest.get("min_supported_version", "")).strip()
    force = bool(manifest.get("force_update")) or (
        bool(min_supported) and compare_version(current, min_supported) < 0)
    download_urls = manifest.get("download_urls") or []
    if isinstance(download_urls, str):
        download_urls = [download_urls]
    download_urls = [str(u).strip() for u in download_urls if str(u).strip()]
    single = str(manifest.get("download_url", "")).strip()
    if single and single not in download_urls:
        download_urls.append(single)
    # Gitee 分片源（国内直链，单附件上限 100MB 故切分）：优先于整包多源。
    parts = []
    for p in manifest.get("parts") or []:
        if not isinstance(p, dict):
            continue
        url = str(p.get("url", "")).strip()
        try:
            size = int(p.get("size") or 0)
        except Exception:
            size = 0
        if url and size > 0:
            parts.append({"url": url, "size": size})
    sha256 = str(manifest.get("sha256", "")).strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        sha256 = ""
    try:
        total_size = int(manifest.get("total_size") or 0)
    except Exception:
        total_size = 0
    if total_size <= 0 and parts:
        total_size = sum(p["size"] for p in parts)
    changelog = manifest.get("changelog") or []
    if isinstance(changelog, str):
        changelog = [changelog]
    return {
        "has_update": has_update,
        "force": bool(force and has_update),
        "current_version": current,
        "latest_version": latest,
        "download_url": download_urls[0] if download_urls else "",
        "download_urls": download_urls,
        "parts": parts,
        "sha256": sha256,
        "total_size": total_size,
        "changelog": [str(x) for x in changelog],
    }


def _state_file():
    return Path(__file__).resolve().parent / "update_state.json"


def prompted_today(version, state_path=None):
    """同一版本今天是否已提示过（强制更新不走这个判断）。"""
    try:
        st = json.loads(Path(state_path or _state_file()).read_text(encoding="utf-8"))
    except Exception:
        return False
    return (st.get("version") == version
            and st.get("date") == time.strftime("%Y-%m-%d"))


def mark_prompted(version, state_path=None):
    try:
        Path(state_path or _state_file()).write_text(
            json.dumps({"version": version, "date": time.strftime("%Y-%m-%d")},
                       ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def check(current=APP_VERSION, urls=None, timeout=TIMEOUT):
    """一站式检测：返回 evaluate 结果；网络全失败/清单坏返回 None。"""
    return evaluate(fetch_manifest(urls=urls, timeout=timeout), current=current)
