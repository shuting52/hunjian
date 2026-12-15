#!/usr/bin/env python3
import hashlib, json, math, os, random, re, shutil, subprocess, sys, threading, time, urllib.parse, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ai-batch-editor-cache"; OUT = BASE / "outputs"; TMP = BASE / "tmp"; IMPORTS = BASE / "imports"
for d in (CACHE, OUT, TMP, IMPORTS): d.mkdir(parents=True, exist_ok=True)
FONT_CANDIDATES = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/msyhbd.ttc", "/System/Library/Fonts/PingFang.ttc"]
FONT_CANDIDATES += ["C:/Windows/Fonts/simsun.ttc", "C:/Windows/Fonts/Deng.ttf", "C:/Windows/Fonts/msyhbd.ttc"]
FONT = next((f for f in FONT_CANDIDATES if Path(f).exists()), "")
def _font_arg():
    # 字体文件不存在时不传fontfile（让ffmpeg用默认字体），传不存在的路径会让整条渲染失败
    return f"fontfile='{_esc(FONT)}':" if FONT and Path(FONT).exists() else ""
def _uniq(prefix, suffix=""):
    return f"{prefix}_{int(time.time()*1000)}_{uuid.uuid4().hex[:8]}{suffix}"
def _esc(p): return p.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
def _is_image(path):
    return Path(str(path)).suffix.lower() in IMAGE_EXTS
RATIOS = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (1080, 1080), "4:5": (864, 1080), "4:3": (1080, 810), "3:4": (810, 1080)}
QUALITY = {"high": ("18", "medium"), "standard": ("23", "veryfast"), "fast": ("28", "veryfast"), "small": ("30", "medium"), "medium": ("23", "veryfast")}

_NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_SI = None
if sys.platform.startswith("win"):
    _SI = subprocess.STARTUPINFO(); _SI.dwFlags |= subprocess.STARTF_USESHOWWINDOW; _SI.wShowWindow = subprocess.SW_HIDE
class StoppedError(BaseException): pass
_STOP = threading.Event(); _PROCS = set(); _PLOCK = threading.Lock()
def request_stop():
    _STOP.set()
    with _PLOCK: procs = list(_PROCS)
    for p in procs:
        try: p.terminate()
        except Exception: pass
def clear_stop(): _STOP.clear()
def check_stop():
    if _STOP.is_set(): raise StoppedError("已停止")
def _cpu_count():
    try: return max(1, len(os.sched_getaffinity(0)))
    except Exception: return max(1, os.cpu_count() or 1)
def _adaptive_threads():
    return max(1, min(8, _cpu_count()))
def _ffmpeg_bin():
    if os.name == "nt":
        cand = BASE / "ffmpeg" / "bin" / "ffmpeg.exe"
        if cand.exists(): return str(cand)
        return "ffmpeg"
    cand = BASE / "ffmpeg" / "bin" / "ffmpeg"
    if cand.exists() and os.access(cand, os.X_OK): return str(cand)
    return "ffmpeg"
def _ffprobe_bin():
    if os.name == "nt":
        cand = BASE / "ffmpeg" / "bin" / "ffprobe.exe"
        if cand.exists(): return str(cand)
        return "ffprobe"
    cand = BASE / "ffmpeg" / "bin" / "ffprobe"
    if cand.exists() and os.access(cand, os.X_OK): return str(cand)
    return "ffprobe"
def run(cmd, timeout=None):
    check_stop()
    cmd = list(cmd)
    if cmd and cmd[0] == "ffmpeg":
        cmd[0] = _ffmpeg_bin()
        if "-nostdin" not in cmd: cmd.insert(1, "-nostdin")  # 防ffmpeg等stdin输入假死
    elif cmd and cmd[0] == "ffprobe": cmd[0] = _ffprobe_bin()
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=_NW, startupinfo=_SI)
    except FileNotFoundError:
        raise RuntimeError(f"找不到程序：{cmd[0] if cmd else ''}，请确认 ffmpeg 已随软件一起安装")
    with _PLOCK: _PROCS.add(p)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        try: p.communicate(timeout=10)
        except Exception: pass
        raise RuntimeError(f"命令超时（>{timeout}秒）已终止：{Path(str(cmd[0])).name if cmd else ''}")
    finally:
        with _PLOCK: _PROCS.discard(p)
    check_stop()
    if p.returncode != 0:
        raise RuntimeError((err or out or f"命令失败，退出码{p.returncode}")[-3000:])
    return out

_PROBE_CACHE = {}
def probe(path):
    try:
        _ck = (str(path), Path(path).stat().st_mtime, Path(path).stat().st_size)
        if _ck in _PROBE_CACHE: return dict(_PROBE_CACHE[_ck])
    except Exception: _ck = None
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration,bit_rate:stream=codec_type,width,height,r_frame_rate,avg_frame_rate,duration:stream_tags=rotate:stream_side_data=rotation", "-of", "json", str(path)], timeout=120)
    data = json.loads(out)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    fps = 30.0
    for _rk in ("avg_frame_rate", "r_frame_rate"):
        try:
            n, d = str(v.get(_rk) or "0/1").split("/"); _f = float(n) / float(d or 1)
            if _f > 0: fps = _f; break
        except Exception: pass
    _rot = 0
    try: _rot = int(float((v.get("tags") or {}).get("rotate") or 0))
    except Exception: pass
    if not _rot:
        for _sd in (v.get("side_data_list") or []):
            try:
                if _sd.get("rotation") is not None: _rot = int(float(_sd["rotation"])); break
            except Exception: pass
    _w, _h = int(v.get("width") or 0), int(v.get("height") or 0)
    if abs(_rot) % 180 == 90: _w, _h = _h, _w  # 竖拍旋转视频：宽高按显示方向
    _dur = float(data.get("format", {}).get("duration") or 0) or float(v.get("duration") or 0)
    _res = {"path": str(path), "name": Path(path).name, "duration": _dur, "width": _w, "height": _h, "fps": round(fps, 3), "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])), "bit_rate": int(float(data.get("format", {}).get("bit_rate") or 0)), "rotation": _rot}
    if _ck: _PROBE_CACHE[_ck] = dict(_res)
    return _res

def numeric_key(p):
    nums = "".join(re.findall(r"\d+", Path(p).stem))
    return (int(nums) if nums else 10**18, str(p).lower())

def resolve_folder(folder):
    raw = str(folder or "").strip().strip('"').strip("'")
    if not raw: raise ValueError("先填素材文件夹路径，例如 C:\\Users\\你的名字\\Desktop\\素材")
    root = Path(raw).expanduser()
    if root.is_file(): root = root.parent
    if root.exists(): return root
    name = Path(raw).name
    bases = [Path.home(), Path.home() / "Desktop", Path.home() / "Downloads", Path.home() / "Documents", BASE.parent]
    for base in bases:
        cand = base / name
        if cand.is_dir(): return cand
        if base.exists():
            try:
                for hit in base.rglob(name):
                    if hit.is_dir(): return hit
            except (PermissionError, OSError):
                pass
    raise FileNotFoundError(f"没找到这个文件夹：{raw}。请填完整路径，例如 C:\\Users\\你的名字\\Desktop\\素材")

def scan(folder, recursive=True):
    root = resolve_folder(folder)
    files = [p for p in (root.rglob("*") if recursive else root.iterdir()) if p.is_file() and p.suffix.lower() in VIDEO_EXT]
    if not files: raise ValueError(f"这个文件夹里没找到视频：{root}。支持 mp4、mov、mkv、webm、avi、m4v")
    files = sorted(files, key=lambda p: (numeric_key(p.parent.name), numeric_key(p.name)))[:300]
    items = []
    for p in files:
        try:
            info = probe(p); info["category"] = p.parent.name if p.parent != root else "根目录"; items.append(info)
        except Exception as e: items.append({"path": str(p), "name": p.name, "category": p.parent.name, "error": str(e)[:200]})
    return items

_PS_OWNER = (
    "Add-Type -AssemblyName System.Windows.Forms;"
    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
    "Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public class Win32{[DllImport(\"user32.dll\")]public static extern bool SetForegroundWindow(IntPtr h);}';"
    "$f=New-Object System.Windows.Forms.Form;"
    "$f.TopMost=$true;$f.ShowInTaskbar=$false;$f.Width=2;$f.Height=2;$f.Opacity=0;$f.StartPosition='CenterScreen';"
    "$f.Show();$f.BringToFront();$f.Activate();[Win32]::SetForegroundWindow($f.Handle);[System.Windows.Forms.Application]::DoEvents();"
)
_FOLDER_SCRIPT = _PS_OWNER + (
    "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
    "$d.Description='选择素材文件夹';$d.ShowNewFolderButton=$false;"
    "$r=$d.ShowDialog($f);"
    "if($r -eq 'OK'){[Console]::WriteLine($d.SelectedPath)};"
    "$f.Close()"
)
_FILE_FILTERS = {
    "srt": "字幕文件 (*.srt;*.vtt;*.ass)|*.srt;*.vtt;*.ass|所有文件 (*.*)|*.*",
    "image": "图片 (*.jpg;*.jpeg;*.png;*.webp;*.gif)|*.jpg;*.jpeg;*.png;*.webp;*.gif|所有文件 (*.*)|*.*",
    "all": "所有文件 (*.*)|*.*",
}

def _ps_dialog(script):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    p = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", script],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600, creationflags=flags, startupinfo=_SI,
    )
    return p.stdout.decode("utf-8", "replace").strip()

def pick_folder_native():
    if os.name != "nt":
        raise RuntimeError("本机文件夹窗口只在 Windows 上可用")
    out = _ps_dialog(_FOLDER_SCRIPT)
    if not out:
        return {"cancelled": True}
    return {"folder": out.splitlines()[-1].strip()}

def pick_file_native(kind="all"):
    if os.name != "nt":
        raise RuntimeError("本机选文件窗口只在 Windows 上可用")
    flt = _FILE_FILTERS.get(kind, _FILE_FILTERS["all"]).replace("'", "''")
    script = _PS_OWNER + (
        "$d=New-Object System.Windows.Forms.OpenFileDialog;"
        f"$d.Filter='{flt}';$d.Multiselect=$false;"
        "$r=$d.ShowDialog($f);"
        "if($r -eq 'OK'){[Console]::WriteLine($d.FileName)};"
        "$f.Close()"
    )
    out = _ps_dialog(script)
    if not out:
        return {"cancelled": True}
    return {"file": out.splitlines()[-1].strip()}

def thumb(path, t):
    try: _st = Path(path).stat(); _sig = f"{_st.st_mtime}|{_st.st_size}"
    except Exception: _sig = ""
    key = hashlib.sha1(f"{path}|{_sig}|{max(0.0, float(t or 0)):.2f}".encode()).hexdigest()
    out = CACHE / f"{key}.jpg"
    if not out.exists() or out.stat().st_size == 0:
        _tmp = CACHE / _uniq("thumb", ".jpg")
        run(["ffmpeg", "-y", "-ss", str(max(0.0, float(t or 0))), "-i", str(path), "-frames:v", "1", "-vf", "scale=240:-2", "-q:v", "4", str(_tmp)], timeout=60)
        if _tmp.exists(): _tmp.replace(out)
    return out

def ratio_filter(ratio):
    if ratio not in RATIOS: return "fps=30,setsar=1,format=yuv420p"
    w, h = RATIOS[ratio]
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,setsar=1,format=yuv420p"

def subtitle_filter(text, opts=None, dur=None):
    """烧录字幕drawtext片段（带前导逗号）。长句按时长分块轮显，不截断、不溢出；
    无时长时自动换行。路径必须转义：Windows盘符冒号不转义ffmpeg直接解析失败。"""
    text = str(text or "").strip()
    if not text: return ""
    opts = opts or {}
    try: size = int(float(opts.get("subsize") or 46))
    except Exception: size = 46
    size = max(12, min(120, size))
    color = str(opts.get("subcolor") or "#ffffff").strip().lstrip("#")
    color = "0x" + color if re.fullmatch(r"[0-9a-fA-F]{6}", color) else "white"
    try: border = int(float(opts.get("subborder") or 3))
    except Exception: border = 3
    border = max(0, min(12, border))
    pos = opts.get("subpos") or "bottom"
    x = "40" if pos == "left" else "(w-text_w)/2"
    y = "(h-text_h)/2" if pos == "center" else ("40" if pos == "top" else "h-text_h-40")
    clean = " ".join(text.split()) if re.search(r"[A-Za-z] [A-Za-z]", text) else re.sub(r"\s+", "", text)
    chunks = [(clean, None, None)]
    if dur and float(dur) > 0 and len(clean) > 16:
        n = max(2, math.ceil(len(clean) / 14))
        per = math.ceil(len(clean) / n)
        chunks = [(clean[i*per:(i+1)*per], float(dur) * i / n, float(dur) * (i + 1) / n)
                  for i in range(n) if clean[i*per:(i+1)*per]]
    elif len(clean) > 16:
        chunks = [("\n".join(clean[i:i+16] for i in range(0, len(clean), 16)), None, None)]
    out = ""
    for part, cs, ce in chunks:
        tf = TMP / _uniq("sub", ".txt"); tf.write_text(part, encoding="utf-8")
        en = f":enable='between(t\\,{cs:.2f}\\,{ce:.2f})'" if cs is not None else ""
        out += (f",drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:"
                f"fontsize={size}:fontcolor={color}:borderw={border}:bordercolor=black:x={x}:y={y}{en}")
    return out

def export_segment(path, start, end, opts, out):
    opts = opts or {}
    start = max(0.0, float(start or 0)); end = max(start + 0.2, float(end or 0))
    info = probe(path); dur = max(0.2, end - start); freeze = max(0.0, float(opts.get("freeze") or 0)); fade = max(0.0, float(opts.get("fade") or 0))
    total = dur + freeze
    fill = opts.get("fill", "crop")
    if fill in ("pad", "color") and opts.get("ratio") in RATIOS:
        w, h = RATIOS[opts["ratio"]]; color = opts.get("fill_color") or "black"; vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:{color},fps=30,setsar=1,format=yuv420p"
    elif fill == "blur" and opts.get("ratio") in RATIOS:
        w, h = RATIOS[opts["ratio"]]; blur = int(float(opts.get("blur") or 20)); vf = f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur={blur}[bg];[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30,setsar=1,format=yuv420p[vout]"
    else:
        vf = ratio_filter(opts.get("ratio", "9:16"))
        if opts.get("out_w") and opts.get("out_h"):
            _w, _h = max(2, int(opts["out_w"]) // 2 * 2), max(2, int(opts["out_h"]) // 2 * 2); vf = f"scale={_w}:{_h}:force_original_aspect_ratio=increase,crop={_w}:{_h},fps=30,setsar=1,format=yuv420p"
    _extra = ""
    if True:
        fm = opts.get("flip") or "none"
        do_flip = fm == "flip" or (fm == "random" and (hash((str(path), round(start, 1))) % 2 == 0)) or (fm == "interval" and int(opts.get("flip_index") or 0) % 2 == 1)
        if do_flip: _extra += ",hflip"
        cp = opts.get("color_preset") or "none"
        if cp in COLOR_PRESETS: _extra += "," + COLOR_PRESETS[cp]
        elif cp == "vivid": _extra += ",eq=saturation=1.35:contrast=1.08"
        elif cp == "warm": _extra += ",colorbalance=rs=.12:gs=.04:bs=-.12,eq=saturation=1.1"
        elif cp == "cool": _extra += ",colorbalance=rs=-.1:bs=.12,eq=saturation=1.05"
        elif cp == "bw": _extra += ",hue=s=0"
        elif cp == "soft": _extra += ",eq=brightness=.03:contrast=.95:saturation=.9"
        _extra += subtitle_filter(opts.get("subtitle", ""), opts, dur=total)
        if freeze > 0: _extra += f",tpad=stop_mode=clone:stop_duration={freeze}"
        if fade > 0: _extra += f",fade=t=in:st=0:d={fade},fade=t=out:st={max(0,total-fade):.3f}:d={fade}"
    if "[vout]" in vf:
        # blur填充是filter_complex图：附加效果接在[vout]之后再输出（旧版整段丢字幕/翻转/定格）
        if _extra: vf = vf.replace("[vout]", "[vbase]") + f";[vbase]{_extra.lstrip(chr(44))}[vout]"
    else:
        vf += _extra
    crf, preset = QUALITY.get(opts.get("quality", "standard"), QUALITY["standard"])
    if opts.get("clarity_mode") == "dynamic" and str(opts.get("crf", "")).strip() != "": crf = str(max(0, min(51, int(float(opts["crf"])))))
    cmd = ["ffmpeg", "-y"] + (["-loop", "1", "-framerate", "30", "-t", f"{total:.3f}", "-i", str(path)] if _is_image(path) else ["-ss", str(start), "-to", str(end), "-i", str(path)])
    if not info["has_audio"]:
        cmd += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    if "[vout]" in vf:
        cmd += ["-filter_complex", vf, "-map", "[vout]"]
        if info["has_audio"]: cmd += ["-map", "0:a:0", "-af", f"apad=whole_dur={total:.3f},atrim=0:{total:.3f},afade=t=in:st=0:d=0.03,afade=t=out:st={max(0,total-0.03):.3f}:d=0.03,aresample=48000"]
        else: cmd += ["-map", "1:a:0"]
    elif info["has_audio"]:
        cmd += ["-map", "0:v:0", "-map", "0:a:0", "-af", f"apad=whole_dur={total:.3f},atrim=0:{total:.3f},afade=t=in:st=0:d=0.03,afade=t=out:st={max(0,total-0.03):.3f}:d=0.03,aresample=48000", "-vf", vf]
    else:
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-vf", vf]
    if opts.get("fast_mode"): preset = "ultrafast"
    cmd += ["-t", f"{total:.3f}", "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-preset", preset]
    if opts.get("clarity_mode") == "fixed": cmd += ["-b:v", f"{int(float(opts.get('bitrate_kbps') or 4000))}k"]
    else: cmd += ["-crf", crf]
    cmd += ["-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
    cmd += ["-movflags", "+faststart", str(out)]
    if opts.get("gpu") == "nvidia":
        try:
            gc = [("h264_nvenc" if x == "libx264" else ("p4" if x == preset else x)) for x in cmd]; run(gc); return out
        except Exception: pass
    run(cmd); return out

_NVENC_OK = None
def _nvenc_ok():
    global _NVENC_OK
    if _NVENC_OK is not None: return _NVENC_OK
    try:
        r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=black:s=64x64:d=0.1", "-c:v", "h264_nvenc", "-f", "null", "-"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, creationflags=_NW, startupinfo=_SI)
        _NVENC_OK = r.returncode == 0
    except Exception: _NVENC_OK = False
    return _NVENC_OK
def _use_nvenc(opts=None):
    if (opts or {}).get("gpu") == "none": return False
    return _nvenc_ok()

def export_mix_single(seq, opts, out):
    if not seq: raise ValueError("没有可合成的片段")
    opts = opts or {}
    paths = []
    for p, st, en, sub in seq:
        if p not in paths: paths.append(p)
    idx = {p: i for i, p in enumerate(paths)}
    cmd = ["ffmpeg", "-y"]
    for p in paths: cmd += (["-loop", "1", "-framerate", "30", "-i", str(p)] if _is_image(p) else ["-i", str(p)])
    _has_audio = {p: bool(probe(p).get("has_audio")) for p in paths}
    _silent_idx = {}
    for p in paths:
        if not _has_audio[p]:
            _silent_idx[p] = len(paths) + len(_silent_idx)
            cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    vf = []; af = []; durs = []
    for k, (p, st, en, sub) in enumerate(seq):
        i = idx[p]; d = max(0.2, en - st); durs.append(d)
        chain = f"[{i}:v]trim=start={st:.3f}:end={en:.3f},setpts=PTS-STARTPTS," + ratio_filter(opts.get("ratio", "9:16"))
        fm = opts.get("flip") or "none"
        if fm == "flip" or (fm == "random" and (hash((str(p), round(st, 1))) % 2 == 0)) or (fm == "interval" and k % 2 == 1): chain += ",hflip"
        cp = opts.get("color_preset") or "none"
        if cp == "vivid": chain += ",eq=saturation=1.35:contrast=1.08"
        elif cp == "warm": chain += ",colorbalance=rs=.12:gs=.04:bs=-.12,eq=saturation=1.1"
        elif cp == "cool": chain += ",colorbalance=rs=-.1:bs=.12,eq=saturation=1.05"
        elif cp == "bw": chain += ",hue=s=0"
        elif cp == "soft": chain += ",eq=brightness=.03:contrast=.95:saturation=.9"
        if sub: chain += subtitle_filter(sub, opts, dur=d)
        chain += f"[v{k}]"; vf.append(chain)
        _ln = ",dynaudnorm=f=100:g=5:p=0.9:m=20,aresample=48000" if opts.get("loudnorm") else ""
        if _has_audio[p]:
            af.append(f"[{i}:a]atrim=start={st:.3f}:end={en:.3f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.03,afade=t=out:st={max(0,d-0.03):.3f}:d=0.03,aresample=48000{_ln}[a{k}]")
        else:
            af.append(f"[{_silent_idx[p]}:a]atrim=0:{d:.3f},asetpts=PTS-STARTPTS,aresample=48000[a{k}]")
    trans = opts.get("transition") or "none"
    if trans in ("fade", "dissolve", "slideleft", "wipeleft") and len(seq) > 1 and min(durs) > 0.35:
        td = 0.3; offset = durs[0] - td
        vf.append(f"[v0][v1]xfade=transition={trans}:duration={td}:offset={offset:.3f}[vx1]"); af.append(f"[a0][a1]acrossfade=d={td}:c1=qsin:c2=qsin[ax1]")
        for k in range(2, len(seq)):
            offset += durs[k - 1] - td
            vf.append(f"[vx{k-1}][v{k}]xfade=transition={trans}:duration={td}:offset={offset:.3f}[vx{k}]"); af.append(f"[ax{k-1}][a{k}]acrossfade=d={td}:c1=qsin:c2=qsin[ax{k}]")
        vlab = f"[vx{len(seq)-1}]"; alab = f"[ax{len(seq)-1}]"
    else:
        ins = "".join(f"[v{k}][a{k}]" for k in range(len(seq)))
        vf.append(f"{ins}concat=n={len(seq)}:v=1:a=1[vc][ac]"); vlab = "[vc]"; alab = "[ac]"
    crf, preset = QUALITY.get(opts.get("quality", "standard"), QUALITY["standard"])
    preset = "veryfast"
    _fct = max(1, min(4, _cpu_count()))
    base = cmd + ["-filter_complex_threads", str(_fct), "-filter_complex", ";".join(vf + af), "-map", vlab, "-map", alab, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart"]
    if _use_nvenc(opts):
        try:
            run(base + ["-c:v", "h264_nvenc", "-profile:v", "high", "-preset", "p4", "-cq", crf, str(out)]); return out
        except Exception: pass
    run(base + ["-c:v", "libx264", "-profile:v", "high", "-preset", preset, "-crf", crf, str(out)]); return out

def concat_files(files, out, opts):
    files = [f for f in (files or []) if f]
    if not files: raise ValueError("没有可拼接的文件")
    trans = (opts or {}).get("transition") or "none"
    if trans in ("fade", "dissolve", "slideleft", "wipeleft") and len(files) > 1 and all(probe(f).get("has_audio") for f in files):
        try:
            td = 0.3; durs = [float(probe(f).get("duration") or 0) for f in files]
            cmd = ["ffmpeg", "-y"]
            for f in files: cmd += ["-i", str(f)]
            vf = []; af = []; offset = durs[0] - td
            vf.append(f"[0:v][1:v]xfade=transition={trans}:duration={td}:offset={offset:.3f}[vx1]"); af.append(f"[0:a][1:a]acrossfade=d={td}:c1=qsin:c2=qsin[ax1]")
            for i in range(2, len(files)):
                offset += durs[i-1] - td
                vf.append(f"[vx{i-1}][{i}:v]xfade=transition={trans}:duration={td}:offset={offset:.3f}[vx{i}]"); af.append(f"[ax{i-1}][{i}:a]acrossfade=d={td}:c1=qsin:c2=qsin[ax{i}]")
            last = len(files) - 1
            crf, preset = QUALITY.get(opts.get("quality", "standard"), QUALITY["standard"])
            cmd += ["-filter_complex", ";".join(vf + af), "-map", f"[vx{last}]", "-map", f"[ax{last}]", "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-crf", crf, "-preset", preset, "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
            run(cmd); return out
        except Exception: pass
    lst = TMP / _uniq("concat", ".txt")
    lst.write_text("".join("file '" + str(Path(f).resolve()).replace("'", "'\\''") + "'\n" for f in files), encoding="utf-8")
    crf, preset = QUALITY.get(opts.get("quality", "standard"), QUALITY["standard"])
    af = ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000"] if (opts or {}).get("loudnorm") else []
    if not af:
        try:
            run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(out)]); return out
        except Exception: pass
    if _use_nvenc(opts):
        try:
            run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst)] + af + ["-c:v", "h264_nvenc", "-profile:v", "high", "-pix_fmt", "yuv420p", "-preset", "p4", "-cq", crf, "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]); return out
        except Exception: pass
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst)] + af + ["-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-crf", crf, "-preset", preset, "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)])
    return out

def export_grid(items, opts):
    chosen = []
    for it in items[:16]:
        segs = it.get("segments") or [[0, min(8, probe(it["path"])["duration"] or 8)]]
        chosen.append((it["path"], float(segs[0][0]), float(segs[0][1])))
    if not chosen: raise ValueError("没有可合成的素材")
    if len(chosen) == 1: return export_segment(chosen[0][0], chosen[0][1], chosen[0][2], opts, OUT / f"grid_{int(time.time())}.mp4")
    cols = int(opts.get("grid_cols") or math.ceil(math.sqrt(len(chosen)))); cols = max(1, min(len(chosen), cols)); rows = math.ceil(len(chosen) / cols)
    W, H = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); cw, ch = max(2, W // cols // 2 * 2), max(2, H // rows // 2 * 2)
    dur = min(max(0.5, e - s) for _, s, e in chosen); dur = min(dur, 20)
    cmd = ["ffmpeg", "-y"]; filters = []
    for i, (p, s, e) in enumerate(chosen):
        cmd += ["-ss", str(s), "-t", str(dur), "-i", str(p)]
        filters.append(f"[{i}:v]scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch},fps=30,setsar=1,format=yuv420p[v{i}]")
    layout = "|".join(f"{(i%cols)*cw}_{(i//cols)*ch}" for i in range(len(chosen)))
    filters.append("".join(f"[v{i}]" for i in range(len(chosen))) + f"xstack=inputs={len(chosen)}:layout={layout}[v]")
    out = OUT / f"grid_{int(time.time())}.mp4"
    crf, preset = QUALITY.get(opts.get("quality", "standard"), QUALITY["standard"])
    audio_idx = next((i for i, (pp, _, _) in enumerate(chosen) if probe(pp)["has_audio"]), None)
    if audio_idx is None:
        cmd += ["-f", "lavfi", "-t", str(dur), "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        amap = [f"{len(chosen)}:a:0"]
    else:
        filters.append(f"[{audio_idx}:a]apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},aresample=48000[a]")
        amap = ["[a]"]
    cmd += ["-filter_complex", ";".join(filters), "-map", "[v]", "-map", amap[0], "-t", str(dur), "-c:v", "libx264", "-crf", crf, "-preset", preset, "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    run(cmd); return out

def auto_segment(info, opts, rng):
    dur = float(info.get("duration") or 0)
    if dur <= 0: return [0, 0]
    mode = opts.get("duration_mode", "manual")
    if mode == "percent": seg = dur * max(1, min(100, float(opts.get("percent") or 30))) / 100
    elif mode == "random": seg = rng.uniform(float(opts.get("dur_min") or 1.5), float(opts.get("dur_max") or 2.0))
    else: seg = min(dur, float(opts.get("fixed_duration") or dur))
    seg = max(0.2, min(dur, seg)); latest = max(0, dur - seg)
    strategy = opts.get("start_strategy", "random")
    if strategy == "zero": start = 0
    elif strategy == "front": start = rng.uniform(0, latest / 2) if latest else 0
    else: start = rng.uniform(0, latest) if latest else 0
    return [round(start, 3), round(start + seg, 3)]


def frame_stats(path):
    key = hashlib.sha1(f"smart|{path}|{Path(path).stat().st_mtime}".encode()).hexdigest()
    cache = CACHE / f"{key}.json"
    if cache.exists():
        try: return json.loads(cache.read_text(encoding="utf-8"))
        except Exception: pass
    cmd = [_ffmpeg_bin(), "-nostdin", "-v", "error", "-i", str(path), "-vf", "fps=2,scale=48:48,format=gray", "-f", "rawvideo", "-"]
    try:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900, creationflags=_NW, startupinfo=_SI)
    except Exception:
        return []
    raw = proc.stdout; size = 48 * 48; stats = []; prev = None
    for i in range(0, len(raw) - size + 1, size):
        fr = raw[i:i+size]; n = len(fr); mean = sum(fr) / n
        var = sum((x - mean) ** 2 for x in fr) / n; std = var ** 0.5
        diff = 0.0
        if prev is not None: diff = sum(abs(a - b) for a, b in zip(fr, prev)) / n
        prev = fr
        score = min(std / 45, 1.2) * 55 + min(diff / 18, 1.2) * 45
        if mean < 18 or mean > 248: score -= 60
        if std < 7: score -= 35
        if diff < 0.8: score -= 12
        stats.append({"t": round(len(stats) * 0.5, 2), "mean": round(mean, 2), "std": round(std, 2), "diff": round(diff, 2), "score": round(score, 2)})
    if stats:
        try: cache.write_text(json.dumps(stats), encoding="utf-8")
        except Exception: pass
    return stats


HOOK_WORDS = ["别买", "不要", "千万", "注意", "避坑", "后悔", "居然", "没想到", "实测", "对比", "只要", "便宜", "免费", "看完", "收藏", "问题", "解决", "效果", "真假", "别再", "等等", "揭秘", "真相", "省钱", "必看", "警告", "错误", "坑", "元", "秒杀", "限时", "最后", "重要", "提醒", "小心", "原来", "竟然", "绝了", "太值", "划算", "干货", "教程", "攻略"]

def audio_stats(path):
    key = hashlib.sha1(f"audio|{path}|{Path(path).stat().st_mtime}".encode()).hexdigest()
    cache = CACHE / f"{key}.json"
    if cache.exists():
        try: return json.loads(cache.read_text(encoding="utf-8"))
        except Exception: pass
    cmd = [_ffmpeg_bin(), "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
    try:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900, creationflags=_NW, startupinfo=_SI)
    except Exception:
        return []
    raw = proc.stdout; stats = []; step = 8000 * 2
    for i in range(0, len(raw) - step + 1, step):
        chunk = raw[i:i+step]; vals = [int.from_bytes(chunk[j:j+2], "little", signed=True) for j in range(0, len(chunk), 2)]
        rms = (sum(v * v for v in vals) / max(1, len(vals))) ** 0.5 / 32768
        stats.append({"t": round(len(stats) * 0.5, 2), "rms": round(rms, 4)})
    if stats:
        try: cache.write_text(json.dumps(stats), encoding="utf-8")
        except Exception: pass
    return stats

def sidecar_text(path, start, end):
    pp = Path(path)
    for ext in (".srt", ".txt"):
        f = pp.with_suffix(ext)
        if f.exists():
            try: txt = f.read_text(encoding="utf-8", errors="ignore")
            except Exception: return ""
            if ext == ".txt": return txt[:4000]
            out = []
            for block in txt.split("\n\n"):
                m = re.search(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", block)
                if not m: continue
                a = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000
                b = int(m.group(5)) * 3600 + int(m.group(6)) * 60 + int(m.group(7)) + int(m.group(8)) / 1000
                if b >= start and a <= end: out.append(block)
            return " ".join(out)
    return ""

def content_score(path, start, end):
    score = 0.0
    try:
        ast = audio_stats(path); seg = [a for a in ast if start <= a["t"] < end]
        head = [a for a in ast if start <= a["t"] < start + 1.0]
        if seg:
            avg = sum(a["rms"] for a in seg) / len(seg)
            score += min(avg * 400, 40)
            if head and max(a["rms"] for a in head) > 0.08: score += 25
            if head and head[0]["rms"] > 0.08: score += 15
    except Exception: pass
    txt = sidecar_text(path, start, end)
    if txt:
        cats = {
            "数字": ["90%", "3个", "三招", "第一步", "个方法", "天", "秒"],
            "反常识": ["别再", "其实", "真相", "居然", "竟然", "没想到", "反常识"],
            "提问": ["是不是", "有没有", "为什么", "？", "吗"],
            "身份": ["新手", "必看", "做电商", "宝妈", "老板", "运营"],
            "损失": ["别买", "避坑", "后悔", "白干", "智商税", "千万", "小心", "坑"],
            "对比": ["不如", "对比", "同样", "更便宜", "差距"],
            "悬念": ["秘密", "没人讲", "关键一步", "揭秘", "内幕"],
            "结果": ["先说结果", "做到", "秒变", "搞定", "效果", "实测"],
            "冲突": ["差点", "翻车", "被坑", "亏"],
            "否定": ["都说", "别信", "错了", "误区"],
            "价格": ["只要", "元", "便宜", "划算", "省钱", "免费"],
            "收藏": ["收藏", "干货", "教程", "攻略", "备用"],
        }
        hit = 0
        for ws in cats.values():
            if any(w in txt for w in ws): hit += 1
        score += hit * 18
        if re.search(r"\d", txt): score += 10
        if "你" in txt: score += 6
        for bad in ["大家好", "欢迎收看", "今天给大家介绍", "随着社会", "我是"]:
            if bad in txt: score -= 25
        head_txt = sidecar_text(path, start, min(end, start + 3))
        n = len(re.sub(r"\s", "", head_txt))
        if 12 <= n <= 40: score += 10
    return score

def cues_for(path):
    f = Path(path).with_suffix(".srt")
    if not f.exists(): return []
    try: txt = f.read_text(encoding="utf-8", errors="ignore")
    except Exception: return []
    cues = []
    for block in txt.split("\n\n"):
        m = re.search(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", block)
        if not m: continue
        a = int(m.group(1))*3600+int(m.group(2))*60+int(m.group(3))+int(m.group(4))/1000
        b = int(m.group(5))*3600+int(m.group(6))*60+int(m.group(7))+int(m.group(8))/1000
        lines = [x.strip() for x in block.splitlines() if x.strip() and "-->" not in x and not x.strip().isdigit()]
        cues.append((a, b, " ".join(lines)))
    return cues

def cue_text_for(path, start, end):
    return " ".join(t for a, b, t in cues_for(path) if b >= start and a <= end).strip()

def stage_of(text):
    t = text or ""
    if any(w in t for w in ["下单", "拍下", "链接", "库存", "囤", "多拍", "赶紧", "优惠", "划算", "价格", "什么价", "价位", "元", "限时", "收藏", "关注", "运费险"]): return 3
    if any(w in t for w in ["测试", "弯折", "扭", "实测", "演示", "对比", "看看", "打开", "插上", "试"]): return 1
    if any(w in t for w in ["不发烫", "断电", "芯片", "协议", "兼容", "快充", "颜值", "耐看", "配色", "加长", "编织", "加固", "不断裂", "不开裂", "方便", "好用", "保护", "低温", "智能"]): return 2
    return 0

def topic_of(text):
    t = text or ""
    if any(w in t for w in ["弯折", "接口", "断裂", "开裂", "扭", "对折", "加固", "编织", "耐用", "耐造", "不断"]): return 0
    if any(w in t for w in ["2米", "两米", "长度", "加长", "躺着", "坐着", "整夜", "睡前", "边充边玩", "一整夜"]): return 1
    if any(w in t for w in ["发烫", "发热", "烫手", "温控", "低温", "涓流", "断电", "过充", "保护", "满电", "芯片", "智能"]): return 2
    if any(w in t for w in ["安卓", "全协议", "协议", "兼容", "快充", "小家电", "激活", "苹果"]): return 3
    if any(w in t for w in ["颜值", "颜色", "好看", "配色", "多巴胺", "锁死", "耐看"]): return 4
    return 5

def topics_of(text):
    t = text or ""; out = set()
    if any(w in t for w in ["开裂", "断充", "接口", "弯折", "对折", "断裂", "编织", "加固", "不断", "扭"]): out.add("crack")
    if any(w in t for w in ["发烫", "发热", "烫手", "温控", "低温", "芯片", "智能"]): out.add("heat")
    if any(w in t for w in ["满电", "断电", "涓流", "过充", "整夜", "睡前", "睡觉", "电池", "一整夜", "不拔", "满分", "用了一年", "一年多"]): out.add("battery")
    if any(w in t for w in ["2米", "两米", "长度", "加长", "躺着", "坐着"]): out.add("length")
    if any(w in t for w in ["安卓", "全协议", "协议", "兼容", "快充", "小家电", "激活", "苹果", "适配"]): out.add("compat")
    if any(w in t for w in ["颜值", "颜色", "好看", "配色", "多巴胺", "锁死", "耐看", "马卡龙"]): out.add("look")
    if any(w in t for w in ["价格", "划算", "拍", "链接", "运费险", "库存", "优惠", "元"]): out.add("price")
    return out

def role_of(text):
    t = text or ""
    if stage_of(t) == 3: return "cta"
    if any(w in t for w in ["用了一年", "满分", "100", "电池健康", "实测", "测温", "不会骗你", "嘴"]): return "proof"
    sol = any(w in t for w in ["加固", "万次", "千次", "不会", "不断裂", "不发烫", "低温", "自动断", "涓流", "温控", "全协议", "适配", "加长", "2米", "两米", "智能", "保护"])
    prob = any(w in t for w in ["普通", "开裂", "断充", "用不了多久", "发烫", "发热", "伤", "担心", "过充", "裂", "智商税"])
    if prob and not sol: return "problem"
    if sol: return "solution"
    if any(w in t for w in ["睡前", "睡觉", "整夜", "边充边玩", "躺着", "坐着", "经常"]): return "scene"
    return "feature"

_PRICE_WORDS = ["价格", "什么价", "价位", "两位数", "划算", "太香了", "囤", "多拍", "链接", "库存", "下单", "拍下", "赶紧", "优惠", "元", "限时", "收藏", "关注", "运费险"]
_INCOMPLETE_END = ("的", "充", "电", "就", "才", "便", "会", "能", "可", "要", "把", "被", "在", "和", "与", "对", "向", "从", "由", "比", "像", "是", "上", "整", "这", "那", "芯片", "多巴胺", "多巴安", "线身", "线材", "接口", "插头", "外壳", "电池", "屏幕", "认证", "模式", "配色", "长度", "颜值", "切换", "监测", "识别", "保护", "管理", "控制", "调节", "保持", "实现", "支持", "激活", "适配", "兼容", "断充", "断电", "发烫", "开裂", "断裂", "弯折", "使用", "充电", "电流", "电压", "断开", "连接", "提升", "延长", "防止", "避免", "确保", "提供", "解决", "改善", "增强", "加快", "减慢", "开始", "停止", "继续", "完成", "进行", "通过", "采用", "利用", "借助", "凭借", "依靠", "自动", "实时", "持续", "叫", "看", "买", "用", "拿", "放", "给", "去", "它", "次", "什么")
def _is_price(text):
    return any(w in (text or "") for w in _PRICE_WORDS)
def _ends_incomplete(text):
    t = (text or "").strip()
    if re.search(r"[。！？!?]$", t): return False
    c = re.sub(r"\s", "", t).rstrip("，、：:；;")
    return c.endswith(_INCOMPLETE_END) or c.endswith("插上就") or c.endswith("喜欢整")
def _is_hook(text):
    t = text or ""
    if _is_price(t): return False
    if role_of(t) in ("problem", "proof"): return True
    _parts = re.split(r"[，。；、！？!?;]", t)
    _first = _parts[0]
    if _first.startswith("只要") and len(_parts) > 1:
        _first = _first + "，" + _parts[1]
    if any(w in _first for w in ["普通", "断充", "拒绝不了", "不会骗", "嘴", "用了一年", "满分", "乱", "慢", "担心", "过充", "容易断", "断的", "开裂", "断裂", "伤", "骗", "夸大", "发热充电", "充电慢", "发烫", "搞定", "智商税"]): return True
    return False

# ---- v5.72: 句子级完整度 / 价格尾 / 钩子句意去重 ----
_ASR_FIX = {"现身": "线身", "整页": "整夜", "捐流": "涓流", "起芯": "起新", "刷具": "刷剧", "刷去": "刷剧", "多八按": "多巴胺", "多巴按": "多巴胺", "多巴安": "多巴胺", "闭业": "毕业", "单屏": "单凭"}
def _norm_asr(text):
    t = text or ""
    for _a, _b in _ASR_FIX.items():
        t = t.replace(_a, _b)
    return t

_NARROW_INCOMPLETE = ("的", "就", "才", "便", "会", "能", "可", "要", "把", "被", "在", "和", "与", "对", "向", "从", "由", "比", "像", "是", "上", "整", "这", "那", "叫", "看", "买", "用", "拿", "放", "给", "去", "它", "次", "什么", "识别", "切换", "监测", "插上就", "喜欢整")
_SETUP_START = ("但", "可是", "但是", "不过", "而", "却", "还是", "而且", "所以", "因为", "只要", "无论", "就算", "如果", "特别", "趁着", "除了", "除非", "虽然", "尽管", "既然", "以免", "为了")
_CONT_START = _SETUP_START + ("还", "也", "就", "都", "不会", "不用", "边充", "快满", "充满", "线身", "习惯", "喜欢", "满电", "自动", "接口", "编织")

def _split_sentences(text):
    return [p for p in re.split(r"(?<=[。！？；;])", text or "") if p.strip()]

def _sentence_complete(s):
    t = re.sub(r"\s", "", _norm_asr(s or "")).strip()
    if len(t) < 4:
        return False
    core = t.rstrip("，。、：:；;。！？!?")
    if core.endswith(("好看", "耐看", "难看", "好用", "耐用", "值得买", "备用")):
        pass
    elif core.endswith(_NARROW_INCOMPLETE) and not core.endswith("可以用") and not re.search(r"(?<![别可于便但])是[^，。、；：]*的$", core):
        return False
    if re.search(r"(?<!快)充协议", t):
        return False
    if "试一时间" in t or "适以升" in t:
        return False
    if re.search(r"安卓安卓|你你|我我", t):
        return False
    for _w in ("协议", "安卓", "线身", "充电", "快充", "手机", "数据", "接口", "芯片", "电量", "价格", "多巴胺", "断电", "断充", "发烫", "开裂", "弯折", "对折", "编织", "智能", "认证", "毕业", "颜值", "配色", "喜欢", "习惯", "睡前", "整夜", "涓流"):
        if _w + _w in t:
            return False
    if core.endswith(("试一", "要试")) or core.endswith("这个功能") or core.endswith("这功能"):
        return False
    return True

def _text_all_complete(text):
    ss = _split_sentences(_norm_asr(text))
    return bool(ss) and all(_sentence_complete(s) for s in ss)

def _sentence_is_price(s):
    return any(w in (s or "") for w in ["价格", "什么价", "价位", "两位数", "划算", "太香了"])

_CTA_ACTION = ["点开看看", "看看", "赶紧", "多拍", "多搞", "拍几", "囤", "下单", "拍下", "趁着", "刷到"]
_SELL_WORDS = ["发烫", "发热", "烫手", "弯折", "对折", "开裂", "断裂", "接口容易断", "万次", "千次", "芯片怎么玩", "内置的芯片", "不发烫", "低温", "编织", "加固", "2米", "两米", "躺着", "坐着", "小家电", "颜值", "配色", "好看", "多巴胺", "安全认证", "毕业", "锁死", "耐用", "耐造", "满电自动断", "自动断电", "涓流", "护电池", "不拔", "整夜", "睡前", "边充边玩", "安卓", "协议", "兼容", "激活", "全系", "全协议", "实测", "演示", "对比", "打开", "插上", "温控", "加长", "加粗", "线身", "断充", "过充", "保护", "智能", "断的", "容易断", "伤电池", "随便扭", "抗弯折", "不断裂", "不开裂", "怎么玩", "值得试一试", "全都给你搞定", "足够一天", "电量", "分钟"]

def _sentence_is_selling(s):
    t = s or ""
    if _sentence_is_price(t):
        return False
    if any(w in t for w in _CTA_ACTION):
        return False
    return any(w in t for w in _SELL_WORDS)

def _sentence_is_cta(s):
    t = s or ""
    if _sentence_is_selling(t):
        return False
    return any(w in t for w in ["价格", "什么价", "价位", "两位数", "划算", "太香了", "囤", "多拍", "多搞", "拍几", "链接", "库存", "下单", "拍下", "赶紧", "优惠", "元", "限时", "收藏", "关注", "运费险", "趁着", "刷到"])

def _all_sentences_cta(text):
    ss = _split_sentences(_norm_asr(text))
    return bool(ss) and all(_sentence_is_cta(s) for s in ss)

def _complete_cta_sentence(s):
    t = s or ""
    if not _sentence_is_cta(t):
        return False
    if any(w in t for w in _SELL_WORDS):
        return False
    return any(w in t for w in _CTA_ACTION)

def _entry_price_then_selling(text):
    ss = [c for c in re.split(r"[，。！？；、]", _norm_asr(text) or "") if c.strip()]
    seen_price = False
    for s in ss:
        if _sentence_is_price(s):
            seen_price = True
        elif seen_price and not _sentence_is_cta(s):
            return True
    return False

def _hook_key(text):
    t = re.split(r"[，。；、！？!?;]", text or "")[0]
    if any(w in t for w in ["嘴", "骗"]): return "lie"
    if "充电慢" in t:
        return "slow-heat" if any(w in t for w in ["发热", "发烫"]) else "slow-try"
    if "数据线乱" in t: return "messy"
    if "智商税" in t: return "tax"
    if any(w in t for w in ["用了一年", "满分", "一年多"]): return "proof-year"
    if any(w in t for w in ["发热", "发烫"]): return "heat"
    if "接口" in t: return "crack-interface"
    if any(w in t for w in ["弯折", "对折", "开裂"]): return "crack-bend"
    if "断充" in t: return "crack-power"
    if "拒绝不了" in t: return "irresistible"
    if "搞定" in t and "分钟" in t: return "proof-fast"
    if "普通" in t: return "ordinary"
    if "颜值" in t: return "look"
    return "other:" + re.sub(r"\s", "", t)[:8]

def _hook_complete(text):
    t = _norm_asr(text or "")
    ss = _split_sentences(t)
    if not ss:
        return False
    first = ss[0]
    if not _sentence_complete(first):
        return False
    _fc = re.split(r"[，。；、！？!?;]", t)[0]
    if _fc.startswith(("而且", "但是", "可是", "不过", "所以", "因为", "如果", "虽然", "尽管", "既然", "趁着", "除了", "除非", "以免", "为了", "而", "却")):
        return False
    if re.search(r"可能会骗你\s*[，。、；:；;。！？!?]?$", re.sub(r"\s", "", first)):
        return False
    if not _is_hook(t):
        return False
    return True

_DUP_WORDS = ("协议", "安卓", "线身", "充电", "快充", "手机", "数据", "接口", "芯片", "电量", "价格", "多巴胺", "断电", "断充", "发烫", "开裂", "弯折", "对折", "编织", "智能", "认证", "毕业", "颜值", "配色", "喜欢", "习惯", "睡前", "整夜", "涓流")
def _boundary_dup(prev_tx, tx):
    """v5.72: 上一段尾词与下一段首词相同（如“激活快充”+“快充持续控温”），
    拼出来是“快充快充”式口吃。"""
    a = re.sub(r"\s", "", _norm_asr(prev_tx or "")).strip().rstrip("，。、：:；;。！？!?")
    b = re.sub(r"\s", "", _norm_asr(tx or "")).strip().lstrip("，。、：:；;。！？!?")
    for _w in _DUP_WORDS:
        if a.endswith(_w) and b.startswith(_w):
            return True
    return False

def _is_setup_fragment(text):
    """v5.72: 钩子 setup 半截（“我的嘴可能会骗你”只有前半句、没有“但…”收尾）
    不能当片段用，否则拼在钩子后面会把钩子拖成半截话。"""
    t = re.sub(r"\s", "", _norm_asr(text or "")).strip().rstrip("，。、：:；;。！？!?")
    return t.endswith("可能会骗你") or t.endswith("未必靠谱")

def _clip_text(path, a, b):
    """v5.72: 转写 [a,b] 音频片段原文（不走 asr_sentences 缓存），供边界核对用。"""
    rec = _asr_recognizer()
    if rec is None:
        return ""
    try:
        wav = TMP / ("repair_%d_%s.wav" % (os.getpid(), hashlib.sha1(("%s|%s|%s" % (path, round(a, 2), round(b, 2))).encode()).hexdigest()[:12]))
        run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-ss", str(round(a, 3)), "-to", str(round(b, 3)), "-vn", "-ar", "16000", "-ac", "1", str(wav)])
        import struct as _st, wave as _wv
        w = _wv.open(str(wav))
        n = w.getnframes(); sr = w.getframerate(); raw = w.readframes(n); w.close()
        if n <= 0:
            return ""
        samples = [v / 32768.0 for v in _st.unpack("<%dh" % n, raw)]
        s = rec.create_stream(); s.accept_waveform(sr, samples); rec.decode_stream(s)
        out = "".join(list(s.result.tokens))
        try:
            wav.unlink()
        except Exception:
            pass
        return out
    except Exception:
        return ""

def _text_match(tx, expect, n=8, thresh=0.85):
    import difflib
    a = re.sub(r"\s", "", _norm_asr(tx or ""))[:n]
    b = re.sub(r"\s", "", _norm_asr(expect or ""))[:n]
    if not a or not b:
        return False
    if a[:4] == b[:4]:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= thresh and a[:2] == b[:2]

def _repair_piece_bounds(path, a, b, text):
    """v5.72: token 时间戳会漂移（实测某价格段起点早了约 1.4 秒，音频里还含着
    上一句的尾巴）。用转写核对片段首尾：开头对不上就把起点往后挪（0.15s 步进，
    最多 +1.5s），修不好返回 None（弃用该段）；结尾伸进下一句则往回收（最多 -0.6s），
    结尾缺末字（如“值得试”缺“一试”）则往外延（最多 +0.6s）。
    返回 (new_a, new_b)。"""
    if _asr_recognizer() is None:
        return (a, b)
    if not text or b - a < 1.0:
        return (a, b)
    expect = re.sub(r"\s", "", _norm_asr(text))
    if len(expect) < 4:
        return (a, b)
    na = a
    ok = False
    for _shift in (0.0, -0.15, -0.3, 0.15, 0.3, 0.45, 0.6, 0.75, 0.9, 1.05, 1.2, 1.35, 1.5):
        _s = a + _shift
        if _s < 0 or _s >= b - 0.5:
            continue
        if _text_match(_clip_text(path, _s, min(b, _s + 2.0)), expect):
            na = _s; ok = True; break
    if not ok:
        return None
    nb = b
    _tail = expect.rstrip("，。、：:；;。！？!?")[-6:]
    _end_found = False
    for _shift in (0.0, -0.3, -0.6):
        _e = b + _shift
        if _e <= na + 0.5:
            break
        _tn = re.sub(r"\s", "", _norm_asr(_clip_text(path, max(na, _e - 1.5), _e)))
        if not _tn:
            continue
        if _tail in _tn and len(_tn[_tn.rfind(_tail) + len(_tail):]) <= 1:
            nb = _e; _end_found = True; break
    if not _end_found:
        for _shift in (0.3, 0.6):
            _e = b + _shift
            _tn = re.sub(r"\s", "", _norm_asr(_clip_text(path, max(na, _e - 1.5), _e)))
            if not _tn:
                continue
            if _tail in _tn and len(_tn[_tn.rfind(_tail) + len(_tail):]) <= 2:
                nb = _e; break
    if nb == b and (expect.rstrip("，。、：:；;。！？!?").endswith("试试") or expect.rstrip("，。、：:；;。！？!?").endswith("试一试")):
        nb = round(nb + 0.15, 3)
    if nb - na < 0.5:
        return None
    return (round(na, 3), round(nb, 3))

# ---- v5.72-round2: 词级接头核对（run11 漏检教训）----
# 根因：_repair_piece_bounds 的 +0.15s 尾延会把片尾伸进下一句（“值得试一试，”
# 的片尾伸到“内置”的“内/置”上），scene_snap 会把片首吸到落在词中的场景切点
# 上（“普通”切成“通”、“不易断”切成“易断”）。片首片尾必须落在词边界上：
# 片段文本在源音频 token 流里的起止位置即为准绳，超出的收回来、缺了的补回去，
# 补不好就弃用该段，不要硬拼。
_WORD2 = tuple(_DUP_WORDS) + ("内置", "温控", "值得", "试一", "一试", "不易",
    "容易", "不仅", "而且", "所以", "因为", "只要", "如果", "特别", "自动",
    "满电", "加固", "万次", "千次", "实时", "持续", "保护", "控制", "监测",
    "识别", "切换", "管理", "兼容", "激活", "适配", "断开", "连接", "易断",
    "易坏", "易裂", "断连", "模式", "电流", "电压", "电池", "屏幕", "外壳",
    "插头", "线材", "长度")
_FRAG_HEAD = {"内": ("置", "容"), "置": (), "芯": ("片",), "片": (),
              "智": ("能", "商"), "控": ("温", "制"), "温": ("控", "度")}
_SRC_TOKS_CACHE = {}
def _source_tokens(path):
    """源文件全量词 token [(token, ts)]，按时间排序，同一 (token, 时间戳) 去重。
    取自 asr_sentences 留下的 _SENT_TOKS（各段 token 表），未跑过转写时现跑一次。"""
    key = str(path)
    if key in _SRC_TOKS_CACHE:
        return _SRC_TOKS_CACHE[key]
    toks = []
    for (pp, _a), _tl in list(_SENT_TOKS.items()):
        if pp != key:
            continue
        toks.extend([(str(t), float(ts)) for t, ts in _tl])
    if not toks:
        try:
            info = probe(path)
            asr_sentences(path, info)
        except Exception:
            pass
        for (pp, _a), _tl in list(_SENT_TOKS.items()):
            if pp != key:
                continue
            toks.extend([(str(t), float(ts)) for t, ts in _tl])
    toks.sort(key=lambda x: x[1])
    out = []
    for tk, ts in toks:
        if out and out[-1][0] == tk and abs(out[-1][1] - ts) < 0.03:
            continue
        out.append((tk, ts))
    _SRC_TOKS_CACHE[key] = out
    return out

def _clamp_piece_to_tokens(path, st, en, text):
    """把片段 [st, en] 收/放到其文本在源 token 流里的起止位置。
    返回 (new_st, new_en, new_text)，文本随补全而变；无法核对时原样返回；
    检出切词且补不好时返回 None（弃用该段）。"""
    tx = re.sub(r"\s", "", _norm_asr(text or ""))
    content = re.sub(r"[，。！？；、:；\s]", "", tx)
    if len(content) < 2:
        return (st, en, text)
    toks = _source_tokens(path)
    if not toks:
        return (st, en, text)
    # 逐字展开 token 流（多字 token 内各字共用该 token 的时间戳），再做 ASR 同音修正；
    # 标点不参与匹配（文本侧也去标点），否则 find 永远对不上；
    # _ASR_FIX 全部是等长替换，修正后的字串与时间戳数组可按下标对齐
    _raw = []
    for tk, ts in toks:
        for ch in tk:
            if ch in "，。！？；、：: ":
                continue
            _raw.append((ch, ts))
    _norm = _norm_asr("".join(c for c, _ in _raw))
    chars = [(c, _raw[i][1]) for i, c in enumerate(_norm)]
    tstr = _norm_asr("".join(c for c, _ in chars))
    # 定位文本在 token 流里的位置：先精确找，找不到放宽到前 6 字找
    pos = tstr.find(content)
    if pos < 0 and len(content) >= 6:
        pos = tstr.find(content[:6])
    if pos < 0:
        return (st, en, text)
    # 只认落在 [st, en] 附近的匹配（1.0s 内），否则是别处同文
    if abs(chars[pos][1] - st) > 1.0:
        _near = [i for i, (c, ts) in enumerate(chars) if c == content[0] and abs(ts - st) <= 1.0]
        if not _near:
            return (st, en, text)
        pos = _near[0]
    # 文本对应 token 的起止下标
    i0 = pos
    j = pos
    matched = 0
    while j < len(chars) and matched < len(content):
        if chars[j][0] == content[matched]:
            matched += 1
            j += 1
        else:
            break
    if matched < max(2, len(content) - 2):
        return (st, en, text)
    first_ts = chars[i0][1]
    last_idx = j - 1
    while last_idx > i0 and chars[last_idx][0] in "，。！？；、：: ":
        last_idx -= 1
    last_ts = chars[last_idx][1]
    # 下一个内容 token（跳过标点）
    nxt = j
    while nxt < len(chars) and chars[nxt][0] in "，。！？；、：: ":
        nxt += 1
    nxt_ts = chars[nxt][1] if nxt < len(chars) else None
    nxt_ch = chars[nxt][0] if nxt < len(chars) else ""
    # --- 片首：必须含住第一个词；落在词中（上一 token 与首字成词且间隔 <0.5s）则往回补
    new_text = text
    head = i0
    for _ in range(3):
        if head <= 0:
            break
        prev_ch = chars[head - 1][0]
        if prev_ch in "，。！？；、：: ":
            break
        if chars[head][1] - chars[head - 1][1] > 0.5:
            break
        if (prev_ch + chars[head][0]) in _WORD2:
            head -= 1
            new_text = prev_ch + new_text
        else:
            break
    first_ts = chars[head][1]
    # --- 片尾：必须含住最后一个词；尾字与下一 token 成词且间隔 <0.5s 则往外补
    tail = last_idx
    for _ in range(3):
        if tail + 1 >= len(chars):
            break
        nch = chars[tail + 1][0]
        if nch in "，。！？；、：: ":
            break
        if chars[tail + 1][1] - chars[tail][1] > 0.5:
            break
        if (chars[tail][0] + nch) in _WORD2:
            tail += 1
            new_text = new_text + nch
        else:
            break
    last_ts = chars[tail][1]
    nxt2 = tail + 1
    while nxt2 < len(chars) and chars[nxt2][0] in "，。！？；、：: ":
        nxt2 += 1
    nxt_ts = chars[nxt2][1] if nxt2 < len(chars) else None
    # --- 收放边界到 token 跨度
    # v5.73: 片首必须留预卷（pre-roll）——ASR token 时间戳比音节真实起点滞后
    # 约 0.1–0.2s，直接从 token 时间戳起切会削掉首音节的起音（实测“不易断”的“不”
    # 被削成“无”，用户成片 v1/v5 均中招；剪辑实验：从 6.56 起切“不”已丢，
    # 6.54/6.51 起切“不”才回来，故预卷取 0.15s）。片首统一退到首 token 前
    # 0.15s，但不得吞进上一音节（不早于上一 token 起点 +0.10s），且至少比
    # 首 token 早 0.03s。st 本就早于首 token 时也一并收到同一位置（去前置空音）。
    _prev_ts = chars[head - 1][1] if head > 0 else None
    _na_target = first_ts - 0.15
    if _prev_ts is not None:
        _na_target = max(_na_target, _prev_ts + 0.10)
    _na_target = min(_na_target, first_ts - 0.03)
    na = round(max(0.0, _na_target), 3)
    nb = en
    if nxt_ts is not None and en > nxt_ts:
        nb = round(nxt_ts - 0.02, 3)
    if nb < last_ts + 0.08:
        nb = round(min(last_ts + 0.18, (nxt_ts - 0.02) if nxt_ts is not None else last_ts + 0.18), 3)
    if nb - na < 0.3:
        return None
    if nb <= na:
        return None
    return (round(na, 3), round(nb, 3), new_text)

def _frag_head(text):
    """文本是否以碎字头开头（“内”而非“内置”等）。是返回碎字，否则返回 ''。"""
    c = re.sub(r"\s", "", _norm_asr(text or "")).lstrip("，。、：:；;。！？!?")
    if not c:
        return ""
    h = c[0]
    if h in _FRAG_HEAD:
        partners = _FRAG_HEAD[h]
        if partners and len(c) > 1 and c[1] in partners:
            return ""
        return h
    return ""

def _neg_tokens_intact(prev_toks, cur_toks):
    """v5.73: token 流否定词检查——cur 里每个 易断/易坏/易裂，其前一内容字
    必须是 不/容/很/更/太（本段内，或上一段尾字，如跨段“不仅不”+“易断”）。
    只看 clamped 后的段内 token（即音频里实际会有的字），不看文本——
    文本写着“不易断”而音频被切掉“不”时，文本检查会放行，token 检查
    配合片首预卷才能拦住。缺失返回 False。"""
    _NEG = set("不容很更太")
    _PUNCT = set("，。！？；、：: ")
    def _chars(toks):
        return "".join(t for t in (toks or []) if t not in _PUNCT and str(t).strip())
    c = _chars(cur_toks)
    p = _chars(prev_toks)
    combined = (p[-1] if p else "") + c
    for m in re.finditer(r"易[断坏裂]", combined):
        if m.start() == 0 or combined[m.start() - 1] not in _NEG:
            return False
    return True


def _gate_render_seq(seq):
    """渲染前最后一道接头关。seq 为 [(path, st, en), ...]。
    ① 每段先过 _clamp_piece_to_tokens（词级边界），修不好弃该段；
    ② 同源相邻两段在源时间上重叠（前段尾巴伸进后段，如修尾 +0.15s 撞上下一段
       起点）→ 前段 en 收回后段 st；收回后前段尾词被切则弃后段；
    ③ 文本接头：上段以“值得试/得试”结尾而下段不以“一试/试”开头、
       上段以“仅”结尾而下段以“易”开头、下段以碎字头开头、
       上段尾字与下段首字相同且该字在重复集合里 → 弃下段。
    ④ token 流否定词：段内 易断/易坏/易裂 前一内容字不是 不/容/很/更/太
       （本段内或上一段尾）→ 弃该段（“无易断”式丢否定词）。
    无文本段（片头/片尾）只过 ①② 的时间项。返回新 seq。"""
    if not seq:
        return seq
    # ① 逐段词级核对
    checked = []
    for _it in seq:
        pp, st, en = _it[0], float(_it[1]), float(_it[2])
        _extra = tuple(_it[3:])
        tx = seg_text(pp, st, en)
        cl = _clamp_piece_to_tokens(pp, st, en, tx)
        if cl is None:
            continue
        na, nb, ntx = cl
        if nb - na < 0.3:
            continue
        # v5.73-fix: 边界变了就要 re-key，哪怕文本没变。clamp 的 token 对齐
        # 可把起点拉偏 1s 以上；只在文本变时才 re-key 会让 seg_text 在新
        # 边界上查不到（fallback 只认 1.2s 内），下游 _price_ok/_hook_ok
        # 就看不到这段的价格/钩子，误报 NO_PRICE。
        if ntx:
            _SEG_TEXT[(pp, round(na, 3))] = ntx
        checked.append((pp, float(na), float(nb)) + _extra)
    if not checked:
        return []
    # ④ 首段 token 流否定词（无上一段，段内必须自带否定词）
    _tok_cache = {}
    def _toks_in(path, a, b):
        if path not in _tok_cache:
            try:
                _tok_cache[path] = list(_source_tokens(path))
            except Exception:
                _tok_cache[path] = []
        return [tk for tk, ts in _tok_cache[path] if a - 0.05 <= ts < b + 0.05]
    if not _neg_tokens_intact([], _toks_in(checked[0][0], checked[0][1], checked[0][2])):
        checked = checked[1:]
        if not checked:
            return []
    # ②③④ 接头检查
    out = [checked[0]]
    for cur in checked[1:]:
        prev = out[-1]
        ptx = seg_text(prev[0], prev[1], prev[2])
        ctx = seg_text(cur[0], cur[1], cur[2])
        drop_cur = False
        # ② 同源重叠
        if cur[0] == prev[0] and prev[2] > cur[1] + 0.02:
            _trimmed = (prev[0], prev[1], float(cur[1])) + tuple(prev[3:])
            # 收回前段尾巴时，只看前段“文本”的最后一个字（不是音频里被修尾带进来的
            # 下一句字，如“值得试一试，”的尾字是“试”，不是修尾伸进来的“内/置”）；
            # 尾字保得住就收回，保不住才弃后段
            _pc = re.sub(r"[，。！？；、:；\s]", "", re.sub(r"\s", "", _norm_asr(ptx or "")))
            _last_ts = None
            if _pc:
                _ptoks = _source_tokens(prev[0])
                _cands = [ts for tk, ts in _ptoks
                          if tk == _pc[-1] and prev[1] - 0.05 <= ts < prev[2]]
                _last_ts = _cands[-1] if _cands else None
            if _last_ts is not None and cur[1] - _last_ts < 0.06:
                drop_cur = True
            else:
                out[-1] = _trimmed
                prev = _trimmed
                ptx = seg_text(prev[0], prev[1], prev[2])
        if drop_cur:
            continue
        # ④ token 流否定词（本段内或上一段尾）
        if not _neg_tokens_intact(_toks_in(prev[0], prev[1], prev[2]),
                                  _toks_in(cur[0], cur[1], cur[2])):
            continue
        # ③ 文本接头（无文本段跳过）
        if ptx and ctx:
            pc = re.sub(r"\s", "", _norm_asr(ptx)).rstrip("，。、：:；;。！？!?")
            nc = re.sub(r"\s", "", _norm_asr(ctx)).lstrip("，。、：:；;。！？!?")
            if (pc.endswith("值得试") or pc.endswith("得试")) and not (
                    nc.startswith("一试") or nc.startswith("试")):
                continue
            if pc.endswith("仅") and nc.startswith("易"):
                continue
            if _frag_head(ctx):
                continue
            if pc and nc and pc[-1] == nc[0] and pc[-1] in ("内", "置", "芯", "片", "智", "控", "温", "断", "易", "得", "值"):
                continue
        out.append(cur)
    return out

def _seq_with_cand(seq4, cand):
    """把候选段按 CTA 前插入规则放进 seq4，跑一遍 _gate_render_seq；
    候选段被 gate 弃掉（或整条被清空）返回 None，否则返回门控后的 seq4。
    供补时长循环用：只插得进接头关的段，避免“加一段、被 gate 掉一段”空转
    （run12 少素材 v4 59.6 秒即因此卡住：补的段反复被弃，8 次重试耗尽）。
    v5.73: 保持输入元组元数（3 元 seq 与 4 元 seq4 都能用）。"""
    _arity4 = bool(seq4) and len(seq4[0]) >= 4
    _new4 = (cand[0], cand[1], cand[2], "") if _arity4 else (cand[0], cand[1], cand[2])
    _ci = next((i for i, s in enumerate(seq4) if stage_of(seg_text(s[0], s[1], s[2])) == 3), None)
    if _ci is not None and stage_of(seg_text(cand[0], cand[1], cand[2])) != 3:
        _trial = seq4[:_ci] + [_new4] + seq4[_ci:]
    else:
        _trial = seq4 + [_new4]
    _g = _gate_render_seq(list(_trial))
    if not _g:
        return None
    # 候选段还在（门控可能微调了边界，用 2.5s 容差认；v5.73-fix：1.0s 太严，
    # clamp 的 token 对齐可把长段起点拉偏 1s 以上，导致明明留下了却判丢失）
    for s in _g:
        if s[0] == cand[0] and abs(s[1] - cand[1]) < 2.5 and abs(s[2] - cand[2]) < 2.5:
            return _g
    return None

_PRICE_WORDS_FINAL = ["价格", "什么价", "价位", "两位数", "划算", "太香了", "元"]
def _is_price_sent_final(s):
    """v5.73: 最终校验用的价格句判定，与审计 PRICE_WORDS_AUDIT 同词表
    （含“元”），保证校验与审计口径一致。"""
    return any(w in (s or "") for w in _PRICE_WORDS_FINAL)

def _final_check_seq(seq, by_stage, used_hook_keys=None, hi=0, pool=None):
    """v5.73 出片前最终校验（选段级 + 渲染级共用，最后一道防线）。
    查三项：① 价格句必须存在且在尾区（最后 2 段或后 40% 时长内），且价格之后
    只剩促单句；② 开头第一句必须过 _hook_complete；③ 尾句必须是完整促单。
    不过关就换段重拼（价格/促单走 _seq_with_cand 插进尾区；钩子换首段后重跑
    _gate_render_seq），不要直接出片。返回 (new_seq, problems)；
    problems 非空时调用方须大声警告（不许静默出片）。
    seq 为 [(path, st, en), ...]；by_stage 为 {0:[...],1:[...],2:[...],3:[...]}；
    pool 为全池（by_stage[3] 候选不够/全被 gate 拒时回落到池里找价格/促单段）。"""
    problems = []
    seq = list(seq or [])
    if not seq:
        return seq, ["EMPTY_SEQ"]
    by_stage = by_stage or {}

    def _dur3(x):
        return float(x[2]) - float(x[1])

    def _tx3(x):
        return seg_text(x[0], x[1], x[2]) or ""

    def _sents3(x):
        return _split_sentences(_norm_asr(_tx3(x)))

    def _seg_has_price(x):
        return any(_is_price_sent_final(_cl) for _cl in _sents3(x))

    def _seg_last_complete_cta(x):
        ss = _sents3(x)
        return bool(ss) and _complete_cta_sentence(ss[-1])

    def _price_ok(s):
        total = sum(_dur3(x) for x in s)
        first_price_i = None
        for i, x in enumerate(s):
            if _seg_has_price(x):
                first_price_i = i
                break
        if first_price_i is None:
            return False, "NO_PRICE"
        _start = sum(_dur3(x) for x in s[:first_price_i])
        in_tail = (first_price_i >= len(s) - 2) or (_start >= total * 0.6)
        if not in_tail:
            return False, "PRICE_NOT_IN_TAIL"
        for x in s[first_price_i:]:
            for _cl in _sents3(x):
                if _cl.strip() and not _sentence_is_cta(_cl):
                    return False, "PRICE_TAIL_BAD"
        return True, ""

    def _hook_ok(s):
        if not s:
            return False
        # 只看开头第一句：_hook_complete 内部 _is_hook 会整段查价格词，
        # 若把全片文本拼进来、尾部价格句会让它误判为“非钩子”。审计同理，
        # 只对第一段文本（约等于开头第一句）判钩子。
        tx = "".join(_tx3(x) for x in s)
        ss = _split_sentences(_norm_asr(tx))
        if not ss:
            return False
        return _hook_complete(ss[0])

    def _last_cta_ok(s):
        return bool(s) and _seg_last_complete_cta(s[-1])

    def _trim_to_hi(s):
        if not hi or hi <= 0:
            return s
        s = list(s)
        while sum(_dur3(x) for x in s) > hi and len(s) > 2:
            _best, _bd = None, -1.0
            for i in range(1, len(s) - 1):
                if stage_of(_tx3(s[i])) == 3:
                    continue
                if _seg_has_price(s[i]):
                    continue
                if _dur3(s[i]) > _bd:
                    _best, _bd = i, _dur3(s[i])
            if _best is None:
                break
            s = s[:_best] + s[_best + 1:]
        return s

    # ---- ② 钩子：开头第一句过 _hook_complete ----
    if not _hook_ok(seq):
        _first_tx_i = next((i for i, x in enumerate(seq) if _tx3(x).strip()), 0)
        _hk = []
        for _st in (0, 1):
            for c in by_stage.get(_st) or []:
                tx = _tx3(c)
                if _is_hook(tx) and _hook_complete(tx):
                    _hk.append(c)

        def _hk_rank(c):
            tx = _tx3(c)
            ends = bool(re.search(r"[。！？]$", re.sub(r"\s", "", _norm_asr(tx)).strip()))
            fresh = _hook_key(tx) not in (used_hook_keys or set())
            return (0 if ends else 1, 0 if fresh else 1, _dur3(c))

        _hk.sort(key=_hk_rank)
        swapped = False
        for _cand in _hk[:6]:
            _trial = _gate_render_seq(list(seq[:_first_tx_i]) + [_cand] + list(seq[_first_tx_i + 1:]))
            if not _trial:
                continue
            if not any(s[0] == _cand[0] and abs(s[1] - _cand[1]) < 0.15 for s in _trial):
                continue
            if _hook_ok(_trial):
                seq = _trim_to_hi(_trial)
                swapped = True
                break
        if not swapped:
            problems.append("HOOK_BAD")
    # ---- ①③ 价格在尾区 + 尾句完整促单（分两步先后修：价格与促单常是
    # 两个分开的段，如“关键这个价格非常划算，”+“多拍几条…”，一步只修
    # 一项、两步都走 _seq_with_cand 插进尾区） ----
    _pok, _perr = _price_ok(seq)
    if not _pok:
        _pc = [c for c in (by_stage.get(3) or []) if _seg_has_price(c)]
        _pc_cta = [c for c in _pc if _seg_last_complete_cta(c)]
        # v5.73-fix: _pc_cta 只有一个时若它插不进（与 seq 尾段同源重叠被 gate
        # 弃），必须回落到其余价格段再试，不能只试一个就报 NO_PRICE。
        # （n=1/n=2 实测：'你再看看这个价格真的太香了。'与 seq 尾段
        # '发热充电慢的…可以试试。'同源重叠，_seq_with_cand 返回 None；
        # 其余两价格段不在同源重叠区，能插进。）
        _cands = _pc_cta + [c for c in _pc if c not in _pc_cta]
        swapped = False
        for _cand in _cands[:6]:
            _trial = _seq_with_cand(list(seq), _cand)
            if not _trial:
                continue
            _pok2, _ = _price_ok(_trial)
            if _pok2:
                seq = _trim_to_hi(_trial)
                swapped = True
                break
        if not swapped and pool:
            # v5.73-fix2: by_stage[3] 里价格候选不够（实测只剩 1 个且被 gate
            # 拒）时，回落到全池找价格段再试。
            _pool_prices = [c for c in pool if _seg_has_price(c) and c not in _cands]
            for _cand in _pool_prices[:6]:
                _trial = _seq_with_cand(list(seq), _cand)
                if not _trial:
                    continue
                _pok2, _ = _price_ok(_trial)
                if _pok2:
                    seq = _trim_to_hi(_trial)
                    swapped = True
                    break
        if not swapped:
            problems.append(_perr or "NO_PRICE")
    if not _last_cta_ok(seq):
        _cands = [c for c in (by_stage.get(3) or []) if _seg_last_complete_cta(c)]
        swapped = False
        for _cand in _cands[:6]:
            _trial = _seq_with_cand(list(seq), _cand)
            if not _trial:
                continue
            _pok2, _ = _price_ok(_trial)
            if _pok2 and _last_cta_ok(_trial):
                seq = _trim_to_hi(_trial)
                swapped = True
                break
        if not swapped:
            problems.append("LAST_CTA_BAD")
    return seq, problems

_TOPIC_ORDER = ["crack", "heat", "battery", "compat", "length", "look"]
_TOPIC_RANK = {"crack": 0, "battery": 1, "heat": 2, "length": 3, "compat": 4, "look": 5, "price": 6}
def _trans_score(prev_tx, cand_tx, prev_c, cand_c, covered):
    pr, cr = role_of(prev_tx), role_of(cand_tx)
    pt, ct = topics_of(prev_tx), topics_of(cand_tx)
    shared = pt & ct
    s = 0.0
    if shared: s += 40
    if pr == "problem":
        if cr in ("solution", "proof") and shared: s += 100
        elif cr == "problem": s += 10
        else: s -= 80
    elif pr == "proof":
        if cr == "proof" and shared: s += 70
        elif cr == "solution" and shared: s += 60
        elif cr == "problem": s += 15
        else: s -= 40
    elif pr == "scene":
        if cr in ("solution", "proof") and shared: s += 90
        elif shared: s += 30
        else: s -= 50
    elif pr == "solution":
        if cr == "proof" and shared: s += 60
        elif cr == "solution" and shared: s += 25
        elif cr == "problem": s += 20
        elif cr == "feature": s += 10
        else: s -= 20
    else:
        if shared: s += 25
        elif cr == "problem": s += 15
    if prev_c and cand_c and prev_c[0] == cand_c[0] and 0 <= cand_c[1] - prev_c[2] <= 1.5: s += 35
    if ct and ct <= covered: s -= 15
    if pt and ct:
        pr_rank = min(_TOPIC_RANK.get(x, 5) for x in pt); cr_rank = min(_TOPIC_RANK.get(x, 5) for x in ct)
        s += 5 if cr_rank >= pr_rank else -10
    return s

_SEG_TEXT = {}
_SENT_TOKS = {}
_ASR_REC = None
def _asr_recognizer():
    global _ASR_REC
    if _ASR_REC is not None: return _ASR_REC
    try:
        import sherpa_onnx
        model = BASE / "asr" / "model.int8.onnx"; tokens = BASE / "asr" / "tokens.txt"
        if not model.exists(): return None
        if not tokens.exists():
            print("WARNING 语音模型文件不完整（缺tokens.txt），转写不可用", flush=True); return None
        _ASR_REC = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(model), tokens=str(tokens), num_threads=min(8, os.cpu_count() or 2), use_itn=True, language="zh")
        return _ASR_REC
    except Exception as e:
        print(f"WARNING 语音模型加载失败，转写不可用：{e}", flush=True)
        return None

def asr_sentences(path, info):
    dur = float(info.get("duration") or 0)
    if dur <= 0: return []
    key = hashlib.sha1(f"asr20|{path}|{Path(path).stat().st_mtime}".encode()).hexdigest()
    cache_file = CACHE / f"{key}.json"
    if cache_file.exists():
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for a, b, t in data.get("sents", []): _SEG_TEXT[(str(path), round(a, 3))] = t
                for k, v in (data.get("toks") or {}).items():
                    _SENT_TOKS[(str(path), float(k))] = [(tt, float(ts)) for tt, ts in v]
                return [(float(a), float(b), t) for a, b, t in data.get("sents", [])]
            for a, b, t in data: _SEG_TEXT[(str(path), round(a, 3))] = t
            return [(float(a), float(b), t) for a, b, t in data]
        except Exception: pass
    rec = _asr_recognizer()
    if rec is None: return []
    try:
        import struct as _st, wave as _wv
        wav = TMP / f"asr_{key}.wav"
        run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-vn", "-ar", "16000", "-ac", "1", str(wav)])
        w = _wv.open(str(wav)); n = w.getnframes(); sr = w.getframerate(); raw = w.readframes(n); w.close()
        samples = [v / 32768.0 for v in _st.unpack(f"<{n}h", raw)]
        s = rec.create_stream(); s.accept_waveform(sr, samples); rec.decode_stream(s)
        r = s.result; toks = list(r.tokens); tss = list(r.timestamps)
        if not toks: return []
        sents = []; sent_toks = []; cur_t = []; cur_toks = []; cur_start = None; prev_ts = None
        for tok, ts in zip(toks, tss):
            if cur_start is None: cur_start = ts
            gap = (ts - prev_ts) if prev_ts is not None else 0
            cur_len = (prev_ts - cur_start) if (cur_t and prev_ts is not None) else 0
            if cur_t and ((gap >= 0.42 and cur_len >= 2.2) or (gap >= 0.28 and cur_len >= 3.5)):
                sents.append((cur_start, prev_ts, "".join(cur_t))); sent_toks.append(cur_toks); cur_t = []; cur_toks = []; cur_start = ts
            cur_t.append(tok); cur_toks.append((tok, ts)); prev_ts = ts
            if tok in "。！？!?；;":
                sents.append((cur_start, ts, "".join(cur_t))); sent_toks.append(cur_toks); cur_t = []; cur_toks = []; cur_start = None
            elif tok in "，、" and cur_start is not None and ts - cur_start >= 3.0 and not _ends_incomplete("".join(cur_t)):
                sents.append((cur_start, ts, "".join(cur_t))); sent_toks.append(cur_toks); cur_t = []; cur_toks = []; cur_start = None
        if cur_t: sents.append((cur_start, prev_ts, "".join(cur_t))); sent_toks.append(cur_toks)
        merged = []
        for a, b, t in sents:
            t = t.strip()
            if not t: continue
            if merged and (b - a < 2.0 or len(t) <= 3):
                pa, pb, pt = merged[-1]; merged[-1] = (pa, b, pt + t)
            else: merged.append((a, b, t))
        merged2 = []
        for a, b, t in merged:
            if merged2 and (merged2[-1][1] - merged2[-1][0] < 2.5) and not re.search(r"[。！？!?]$", merged2[-1][2].strip()):
                pa, pb, pt = merged2[-1]; merged2[-1] = (pa, b, pt + t)
            else: merged2.append((a, b, t))
        merged = merged2
        cont_start = ("但", "而且", "所以", "因为", "只要", "无论", "就算", "如果", "特别是", "还", "也", "就", "都", "不会", "像", "普通", "这条", "它", "现身", "线身", "习惯", "边充")
        merged3 = []
        for a, b, t in merged:
            ts = t.strip()
            if merged3:
                pa, pb, pt = merged3[-1]; pts = pt.strip()
                incomplete_prev = pts.endswith(("，", "、", "：", ":")) or not re.search(r"[。！？!?；;]$", pts)
                frag = len(re.sub(r"\s", "", ts)) <= 8
                if (incomplete_prev and (ts.startswith(cont_start) or frag)) or (frag and not re.search(r"[。！？!?]$", ts)):
                    merged3[-1] = (pa, b, pt + t); continue
            merged3.append((a, b, t))
        merged = merged3
        back_cont = ("但", "而且", "所以", "因为", "只要", "无论", "就算", "如果", "特别是", "还", "也", "就", "都", "不会", "像", "普通", "这条", "它", "现身", "线身")
        fwd_start = ("习惯", "边充", "喜欢", "满电", "自动", "接口", "编织")
        merged4 = []; pending = None
        for a, b, t in merged:
            ts = t.strip(); clean = re.sub(r"\s", "", ts)
            if merged4 and ts.startswith(back_cont):
                pa, pb, pt = merged4[-1]; merged4[-1] = (pa, b, pt + t); continue
            if merged4 and ts.startswith(fwd_start) and re.sub(r"\s", "", merged4[-1][2]).endswith(("充", "电", "的")):
                pa, pb, pt = merged4[-1]; merged4[-1] = (pa, b, pt + t); continue
            _core = clean.rstrip("，、：:；;。！？!?")
            is_frag = len(clean) <= 8 or (ts.startswith(fwd_start) and len(clean) < 12) or clean.endswith(("，", "、", "：", ":", "；", ";")) or _ends_incomplete(ts)
            if is_frag:
                pending = (a, b, t) if pending is None else (pending[0], b, pending[2] + t); continue
            if pending is not None:
                merged4.append((pending[0], b, pending[2] + t)); pending = None
            else:
                merged4.append((a, b, t))
        if pending is not None:
            if merged4:
                pa, pb, pt = merged4[-1]; merged4[-1] = (pa, pending[1], pt + pending[2])
            else:
                merged4.append(pending)
        merged = merged4
        _m5 = []
        for a, b, t in merged:
            if _m5 and _ends_incomplete(_m5[-1][2]):
                pa, pb, pt = _m5[-1]; _m5[-1] = (pa, b, pt + t)
            else: _m5.append((a, b, t))
        merged = _m5
        _tokmap = {}
        for (oa, ob, ot), otoks in zip(sents, sent_toks):
            for (ma, mb, mt) in merged:
                if abs(oa - ma) < 0.05 or (ma - 0.05 <= oa < mb + 0.05):
                    _tokmap.setdefault(round(ma, 3), []).extend(otoks)
                    break
        cuts = []
        try: cuts = scene_cuts(path)
        except Exception: pass
        out = []
        try: sils = silence_intervals(path)
        except Exception: sils = []
        for i, (a, b, t) in enumerate(merged):
            start = max(0.0, a - 0.12)
            for ss, se in sils:
                if a - 0.6 <= se <= a: start = max(0.0, se - 0.08)
            end_cap = merged[i + 1][0] - 0.02 if i + 1 < len(merged) else min(dur, b + 0.5)
            end = min(end_cap, b + 0.45)
            for ss, se in sils:
                if b - 0.15 <= ss <= b + 0.6: end = min(end_cap, ss + 0.15); break
            end = min(end_cap, max(end, b + 0.28))
            if end - start < 0.8: end = min(dur, start + 0.8)
            out.append((round(start, 3), round(end, 3), t))
            _SENT_TOKS[(str(path), round(start, 3))] = _tokmap.get(round(a, 3), [])
        cache_file.write_text(json.dumps({"sents": out, "toks": {str(round(a, 3)): _SENT_TOKS.get((str(path), round(a, 3)), []) for a, b, t in out}}, ensure_ascii=False), encoding="utf-8")
        for a, b, t in out: _SEG_TEXT[(str(path), round(a, 3))] = t
        return out
    except Exception as e:
        print(f"WARNING 转写失败（{Path(path).name}）：{e}", flush=True)
        return []

def _sentence_split(path, a, b, t):
    """v5.72: 按完整句子切分 ASR 片段。
    只在逗号/句号处断开；断点取下一句首个 token 的起始时间（保证落在 token
    之间、不落在 token 跨度内）；每句文本与 token 流逐字校验，对不上就整段
    返回原样，不凭字符数硬切；残句直接丢弃。"""
    text = t or ""
    if not text.strip() or b - a < 0.5:
        return [(a, b, t)]
    toks = list(_SENT_TOKS.get((str(path), round(a, 3))) or [])
    raw = [p for p in re.split(r"(?<=[。！？；;])", text) if p.strip()]
    pieces = []
    for sent in raw:
        clauses = [c for c in re.split(r"(?<=[，、：:])", sent) if c.strip()]
        if len(clauses) <= 1:
            pieces.append(sent)
            continue
        cur = ""
        for i, c in enumerate(clauses):
            nxt = cur + c
            complete = _sentence_complete(nxt) or nxt.rstrip().endswith(("这个功能，", "这个功能、", "这功能，", "这功能、"))
            last_setup = c.startswith(_SETUP_START)
            has_price = _sentence_is_price(nxt)
            nxt_clause = clauses[i + 1] if i + 1 < len(clauses) else ""
            nxt_cont = bool(nxt_clause) and nxt_clause.startswith(_CONT_START)
            nxt_selling = bool(nxt_clause) and _sentence_is_selling(nxt_clause)
            if complete and not last_setup and not nxt_cont:
                pieces.append(nxt)
                cur = ""
            else:
                cur = nxt
        if cur and _sentence_complete(cur):
            pieces.append(cur)
    if not toks:
        return [(a, b, t)]
    def _ntok(s):
        return re.sub(r"[，。！？；、:；\s]", "", s)
    bounds = []
    ok_pieces = []
    idx = 0
    for p in pieces:
        n = len(_ntok(p))
        if n == 0:
            continue
        cnt = 0
        j = idx
        while j < len(toks) and cnt < n:
            cnt += len(_ntok(toks[j][0]))
            j += 1
        if cnt != n:
            return [(a, b, t)]
        st_ts = toks[idx][1]
        en_ts = toks[j][1] if j < len(toks) else float(b)
        bounds.append((st_ts, en_ts))
        ok_pieces.append(p)
        idx = j
    if not bounds:
        return [(a, b, t)]
    try:
        sils = silence_intervals(path)
    except Exception:
        sils = []
    starts = [bounds[0][0]]
    ends = []
    for _k in range(1, len(bounds)):
        _cut = bounds[_k][0]
        _snap = None
        for _ss, _se in sils:
            if _ss - 0.4 <= _cut <= _se:
                _snap = min(max(_cut, _ss), _se)
                break
        if _snap is not None:
            ends.append(round(_snap, 3)); starts.append(round(_snap, 3))
        else:
            ends.append(round(_cut, 3)); starts.append(round(_cut + 0.06, 3))
    ends.append(float(b))
    out = []
    for _k, _p in enumerate(ok_pieces):
        _st, _en = round(starts[_k], 3), round(ends[_k], 3)
        if _en - _st < 0.2:
            _st, _en = round(bounds[_k][0], 3), round(bounds[_k][1], 3)
        out.append((_st, _en, _p))
        _SEG_TEXT[(str(path), round(_st, 3))] = _p
    return out or [(a, b, t)]


def seg_text(path, start, end):
    exact = _SEG_TEXT.get((str(path), round(start, 3)), "")
    if exact: return exact
    # 修/吸过的边界与原键差几十分之一秒：按“起点最接近”找（不是按重叠长度——
    # 两段重叠长度相同时会错认成上一段，如 7.9 查到“时不时断充。”）。
    best = ""; best_d = 1.2; best_ov = -1.0
    for (pp, a), t in _SEG_TEXT.items():
        if pp != str(path): continue
        _d = abs(a - start)
        if _d > 1.2: continue
        ov = min(end, a + 12.0) - max(start, a)
        if _d < best_d - 1e-9 or (_d <= best_d + 1e-9 and ov > best_ov):
            best_d = _d; best_ov = ov; best = t
    return best or cue_text_for(path, start, end)

def hook_score(text):
    t = text or ""; s = 0.0
    for ws, v in [(["如果", "经常", "特别是", "别", "不要", "为什么", "是不是", "有没有", "？", "?"], 18), (["发烫", "发热", "断", "开裂", "乱", "伤", "骗", "夸大", "不会", "没"], 14), (["实测", "看看", "一年", "满分", "100", "2米", "两米"], 10), (["你"], 6)]:
        if any(w in t for w in ws): s += v
    if re.search(r"\d", t): s += 8
    n = len(re.sub(r"\s", "", t))
    if 10 <= n <= 42: s += 10
    if any(w in t for w in ["下单", "链接", "价格", "划算", "拍"]): s -= 30
    return s

def _text_sim(a, b):
    import difflib as _dl
    a = re.sub(r"[^\w]", "", a or ""); b = re.sub(r"[^\w]", "", b or "")
    if not a or not b: return 0.0
    if a in b or b in a: return 0.95
    m = _dl.SequenceMatcher(None, a, b)
    if m.find_longest_match(0, len(a), 0, len(b)).size >= 8: return 0.9
    return m.ratio()

def _clauses(text):
    return [re.sub(r"[^\w]", "", c) for c in re.split(r"[，。；、！？!?;]", text or "") if len(re.sub(r"[^\w]", "", c)) >= 5]

def _clause_dup(tx, chosen_texts):
    import difflib as _dl
    mine = _clauses(tx)
    if not mine: return False
    for ct in chosen_texts:
        for oc in _clauses(ct):
            for mc in mine:
                if mc in oc or oc in mc: return True
                if _dl.SequenceMatcher(None, mc, oc).ratio() > 0.7: return True
    return False

def sentence_segments(path, info, opts, limit=24):
    dur = float(info.get("duration") or 0)
    if dur <= 0: return []
    cues = cues_for(path); segs = []
    if cues:
        cur = None
        for a, b, t in cues:
            if cur is None: cur = [a, b, t]
            else: cur[1] = b; cur[2] += " " + t
            if cur[1] - cur[0] >= 2.2 or re.search(r"[。！？!?；;]$", t.strip()):
                segs.append(tuple(cur)); cur = None
            if cur and cur[1] - cur[0] >= 6.0:
                segs.append(tuple(cur)); cur = None
        if cur: segs.append(tuple(cur))
    else:
        ivs = silence_intervals(path)
        if ivs:
            spans = []; prev = 0.0
            for a, b in ivs:
                if a - prev >= 0.8: spans.append((prev, a))
                prev = max(prev, b)
            if dur - prev >= 0.8: spans.append((prev, dur))
            cur = None
            for a, b in spans:
                if cur is None: cur = [a, b]
                elif a - cur[1] <= 0.45 and b - cur[0] <= 6.0: cur[1] = b
                else: segs.append((cur[0], cur[1], "")); cur = [a, b]
            if cur: segs.append((cur[0], cur[1], ""))
    out = []
    for a, b, t in segs:
        a = max(0.0, a - 0.05); b = min(dur, b + 0.05)
        if b - a < 1.2: continue
        score = content_score(path, a, b) + 30
        out.append((round(a, 3), round(b, 3), round(score, 2)))
    return out[:limit]


def _silence_dips(path):
    try:
        r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-i", str(path), "-af", "silencedetect=noise=-30dB:d=0.15", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
        dips = []; start = None
        for line in r.stderr.splitlines():
            if "silence_start" in line: start = float(line.rsplit(":", 1)[-1])
            elif "silence_end" in line and start is not None:
                end = float(line.split("silence_end:")[-1].split("|")[0]); dips.append((start + end) / 2); start = None
        return dips
    except Exception: return []

def shot_segments(path, info, limit=60):
    dur = float(info.get("duration") or 0)
    if dur <= 0: return []
    bounds = [0.0]
    try: bounds += [c for c in scene_cuts(path) if 0.5 < c < dur - 0.5]
    except Exception: pass
    dips = _silence_dips(path)
    bounds = sorted(set(round(b, 2) for b in bounds)) + [dur]
    snapped = []
    for b in bounds:
        near = min(dips, key=lambda d: abs(d - b)) if dips else None
        snapped.append(round(near, 3) if near is not None and abs(near - b) <= 0.5 else round(b, 3))
    bounds = sorted(set(snapped))
    spans = []
    for a, b in zip(bounds, bounds[1:]):
        if b - a < 1.0:
            if spans: spans[-1] = (spans[-1][0], b)
            else: spans.append((a, b))
        elif b - a > 7.0:
            mid = [d for d in dips if a + 1.5 < d < b - 1.5]
            pts = [a] + mid + [b]
            for x, y in zip(pts, pts[1:]):
                while y - x > 7.0:
                    spans.append((x, x + 5.0)); x += 5.0
                if y - x >= 1.0: spans.append((x, y))
        else: spans.append((a, b))
    return [(round(a, 3), round(b, 3)) for a, b in spans if b - a >= 1.0][:limit]

def _seg_fingerprint(path, st, en):
    try:
        mid = (st + en) / 2
        r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-v", "error", "-ss", str(mid), "-i", str(path), "-frames:v", "1", "-vf", "scale=16:16,format=gray", "-f", "rawvideo", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
        return r.stdout[:256]
    except Exception: return b""

def _fp_same(a, b):
    if not a or not b or len(a) != len(b): return False
    diff = sum(abs(x - y) for x, y in zip(a, b)) / len(a)
    return diff < 12

def _audio_contour(path, st, en):
    try:
        r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-v", "error", "-ss", str(st), "-t", str(max(0.1, en - st)), "-i", str(path), "-vn", "-ar", "8000", "-ac", "1", "-f", "s16le", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
        raw = r.stdout
        if len(raw) < 800: return []
        import struct as _st
        n = len(raw) // 2
        vals = _st.unpack(f"<{n}h", raw[:n * 2])
        win = 400; out = []
        for i in range(0, n - win, win):
            seg = vals[i:i + win]
            out.append((sum(v * v for v in seg) / win) ** 0.5)
        mx = max(out) if out else 0
        return [round(v / mx, 3) for v in out] if mx > 0 else []
    except Exception: return []

def _audio_same(a, b):
    if not a or not b: return False
    if abs(len(a) - len(b)) > max(3, int(0.2 * max(len(a), len(b)))): return False
    m = min(len(a), len(b))
    if m < 8: return False
    ma = sum(a[:m]) / m; mb = sum(b[:m]) / m
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(m))
    da = sum((a[i] - ma) ** 2 for i in range(m)) ** 0.5; db = sum((b[i] - mb) ** 2 for i in range(m)) ** 0.5
    if da <= 0 or db <= 0: return False
    return (num / (da * db)) > 0.88

def smart_segments(path, info, opts, limit=16):
    dur = float(info.get("duration") or 0)
    if dur <= 0: return []
    asr = asr_sentences(path, info)
    if len(asr) >= 3: return [(a, b, 80.0) for a, b, t in asr][:max(limit, 24)]
    sent = sentence_segments(path, info, opts, limit=max(limit, 24))
    if len(sent) >= 2: return sent[:limit]
    shots = shot_segments(path, info)
    if len(shots) >= 2: return [(a, b, 50.0) for a, b in shots][:max(limit, 24)]
    lo = float(opts.get("dur_min") or 1.5); hi = float(opts.get("dur_max") or 2.5); seg = max(2.8, min(dur, (lo + hi) / 2 + 1.2))
    try: stats = frame_stats(path)
    except Exception: return []
    if not stats: return []
    win = max(1, int(round(seg * 2))); cands = []
    for i in range(0, max(1, len(stats) - win + 1)):
        chunk = stats[i:i+win]; start = chunk[0]["t"]; end = min(dur, start + seg)
        if end - start < 0.4: continue
        score = sum(x["score"] for x in chunk) / len(chunk)
        cs = content_score(path, start, end)
        cands.append((cs, round(start, 3), round(end, 3), score))
    cands.sort(reverse=True); chosen = []
    for score, st, en, fscore in cands:
        if score < 25 and fscore < 5: continue
        if any(not (en <= a or st >= b) for _, a, b in chosen): continue
        chosen.append((score, st, en))
        if len(chosen) >= limit: break
    return [(st, en, score) for score, st, en in chosen]

def prepare_items(items, opts):
    rng = random.Random(int(opts.get("seed") or 20261203))
    prepared = []
    for it in items:
        info = probe(it["path"]); segs = it.get("segments") or []
        if opts.get("duration_mode") == "smart" and not segs:
            ss = smart_segments(it["path"], info, opts, limit=3); segs = [[a, b] for a, b, _ in ss] or [auto_segment(info, opts, rng)]
        elif opts.get("duration_mode") in ("random", "percent", "fixed") and not segs: segs = [auto_segment(info, opts, rng)]
        prepared.append({**it, "segments": segs, "category": it.get("category") or Path(it["path"]).parent.name})
    if opts.get("unordered"): rng.shuffle(prepared)
    return prepared

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


_SIL_CACHE = {}
def silence_intervals(path):
    try:
        _ck = (str(path), Path(path).stat().st_mtime)
        if _ck in _SIL_CACHE: return _SIL_CACHE[_ck]
    except Exception: _ck = None
    try:
        r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-i", str(path), "-af", "silencedetect=noise=-35dB:d=0.3", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
        txt = r.stderr; ivs = []; start = None
        for line in txt.splitlines():
            if "silence_start" in line: start = float(line.rsplit(":", 1)[-1])
            elif "silence_end" in line and start is not None:
                ivs.append((start, float(line.split("silence_end:")[-1].split("|")[0]))); start = None
        if _ck: _SIL_CACHE[_ck] = ivs
        return ivs
    except Exception: return []

def seg_silent_ratio(path, st, en, ivs):
    if en <= st: return 1.0
    sil = 0.0
    for a, b in ivs: sil += max(0.0, min(en, b) - max(st, a))
    return sil / (en - st)

_CUTS_CACHE = {}
def scene_cuts(path):
    try:
        ck = (str(path), Path(path).stat().st_mtime)
        if ck in _CUTS_CACHE: return _CUTS_CACHE[ck]
    except Exception: ck = None
    try:
        r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-i", str(path), "-vf", "select='gt(scene,0.4)',showinfo", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
        cuts = []
        for line in r.stderr.splitlines():
            if "pts_time:" in line:
                try: cuts.append(float(line.split("pts_time:")[-1].split()[0]))
                except Exception: pass
        if ck: _CUTS_CACHE[ck] = cuts
        return cuts
    except Exception: return []

def beat_interval(path):
    # 简易节拍估计：解码音频算能量峰间隔中位数（免费本地实现，思路同 librosa beat tracking）
    try:
        import array as _arr
        r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
        a = _arr.array("h"); a.frombytes(r.stdout[:8000*2*120])
        if len(a) < 8000: return 0.0
        win = 400; energy = []
        for i in range(0, len(a) - win, win):
            chunk = a[i:i+win]; energy.append(sum(abs(x) for x in chunk) / win)
        peaks = []
        for i in range(2, len(energy) - 2):
            if energy[i] > energy[i-1] and energy[i] >= energy[i+1] and energy[i] > 800: peaks.append(i * win / 8000)
        gaps = [peaks[i+1] - peaks[i] for i in range(len(peaks) - 1) if 0.25 < peaks[i+1] - peaks[i] < 1.2]
        if not gaps: return 0.0
        gaps.sort(); return gaps[len(gaps)//2]
    except Exception: return 0.0

def _dir_videos(d):
    if not d: return []
    pp = Path(d)
    if not pp.is_dir(): return []
    return [str(x) for x in sorted(pp.rglob("*")) if x.suffix.lower() in VIDEO_EXTS]

def batch_mix(items, opts):
    _set_out(opts)  # 简易混剪入口直调batch_mix不走do_export，旧版保存目录不生效
    _has_speech_src = any((not _is_image(it["path"])) and probe(it["path"]).get("has_audio") for it in items)
    if opts.get("duration_mode") == "smart" and opts.get("mix_enabled") is not False and _has_speech_src:
        try:
            import core2
            return core2.batch_mix2(items, opts)
        except StoppedError:
            raise
        except Exception as e:
            print(f"WARNING 新核心异常，回落旧核心出片：{e}", flush=True)
            _pg = opts.get("progress")
            if callable(_pg):
                try: _pg(f"警告：新核心异常（{e}），已回落旧核心出片，请把日志发回排查", 0)
                except Exception: pass
    rng = random.Random(int(opts.get("seed") or (time.time_ns() % 1000000007)) + 7)
    count = max(1, int(opts.get("output_count") or 1)); per = max(1, int(opts.get("segments_per_output") or 3))
    if opts.get("total_mode") == "count": per = max(1, int(opts.get("count_materials") or per))
    if opts.get("total_mode") == "all": per = max(per, len(items))
    total_target = float(opts.get("total_duration") or 0)
    pool = []; smart = opts.get("duration_mode") == "smart"
    for it in items:
        info = probe(it["path"])
        if _is_image(it["path"]):
            _pd = max(0.5, float(opts.get("photo_seconds") or 3))
            pool.append((it["path"], 0.0, _pd, 0.0))
        elif float(info.get("duration") or 0) <= 0:
            continue
        elif opts.get("mix_enabled") is False:
            pool.append((it["path"], 0.0, float(info["duration"]), 0.0))
        elif smart:
            sents = asr_sentences(it["path"], info)
            if len(sents) >= 1:
                for a, b, t in sents:
                    for ca, cb, ct in _sentence_split(it["path"], float(a), float(b), t):
                        pool.append((it["path"], float(ca), float(cb), float(stage_of(ct))))
            elif not it.get("segments"):
                for a, b, score in smart_segments(it["path"], info, opts, limit=max(8, per * 3, int(float(opts.get("total_max") or total_target) / 2) + 8)): pool.append((it["path"], float(a), float(b), float(score)))
            else:
                for seg in it["segments"]: pool.append((it["path"], float(seg[0]), float(seg[1]), 0.0))
        else:
            segs = it.get("segments") or [auto_segment(info, opts, rng) for _ in range(8)]
            for seg in segs: pool.append((it["path"], float(seg[0]), float(seg[1]), 0.0))
    if not pool: raise ValueError("没有可用片段：素材时长为0或无法读取，请换视频/图片素材")
    # 唐易逻辑：前几个素材顺序，其余乱序；无序则整体乱序；智能则按分数
    front_n = int(opts.get("front_order") or 0)
    if smart: pool.sort(key=lambda x: x[3], reverse=True)
    elif front_n > 0:
        head, tail = pool[:front_n], pool[front_n:]; rng.shuffle(tail); pool = head + tail
    elif opts.get("unordered"): rng.shuffle(pool)
    if opts.get("quality_gate"):
        gated = []
        for (pp, st, en, sc) in pool:
            try:
                stats = frame_stats(pp)
                seg = [x for x in stats if st <= x["t"] < en]
                if seg and (sum(x["score"] for x in seg) / len(seg)) < 5: continue
            except Exception: pass
            gated.append((pp, st, en, sc))
        if gated: pool = gated
    if opts.get("skip_silence") or opts.get("scene_snap"):
        newpool = []
        cache = {}
        for (pp, st, en, sc) in pool:
            if pp not in cache: cache[pp] = (silence_intervals(pp), scene_cuts(pp))
            ivs, cuts = cache[pp]
            if opts.get("scene_snap") and cuts:
                near = min(cuts, key=lambda c: abs(c - st))
                if abs(near - st) <= 0.6 and en - near >= 0.4:
                    _tx0 = _SEG_TEXT.get((pp, round(st, 3)), "")
                    st = near
                    if _tx0: _SEG_TEXT[(pp, round(st, 3))] = _tx0
            if opts.get("skip_silence") and seg_silent_ratio(pp, st, en, ivs) > 0.7: continue
            newpool.append((pp, st, en, sc))
        if newpool: pool = newpool
    if opts.get("beat_sync"):
        mf = _dir_videos(opts.get("music_dir")) if opts.get("music_dir") else []
        bi = beat_interval(mf[0]) if mf else 0.0
        if bi > 0:
            pool = [(pp, st, min(en, st + max(bi, round((en - st) / bi) * bi)), sc) for (pp, st, en, sc) in pool]
    if smart:
        src_order0 = {it["path"]: i for i, it in enumerate(items)}
        ordered = sorted(pool, key=lambda x: (src_order0.get(x[0], 99), x[1]))
        seen_fp = []; seen_au = []; seen_tx = []; deduped = []
        for (pp, st, en, sc) in ordered:
            tx = seg_text(pp, st, en)
            if tx:
                if any(_text_sim(tx, x) > 0.72 for x in seen_tx): continue
                seen_tx.append(tx); deduped.append((pp, st, en, sc)); continue
            fp = _seg_fingerprint(pp, st, en)
            if fp and any(_fp_same(fp, f) for f in seen_fp): continue
            au = _audio_contour(pp, st, en)
            if au and any(_audio_same(au, x) for x in seen_au): continue
            if fp: seen_fp.append(fp)
            if au: seen_au.append(au)
            deduped.append((pp, st, en, sc))
        if deduped: pool = deduped
    if smart and pool:
        _tc = {}
        for (pp, st, en, sc) in pool:
            _m = re.search(r"(\d+)\s*分钟[^。；!？]*?(?:一天的电量|足够一天|搞定你一天)", seg_text(pp, st, en) or "")
            if _m: _tc[_m.group(1)] = _tc.get(_m.group(1), 0) + 1
        if len(_tc) > 1:
            _keep = max(_tc, key=lambda k: _tc[k])
            def _tc_num(tx):
                _m = re.search(r"(\d+)\s*分钟[^。；!？]*?(?:一天的电量|足够一天|搞定你一天)", tx or "")
                return _m.group(1) if _m else None
            pool = [c for c in pool if _tc_num(seg_text(c[0], c[1], c[2])) in (None, _keep)]
        _pool_full = [c for c in pool if _text_all_complete(seg_text(c[0], c[1], c[2]))]
        if _pool_full: pool = _pool_full
        _pool_tail = [c for c in pool if not _entry_price_then_selling(seg_text(c[0], c[1], c[2]))]
        if _pool_tail: pool = _pool_tail
        _pool_frag = [c for c in pool if not _is_setup_fragment(seg_text(c[0], c[1], c[2]))]
        if _pool_frag: pool = _pool_frag
        _repaired_pool = []
        for _c in pool:
            _tx = seg_text(_c[0], _c[1], _c[2])
            _critical = stage_of(_tx) == 3 or _is_hook(_tx)
            _rb = _repair_piece_bounds(_c[0], _c[1], _c[2], _tx)
            if _rb is None:
                if _critical:
                    continue
                _repaired_pool.append(_c)
                continue
            _na, _nb = _rb
            if _nb - _na < 0.5:
                if _critical:
                    continue
                _repaired_pool.append(_c)
                continue
            if round(_na, 3) != round(_c[1], 3):
                _SEG_TEXT[(_c[0], round(_na, 3))] = _tx
            _repaired_pool.append((_c[0], float(_na), float(_nb), _c[3]))
        if _repaired_pool: pool = _repaired_pool
        # v5.72-round2: 池级词级核对——每段首尾对齐到其文本在源 token 流里的位置，
        # 修尾伸进下一句 / 片首落在词中 的段直接收回或补齐，补不好弃用该段。
        _clamped_pool = []
        for _c in pool:
            _ctx = seg_text(_c[0], _c[1], _c[2])
            _cl = _clamp_piece_to_tokens(_c[0], _c[1], _c[2], _ctx)
            if _cl is None:
                continue
            _na, _nb, _ntx = _cl
            if _nb - _na < 0.3:
                continue
            # v5.73-fix: 同 gate，边界变了就 re-key（文本没变也要），否则
            # seg_text 在新边界上查不到，下游价格/钩子判定会瞎。
            if _ntx:
                _SEG_TEXT[(_c[0], round(_na, 3))] = _ntx
            _clamped_pool.append((_c[0], float(_na), float(_nb), _c[3]))
        if _clamped_pool: pool = _clamped_pool
        if not pool: raise ValueError("没有可用片段")
    intro_files = _dir_videos(opts.get("intro_dir")) if opts.get("intro_on") else []
    outro_files = _dir_videos(opts.get("outro_dir")) if opts.get("outro_on") else []
    music_files = _dir_videos(opts.get("music_dir")) if opts.get("music_on") else []
    audio_files = _dir_videos(opts.get("audio_dir")) if opts.get("audio_on") else []
    results = []; jobs = []; stamp = int(time.time_ns() % 100000000000); used = set(); cursor = 0; seg_use = {}; hook_used = []; hook_used_keys = set(); hook_key_counts = {}; used_texts_all = []; used_targets = []; used_pairs_all = []
    for n in range(count):
        check_stop()
        lo = hi = 0.0
        if opts.get("total_mode") == "audio" and audio_files:
            total_target = float(probe(audio_files[n % len(audio_files)]).get("duration") or 0); lo = hi = total_target
        if float(opts.get("total_max") or 0) > 0 and opts.get("total_mode") in (None, "", "range"):
            lo = float(opts.get("total_min") or 0); hi = float(opts.get("total_max") or lo)
            lo, hi = min(lo, hi), max(lo, hi)
            total_target = rng.uniform(lo, hi)
            for _rt in range(20):
                if not any(abs(total_target - _t) < 2.0 for _t in used_targets): break
                total_target = rng.uniform(lo, hi)
            used_targets.append(total_target)
            _id = float(probe(intro_files[n % len(intro_files)]).get("duration") or 0) if intro_files else 0.0
            _od = float(probe(outro_files[n % len(outro_files)]).get("duration") or 0) if outro_files else 0.0
            _extra = (1 if intro_files else 0) + (1 if outro_files else 0)
            _td = 0.3 if (opts.get("transition") or "none") in ("fade", "dissolve", "slideleft", "wipeleft") else 0.0
            total_target = max(1.0, total_target - (_id if opts.get("intro_included", True) else 0) - _od)
        chosen = []; acc = 0.0; guard = 0; by_stage = {0: [], 1: [], 2: [], 3: []}; has_text = False; _td = 0.0; _extra = 0
        if smart and pool:
            goal_lo = lo if hi > 0 else (total_target * 0.9 if total_target > 0 else 0)
            goal_hi = hi if hi > 0 else (total_target * 1.1 if total_target > 0 else 0)
            by_src = {}
            for c in pool: by_src.setdefault(c[0], []).append(c)
            srcs = [it["path"] for it in items if it["path"] in by_src]
            main_src = srcs[n % len(srcs)] if srcs else pool[0][0]
            window = list(by_src.get(main_src, pool))
            has_text = any(seg_text(c[0], c[1], c[2]) for c in pool)
            if has_text:
                by_stage = {0: [], 1: [], 2: [], 3: []}
                for c in pool:
                    tx = seg_text(c[0], c[1], c[2])
                    if not tx or len(re.sub(r"\s", "", tx)) <= 5: continue
                    _st = stage_of(tx)
                    if _st == 3 and _entry_price_then_selling(tx): _st = 2
                    by_stage[_st].append(c)
                hook_cands = []
                _hook_keys_seen = set()
                for c in by_stage[0] + by_stage[1] + by_stage[2]:
                    tx = seg_text(c[0], c[1], c[2])
                    if not _is_hook(tx): continue
                    if not _hook_complete(tx): continue
                    _hk = _hook_key(tx)
                    if _hk in _hook_keys_seen: continue
                    if any(_text_sim(tx, seg_text(x[0], x[1], x[2])) > 0.72 for x in hook_cands): continue
                    _hook_keys_seen.add(_hk)
                    hook_cands.append(c)
                hook_cands.sort(key=lambda c: (0 if role_of(seg_text(c[0], c[1], c[2])) in ("problem", "proof") else 1, -(hook_score(seg_text(c[0], c[1], c[2])) + content_score(c[0], c[1], c[2]) * 0.2)))
                hook_seg = None
                if hook_cands:
                    fresh = [c for c in hook_cands if _hook_key(seg_text(c[0], c[1], c[2])) not in hook_used_keys and not any(_text_sim(seg_text(c[0], c[1], c[2]), u) > 0.5 for u in hook_used)]
                    if not fresh:
                        _extra = [c for c in by_stage[1] + by_stage[2] if _hook_complete(seg_text(c[0], c[1], c[2])) and _hook_key(seg_text(c[0], c[1], c[2])) not in hook_used_keys and not any(_text_sim(seg_text(c[0], c[1], c[2]), u) > 0.5 for u in hook_used)]
                        _extra.sort(key=lambda c: hook_score(seg_text(c[0], c[1], c[2])), reverse=True)
                        fresh = _extra[:6]
                    if fresh:
                        hook_seg = fresh[n % len(fresh)]
                    else:
                        _min_use = min(hook_key_counts.get(_hook_key(seg_text(c[0], c[1], c[2])), 0) for c in hook_cands)
                        _reuse = [c for c in hook_cands if hook_key_counts.get(_hook_key(seg_text(c[0], c[1], c[2])), 0) == _min_use]
                        hook_seg = _reuse[n % len(_reuse)]
                    hook_used.append(seg_text(hook_seg[0], hook_seg[1], hook_seg[2]))
                    hook_used_keys.add(_hook_key(seg_text(hook_seg[0], hook_seg[1], hook_seg[2])))
                    hook_key_counts[_hook_key(seg_text(hook_seg[0], hook_seg[1], hook_seg[2]))] = hook_key_counts.get(_hook_key(seg_text(hook_seg[0], hook_seg[1], hook_seg[2])), 0) + 1
                promo_seg = by_stage[3][-1] if by_stage[3] else None
                src_order = {it["path"]: i for i, it in enumerate(items)}
                def _ordered(group, by_topic=False):
                    nsrc = max(1, len(src_order))
                    def _key(c):
                        so = (src_order.get(c[0], 99) - n) % nsrc
                        if by_topic:
                            return (topic_of(seg_text(c[0], c[1], c[2])), so, c[1])
                        return (so, c[1])
                    return sorted(group, key=_key)
                plen = (promo_seg[2] - promo_seg[1]) if promo_seg else 0.0
                fill_target = total_target if goal_hi > 0 else 0.0
                core_target = fill_target
                if plen > 0 and fill_target > plen: core_target = max(goal_lo, fill_target - plen)
                use_cap = 999
                non_cta = [c for c in pool if stage_of(seg_text(c[0], c[1], c[2])) != 3 and len(re.sub(r"\s", "", seg_text(c[0], c[1], c[2]))) > 5]
                few = len(items) <= 3 or (goal_lo > 0 and sum(c[2] - c[1] for c in pool) < goal_lo * 2.2)
                _pref2 = {_TOPIC_ORDER[(n * 2) % 6], _TOPIC_ORDER[(n * 2 + 1) % 6]}
                chosen = []
                acc = 0.0
                if hook_seg:
                    chosen = [hook_seg]; acc = hook_seg[2] - hook_seg[1]
                covered = set(topics_of(seg_text(chosen[0][0], chosen[0][1], chosen[0][2]))) if chosen else set()
                remaining = [c for c in non_cta if not chosen or c is not chosen[0]]
                def _slot_pick(cands):
                    if not chosen: return None
                    pv = chosen[-1]; pv_tx = seg_text(pv[0], pv[1], pv[2])
                    bst = None; bs = -1e18
                    for cand in cands:
                        if cand in chosen or seg_use.get(cand, 0) >= use_cap: continue
                        tx = seg_text(cand[0], cand[1], cand[2])
                        if any(_text_sim(tx, seg_text(x[0], x[1], x[2])) > 0.6 for x in chosen): continue
                        if role_of(tx) == "proof" and any(role_of(seg_text(x[0], x[1], x[2])) == "proof" for x in chosen): continue
                        if _clause_dup(tx, [seg_text(x[0], x[1], x[2]) for x in chosen]): continue
                        sc = _trans_score(pv_tx, tx, pv, cand, covered) - seg_use.get(cand, 0) * 60 - 60 * sum(1 for u in used_texts_all if _text_sim(tx, u) > 0.72) - (200 if _boundary_dup(pv_tx, tx) else 0)
                        if any(_text_sim(tx, u[1]) > 0.8 and _text_sim(pv_tx, u[0]) > 0.8 for u in used_pairs_all): sc -= 60
                        if topics_of(tx) & _pref2 and len(chosen) <= 2: sc += 30
                        if sc > bs: bs = sc; bst = cand
                    return bst
                def _slot_add(cand):
                    nonlocal acc
                    if cand is None: return False
                    ln = cand[2] - cand[1]
                    if goal_hi > 0 and acc >= goal_lo and acc + ln > goal_hi + 2.0: return False
                    chosen.append(cand); acc += ln; covered.update(topics_of(seg_text(cand[0], cand[1], cand[2])))
                    if cand in remaining: remaining.remove(cand)
                    return True
                if chosen and not few:
                    hook_role = role_of(seg_text(chosen[0][0], chosen[0][1], chosen[0][2]))
                    _topics = _TOPIC_ORDER[n % len(_TOPIC_ORDER):] + _TOPIC_ORDER[:n % len(_TOPIC_ORDER)]
                    for _pass in range(3):
                        for topic in _topics:
                            if core_target > 0 and acc >= core_target: break
                            probs = [c for c in remaining if role_of(seg_text(c[0], c[1], c[2])) == "problem" and topic in topics_of(seg_text(c[0], c[1], c[2]))]
                            sols = [c for c in remaining if role_of(seg_text(c[0], c[1], c[2])) in ("solution", "proof") and topic in topics_of(seg_text(c[0], c[1], c[2]))]
                            if _pass == 0 and probs and topic not in covered and hook_role != "problem":
                                _slot_add(_slot_pick(probs))
                            _slot_add(_slot_pick(sols))
                relax = False
                while remaining:
                    if core_target > 0 and acc >= core_target: break
                    if goal_hi <= 0 and len(chosen) >= per: break
                    if not chosen:
                        first = max(remaining, key=lambda c: hook_score(seg_text(c[0], c[1], c[2])))
                        chosen = [first]; acc = first[2] - first[1]; covered = set(topics_of(seg_text(first[0], first[1], first[2]))); remaining.remove(first); continue
                    prev = chosen[-1]; prev_tx = seg_text(prev[0], prev[1], prev[2])
                    _tail = re.split(r"[，。；、！？!?;]", prev_tx or "")[-2] if re.search(r"[，。；、！？!?;]$", (prev_tx or "").strip()) else re.split(r"[，。；、！？!?;]", prev_tx or "")[-1]
                    _need_succ = (_tail or "").strip().rstrip("，、：:；;。！？!?").endswith(("的", "切换", "监测", "识别", "保护", "管理", "控制", "调节", "保持", "实现", "支持", "激活", "适配", "兼容", "断充", "断电", "发烫", "开裂", "断裂", "弯折", "使用", "充电", "电流", "电压", "芯片", "线身", "线材", "接口", "电池", "模式", "配色", "断开", "连接", "提升", "延长", "防止", "避免", "确保", "提供", "解决", "改善", "增强", "加快", "减慢", "开始", "停止", "继续", "完成", "进行", "通过", "采用", "利用", "借助", "凭借", "依靠", "自动", "实时", "持续", "叫", "看", "买", "用", "拿", "放", "给", "去", "它", "次")) or role_of(prev_tx) == "problem"
                    _ptop = set(topics_of(prev_tx))
                    _allowed = [c for c in remaining if (set(topics_of(seg_text(c[0], c[1], c[2]))) & _ptop) or (c[0] == prev[0] and -0.3 <= c[1] - prev[2] < 2.5)] if _need_succ else remaining
                    if _need_succ and not _allowed: _allowed = remaining
                    best = None; best_s = -1e18; best_tx = ""
                    for cand in _allowed:
                        if seg_use.get(cand, 0) >= use_cap: continue
                        tx = seg_text(cand[0], cand[1], cand[2])
                        if any(_text_sim(tx, seg_text(x[0], x[1], x[2])) > 0.6 for x in chosen): continue
                        if role_of(tx) == "proof" and any(role_of(seg_text(x[0], x[1], x[2])) == "proof" for x in chosen): continue
                        if role_of(tx) == "problem" and covered and not few: continue
                        if _clause_dup(tx, [seg_text(x[0], x[1], x[2]) for x in chosen]): continue
                        sc = _trans_score(prev_tx, tx, prev, cand, covered)
                        if _boundary_dup(prev_tx, tx): sc -= 200
                        if few and cand[0] == prev[0] and -0.3 <= cand[1] - prev[2] < 2.5: sc += 150
                        sc -= seg_use.get(cand, 0) * 60
                        sc -= 60 * sum(1 for u in used_texts_all if _text_sim(tx, u) > 0.72)
                        if any(_text_sim(tx, u[1]) > 0.8 and _text_sim(prev_tx, u[0]) > 0.8 for u in used_pairs_all): sc -= 60
                        if topics_of(tx) & _pref2 and len(chosen) <= 2: sc += 30
                        if sc > best_s: best_s = sc; best = cand; best_tx = tx
                    if best is None: break
                    if best_s < -30 and not relax and goal_lo > 0 and acc >= goal_lo: break
                    if best_s < -30 and not relax and goal_lo > 0 and acc < goal_lo: relax = True
                    ln = best[2] - best[1]
                    if goal_hi > 0 and acc >= goal_lo and acc + ln > goal_hi + 2.0: break
                    chosen.append(best); acc += ln; remaining.remove(best); covered |= topics_of(best_tx)
                for cand in chosen:
                    seg_use[cand] = seg_use.get(cand, 0) + 1
                    used_texts_all.append(seg_text(cand[0], cand[1], cand[2]))
                by_stage[3] = _ordered(by_stage[3])
                cta_cap = max(7.0, (fill_target or goal_hi or 30.0) * (0.35 if few else 0.3)); cta_acc = 0.0
                for cand in by_stage[3]:
                    if cta_acc >= cta_cap: break
                    if seg_use.get(cand, 0) >= use_cap: continue
                    tx = seg_text(cand[0], cand[1], cand[2])
                    if any(_text_sim(tx, seg_text(x[0], x[1], x[2])) > 0.6 for x in chosen): continue
                    if _clause_dup(tx, [seg_text(x[0], x[1], x[2]) for x in chosen]): continue
                    if chosen and _boundary_dup(seg_text(chosen[-1][0], chosen[-1][1], chosen[-1][2]), tx): continue
                    if any(w in tx for w in ["嘴", "骗你", "用了一年", "满分"]) and any(role_of(seg_text(x[0], x[1], x[2])) == "proof" for x in chosen): continue
                    ln = cand[2] - cand[1]
                    if goal_hi > 0 and acc >= fill_target: break
                    if goal_hi > 0 and acc + ln > goal_hi + 2.0 and acc >= goal_lo: break
                    chosen.append(cand); acc += ln; cta_acc += ln; seg_use[cand] = seg_use.get(cand, 0) + 1; used_texts_all.append(tx)
                    if goal_hi <= 0 and len(chosen) >= per: break
                if chosen and by_stage[3] and not any(stage_of(seg_text(x[0], x[1], x[2])) == 3 for x in chosen):
                    cta_ok = [c for c in by_stage[3] if seg_use.get(c, 0) < use_cap and not _clause_dup(seg_text(c[0], c[1], c[2]), [seg_text(x[0], x[1], x[2]) for x in chosen])]
                    if cta_ok:
                        pick = min(cta_ok, key=lambda c: c[2] - c[1])
                        while goal_hi > 0 and len(chosen) > 1 and acc + (pick[2] - pick[1]) > goal_hi + 2.0:
                            drop = chosen.pop(); acc -= drop[2] - drop[1]
                        chosen.append(pick); acc += pick[2] - pick[1]; seg_use[pick] = seg_use.get(pick, 0) + 1; used_texts_all.append(seg_text(pick[0], pick[1], pick[2]))
                if not chosen and window: chosen = [window[0]]; acc = window[0][2] - window[0][1]
                if chosen:
                    _ftx = seg_text(chosen[0][0], chosen[0][1], chosen[0][2])
                    if not _is_hook(_ftx):
                        _hk = None
                        for c in pool:
                            if c in chosen: continue
                            _htx = seg_text(c[0], c[1], c[2])
                            if _is_hook(_htx) and _hook_complete(_htx) and _hook_key(_htx) not in hook_used_keys and not any(_text_sim(_htx, u) > 0.5 for u in hook_used) and not any(_text_sim(_htx, seg_text(x[0], x[1], x[2])) > 0.6 for x in chosen):
                                _hk = c; break
                        if _hk is None:
                            for c in pool:
                                if c in chosen: continue
                                _htx = seg_text(c[0], c[1], c[2])
                                if _is_hook(_htx) and _hook_complete(_htx) and not any(_text_sim(_htx, seg_text(x[0], x[1], x[2])) > 0.6 for x in chosen):
                                    _hk = c; break
                        if _hk is None:
                            for _i in range(1, len(chosen)):
                                if _is_hook(seg_text(chosen[_i][0], chosen[_i][1], chosen[_i][2])):
                                    _hk = chosen.pop(_i); break
                        if _hk is not None:
                            chosen = [_hk] + chosen
                            hook_used.append(seg_text(_hk[0], _hk[1], _hk[2]))
                            hook_used_keys.add(_hook_key(seg_text(_hk[0], _hk[1], _hk[2])))
                            hook_key_counts[_hook_key(seg_text(_hk[0], _hk[1], _hk[2]))] = hook_key_counts.get(_hook_key(seg_text(_hk[0], _hk[1], _hk[2])), 0) + 1
                            while hi > 0 and sum(c[2] - c[1] for c in chosen) > hi + 2.0 and len(chosen) > 2:
                                _di = next((i for i in range(len(chosen) - 1, 0, -1) if stage_of(seg_text(chosen[i][0], chosen[i][1], chosen[i][2])) != 3), None)
                                if _di is None: break
                                chosen.pop(_di)
            else:
                cand_list = [c for i, c in enumerate(window) if not (i > 0 and rng.random() < 0.15)]
                if goal_hi > 0 and sum(c[2] - c[1] for c in cand_list) < goal_lo:
                    for s2 in srcs:
                        if s2 != main_src: cand_list += list(by_src.get(s2, []))
                for cand in cand_list:
                    ln = cand[2] - cand[1]
                    if goal_hi > 0 and acc >= goal_lo and acc + ln > goal_hi: break
                    chosen.append(cand); acc += ln
                    if goal_hi > 0 and acc >= goal_lo: break
                    if goal_hi <= 0 and len(chosen) >= per: break
            while chosen and goal_hi > 0 and sum(c[2] - c[1] for c in chosen) > goal_hi and len(chosen) > 1:
                _di = next((i for i in range(len(chosen) - 1, -1, -1) if stage_of(seg_text(chosen[i][0], chosen[i][1], chosen[i][2])) != 3), None)
                if _di is None: chosen.pop()
                else: chosen.pop(_di)
            if has_text and chosen and by_stage.get(3):
                _acc = sum(c[2] - c[1] for c in chosen)
                def _complete_cta(tx):
                    _ss = [c for c in re.split(r"[，。！？；、]", _norm_asr(tx) or "") if c.strip()]
                    if not _ss: return False
                    return all(_sentence_is_cta(s) for s in _ss) and _complete_cta_sentence(_ss[-1])
                _PRICE_ONLY = ["价格", "什么价", "价位", "两位数", "划算", "太香了", "元"]
                _has_price = lambda tx: any(w in (tx or "") for w in _PRICE_ONLY)
                if not any(_has_price(seg_text(x[0], x[1], x[2])) for x in chosen):
                    _pc = [c for c in by_stage[3] if _has_price(seg_text(c[0], c[1], c[2])) and c not in chosen]
                    if _pc:
                        _pc_cta = [c for c in _pc if _complete_cta(seg_text(c[0], c[1], c[2]))]
                        _pick = min(_pc_cta or _pc, key=lambda c: (seg_use.get(c, 0), c[2] - c[1]))
                        while goal_hi > 0 and len(chosen) > 1 and _acc + (_pick[2] - _pick[1]) > goal_hi + 2.0:
                            _di = next((i for i in range(len(chosen) - 1, -1, -1) if stage_of(seg_text(chosen[i][0], chosen[i][1], chosen[i][2])) != 3), None)
                            if _di is None: break
                            _dd = chosen.pop(_di); _acc -= _dd[2] - _dd[1]
                        chosen.append(_pick); _acc += _pick[2] - _pick[1]; seg_use[_pick] = seg_use.get(_pick, 0) + 1; used_texts_all.append(seg_text(_pick[0], _pick[1], _pick[2]))
                _cta_idx = [i for i, x in enumerate(chosen) if stage_of(seg_text(x[0], x[1], x[2])) == 3]
                if _cta_idx:
                    _li = _cta_idx[-1]; _ltx = seg_text(chosen[_li][0], chosen[_li][1], chosen[_li][2])
                    if not _complete_cta(_ltx):
                        _alts = [c for c in by_stage[3] if c not in chosen and _complete_cta(seg_text(c[0], c[1], c[2])) and not _clause_dup(seg_text(c[0], c[1], c[2]), [seg_text(x[0], x[1], x[2]) for x in chosen])]
                        _alts_p = [c for c in _alts if _has_price(seg_text(c[0], c[1], c[2]))]
                        if _alts_p: _alts = _alts_p
                        if _alts:
                            _pick = min(_alts, key=lambda c: (seg_use.get(c, 0), c[2] - c[1]))
                            _acc += (_pick[2] - _pick[1]) - (chosen[_li][2] - chosen[_li][1]); chosen[_li] = _pick; seg_use[_pick] = seg_use.get(_pick, 0) + 1; used_texts_all.append(seg_text(_pick[0], _pick[1], _pick[2]))
                        elif len(_cta_idx) > 1:
                            _dd = chosen.pop(_li); _acc -= _dd[2] - _dd[1]
                acc = _acc
                # v5.72: 句子级价格尾强制——第一个价格句之后只许促单句，末段必须是完整促单句
                if chosen:
                    _ctx = [seg_text(x[0], x[1], x[2]) for x in chosen]
                    _fp = next((i for i, _tx in enumerate(_ctx) if any(_sentence_is_price(s) for s in _split_sentences(_tx))), None)
                    if _fp is not None:
                        _kept = []
                        for _i, _x in enumerate(chosen):
                            _cls = [c for c in re.split(r"[，。！？；、]", _ctx[_i] or "") if c.strip()]
                            if _i > _fp and _cls and not all(_sentence_is_cta(_cl) for _cl in _cls):
                                continue
                            _kept.append(_x)
                        if _kept: chosen = _kept
                    _acc2 = sum(c[2] - c[1] for c in chosen)
                    while chosen:
                        _ltx = seg_text(chosen[-1][0], chosen[-1][1], chosen[-1][2])
                        _ls = [c for c in re.split(r"[，。！？；、]", _ltx or "") if c.strip()]
                        if _ls and _complete_cta_sentence(_ls[-1]) and all(_sentence_is_cta(s) for s in _ls):
                            break
                        _alts = [c for c in by_stage[3] if c not in chosen and seg_use.get(c, 0) < use_cap and _complete_cta(seg_text(c[0], c[1], c[2])) and not _clause_dup(seg_text(c[0], c[1], c[2]), [seg_text(x[0], x[1], x[2]) for x in chosen])]
                        _alts_p = [c for c in _alts if _has_price(seg_text(c[0], c[1], c[2]))]
                        if _alts_p: _alts = _alts_p
                        if _alts:
                            _pick = min(_alts, key=lambda c: (seg_use.get(c, 0), c[2] - c[1]))
                            _old = chosen.pop(); _acc2 -= _old[2] - _old[1]
                            chosen.append(_pick); _acc2 += _pick[2] - _pick[1]
                            seg_use[_pick] = seg_use.get(_pick, 0) + 1; used_texts_all.append(seg_text(_pick[0], _pick[1], _pick[2]))
                            break
                        if len(chosen) > 1:
                            _old = chosen.pop(); _acc2 -= _old[2] - _old[1]
                            if _acc2 < goal_lo:
                                chosen.append(_old); _acc2 += _old[2] - _old[1]; break
                            continue
                        break
                    for _ri in range(max(0, len(chosen) - 2), len(chosen)):
                        _rc = chosen[_ri]
                        _rtx = seg_text(_rc[0], _rc[1], _rc[2])
                        _rb = _repair_piece_bounds(_rc[0], _rc[1], _rc[2], _rtx)
                        if _rb is None:
                            continue
                        _rna, _rnb = _rb
                        if _rnb - _rna < 0.5:
                            continue
                        if round(_rna, 3) != round(_rc[1], 3):
                            _SEG_TEXT[(_rc[0], round(_rna, 3))] = _rtx
                        chosen[_ri] = (_rc[0], float(_rna), float(_rnb), _rc[3])
                    _acc2 = sum(c[2] - c[1] for c in chosen)
                    acc = _acc2
            if not chosen: chosen = [window[0]]
            acc = sum(c[2] - c[1] for c in chosen)
        if smart and pool:
            pass
        elif smart and opts.get("hook_first") and pool:
            cands = [x for x in pool if x not in used] or pool
            hook = max(cands, key=lambda x: content_score(x[0], x[1], x[2]))
            try:
                ast = audio_stats(hook[0]); seg = [a for a in ast if hook[1] <= a["t"] < hook[2] and a["rms"] > 0.08]
                if seg:
                    ln = hook[2] - hook[1]; ns = max(hook[1], seg[0]["t"] - 0.1)
                    hook = (hook[0], round(ns, 3), round(ns + ln, 3), hook[3])
            except Exception: pass
            chosen.append(hook); used.add(hook); acc += hook[2] - hook[1]
        while (not smart) and guard < len(pool) * 60:
            _goal = total_target + (_td * max(0, len(chosen) + _extra - 1) if hi > 0 else 0)
            if total_target > 0 and acc >= _goal: break
            if total_target <= 0 and len(chosen) >= per: break
            cand = pool[cursor % len(pool)]; cursor += 1; guard += 1
            if opts.get("no_repeat") and cand in used:
                if len(used) >= len(pool):
                    if opts.get("stop_once"): break
                    used.clear()
                else: continue
            if cand in chosen:
                if total_target > 0 and acc < total_target and not opts.get("stop_once"):
                    it2 = rng.choice(items); info2 = probe(it2["path"]); o2 = dict(opts); o2["duration_mode"] = "random"; s2, e2 = auto_segment(info2, o2, rng)
                    cand = (it2["path"], float(s2), float(e2), 0.0)
                    if cand in chosen: continue
                else: continue
            st, en = cand[1], cand[2]
            if smart:
                _ct = re.sub(r"[^\w]", "", cue_text_for(cand[0], st, en))
                if _ct and any(re.sub(r"[^\w]", "", cue_text_for(c[0], c[1], c[2])) == _ct for c in chosen): continue
            _goal = total_target + (_td * max(0, len(chosen) + _extra) if hi > 0 else 0)
            if total_target > 0 and acc + (en - st) > _goal:
                if smart and acc >= max(lo, total_target * 0.85): break
                if not (smart and acc + (en - st) <= _goal + 1.2): en = st + (_goal - acc)
            if en - st < 0.2: continue
            chosen.append((cand[0], st, en, cand[3])); used.add(cand); acc += en - st
        if not chosen:
            if opts.get("stop_once"): break
            continue
        if smart and len(chosen) > 1:
            for _i in range(len(chosen) - 1):
                used_pairs_all.append((seg_text(chosen[_i][0], chosen[_i][1], chosen[_i][2]), seg_text(chosen[_i + 1][0], chosen[_i + 1][1], chosen[_i + 1][2])))
        seq = []
        if intro_files:
            ip = rng.choice(intro_files) if opts.get("intro_random") else intro_files[n % len(intro_files)]
            if opts.get("intro_mix"):
                _is, _ie = auto_segment(probe(ip), dict(opts, duration_mode="random"), rng); seq.append((ip, float(_is), float(_ie)))
            else: seq.append((ip, 0.0, float(probe(ip).get("duration") or 0)))
        seq += [(c[0], c[1], c[2]) for c in chosen]
        if outro_files:
            op_ = rng.choice(outro_files) if opts.get("outro_random") else outro_files[n % len(outro_files)]; seq.append((op_, 0.0, float(probe(op_).get("duration") or 0)))
        if opts.get("vary_outputs") and len(seq) > 2 and not smart:
            head, tail = seq[:1], seq[1:]; rng.shuffle(tail); seq = head + tail
        co = dict(opts)
        if smart:
            co["loudnorm"] = True
        if opts.get("vary_outputs"):
            co["transition"] = ["fade", "dissolve", "slideleft", "wipeleft"][n % 4] if (opts.get("transition") or "none") != "none" else "none"
            co["color_preset"] = ["vivid", "warm", "cool", "soft"][n % 4] if (opts.get("color_preset") or "none") == "none" else opts.get("color_preset")
            co["subpos"] = ["bottom", "left", "center"][n % 3]
        final = OUT / (f"{Path(chosen[0][0]).stem}_{n+1:02d}.mp4" if opts.get("name_mode") == "first" else f"{stamp}_mix_{n+1:02d}.mp4")
        if final.exists(): final = OUT / f"{final.stem}_{stamp}.mp4"
        audio_pick = (rng.choice(audio_files) if opts.get("audio_random") else audio_files[n % len(audio_files)]) if audio_files else None
        music_pick = (rng.choice(music_files) if opts.get("music_random") else music_files[n % len(music_files)]) if music_files else None
        # v5.73: 出片前最终校验（选段级）——价格在尾区 + 开头第一句完整 +
        # 尾句完整促单；不过关换段重拼；仍不过关大声警告（不静默出片）
        if smart and any(by_stage.values()):
            _seq2, _probs = _final_check_seq(list(seq), by_stage, hook_used_keys, hi, pool)
            if _seq2:
                _cmap = {(c[0], round(c[1], 3)): c for c in chosen}
                seq = _seq2
                chosen = [_cmap.get((s[0], round(s[1], 3)), (s[0], s[1], s[2], "")) for s in seq]
            if _probs:
                print(f"WARNING batch_mix n={n} FINAL_CHECK {','.join(_probs)} (seq={len(seq)} segs, dur={sum(s[2]-s[1] for s in seq):.1f}s)", flush=True)
                _pg = opts.get("progress")
                if callable(_pg):
                    try:
                        _pg(f"警告：第 {n+1} 条最终校验未通过（{','.join(_probs)}），已尽力换段重拼", 0)
                    except Exception:
                        pass
        jobs.append({"n": n, "seq": seq, "chosen": chosen, "co": co, "final": final, "lo": lo, "hi": hi, "target": total_target, "audio_pick": audio_pick, "music_pick": music_pick, "by_stage": by_stage if smart else {}})
    def render(job):
        n = job["n"]; seq = job["seq"]; chosen = job["chosen"]; co = job["co"]; final = job["final"]; lo = job["lo"]; hi = job["hi"]; _tgt = min(float(job.get("target") or lo), hi) if hi > 0 else lo
        if smart and chosen:
            _non = [c for c in chosen if stage_of(seg_text(c[0], c[1], c[2])) != 3]
            _cta = [c for c in chosen if stage_of(seg_text(c[0], c[1], c[2])) == 3]
            if _cta: chosen = _non + _cta
        # v5.72-round2: 渲染前接头关（词级边界 + 同源重叠 + 文本接头）；空了则保留原 seq
        _gated = _gate_render_seq(list(seq))
        if _gated:
            seq = _gated
        # v5.73: 渲染级最终校验（接头关可能弃掉价格/钩子段）——价格在尾区 +
        # 开头第一句完整 + 尾句完整促单；不过关换段重拼；仍不过关大声警告
        if smart and job.get("by_stage"):
            _seq3, _probs3 = _final_check_seq(list(seq), job.get("by_stage"), None, hi, pool)
            if _seq3:
                seq = _seq3
            if _probs3:
                print(f"WARNING render n={n} FINAL_CHECK {','.join(_probs3)} (seq={len(seq)} segs, dur={sum(s[2]-s[1] for s in seq):.1f}s)", flush=True)
                _pg = opts.get("progress")
                if callable(_pg):
                    try:
                        _pg(f"警告：第 {n+1} 条渲染前最终校验未通过（{','.join(_probs3)}），已尽力换段重拼", 0)
                    except Exception:
                        pass
        # v5.73: 补时长预填充（提到单片/非单片分支之前，两路共用）——门控会收短
        # 片段，补时长须按门控后的时长算；走 _seq_with_cand，只插得进接头关的
        # 段，避免空转。v5.72 的教训：非单片路径（fill=blur，用户界面实际值）
        # 没有这一步，选段不够 60 秒时只靠导出后一次性补垫（最多 1 段约 2–8 秒），
        # 补不够就静默出 30 多秒的短片。
        if hi > 0:
            _td0 = 0.3 if (co.get("transition") or "none") in ("fade", "dissolve", "slideleft", "wipeleft") else 0.0
            _reused = set()
            for _pre in range(12):
                _est = sum(s[2] - s[1] for s in seq) - _td0 * max(0, len(seq) - 1)
                if _est >= _tgt:
                    break
                _usedset = {(s[0], round(s[1], 3)) for s in seq}
                _pc = [c for c in pool if (c[0], round(c[1], 3)) not in _usedset and role_of(seg_text(c[0], c[1], c[2])) not in ("problem", "proof") and stage_of(seg_text(c[0], c[1], c[2])) != 3]
                _fitted = None
                for _cand in _pc:
                    if (_cand[0], round(_cand[1], 3)) in _usedset:
                        continue
                    _fitted = _seq_with_cand(list(seq), _cand)
                    if _fitted is not None:
                        break
                _is_reuse = False
                if _fitted is None:
                    # v5.73-fix: 未用过的段插不进（池耗尽或 gate 全拒）时回落到
                    # 复用已用过的段。池总长约 74.8s、目标可达 118s，不复用
                    # 数学上凑不够；复用是兜底，不是首选。同一段一轮只复用
                    # 一次，避免反复插同一段、gate 抵消后时长原地不动空转。
                    _pc2 = [c for c in pool if (c[0], round(c[1], 3)) not in _reused and role_of(seg_text(c[0], c[1], c[2])) not in ("problem", "proof") and stage_of(seg_text(c[0], c[1], c[2])) != 3]
                    for _cand in _pc2:
                        _fitted = _seq_with_cand(list(seq), _cand)
                        if _fitted is not None:
                            _is_reuse = True
                            _reused.add((_cand[0], round(_cand[1], 3)))
                            break
                if _fitted is None:
                    break
                _est_before = _est
                seq = _fitted
                if _is_reuse:
                    _est_after = sum(s[2] - s[1] for s in seq) - _td0 * max(0, len(seq) - 1)
                    if _est_after <= _est_before + 0.3:
                        # 复用没加时长（gate 把新增段抵消了），再试只会空转
                        break
            if smart:
                seq = [s for s in seq if stage_of(seg_text(s[0], s[1], s[2])) != 3] + [s for s in seq if stage_of(seg_text(s[0], s[1], s[2])) == 3]
        rng2 = random.Random(20261203 + n * 7919)
        files = []
        single_ok = not intro_files and not outro_files and (opts.get("fill") or "crop") not in ("blur", "pad", "color") and not float(opts.get("freeze") or 0) and not float(opts.get("fade") or 0)
        if single_ok:
            try:
                seq4 = []
                for (path, st, en) in seq:
                    _ct = ""
                    if smart and opts.get("auto_subtitle"): _ct = seg_text(path, st, en) or cue_text_for(path, st, en)
                    elif not smart: _ct = opts.get("subtitle", "") or ""
                    seq4.append((path, st, en, _ct))
                if smart: seq4 = [s for s in seq4 if stage_of(seg_text(s[0], s[1], s[2])) != 3] + [s for s in seq4 if stage_of(seg_text(s[0], s[1], s[2])) == 3]
                # v5.72-round2: 先过接头关再补时长——门控会收短片段，补时长须按门控后的时长算
                _g4pre = _gate_render_seq(list(seq4))
                if _g4pre: seq4 = _g4pre
                if hi > 0:
                    _td0 = 0.3 if (co.get("transition") or "none") in ("fade", "dissolve", "slideleft", "wipeleft") else 0.0
                    for _pre in range(12):
                        _est = sum(s[2] - s[1] for s in seq4) - _td0 * max(0, len(seq4) - 1)
                        if _est >= _tgt: break
                        _usedset = {(s[0], round(s[1], 3)) for s in seq4}
                        _pc = [c for c in pool if (c[0], round(c[1], 3)) not in _usedset and role_of(seg_text(c[0], c[1], c[2])) not in ("problem", "proof") and stage_of(seg_text(c[0], c[1], c[2])) != 3]
                        _fitted = None
                        for _cand in _pc:
                            if (_cand[0], round(_cand[1], 3)) in _usedset: continue
                            _fitted = _seq_with_cand(seq4, _cand)
                            if _fitted is not None: break
                        if _fitted is None:
                            # v5.73-fix: 复用兜底（同主预填充）
                            _pc2 = [c for c in pool if role_of(seg_text(c[0], c[1], c[2])) not in ("problem", "proof") and stage_of(seg_text(c[0], c[1], c[2])) != 3]
                            for _cand in _pc2:
                                _fitted = _seq_with_cand(seq4, _cand)
                                if _fitted is not None: break
                        if _fitted is None: break
                        seq4 = _fitted
                    if smart: seq4 = [s for s in seq4 if stage_of(seg_text(s[0], s[1], s[2])) != 3] + [s for s in seq4 if stage_of(seg_text(s[0], s[1], s[2])) == 3]
                _g4 = _gate_render_seq(list(seq4))
                if _g4: seq4 = _g4
                export_mix_single(seq4, co, final)
                if hi > 0:
                    _d = float(probe(final).get("duration") or 0)
                    if _d > hi and len(seq4) > 2:
                        _di = next((i for i in range(len(seq4) - 1, -1, -1) if stage_of(seg_text(seq4[i][0], seq4[i][1], seq4[i][2])) != 3), None)
                        _cut = seq4[:_di] + seq4[_di + 1:] if _di is not None else seq4[:-1]
                        _g4b = _gate_render_seq(list(_cut))
                        export_mix_single(_g4b if _g4b else _cut, co, final)
                    elif _d < _tgt:
                        for _try in range(8):
                            _usedset = {(c[0], round(c[1], 3)) for c in chosen} | {(s[0], round(s[1], 3)) for s in seq4}
                            _pc = [c for c in pool if (c[0], round(c[1], 3)) not in _usedset and role_of(seg_text(c[0], c[1], c[2])) not in ("problem", "proof") and stage_of(seg_text(c[0], c[1], c[2])) != 3]
                            _fitted = None
                            for _cand in _pc:
                                if (_cand[0], round(_cand[1], 3)) in _usedset: continue
                                _fitted = _seq_with_cand(seq4, _cand)
                                if _fitted is not None: break
                            if _fitted is None:
                                # v5.73-fix: 复用兜底（同主预填充）
                                _pc2 = [c for c in pool if role_of(seg_text(c[0], c[1], c[2])) not in ("problem", "proof") and stage_of(seg_text(c[0], c[1], c[2])) != 3]
                                for _cand in _pc2:
                                    _fitted = _seq_with_cand(seq4, _cand)
                                    if _fitted is not None: break
                            if _fitted is None: break
                            seq4 = _fitted
                            if smart: seq4 = [s for s in seq4 if stage_of(seg_text(s[0], s[1], s[2])) != 3] + [s for s in seq4 if stage_of(seg_text(s[0], s[1], s[2])) == 3]
                            export_mix_single(seq4, co, final)
                            _d = float(probe(final).get("duration") or 0)
                            if _d >= _tgt: break
                files = [final]; job["_seq4"] = seq4
            except Exception as _e:
                print(f"WARNING 单片合成失败，回落逐段合成：{_e}", flush=True)
                single_ok = False; files = []
        if not single_ok:
            for k, (path, st, en) in enumerate(seq):
                check_stop()
                so = dict(opts); so["flip_index"] = k
                if smart and opts.get("auto_subtitle"):
                    _ct = seg_text(path, st, en) or cue_text_for(path, st, en)
                    if _ct: so["subtitle"] = _ct
                out = TMP / f"mix_{stamp}_{n}_{k}.mp4"; export_segment(path, st, en, so, out); files.append(out)
            concat_files(files, final, co)
        try:
            if job["audio_pick"]:
                ap = job["audio_pick"]; tmpf = TMP / f"mix_{stamp}_{n}_aud.mp4"
                run(["ffmpeg", "-y", "-i", str(final), "-stream_loop", "-1", "-i", ap, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-shortest", str(tmpf)]); tmpf.replace(final)
            elif job["music_pick"]:
                mp = job["music_pick"]; tmpf = TMP / f"mix_{stamp}_{n}_mus.mp4"; vol = float(opts.get("bgvol") or 0.3)
                _fgv = float(opts.get("fgvol") or 1); _fd = float(probe(final).get("duration") or 0)
                _fgf = f"[0:a]volume={_fgv}" + (f",afade=t=in:st=0:d=1,afade=t=out:st={max(0,_fd-1):.2f}:d=1" if opts.get("fg_fade") else "") + "[fg]"
                _bgf = f"[1:a]volume={vol}" + (f",afade=t=in:st=0:d=1,afade=t=out:st={max(0,_fd-1):.2f}:d=1" if opts.get("bg_fade") else "") + "[bg]"
                run(["ffmpeg", "-y", "-i", str(final), "-stream_loop", "-1", "-i", mp, "-filter_complex", f"{_fgf};{_bgf};[fg][bg]amix=inputs=2:duration=first[a]", "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-shortest", str(tmpf)]); tmpf.replace(final)
        except Exception as _e:
            print(f"WARNING 替换音频/背景音乐失败，成片保留原声：{_e}", flush=True)
        if hi > 0 and not single_ok:
            try:
                _d = float(probe(final).get("duration") or 0)
                if _d > hi and smart and len(files) > 2:
                    _t = TMP / f"mix_{stamp}_{n}_clamp.mp4"; concat_files(files[:-2] + files[-1:], _t, dict(opts, transition="none")); _t.replace(final)
                elif _d > hi:
                    _t = TMP / f"mix_{stamp}_{n}_clamp.mp4"; export_segment(str(final), 0, max(0.5, hi - 0.05), dict(opts), _t); _t.replace(final)
                elif _d < lo:
                    _need = lo - _d + 0.3
                    if smart:
                        # v5.73: 导出后补垫改为循环（最多 8 次），走 _seq_with_cand
                        # （只插得进接头关的段），每次只导新增段、插到对应位置；
                        # 补不够就大声警告（素材池已用尽或接头关全拒），不静默出短片，
                        # 也不回落到未过门控的随机片段。
                        _pad_tries = 0
                        _reused_pad = set()
                        while _d < lo and _pad_tries < 8:
                            _pad_tries += 1
                            _usedset = {(s[0], round(s[1], 3)) for s in seq}
                            _pc = [c for c in pool if (c[0], round(c[1], 3)) not in _usedset and role_of(seg_text(c[0], c[1], c[2])) not in ("problem", "proof") and stage_of(seg_text(c[0], c[1], c[2])) != 3]
                            _fitted = None
                            for _cand in _pc:
                                if (_cand[0], round(_cand[1], 3)) in _usedset:
                                    continue
                                _fitted = _seq_with_cand(list(seq), _cand)
                                if _fitted is not None:
                                    break
                            _is_reuse = False
                            if _fitted is None:
                                # v5.73-fix: 同上，导出后补垫也允许复用兜底，同一段只复用一次
                                _pc2 = [c for c in pool if (c[0], round(c[1], 3)) not in _reused_pad and role_of(seg_text(c[0], c[1], c[2])) not in ("problem", "proof") and stage_of(seg_text(c[0], c[1], c[2])) != 3]
                                for _cand in _pc2:
                                    _fitted = _seq_with_cand(list(seq), _cand)
                                    if _fitted is not None:
                                        _is_reuse = True
                                        _reused_pad.add((_cand[0], round(_cand[1], 3)))
                                        break
                            if _fitted is None:
                                break
                            _old_keys = {(s[0], round(s[1], 3)) for s in seq}
                            _new_seg = None
                            _new_idx = None
                            for _i, _s in enumerate(_fitted):
                                if (_s[0], round(_s[1], 3)) not in _old_keys:
                                    _new_seg = _s
                                    _new_idx = _i
                                    break
                            if _new_seg is None:
                                break
                            _x = TMP / f"mix_{stamp}_{n}_pad{_pad_tries}.mp4"
                            export_segment(_new_seg[0], _new_seg[1], _new_seg[2], dict(opts), _x)
                            files.insert(_new_idx, _x)
                            seq = _fitted
                            _t = TMP / f"mix_{stamp}_{n}_pad2_{_pad_tries}.mp4"
                            concat_files(files, _t, dict(opts, transition="none"))
                            _t.replace(final)
                            _d = float(probe(final).get("duration") or 0)
                        if _d < lo:
                            print(f"WARNING render n={n} SHORT_OUTPUT dur={_d:.1f}s < lo={lo}s after {_pad_tries} pad tries (pool exhausted or gate rejected all candidates) — 素材不够，请补充素材", flush=True)
                            _pg = opts.get("progress")
                            if callable(_pg):
                                try:
                                    _pg(f"警告：第 {n+1} 条成品仅 {_d:.1f} 秒，未达到下限 {lo} 秒（素材池已用尽或接头关全拒），请补充素材", 0)
                                except Exception:
                                    pass
                        raise StopIteration
                    _it = rng2.choice(items); _inf = probe(_it["path"]); _s2, _e2 = auto_segment(_inf, dict(opts, duration_mode="random"), rng2)
                    _e2 = min(_e2, _s2 + _need); _x = TMP / f"mix_{stamp}_{n}_pad.mp4"; export_segment(_it["path"], _s2, _e2, dict(opts), _x)
                    _t = TMP / f"mix_{stamp}_{n}_pad2.mp4"; concat_files([final, _x], _t, dict(opts, transition="none")); _t.replace(final)
            except Exception: pass
        _prog = opts.get("progress")
        if callable(_prog):
            try: _prog(str(final))
            except Exception: pass
        return str(final)
    _threads = int(opts.get("threads") or 0)
    if _threads <= 0: _threads = _adaptive_threads()
    _threads = max(1, min(_threads, _adaptive_threads()))
    if _threads > 1 and len(jobs) > 1:
        from concurrent.futures import ThreadPoolExecutor as _TPE
        with _TPE(max_workers=_threads) as _ex: results = list(_ex.map(render, jobs))
    else:
        results = [render(j) for j in jobs]
    if smart and hi > 0 and len(results) > 1:
        _seen = []
        for _j, _r in zip(jobs, results):
            _d = float(probe(_r).get("duration") or 0)
            if any(abs(_d - _s) < 0.5 for _s in _seen):
                _seq4 = _j.get("_seq4")
                if not _seq4:
                    _seq4 = []
                    for (path, st, en) in _j["seq"]:
                        _ct = seg_text(path, st, en) or cue_text_for(path, st, en) if opts.get("auto_subtitle") else ""
                        _seq4.append((path, st, en, _ct))
                    _seq4 = [s for s in _seq4 if stage_of(seg_text(s[0], s[1], s[2])) != 3] + [s for s in _seq4 if stage_of(seg_text(s[0], s[1], s[2])) == 3]
                for _k in range(len(_seq4) - 1, 0, -1):
                    _cand = _seq4[:_k] + _seq4[_k + 1:]
                    if not _cand or stage_of(seg_text(_cand[-1][0], _cand[-1][1], _cand[-1][2])) != 3: continue
                    if sum(s[2] - s[1] for s in _cand) < lo: continue
                    _tmp = TMP / f"distinct_{stamp}_{_j['n']}.mp4"
                    try:
                        export_mix_single(_cand, _j["co"], _tmp)
                        _nd = float(probe(_tmp).get("duration") or 0)
                        if _nd >= lo and not any(abs(_nd - _s) < 0.5 for _s in _seen):
                            _tmp.replace(Path(_r)); _d = _nd; break
                    except Exception: pass
            _seen.append(_d)
    return results

def op_extract_audio(path, opts):
    out = OUT / f"{int(time.time())}_{Path(path).stem[:24]}.mp3"; run(["ffmpeg", "-y", "-i", str(path), "-vn", "-c:a", "libmp3lame", "-q:a", "2", str(out)]); return [str(out)]

def op_extract_frames(path, opts):
    folder = OUT / f"frames_{int(time.time())}"; folder.mkdir(parents=True, exist_ok=True); fps = opts.get("fps") or "1/2"
    run(["ffmpeg", "-y", "-i", str(path), "-vf", f"fps={fps}", "-q:v", "3", str(folder / "frame_%05d.jpg")]); return [str(folder)]

def op_convert(path, opts):
    fmt = (opts.get("format") or "mp4").lower().strip("."); out = OUT / f"{int(time.time())}_{Path(path).stem[:24]}.{fmt}"
    if fmt in ("mp3", "wav", "m4a", "aac"): run(["ffmpeg", "-y", "-i", str(path), "-vn", str(out)])
    else: run(["ffmpeg", "-y", "-i", str(path), "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)])
    return [str(out)]

def op_image_video(image, opts):
    dur = float(opts.get("seconds") or 5); out = OUT / f"{int(time.time())}_image_video.mp4"; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,format=yuv420p" + subtitle_filter(opts.get("subtitle", ""))
    run(["ffmpeg", "-y", "-loop", "1", "-i", str(image), "-t", str(dur), "-vf", vf, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-pix_fmt", "yuv420p", str(out)]); return [str(out)]

def op_long_image(image, opts):
    dur = float(opts.get("seconds") or 8); out = OUT / f"{int(time.time())}_long_image.mp4"; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    vf = f"scale={w}:-1,crop={w}:{h}:0:'(in_h-{h})*t/{dur}',fps=30,format=yuv420p"
    run(["ffmpeg", "-y", "-loop", "1", "-i", str(image), "-t", str(dur), "-vf", vf, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-pix_fmt", "yuv420p", str(out)]); return [str(out)]

def op_scene_split(path, opts):
    # 不用ffprobe lavfi movie='路径'：Windows盘符/单引号会让filter解析失败
    info = probe(path)
    try: thr = float(opts.get("scene_threshold") or 0.35)
    except Exception: thr = 0.35
    thr = max(0.05, min(0.95, thr))
    r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-v", "info", "-i", str(path),
                        "-vf", f"select='gt(scene,{thr})',showinfo", "-f", "null", "-"],
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, encoding="utf-8", errors="replace", timeout=900,
                       creationflags=_NW, startupinfo=_SI)
    cuts = [0.0] + [float(x) for x in re.findall(r"pts_time:([0-9.]+)", r.stderr or "")] + [info["duration"]]
    cuts = sorted(set(round(x, 3) for x in cuts if 0 <= x <= info["duration"]))
    files = []
    for i in range(len(cuts)-1):
        if cuts[i+1] - cuts[i] < 0.3: continue
        out = OUT / f"{int(time.time())}_scene_{i+1:02d}.mp4"; export_segment(path, cuts[i], cuts[i+1], opts, out); files.append(str(out))
    return files or [str(export_segment(path, 0, info["duration"], opts, OUT / f"{int(time.time())}_scene_01.mp4"))]

def op_fixed_slice(path, opts):
    info = probe(path); step = max(0.3, float(opts.get("seconds") or 15)); files = []; t = 0; i = 1
    while t < info["duration"]:
        out = OUT / f"{int(time.time())}_slice_{i:02d}.mp4"; export_segment(path, t, min(info["duration"], t+step), opts, out); files.append(str(out)); t += step; i += 1
    return files

def op_silence_split(path, opts):
    p = subprocess.run([_ffmpeg_bin(), "-nostdin", "-i", str(path), "-af", f"silencedetect=noise={opts.get('noise') or '-35dB'}:d={opts.get('silence_seconds') or 0.6}", "-f", "null", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", p.stderr)]; ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", p.stderr)]
    info = probe(path); cuts = [0.0]
    for s, e in zip(starts, ends): cuts.append(round((s+e)/2, 3))
    cuts.append(info["duration"]); files = []
    for i in range(len(cuts)-1):
        if cuts[i+1]-cuts[i] < 0.3: continue
        out = OUT / f"{int(time.time())}_pause_{i+1:02d}.mp4"; export_segment(path, cuts[i], cuts[i+1], opts, out); files.append(str(out))
    return files or op_fixed_slice(path, opts)

def op_subtitle_burn(path, opts):
    srt = opts.get("srt_path") or ""
    if not srt or not Path(srt).exists(): raise ValueError("请填写存在的SRT字幕路径")
    out = OUT / f"{int(time.time())}_subtitle.mp4"; vf = ratio_filter(opts.get("ratio", "9:16")) + f",subtitles='{_esc(srt)}'"
    run(["ffmpeg", "-y", "-i", str(path), "-vf", vf, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)]); return [str(out)]

def _ts_to_sec(ts):
    ts = ts.strip().replace(",", "."); parts = ts.split(":")
    if len(parts) == 3: h, m, s = parts
    elif len(parts) == 2: h, m, s = "0", parts[0], parts[1]
    else: raise ValueError(f"字幕时间格式不对：{ts}")
    return int(h) * 3600 + int(m) * 60 + float(s)

def parse_subtitles(path):
    text = Path(path).read_text(encoding="utf-8-sig", errors="ignore").replace("\r\n", "\n")
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = [l.strip() for l in block.strip().split("\n") if l.strip() != ""]
        ti = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if ti is None: continue
        a, b = lines[ti].split("-->", 1); b = b.strip().split()[0]
        body = re.sub(r"<[^>]+>", "", " ".join(lines[ti+1:])).strip()
        if body: cues.append((_ts_to_sec(a), _ts_to_sec(b), body))
    if not cues: raise ValueError("字幕文件里没有可识别的字幕条目（支持SRT/VTT）")
    return cues

def _fmt_ts(sec, comma=True):
    ms = int(round(max(0.0, float(sec or 0)) * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{',' if comma else '.'}{ms:03d}"

def op_subtitle_convert(srt_or_opts, opts=None):
    # 兼容两种调用：do_op传(opts)，旧分发传(srt_path, opts)。此前同名函数定义两次，
    # 后者覆盖前者，do_op的单参调用直接TypeError，字幕互转功能整体不可用。
    if opts is None:
        opts = srt_or_opts or {}; src = opts.get("srt_path") or opts.get("image_path") or ""
    else:
        src = srt_or_opts or opts.get("srt_path") or ""
    if not src or not Path(src).exists(): raise ValueError("请填写存在的字幕路径（SRT/VTT）")
    fmt = (opts.get("format") or "vtt").lower().strip(".")
    if fmt not in ("srt", "vtt", "ass", "txt"): raise ValueError("字幕目标格式只支持 srt/vtt/ass/txt")
    cues = parse_subtitles(src); out = OUT / f"{int(time.time())}_{Path(src).stem[:24]}.{fmt}"
    if fmt == "srt": txt = "\n\n".join(f"{i+1}\n{_fmt_ts(s)} --> {_fmt_ts(e)}\n{t}" for i, (s, e, t) in enumerate(cues)) + "\n"
    elif fmt == "vtt": txt = "WEBVTT\n\n" + "\n\n".join(f"{_fmt_ts(s, False)} --> {_fmt_ts(e, False)}\n{t}" for s, e, t in cues) + "\n"
    elif fmt == "txt": txt = "\n".join(t for _, _, t in cues) + "\n"
    else:
        head = "[Script Info]\nTitle: converted\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 1280\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Microsoft YaHei,48,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,3,0,2,20,20,60,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        def ats(sec):
            cs = int(round(sec * 100)); h, cs = divmod(cs, 360000); m, cs = divmod(cs, 6000); s, cs = divmod(cs, 100); return f"{h}:{m:02d}:{s:02d}.{cs:02d}"
        txt = head + "\n".join(f"Dialogue: 0,{ats(s)},{ats(e)},Default,,0,0,0,,{t}" for s, e, t in cues) + "\n"
    out.write_text(txt, encoding="utf-8"); return [str(out)]

def op_subtitle_slice(path, opts):
    srt = opts.get("srt_path") or ""
    if not srt or not Path(srt).exists(): raise ValueError("请填写存在的SRT/VTT字幕路径")
    cues = parse_subtitles(srt); info = probe(path); pad = max(0.0, min(float(opts.get("pad") or 0), 2.0)); files = []
    for i, (s, e, t) in enumerate(cues):
        s2, e2 = max(0.0, s - pad), min(info["duration"], e + pad)
        if e2 - s2 < 0.3: continue
        out = OUT / f"{int(time.time())}_subslice_{i+1:03d}.mp4"; export_segment(path, s2, e2, opts, out); files.append(str(out))
    if not files: raise ValueError("字幕时间与视频时长对不上，没有可切的片段")
    return files

def op_audio_normalize(path, opts):
    if not probe(path)["has_audio"]: raise ValueError("这个素材没有音频轨，无法做响度统一")
    out = OUT / f"{int(time.time())}_{Path(path).stem[:24]}_loudnorm.mp4"
    run(["ffmpeg", "-y", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", str(out)])
    return [str(out)]

def op_text_video(opts):
    dur = float(opts.get("seconds") or 5); out = OUT / f"{int(time.time())}_text_video.mp4"; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); text = opts.get("subtitle") or "文字视频"
    tf = TMP / f"text_{int(time.time()*1000)}.txt"; tf.write_text(text, encoding="utf-8")
    vf = f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize=54:fontcolor=white:borderw=3:x='w-mod(t*120\\,w+text_w)':y=(h-text_h)/2"
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r=30:d={dur}", "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)]); return [str(out)]

def parse_srt(path):
    """SRT/VTT统一解析（旧实现只认HH:MM:SS，VTT的MM:SS.mmm整文件解析为空）。"""
    if not path or not Path(path).exists(): return []
    try: return parse_subtitles(path)
    except Exception: return []

def fmt_srt_time(t):
    return _fmt_ts(max(0.0, float(t or 0)))

def op_chroma_overlay(bg, green, opts):
    out = OUT / f"{int(time.time())}_chroma.mp4"; sim = float(opts.get("similarity") or 0.13); blend = float(opts.get("blend") or 0.02); x = int(float(opts.get("x") or 0)); y = int(float(opts.get("y") or 0))
    opac = min(1.0, max(0.0, float(opts.get("opacity") or 1.0))); sc = float(opts.get("scale_pct") or 100) / 100
    fc = f"[1:v]scale=iw*{sc}:ih*{sc},chromakey=0x00FF00:{sim}:{blend},format=yuva420p,colorchannelmixer=aa={opac}[fg];[0:v][fg]overlay={x}:{y}:shortest=1,format=yuv420p"
    _bd = float(probe(bg).get("duration") or 0) or float(opts.get("seconds") or 5)
    _gin = ["-loop", "1", "-framerate", "30", "-t", f"{_bd:.3f}", "-i", str(green)] if _is_image(green) else ["-stream_loop", "-1", "-i", str(green)]
    run(["ffmpeg", "-y", "-i", str(bg)] + _gin + ["-filter_complex", fc, "-t", f"{_bd:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-c:a", "aac", "-shortest", str(out)]); return [str(out)]

def op_image_effect(image, opts):
    dur = float(opts.get("seconds") or 3); out = OUT / f"{int(time.time())}_image_effect.mp4"; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); effect = opts.get("effect") or "zoom_in"; frames = int(dur*30)
    if effect == "zoom_out": z = f"zoompan=z='max(1.5-0.0015*on,1)':d={frames}:s={w}x{h}:fps=30"
    elif effect == "pan_left": z = f"scale={int(w*1.2)}:{h},crop={w}:{h}:'(in_w-{w})*t/{dur}':0,fps=30"
    elif effect == "shake": z = f"scale={int(w*1.05)}:{int(h*1.05)},crop={w}:{h}:'(in_w-{w})/2+sin(t*40)*8':'(in_h-{h})/2+cos(t*37)*8',fps=30"
    else: z = f"zoompan=z='min(1+0.0015*on,1.5)':d={frames}:s={w}x{h}:fps=30"
    run(["ffmpeg", "-y", "-loop", "1", "-i", str(image), "-t", str(dur), "-vf", z+",format=yuv420p", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-pix_fmt", "yuv420p", str(out)]); return [str(out)]

def split_ranges(duration, opts):
    mode = opts.get("split_mode") or "fixed"; rng = random.Random(int(opts.get("seed") or 7))
    if mode == "average":
        n = max(1, int(float(opts.get("parts") or 4))); step = duration/n; return [(i*step, min(duration, (i+1)*step)) for i in range(n)]
    if mode == "random":
        out=[]; t=0
        _lo = max(0.2, float(opts.get("dur_min") or 1.5)); _hi = max(_lo, float(opts.get("dur_max") or 2))
        while t < duration:
            seg = rng.uniform(_lo, _hi); out.append((t, min(duration, t+seg))); t += seg
        return out
    if mode == "head_percent":
        return [(0, duration*float(opts.get("percent") or 20)/100)]
    if mode == "tail":
        sec=float(opts.get("seconds") or 5); return [(max(0,duration-sec), duration)]
    if mode == "start":
        st=float(opts.get("start") or 0); sec=float(opts.get("seconds") or 5); return [(st, min(duration, st+sec))]
    step=max(0.3, float(opts.get("seconds") or 15)); return [(t, min(duration,t+step)) for t in [i*step for i in range(int(duration//step)+1)] if t<duration]

def op_split_modes(path, opts, audio=False):
    info=probe(path); files=[]
    for i,(a,b) in enumerate(split_ranges(info["duration"], opts),1):
        if b-a<0.2: continue
        if audio:
            out=OUT/f"{int(time.time())}_audio_split_{i:02d}.mp3"; run(["ffmpeg","-y","-ss",str(a),"-to",str(b),"-i",str(path),"-vn","-c:a","libmp3lame","-q:a","2",str(out)])
        else:
            out=OUT/f"{int(time.time())}_split_{i:02d}.mp4"; export_segment(path,a,b,opts,out)
        files.append(str(out))
    return files

def op_classify(folder, opts):
    root=Path(folder); outroot=OUT/f"classified_{int(time.time())}"; outroot.mkdir(parents=True,exist_ok=True); count=0
    for p in root.rglob("*"):
        if not p.is_file(): continue
        group="other"
        if p.suffix.lower() in VIDEO_EXT:
            try:
                info=probe(p); group="landscape" if info["width"]>info["height"] else "portrait" if info["height"]>info["width"] else "square"
            except Exception: group="unknown"
        elif p.suffix.lower() in (".jpg",".jpeg",".png",".webp",".gif"): group="images"
        dest=outroot/group; dest.mkdir(exist_ok=True); shutil.copy2(p,dest/p.name); count+=1
    return [str(outroot)]

def op_image_convert(image, opts):
    fmt=(opts.get("format") or "png").lower().strip("."); out=OUT/f"{int(time.time())}_image.{fmt}"; run(["ffmpeg","-y","-i",str(image),str(out)]); return [str(out)]

def op_image_crop_ratio(image, opts):
    w,h=RATIOS.get(opts.get("ratio","9:16"),(720,1280)); fmt=(opts.get("format") or "png").lower().strip("."); out=OUT/f"{int(time.time())}_image_ratio.{fmt}"
    run(["ffmpeg","-y","-i",str(image),"-vf",f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",str(out)]); return [str(out)]

def op_image_text(image, opts):
    out=OUT/f"{int(time.time())}_image_text.png"; run(["ffmpeg","-y","-i",str(image),"-vf",subtitle_filter(opts.get("subtitle") or "文字", opts).lstrip(","),str(out)]); return [str(out)]

def op_live_slice(path, opts):
    srt=opts.get("srt_path") or str(Path(path).with_suffix(".srt")); cues=parse_srt(srt)
    if not cues: raise ValueError("没找到可用字幕：请填写SRT/VTT路径，或把同名字幕放在视频旁边")
    gap=float(opts.get("gap_ms") or 500)/1000; minsec=float(opts.get("min_seconds") or 10); groups=[]
    for a,b,t in cues:
        if groups and (a-groups[-1][1]<=gap or b-a<minsec): groups[-1]=(groups[-1][0],b,groups[-1][2]+" "+t)
        else: groups.append((a,b,t))
    files=[]
    for i,(a,b,t) in enumerate(groups,1):
        out=OUT/f"{int(time.time())}_live_{i:02d}.mp4"; export_segment(path,a,b,opts,out); files.append(str(out))
    return files

def op_loop_synth(path, opts):
    info=probe(path); target=float(opts.get("seconds") or 15); out=OUT/f"{int(time.time())}_loop.mp4"
    lc=int(float(opts.get("loop_count") or 0))
    if lc>0: target=info["duration"]*lc
    loops=max(1,int(target/max(info["duration"],0.1))+1)
    run(["ffmpeg","-y","-stream_loop",str(loops),"-i",str(path),"-t",str(target),"-vf",ratio_filter(opts.get("ratio","9:16")),"-c:v","libx264","-crf","23","-preset","medium","-c:a","aac",str(out)]); return [str(out)]

def op_audio_process(path, opts):
    out=OUT/f"{int(time.time())}_audio_process.mp3"; af=[]
    if opts.get("volume"): af.append(f"volume={opts['volume']}")
    if opts.get("speed"): af.append(f"atempo={opts['speed']}")
    if opts.get("loudnorm"): af.append("loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000")
    if not af: af=["loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000"]
    run(["ffmpeg","-y","-i",str(path),"-vn","-af",",".join(af),"-c:a","libmp3lame","-q:a","2",str(out)]); return [str(out)]

def op_text_merge_split(opts):
    text=opts.get("subtitle") or ""; mode=opts.get("split_mode") or "line"; folder=OUT/f"text_{int(time.time())}"; folder.mkdir(parents=True,exist_ok=True)
    parts=[x.strip() for x in text.splitlines() if x.strip()] if mode=="line" else [x.strip() for x in re.split(r"[。！？!?；;]", text) if x.strip()]
    for i,part in enumerate(parts,1): (folder/f"{i:03d}.txt").write_text(part,encoding="utf-8")
    return [str(folder)]

def op_add_audio(path, audio, opts):
    out=OUT/f"{int(time.time())}_add_audio.mp4"; run(["ffmpeg","-y","-i",str(path),"-i",str(audio),"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-shortest",str(out)]); return [str(out)]

def op_subtitle_shift(srt, opts):
    shift=float(opts.get("seconds") or 0); cues=parse_srt(srt or opts.get("srt_path") or "")
    if not cues: raise ValueError("请填写存在的字幕文件（SRT/VTT）")
    out=OUT/f"{int(time.time())}_shifted.srt"
    out.write_text("\n\n".join(f"{i}\n{fmt_srt_time(max(0,a+shift))} --> {fmt_srt_time(max(0,b+shift))}\n{t}" for i,(a,b,t) in enumerate(cues,1)),encoding="utf-8"); return [str(out)]

def op_inventory(items, opts):
    files=[]
    for i,it in enumerate(items):
        info=probe(it["path"]); out=TMP/f"inv_{int(time.time())}_{i}.mp4"; export_segment(it["path"],0,info["duration"],opts,out)
        tf=TMP/f"inv_t_{int(time.time()*1000)}.txt"; tf.write_text(f"{i+1}. {Path(it['path']).stem}",encoding="utf-8")
        titled=TMP/f"inv_{int(time.time())}_{i}_t.mp4"
        run(["ffmpeg","-y","-i",str(out),"-vf",f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize=42:fontcolor=white:borderw=3:x=24:y=24","-c:v","libx264","-crf","23","-preset","medium","-c:a","aac",str(titled)]); files.append(titled)
    final=OUT/f"{int(time.time())}_inventory.mp4"; concat_files(files,final,opts); return [str(final)]

def op_subtitle_extract(path, opts):
    """字幕提取：优先本地faster-whisper（环境变量WHISPER_PYTHON或软件目录whisper-venv），
    没有就用随软件的SenseVoice转写。旧版硬编码开发机路径，用户电脑上必失败。"""
    out = OUT / f"{int(time.time())}_subtitle.srt"
    cands = [os.environ.get("WHISPER_PYTHON") or "",
             str(BASE / "whisper-venv" / "Scripts" / "python.exe"),
             str(BASE / "whisper-venv" / "bin" / "python")]
    py = next((c for c in cands if c and Path(c).exists()), "")
    if py:
        wav = TMP / _uniq("asr", ".wav"); script = TMP / _uniq("asr", ".py")
        run(["ffmpeg", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
        script.write_text("from faster_whisper import WhisperModel\nimport sys\nm=WhisperModel('tiny', device='cpu', compute_type='int8')\nsegs,_=m.transcribe(sys.argv[1], language='zh')\n\ndef f(t):\n h=int(t//3600); m=int((t%3600)//60); s=t%60; return f'{h:02d}:{m:02d}:{s:06.3f}'.replace('.',',')\nwith open(sys.argv[2],'w',encoding='utf-8') as o:\n i=0\n for s in segs:\n  t=s.text.strip()\n  if not t or s.end<=s.start: continue\n  i+=1; o.write(f'{i}\\n{f(s.start)} --> {f(s.end)}\\n{t}\\n\\n')\n", encoding="utf-8")
        run([py, "-u", str(script), str(wav), str(out)])
        return [str(out)]
    cues = get_transcript(path, opts)
    if not cues:
        raise ValueError("字幕提取失败：本地Whisper未安装，内置语音模型也未就绪或素材无人声")
    out.write_text("\n\n".join(f"{i}\n{fmt_srt_time(a)} --> {fmt_srt_time(max(b, a + 0.1))}\n{t}"
                                 for i, (a, b, t) in enumerate(cues, 1)) + "\n", encoding="utf-8")
    return [str(out)]


def _seg(path,a,b,opts,name):
    out=TMP/f"{name}_{int(time.time()*1000)}.mp4"; export_segment(path,a,b,opts,out); return out

def op_allocate(folder,opts):
    root=Path(folder); outroot=OUT/f"allocate_{int(time.time())}"; outroot.mkdir(parents=True,exist_ok=True)
    files=[x for x in root.rglob("*") if x.is_file()]; per=max(1,int(float(opts.get("parts") or 5)))
    for i,f in enumerate(files):
        d=outroot/f"group_{i//per+1:02d}"; d.mkdir(exist_ok=True); shutil.copy2(f,d/f.name)
    return [str(outroot)]

def op_image_grid_split(image,opts):
    n=int(float(opts.get("parts") or 4)); cols=2 if n<=4 else 3; rows=(n+cols-1)//cols; outdir=OUT/f"grid_split_{int(time.time())}"; outdir.mkdir(parents=True,exist_ok=True)
    run(["ffmpeg","-y","-i",str(image),"-vf",f"crop=iw/{cols}:ih/{rows}:mod(n\\,{cols})*iw/{cols}:floor(n/{cols})*ih/{rows}","-frames:v",str(n),str(outdir/"tile_%02d.png")]); return [str(outdir)]

def op_image_grid_join(opts):
    folder=Path(opts.get("image_path") or ""); imgs=[x for x in folder.rglob("*") if x.suffix.lower() in (".jpg",".jpeg",".png",".webp")][:9]
    if not imgs: raise ValueError("没有图片")
    cols=3; rows=(len(imgs)+cols-1)//cols; out=OUT/f"{int(time.time())}_grid_join.png"; inputs=[]; fc=""
    for i,im in enumerate(imgs): inputs+=["-i",str(im)]; fc+=f"[{i}:v]scale=360:360:force_original_aspect_ratio=increase,crop=360:360[v{i}];"
    fc+="".join(f"[v{i}]" for i in range(len(imgs)))+f"xstack=inputs={len(imgs)}:grid={cols}x{rows}:fill=black"
    run(["ffmpeg","-y",*inputs,"-filter_complex",fc,str(out)]); return [str(out)]

def op_video_crop_modes(path,opts):
    pct=float(opts.get("percent") or 80)/100; out=OUT/f"{int(time.time())}_crop.mp4"
    run(["ffmpeg","-y","-i",str(path),"-vf",f"crop=iw*{pct}:ih*{pct}:(iw-iw*{pct})/2:(ih-ih*{pct})/2,fps=30,format=yuv420p","-c:v","libx264","-crf","23","-preset","medium","-c:a","aac",str(out)]); return [str(out)]

def op_smart_ratio(path,opts):
    w,h=RATIOS.get(opts.get("ratio","9:16"),(720,1280)); out=OUT/f"{int(time.time())}_smart_ratio.mp4"
    run(["ffmpeg","-y","-i",str(path),"-vf",f"scale={int(w*1.25)}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:'(in_w-{w})*(0.5+0.5*sin(t*0.5))':'(in_h-{h})/2',fps=30,format=yuv420p","-c:v","libx264","-crf","23","-preset","medium","-c:a","aac",str(out)]); return [str(out)]

def op_frame_template(path,opts):
    info=probe(path); cuts=split_ranges(info["duration"],opts); out=OUT/f"{int(time.time())}_frame_template.json"
    out.write_text(json.dumps({"source":str(path),"cuts":cuts},ensure_ascii=False),encoding="utf-8"); return [str(out)]

def op_same_frame(path,opts):
    tpl=json.loads(Path(opts.get("srt_path") or "").read_text(encoding="utf-8")); files=[]
    for a,b in tpl.get("cuts",[]): files.append(_seg(path,float(a),float(b),opts,"sameframe"))
    out=OUT/f"{int(time.time())}_same_frame.mp4"; concat_files(files,out,opts); return [str(out)]

def op_split_screen(items,opts):
    count=int(float(opts.get("parts") or 4)); o=dict(opts); o["grid_cols"]=2 if count<=4 else 3 if count<=9 else 4
    return [str(export_grid(items[:count],o))]

def op_three_screen(items,opts):
    o=dict(opts); o["grid_cols"]=1; return [str(export_grid(items[:3],o))]

def op_storyboard(items,opts):
    files=[]
    for it in items:
        info=probe(it["path"]); files.append(_seg(it["path"],0,min(info["duration"],float(opts.get("seconds") or 5)),opts,"story"))
    out=OUT/f"{int(time.time())}_storyboard.mp4"; concat_files(files,out,opts); return [str(out)]

def op_independent(items,opts):
    outs=[]
    for i,it in enumerate(items):
        info=probe(it["path"]); out=OUT/f"{int(time.time())}_independent_{i+1:02d}.mp4"; export_segment(it["path"],0,info["duration"],opts,out); outs.append(str(out))
    return outs

def op_multi_process(path,opts):
    out=OUT/f"{int(time.time())}_multi.mp4"; speed=float(opts.get("speed") or 1)
    parts=[]
    if opts.get("flip") in (True, "flip", "hflip", "1"): parts.append("hflip")
    rot=int(float(opts.get("rotate") or 0))
    if rot==90: parts.append("transpose=1")
    elif rot==180: parts.append("hflip,vflip")
    elif rot==270: parts.append("transpose=2")
    parts.append(f"setpts=PTS/{speed}")
    cp={"vivid":"eq=saturation=1.35:contrast=1.08","warm":"colorbalance=rs=.12:gs=.04:bs=-.12,eq=saturation=1.1","cool":"colorbalance=rs=-.1:bs=.12,eq=saturation=1.05","soft":"eq=brightness=.03:contrast=.95:saturation=.9","bw":"hue=s=0"}.get(opts.get("color_preset") or opts.get("color") or "none")
    if cp: parts.append(cp)
    wm=(opts.get("watermark") or "").strip()
    if wm:
        wf=TMP/f"wm_{int(time.time()*1000)}.txt"; wf.write_text(wm,encoding="utf-8")
        parts.append(f"drawtext={_font_arg()}textfile='{_esc(str(wf))}':expansion=none:fontsize=30:fontcolor=white@0.7:borderw=2:x=w-text_w-20:y=20")
    fps=int(float(opts.get("fps") or 30)); parts.append(f"fps={fps}"); parts.append("format=yuv420p")
    vf=",".join(parts); af=f"atempo={speed}" if 0.5<=speed<=2 else "anull"
    codec="libx265" if (opts.get("codec") or "h264")=="h265" else "libx264"
    run(["ffmpeg","-y","-i",str(path),"-vf",vf,"-af",af,"-c:v",codec,"-crf","23","-preset","medium","-c:a","aac",str(out)]); return [str(out)]

def op_mv_make(items,opts):
    audio=opts.get("image_path") or ""; files=[]
    for it in items:
        info=probe(it["path"]); files.append(_seg(it["path"],0,info["duration"],opts,"mv"))
    base=TMP/f"mv_base_{int(time.time())}.mp4"; concat_files(files,base,opts); return op_add_audio(base,audio,opts)

def op_overlay_blend(path,opts):
    top=opts.get("image_path") or ""; out=OUT/f"{int(time.time())}_blend.mp4"
    opac=min(1.0,max(0.0,float(opts.get("opacity") or 0.5)))
    run(["ffmpeg","-y","-i",str(path),"-i",str(top),"-filter_complex",f"[1:v]format=yuva420p,colorchannelmixer=aa={opac}[top];[0:v][top]overlay=0:0:shortest=1,format=yuv420p","-c:v","libx264","-crf","23","-preset","medium","-c:a","aac",str(out)]); return [str(out)]

def op_spoken_insert(path,opts):
    ins=opts.get("image_path") or ""; at=float(opts.get("seconds") or 3); out=OUT/f"{int(time.time())}_spoken_insert.mp4"
    run(["ffmpeg","-y","-i",str(path),"-i",str(ins),"-filter_complex",f"[1:v]scale=240:-1[ins];[0:v][ins]overlay=W-w-20:20:enable='gte(t,{at})':shortest=1,format=yuv420p","-c:v","libx264","-crf","23","-preset","medium","-c:a","aac",str(out)]); return [str(out)]

def op_video_correct(path,opts):
    out=OUT/f"{int(time.time())}_correct.mp4"; run(["ffmpeg","-y","-i",str(path),"-vf","cropdetect=24:16:0,fps=30,format=yuv420p","-c:v","libx264","-crf","23","-preset","medium","-c:a","aac",str(out)]); return [str(out)]

def op_audio_mix(items,opts):
    rng=random.Random(int(opts.get("seed") or time.time_ns())); pool=list(items)
    if (opts.get("order") or "random")=="random": rng.shuffle(pool)
    seg_len=float(opts.get("seconds") or 0); parts=[]
    for x in pool:
        if seg_len>0:
            d=probe(x["path"])["duration"]; st=rng.uniform(0,max(0.0,d-seg_len)); part=TMP/f"amix_{int(time.time()*1000)}.mp3"
            run(["ffmpeg","-y","-ss",str(st),"-t",str(seg_len),"-i",str(x["path"]),"-vn","-c:a","libmp3lame","-q:a","2",str(part)]); parts.append(part)
        else: parts.append(Path(x["path"]))
    lst=TMP/f"amix_{int(time.time())}.txt"; lst.write_text("".join(f"file '{Path(x).resolve()}'\n" for x in parts),encoding="utf-8"); out=OUT/f"{int(time.time())}_audio_mix.mp3"
    run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(lst),"-c:a","libmp3lame","-q:a","2",str(out)]); return [str(out)]

def op_audio_highlight(path,opts):
    a=float(opts.get("start") or 0); b=a+float(opts.get("seconds") or 15); out=OUT/f"{int(time.time())}_highlight.mp3"
    run(["ffmpeg","-y","-ss",str(a),"-to",str(b),"-i",str(path),"-vn","-c:a","libmp3lame","-q:a","2",str(out)]); return [str(out)]

def op_cycle_display(path,opts):
    return op_spoken_insert(path,opts)

def op_quick_synth(items,opts):
    return op_storyboard(items,opts)

def op_same_order(items,opts):
    return op_storyboard(items,opts)

def op_single_mix(path,opts):
    try:
        import core2
        return core2.single_mix2(path, opts)
    except StoppedError:
        raise
    except Exception as e:
        print(f"WARNING 替换插入新核心异常，回落旧逻辑：{e}", flush=True)
    info=probe(path); cuts=split_ranges(info["duration"],dict(opts,split_mode="average",parts=4)); files=[_seg(path,a,b,opts,"single") for a,b in reversed(cuts)]
    out=OUT/f"{int(time.time())}_single_mix.mp4"; concat_files(files,out,opts); return [str(out)]

def op_bilingual(opts):
    a=parse_srt(opts.get("srt_path") or ""); b=parse_srt(opts.get("image_path") or "")
    if not a: raise ValueError("请填写存在的第一份字幕文件（SRT/VTT）")
    if not b: raise ValueError("请填写存在的第二份字幕文件（SRT/VTT）")
    out=OUT/f"{int(time.time())}_bilingual.srt"
    lines=[]
    for i,(st,en,t) in enumerate(a,1):
        t2=b[i-1][2] if i-1<len(b) else ""; lines.append(f"{i}\n{fmt_srt_time(st)} --> {fmt_srt_time(en)}\n{t}\n{t2}")
    out.write_text("\n\n".join(lines),encoding="utf-8"); return [str(out)]

def op_draft_manifest(items,opts):
    folder=OUT/f"draft_manifest_{int(time.time())}"; folder.mkdir(parents=True,exist_ok=True)
    manifest={"note":"本地草稿清单，非剪映可导入草稿","clips":[{"path":x["path"],"segments":x.get("segments") or []} for x in items]}
    (folder/"draft_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8"); return [str(folder)]

def _set_out(opts):
    global OUT
    od = str((opts or {}).get("output_dir") or "").strip()
    if not od:
        OUT = BASE / "outputs"  # 不沿用上一次请求的目录（旧版会把成品写进上次的文件夹）
        OUT.mkdir(parents=True, exist_ok=True); return
    d = Path(od).expanduser()
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise ValueError(f"保存目录打不开：{od}，请重新选择保存文件夹")
    if not d.is_dir():
        raise ValueError(f"保存目录打不开：{od}，请重新选择保存文件夹")
    OUT = d


def _sub_segment(sub, start, length, opts, name):
    ext = Path(sub).suffix.lower()
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        out = TMP / f"{name}_{int(time.time()*1000)}.mp4"; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
        eff = opts.get("sub_effect") or "zoom"
        if eff == "move":
            vf = f"scale={w*2}:{h*2},crop={w}:{h}:'(in_w-{w})*t/{max(length,0.1)}':'(in_h-{h})/2',fps=30,format=yuv420p"
        else:
            vf = f"scale={w*2}:{h*2},zoompan=z='min(zoom+0.0015,1.3)':d={int(length*30)}:s={w}x{h}:fps=30,format=yuv420p"
        run(["ffmpeg", "-y", "-loop", "1", "-i", str(sub), "-t", str(length), "-vf", vf, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", "-shortest", str(out)])
        return out
    dur = probe(sub)["duration"]; start = min(start, max(0.0, dur - 0.3)); length = min(length, dur - start)
    return _seg(sub, start, start + length, opts, name)

def op_replace_insert(main, sub, opts):
    if not main or not Path(main).exists(): raise ValueError("请选择主视频")
    if not sub or not Path(sub).exists(): raise ValueError("请选择副视频/图片")
    mode = opts.get("ri_mode") or "insert"
    sub_start = float(opts.get("sub_start") or 0); sub_len = max(0.3, float(opts.get("sub_len") or 2))
    sub_gap = max(0.0, float(opts.get("sub_gap") or 0)); main_start = max(0.0, float(opts.get("main_start") or 3))
    main_len = max(0.3, float(opts.get("main_len") or 5)); opacity = min(1.0, max(0.0, float(opts.get("opacity") or 1.0)))
    mdur = probe(main)["duration"]; out = OUT / f"{int(time.time_ns() % 100000000000)}_replace_insert.mp4"
    if mode == "insert":
        # v5.74: 插入切点吸附到语音停顿（静音区间中点），不在说话中途切
        try:
            _sils = silence_intervals(main)
        except Exception:
            _sils = []
        def _snap_t(x):
            cand = [(ss + se) / 2 for ss, se in _sils if -1.2 <= (ss + se) / 2 - x <= 2.5]
            return min(cand, key=lambda c: abs(c - x)) if cand else x
        files = []; t = 0.0; k = 0; first = True
        while t < mdur - 0.05:
            seg_len = main_start if first else main_len; first = False
            seg_len = min(seg_len, mdur - t)
            if t + seg_len < mdur - 0.05:
                seg_len = max(0.3, _snap_t(t + seg_len) - t)
            if seg_len > 0.05: files.append(_seg(main, t, t + seg_len, opts, "rimain"))
            t += seg_len
            if t >= mdur - 0.05: break
            files.append(_sub_segment(sub, sub_start + k * (sub_len + sub_gap), sub_len, opts, "risub")); k += 1
        concat_files(files, out, opts); return [str(out)]
    # overlay （主副混剪）: sub segments overlaid on main timeline
    times = []; t = main_start; k = 0
    while t < mdur - 0.05 and k < 20:
        times.append((t, sub_start + k * (sub_len + sub_gap))); t += sub_len + main_len; k += 1
    if not times: raise ValueError("主视频太短，插入点超出时长")
    inputs = ["-i", str(main)]; fc = []
    for i, (mt, ss) in enumerate(times):
        seg = _sub_segment(sub, ss, sub_len, opts, f"riov{i}"); inputs += ["-i", str(seg)]
    prev = "0:v"; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    for i, (mt, ss) in enumerate(times):
        fc.append(f"[{i+1}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,format=yuva420p,colorchannelmixer=aa={opacity},setpts=PTS+{mt}/TB[s{i}]")
        fc.append(f"[{prev}][s{i}]overlay=0:0:enable='between(t,{mt},{mt+sub_len})'[v{i}]"); prev = f"v{i}"
    if mode == "both":
        base = TMP / f"ri_base_{int(time.time_ns() % 100000000000)}.mp4"
        run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", f"[{prev}]", "-map", "0:a?", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(base)])
        o2 = dict(opts); return op_replace_insert(str(base), sub, {**o2, "ri_mode": "insert"})
    run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", f"[{prev}]", "-map", "0:a?", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)])
    return [str(out)]

def op_subtitle_mix(items, opts):
    srt = opts.get("srt_path") or ""
    if not srt or not Path(srt).exists(): raise ValueError("请填写存在的SRT字幕文件")
    cues = parse_subtitles(srt)
    if not cues: raise ValueError("字幕文件没有可用条目")
    rng = random.Random(int(opts.get("seed") or time.time_ns())); files = []; pool = []
    for it in items: pool.append((it["path"], probe(it["path"])["duration"]))
    per = max(1, int(float(opts.get("sub_segs") or 1)))
    for ci, (s0, e0, text) in enumerate(cues):
        dur = max(0.5, e0 - s0)
        for j in range(per):
            path, pdur = rng.choice(pool); seg_dur = dur / per
            rng_mode = opts.get("sub_range") or "random"
            start = 0.0 if rng_mode == "head" else max(0.0, pdur - seg_dur) if rng_mode == "tail" else rng.uniform(0, max(0.0, pdur - seg_dur))
            seg = _seg(path, start, start + seg_dur, opts, "submix")
            if j == 0 and text:
                tf = TMP / f"cue_{int(time.time()*1000)}.txt"; tf.write_text(text, encoding="utf-8")
                styled = TMP / f"cue_{int(time.time()*1000)}.mp4"
                fs = int(float(opts.get("sub_size") or 36)); col = opts.get("sub_color") or "white"
                eff = opts.get("sub_effect") or "none"
                if eff == "fade": dt = f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize={fs}:fontcolor={col}:borderw=3:x=(w-text_w)/2:y=h-text_h-40:alpha='if(lt(t,0.3),t/0.3,if(gt(t,{seg_dur}-0.3),({seg_dur}-t)/0.3,1))'"
                elif eff == "pop": dt = f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize='{fs}*min(1,0.5+t)':fontcolor={col}:borderw=3:x=(w-text_w)/2:y=h-text_h-40"
                elif eff == "shrink": dt = f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize='{fs}*max(0.7,1.3-t*0.3)':fontcolor={col}:borderw=3:x=(w-text_w)/2:y=h-text_h-40"
                elif eff == "karaoke": dt = f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize={fs}:fontcolor={col}:borderw=3:x=(w-text_w)/2:y=h-text_h-40,drawbox=x=(w-text_w)/2:y=h-text_h-44:w='text_w*t/{seg_dur}':h=4:color=yellow@0.8:t=fill"
                else: dt = f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize={fs}:fontcolor={col}:borderw=3:x=(w-text_w)/2:y=h-text_h-40"
                run(["ffmpeg", "-y", "-i", str(seg), "-vf", dt, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(styled)])
                seg = styled
            files.append(seg)
    out = OUT / f"{int(time.time())}_subtitle_mix.mp4"; concat_files(files, out, opts); return [str(out)]

def _folder_videos(folder):
    exts = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
    return sorted([str(x) for x in Path(folder).iterdir() if x.is_file() and x.suffix.lower() in exts], key=lambda x: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", Path(x).name)])

def op_storyboard_folders(opts):
    root = Path(opts.get("image_path") or "")
    if not root.is_dir(): raise ValueError("请选择分镜根目录文件夹（里面按分镜建子文件夹）")
    subs = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda x: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", x.name)])
    if not subs: raise ValueError("根目录下没有分镜子文件夹")
    per_dur = float(opts.get("seconds") or 5); rng = random.Random(int(opts.get("seed") or time.time_ns())); files = []
    for d in subs:
        vids = _folder_videos(d)
        if not vids: continue
        got = 0.0
        while got < per_dur - 0.05:
            v = rng.choice(vids); vd = probe(v)["duration"]; ln = min(per_dur - got, vd)
            st0 = rng.uniform(0, max(0.0, vd - ln)); segf = _seg(v, st0, st0 + ln, opts, "storyf")
            if opts.get("keep_audio") is False:
                muted = TMP / f"muted_{int(time.time()*1000)}.mp4"
                run(["ffmpeg", "-y", "-i", str(segf), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest", str(muted)]); segf = muted
            files.append(segf); got += ln
    out = OUT / f"{int(time.time())}_storyboard_folders.mp4"; concat_files(files, out, opts); return [str(out)]

def op_simple_synth(opts):
    root = Path(opts.get("image_path") or "")
    if not root.is_dir(): raise ValueError("请选择根目录文件夹（每个子文件夹合成一条）")
    subs = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda x: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", x.name)])
    if not subs: raise ValueError("根目录下没有子文件夹")
    outs = []
    for d in subs:
        vids = _folder_videos(d)
        if not vids: continue
        files = [_seg(v, 0, probe(v)["duration"], opts, "ssynth") for v in vids]
        out = OUT / f"{int(time.time())}_{d.name}.mp4"; concat_files(files, out, opts); outs.append(str(out))
    return outs

def op_updown_screen(items, opts):
    if len(items) < 2: raise ValueError("上下分屏需要至少2个素材")
    top, bot = items[0]["path"], items[1]["path"]; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    mode = opts.get("screen_dur") or "longer"; td, bd = probe(top)["duration"], probe(bot)["duration"]
    dur = max(td, bd) if mode == "longer" else min(td, bd) if mode == "shorter" else td if mode == "top" else bd
    keep_audio = opts.get("keep_audio", True)
    out = OUT / f"{int(time.time())}_updown.mp4"
    th = int(h * min(0.9, max(0.1, float(opts.get("top_ratio") or 50) / 100))); bh = h - th
    bot_path = bot
    if len(items) > 2:
        bf = []
        for it in items[1:]: bf.append(_seg(it["path"], 0, probe(it["path"])["duration"], opts, "botcyc"))
        bot_path = str(TMP / f"botcycle_{int(time.time())}.mp4"); concat_files(bf, bot_path, opts)
    fc = f"[0:v]scale={w}:{th}:force_original_aspect_ratio=increase,crop={w}:{th},fps=30[t];[1:v]scale={w}:{bh}:force_original_aspect_ratio=increase,crop={w}:{bh},fps=30[b];[t][b]vstack=inputs=2,format=yuv420p"
    cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(top), "-stream_loop", "-1", "-i", str(bot), "-t", str(dur), "-filter_complex", fc, "-map", "[v]" if False else "0:v", "-c:v", "libx264", "-crf", "23", "-preset", "medium"]
    cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(top), "-stream_loop", "-1", "-i", str(bot_path), "-t", str(dur), "-filter_complex", fc + "[v]", "-map", "[v]", "-c:v", "libx264", "-crf", "23", "-preset", "medium"]
    if keep_audio: cmd += ["-map", "0:a?", "-c:a", "aac"]
    cmd += [str(out)]; run(cmd); return [str(out)]

def op_spoken_edit(path, opts):
    ranges = silence_intervals(path)
    if not ranges: raise ValueError("没有检测到停顿，这个素材不需要去停顿")
    info = probe(path); keeps = []; prev = 0.0
    for a, b in ranges:
        if a - prev > 0.2: keeps.append((prev, a))
        prev = max(prev, b)
    if info["duration"] - prev > 0.2: keeps.append((prev, info["duration"]))
    files = [_seg(path, a, b, opts, "spoken") for a, b in keeps]
    out = OUT / f"{int(time.time())}_spoken_edit.mp4"; concat_files(files, out, opts); return [str(out)]


def op_leftright_screen(items, opts):
    if len(items) < 2: raise ValueError("左右分屏需要至少2个素材")
    left, right = items[0]["path"], items[1]["path"]; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    mode = opts.get("screen_dur") or "longer"; ld, rd = probe(left)["duration"], probe(right)["duration"]
    dur = max(ld, rd) if mode == "longer" else min(ld, rd) if mode == "shorter" else ld if mode == "top" else rd
    style = opts.get("screen_style") or "crop"; hw = w // 2
    if style == "crop":
        lf = f"scale={hw}:{h}:force_original_aspect_ratio=increase,crop={hw}:{h},fps=30"
        rf = lf
    else:
        lf = f"scale={hw}:{h}:force_original_aspect_ratio=decrease,pad={hw}:{h}:(ow-iw)/2:(oh-ih)/2,fps=30"
        rf = lf
    out = OUT / f"{int(time.time())}_leftright.mp4"
    fc = f"[0:v]{lf}[l];[1:v]{rf}[r];[l][r]hstack=inputs=2,format=yuv420p[v]"
    cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(left), "-stream_loop", "-1", "-i", str(right), "-t", str(dur), "-filter_complex", fc, "-map", "[v]", "-c:v", "libx264", "-crf", "23", "-preset", "medium"]
    if opts.get("keep_audio", True): cmd += ["-map", "0:a?", "-c:a", "aac"]
    cmd += [str(out)]; run(cmd); return [str(out)]

def op_cycle_display2(items, opts):
    target = float(opts.get("seconds") or 15); rng = random.Random(int(opts.get("seed") or time.time_ns()))
    pool = list(items)
    if (opts.get("order") or "order") == "random": rng.shuffle(pool)
    files = []; got = 0.0; i = 0
    while got < target - 0.05:
        it = pool[i % len(pool)]; i += 1; d = probe(it["path"])["duration"]; ln = min(target - got, d)
        files.append(_seg(it["path"], 0, ln, opts, "cycle")); got += ln
    out = OUT / f"{int(time.time())}_cycle_display.mp4"; concat_files(files, out, opts); return [str(out)]

def op_quick_synth2(items, opts):
    mode = opts.get("quick_mode") or "single"; target = float(opts.get("seconds") or 15)
    if mode == "multi_independent": return op_simple_synth(opts)
    if mode == "multi_order": return op_storyboard_folders({**opts, "seconds": target})
    files = []; got = 0.0; i = 0
    while got < target - 0.05:
        it = items[i % len(items)]; i += 1; d = probe(it["path"])["duration"]; ln = min(target - got, d)
        files.append(_seg(it["path"], 0, ln, opts, "quick")); got += ln
    out = OUT / f"{int(time.time())}_quick_synth.mp4"; concat_files(files, out, opts); return [str(out)]

# ---------------- 新增功能（开源工具同类能力，本地原生实现） ----------------
def _merge_ranges(ranges, gap=0.4):
    out = []
    for a, b in sorted(ranges):
        if out and a - out[-1][1] <= gap: out[-1] = (out[-1][0], max(out[-1][1], b))
        else: out.append((a, b))
    return out

def _export_seq(seq, opts, out):
    """seq=[(path,start,end,subtitle)] 拼成一条；无音轨素材走分段导出再拼接。"""
    if not seq: raise ValueError("没有可导出的片段")
    if all(probe(p).get("has_audio") for p, _, _, _ in seq):
        return export_mix_single(seq, opts, out)
    pieces = []
    for p, a, b, sub in seq:
        o = dict(opts); o["subtitle"] = sub or ""
        pieces.append(_seg(p, a, b, o, "newop"))
    return concat_files(pieces, out, opts)

def _audio_levels(path, win=0.5):
    """每 win 秒一个 RMS 音量值（0~1 归一），供高光选段。"""
    try:
        import array as _arr
        r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
        a = _arr.array("h"); a.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
        step = max(1, int(8000 * win)); levels = []
        for i in range(0, len(a), step):
            chunk = a[i:i + step]
            levels.append((sum(v * v for v in chunk) / max(1, len(chunk))) ** 0.5 / 32768.0)
        return levels
    except Exception:
        return []

def op_silence_cut(path, opts):
    """静音剪除（auto-editor 式）：剪掉无声段、保留说话，段间留小余量，输出一条。"""
    info = probe(path)
    if not info.get("has_audio"): raise ValueError("这个素材没有音频轨，无法检测静音")
    dur = info["duration"]; pad = max(0.0, min(float(opts.get("pad") or 0.15), 1.0))
    ivs = silence_intervals(path)
    keep = []; cur = 0.0
    for s, e in ivs:
        if s - cur > 0.3: keep.append((max(0.0, cur - (pad if cur > 0 else 0)), min(dur, s + pad)))
        cur = max(cur, e)
    if dur - cur > 0.3: keep.append((max(0.0, cur - pad), dur))
    keep = [(a, b) for a, b in _merge_ranges(keep, gap=0.4) if b - a >= 0.3]
    if not keep: raise ValueError("整条素材几乎都是静音，没有可保留的说话段")
    total = sum(b - a for a, b in keep)
    print(f"静音剪除：保留 {len(keep)} 段，{dur:.1f}秒 -> {total:.1f}秒", flush=True)
    out = OUT / f"{int(time.time())}_silence_cut.mp4"
    return [str(_export_seq([(path, a, b, "") for a, b in keep], opts, out))]

def op_subtitle_clip(path, opts):
    """字幕选段（FunClip 式）：关键词命中句剪成合集；无关键词按句切分导出合集。"""
    info = probe(path); dur = info["duration"]
    srt = opts.get("srt_path") or ""
    if srt and Path(srt).exists():
        cues = parse_subtitles(srt); src = "字幕文件"
    else:
        cues = asr_sentences(path, info); src = "语音识别"
    if not cues: raise ValueError("没有可用字幕：请填写SRT字幕路径，或确认语音模型已就绪且素材有人声")
    kw = (opts.get("subtitle") or "").strip()
    hits = [(s, e, t) for s, e, t in cues if kw in t] if kw else list(cues)
    if kw and not hits: raise ValueError(f"字幕里没有找到包含「{kw}」的句子（共 {len(cues)} 句）")
    pad = max(0.0, min(float(opts.get("pad") or 0.2), 2.0))
    ranges = _merge_ranges([(max(0.0, s - pad), min(dur, e + pad)) for s, e, _ in hits], gap=0.3)
    ranges = [(a, b) for a, b in ranges if b - a >= 0.3]
    if not ranges: raise ValueError("命中的字幕时间与视频时长对不上，没有可切的片段")
    burn = bool(opts.get("auto_subtitle"))
    seq = []
    for a, b in ranges:
        text = " ".join(t for s, e, t in hits if s < b and e > a) if burn else ""
        seq.append((path, a, b, text[:60]))
    print(f"字幕选段（{src}）：{'关键词「' + kw + '」命中 ' if kw else '按句切分 '}{len(hits)} 句，合并为 {len(ranges)} 段", flush=True)
    out = OUT / f"{int(time.time())}_subtitle_clip.mp4"
    return [str(_export_seq(seq, opts, out))]

def op_auto_highlight(path, opts):
    """长视频切片（autoclip 式）：镜头+音量峰值自动切 output_count 条高光短片。"""
    info = probe(path); dur = info["duration"]
    if dur < 4: raise ValueError("素材太短（不足4秒），切不出高光片段")
    count = max(1, int(float(opts.get("output_count") or 3)))
    lo = max(3.0, float(opts.get("total_min") or 8)); hi = max(lo, float(opts.get("total_max") or 15))
    if hi > dur: hi = dur
    lo = min(lo, hi); target = min(hi, max(lo, (lo + hi) / 2))
    levels = _audio_levels(path)
    cuts = []
    try: cuts = scene_cuts(path)
    except Exception: pass
    cue_bonus = []
    try:
        for s, e, t in asr_sentences(path, info):
            if _is_hook(t) or _is_price(t): cue_bonus.append((s, e))
    except Exception: pass
    def score(a, b):
        if levels:
            i0, i1 = int(a / 0.5), max(int(a / 0.5) + 1, int(b / 0.5))
            seg = levels[i0:i1]; vol = sum(seg) / len(seg) if seg else 0
            peak = max(seg) if seg else 0
        else:
            vol = peak = 0
        shot = sum(1 for c in cuts if a < c < b) * 0.02
        talk = sum(1 for s, e in cue_bonus if s < b and e > a) * 0.05
        return vol + peak * 0.5 + shot + talk
    cands = []
    t = 0.0
    while t + lo <= dur + 0.01:
        b = min(dur, t + target)
        cands.append((score(t, b), round(t, 3), round(b, 3))); t += 1.0
    if not cands: cands = [(0, 0.0, dur)]
    cands.sort(reverse=True); chosen = []
    for sc, a, b in cands:
        if any(not (b <= x or a >= y) for x, y in chosen): continue
        chosen.append((a, b))
        if len(chosen) >= count: break
    chosen.sort()
    files = []
    o = dict(opts); o["subtitle"] = ""
    for i, (a, b) in enumerate(chosen, 1):
        out = OUT / f"{int(time.time())}_highlight_{i:02d}.mp4"
        export_segment(path, a, b, o, out); files.append(str(out))
        print(f"高光片段{i}：{a:.1f}-{b:.1f}秒", flush=True)
    return files

def op_lossless_trim(path, opts):
    """无损快剪（lossless-cut 式）：total_min=起始秒、total_max=结束秒（0=到结尾），流拷贝。"""
    info = probe(path); dur = info["duration"]
    start = max(0.0, float(opts.get("total_min") or opts.get("start") or 0))
    end = float(opts.get("total_max") or 0)
    if end <= 0 or end > dur: end = dur
    if start >= end: raise ValueError(f"截取范围不对：起始 {start:.1f} 秒、结束 {end:.1f} 秒（素材共 {dur:.1f} 秒）")
    out = OUT / f"{int(time.time())}_lossless_trim{Path(path).suffix.lower() if Path(path).suffix.lower() in VIDEO_EXT else '.mp4'}"
    try:
        run(["ffmpeg", "-y", "-i", str(path), "-ss", str(start), "-t", str(end - start),
             "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(out)])
        print(f"无损快剪：{start:.1f}-{end:.1f}秒，流拷贝完成（切点对齐到关键帧，实际起点可能略有偏差）", flush=True)
        return [str(out)]
    except Exception as e:
        print(f"流拷贝失败，改走重编码截取：{e}", flush=True)
        out2 = OUT / f"{int(time.time())}_lossless_trim.mp4"
        o = dict(opts); o["subtitle"] = ""
        return [str(export_segment(path, start, end, o, out2))]

_CAPTION_FIX = {
    "现长": "线长", "云费险": "运费险", "运费显": "运费险", "包油": "包邮", "包由": "包邮",
    "夏单": "下单", "到手加": "到手价", "优惠卷": "优惠券", "领卷": "领券", "连结": "链接",
    "拍吓": "拍下", "冲电": "充电", "快冲": "快充", "边织": "编织", "奈用": "耐用",
    "赠平": "赠品", "线身": "线身", "现身": "线身", "接囗": "接口", "防摔": "防摔",
    "买一送一": "买一送一", "拍一发三": "拍一发三", "性价比": "性价比", "直播间": "直播间",
}
def _fix_caption_text(t):
    for wrong, right in _CAPTION_FIX.items():
        if wrong != right: t = t.replace(wrong, right)
    return re.sub(r"\s+", "", t).strip()

def op_caption_fix(path, opts):
    """字幕生成校正（VideoCaptioner 式）：ASR 生成 SRT+同音错字校正，可选烧录版。"""
    info = probe(path); cues = asr_sentences(path, info)
    if not cues: raise ValueError("语音识别没有出字幕：请确认语音模型已就绪且素材有人声")
    fixed = [(s, e, _fix_caption_text(t)) for s, e, t in cues]
    fixed = [(s, e, t) for s, e, t in fixed if t]
    if not fixed: raise ValueError("识别结果为空，没有可输出的字幕")
    out = OUT / f"{int(time.time())}_{Path(path).stem[:24]}_caption.srt"
    out.write_text("\n\n".join(f"{i}\n{fmt_srt_time(s)} --> {fmt_srt_time(e)}\n{t}"
                                for i, (s, e, t) in enumerate(fixed, 1)) + "\n", encoding="utf-8")
    print(f"字幕生成校正：共 {len(fixed)} 条", flush=True)
    files = [str(out)]
    if opts.get("auto_subtitle"):
        o = dict(opts); o["srt_path"] = str(out)
        files += op_subtitle_burn(path, o)
    return files

def _config_clips(items, opts):
    cfg_path = opts.get("image_path") or ""
    if cfg_path and Path(cfg_path).suffix.lower() == ".json" and not Path(cfg_path).exists():
        raise ValueError(f"配置文件不存在：{cfg_path}")
    clips = None; base = None
    if cfg_path and Path(cfg_path).suffix.lower() == ".json" and Path(cfg_path).exists():
        data = json.loads(Path(cfg_path).read_text(encoding="utf-8-sig"))
        clips = data.get("clips") if isinstance(data, dict) else data
        base = Path(cfg_path).parent
        if not isinstance(clips, list) or not clips: raise ValueError("配置文件里没有 clips 列表")
    else:
        for it in items or []:
            for name in ("config.json", "render.json"):
                cand = Path(it["path"]).parent / name
                if cand.exists():
                    return _config_clips([], dict(opts, image_path=str(cand)))
        if not items: raise ValueError("请在图片/音频文件栏填写 JSON 配置文件路径，或先导入素材文件夹")
        step = float(opts.get("dur_max") or opts.get("seconds") or 3)
        clips = [{"file": it["path"], "start": 0, "duration": step} for it in items]
        base = Path(items[0]["path"]).parent
    norm = []
    for c in clips:
        if not isinstance(c, dict): continue
        f = c.get("file") or c.get("path") or c.get("src") or ""
        if not f: continue
        p = Path(f)
        if not p.is_absolute() and base is not None and (base / p).exists(): p = base / p
        if not p.exists(): raise ValueError(f"配置里的素材不存在：{f}")
        start = float(c.get("start") or c.get("in") or 0)
        end = c.get("end") or c.get("out")
        dur = c.get("duration") or c.get("seconds")
        norm.append((str(p), start, float(end) if end else None,
                     float(dur) if dur else None, str(c.get("text") or c.get("subtitle") or "")))
    if not norm: raise ValueError("配置里没有可用片段（每条至少要有 file）")
    return norm

def op_config_render(items, opts):
    """配置合成（editly/moviepy/remotion 式）：按 JSON clips 配置或素材目录合成一条；
    配置含 commands 时走 AI 结构化指令。"""
    _cfg = opts.get("image_path") or ""
    if _cfg and Path(_cfg).suffix.lower() == ".json" and Path(_cfg).exists():
        try:
            _data = json.loads(Path(_cfg).read_text(encoding="utf-8-sig"))
        except Exception:
            _data = None
        if isinstance(_data, dict) and _data.get("commands"):
            return op_ai_commands(items, opts)
        if isinstance(_data, dict) and (_data.get("kind") == "project" or _data.get("texts") is not None):
            return op_timeline_render(items, opts)
    clips = _config_clips(items, opts)
    pieces = []
    for f, start, end, dur, text in clips:
        o = dict(opts); o["subtitle"] = text
        if Path(f).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
            piece = TMP / f"cfg_{int(time.time()*1000)}.mp4"
            w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
            vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,format=yuv420p" + subtitle_filter(text, opts)
            run(["ffmpeg", "-y", "-loop", "1", "-i", str(f), "-f", "lavfi", "-t", str(dur or 3),
                 "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-t", str(dur or 3),
                 "-vf", vf, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-crf", "23",
                 "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(piece)])
            pieces.append(piece)
        else:
            info = probe(f)
            e = end if end else min(info["duration"], start + (dur or info["duration"]))
            e = min(e, info["duration"])
            if e - start < 0.3: raise ValueError(f"配置片段时长太短：{Path(f).name} {start}-{e}秒")
            pieces.append(_seg(f, start, e, o, "cfg"))
    out = OUT / f"{int(time.time())}_config_render.mp4"
    print(f"配置合成：共 {len(pieces)} 个片段", flush=True)
    return [str(concat_files(pieces, out, opts))]

def _topic_sentences(text):
    parts = [p.strip() for p in re.split(r"[。！？!?；;\n]+", text) if p.strip()]
    out = []
    for p in parts:
        while len(p) > 28:
            cut = max(p.rfind("，", 0, 28), p.rfind(",", 0, 28), p.rfind("、", 0, 28))
            if cut < 8: cut = 28
            out.append(p[:cut + 1].strip("，,、")); p = p[cut + 1:]
        if p: out.append(p)
    return [p for p in out if p]

def op_topic_video(items, opts):
    """主题成片（MoneyPrinterTurbo 轻量版）：文案分句 TTS+素材画面+字幕烧录出一条。"""
    text = (opts.get("subtitle") or "").strip()
    if not text: raise ValueError("请在字幕文字栏填写主题文案")
    sents = _topic_sentences(text)
    if not sents: raise ValueError("文案为空，写几句再生成")
    try:
        import core2; tts_wav = core2._tts_wav
    except Exception:
        tts_wav = lambda t, o: False
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    pieces = []; tts_ok = 0; cursor = {}
    for i, sent in enumerate(sents):
        wav = TMP / f"topic_{int(time.time()*1000)}_{i}.wav"
        has_tts = bool(tts_wav(sent, wav))
        if has_tts:
            tts_ok += 1; dur = max(1.0, float(probe(wav).get("duration") or 0) + 0.25)
        else:
            dur = max(2.0, min(8.0, len(sent) / 4.0))
        piece = TMP / f"topic_{int(time.time()*1000)}_{i}.mp4"
        o = dict(opts); o["subtitle"] = sent
        if items:
            src = items[i % len(items)]["path"]; info = probe(src)
            st = cursor.get(src, 0.0)
            if st + dur > info["duration"]: st = 0.0
            cursor[src] = st + dur
            base = _seg(src, st, min(info["duration"], st + dur), o, "topic")
        else:
            base = TMP / f"topic_bg_{int(time.time()*1000)}_{i}.mp4"
            vf = f"color=c=0x1a1a2e:s={w}x{h}:r=30" + subtitle_filter(sent, opts)
            run(["ffmpeg", "-y", "-f", "lavfi", "-i", vf, "-f", "lavfi", "-t", str(dur),
                 "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-t", str(dur),
                 "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(base)])
        if has_tts:
            run(["ffmpeg", "-y", "-i", str(base), "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
                 "-af", f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},aresample=48000",
                 "-t", f"{dur:.3f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", str(piece)])
        elif items:
            run(["ffmpeg", "-y", "-i", str(base), "-f", "lavfi", "-t", str(dur),
                 "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-map", "0:v:0", "-map", "1:a:0",
                 "-t", f"{dur:.3f}", "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(piece)])
        else:
            piece = base
        pieces.append(piece)
    out = OUT / f"{int(time.time())}_topic_video.mp4"
    concat_files(pieces, out, opts)
    fixed = TMP / f"topic_fix_{int(time.time()*1000)}.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-c", "copy",
         "-video_track_timescale", "30", "-movflags", "+faststart", str(fixed)])
    shutil.move(str(fixed), str(out))
    if tts_ok == 0:
        print("主题成片：本机无可用语音合成，已降级为纯字幕版（无配音）", flush=True)
    elif tts_ok < len(sents):
        print(f"主题成片：{tts_ok}/{len(sents)} 句有配音，其余为纯字幕段", flush=True)
    else:
        print(f"主题成片：共 {len(sents)} 句，配音+画面+字幕完成", flush=True)
    return [str(out)]

# ================= Editkin 同类功能（原生实现，简体中文） =================
# 参考 Editkin（GPL-3.0）的功能形态，用本机 ffmpeg/SenseVoice 原生实现，
# 不复制其代码。覆盖：可编辑时间轴、字幕编辑、逐字稿选句、Motion 预设、
# 调色/字幕样式预设、工程文件、AI 结构化指令、预设包等。

COLOR_PRESETS = {
    "电影感": "eq=contrast=1.12:saturation=0.92,colorbalance=rs=-.04:bs=.06,vignette=PI/5",
    "日系清新": "eq=brightness=.05:contrast=.94:saturation=1.05,colorbalance=rs=.03:bs=.03",
    "港风复古": "eq=contrast=1.08:saturation=1.15,colorbalance=rs=.10:gs=.02:bs=-.08,noise=alls=6:allf=t",
    "胶片颗粒": "eq=contrast=1.05:saturation=.95,noise=alls=10:allf=t,vignette=PI/6",
    "黑金高级": "eq=contrast=1.18:saturation=.85,colorbalance=rs=.06:bs=-.06,vignette=PI/4",
    "奶油柔光": "eq=brightness=.06:contrast=.92:saturation=.95,gblur=sigma=0.6",
    "青橙大片": "colorbalance=rs=.08:bs=-.10:rh=-.06:bh=.10,eq=saturation=1.18:contrast=1.06",
    "复古褪色": "eq=saturation=.72:contrast=.96:brightness=.03,colorbalance=rs=.05:gs=.03:bs=-.03",
    "清透人像": "eq=brightness=.04:saturation=1.08:contrast=1.02,colorbalance=rs=.02:bs=.02",
    "夜景霓虹": "eq=contrast=1.15:saturation=1.30,colorbalance=bs=.08:rs=-.03",
    "黑白纪实": "hue=s=0,eq=contrast=1.15",
    "暖阳午后": "colorbalance=rs=.14:gs=.05:bs=-.14,eq=saturation=1.12:brightness=.02",
}
# 旧英文名兼容
COLOR_PRESETS.update({"vivid": "eq=saturation=1.35:contrast=1.08", "warm": "colorbalance=rs=.12:gs=.04:bs=-.12,eq=saturation=1.1",
                      "cool": "colorbalance=rs=-.1:bs=.12,eq=saturation=1.05", "bw": "hue=s=0",
                      "soft": "eq=brightness=.03:contrast=.95:saturation=.9"})

SUBTITLE_STYLES = {
    "大字描边": {"size": 54, "color": "&H00FFFFFF", "outline": 4, "align": 2, "margin_v": 70, "bold": -1, "karaoke": False},
    "黄字黑边": {"size": 50, "color": "&H0000FFFF", "outline": 4, "align": 2, "margin_v": 70, "bold": -1, "karaoke": False},
    "底部黑条": {"size": 44, "color": "&H00FFFFFF", "outline": 0, "align": 2, "margin_v": 50, "bold": 0, "karaoke": False, "border_style": 3, "back": "&H90000000"},
    "居中大字": {"size": 64, "color": "&H00FFFFFF", "outline": 5, "align": 5, "margin_v": 0, "bold": -1, "karaoke": False},
    "逐字高亮": {"size": 52, "color": "&H0000FFFF", "outline": 4, "align": 2, "margin_v": 80, "bold": -1, "karaoke": True},
    "粉色少女": {"size": 50, "color": "&H00C8A2FF", "outline": 3, "align": 2, "margin_v": 70, "bold": -1, "karaoke": False},
    "极简小字": {"size": 36, "color": "&H00FFFFFF", "outline": 2, "align": 2, "margin_v": 46, "bold": 0, "karaoke": False},
    "顶部标题": {"size": 48, "color": "&H00FFFFFF", "outline": 4, "align": 8, "margin_v": 60, "bold": -1, "karaoke": False},
}

def _ass_time(sec):
    cs = int(round(max(0.0, sec) * 100)); h, cs = divmod(cs, 360000); m, cs = divmod(cs, 6000); s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

def write_ass(cues, path, style_name="大字描边", w=720, h=1280):
    st = SUBTITLE_STYLES.get(style_name) or SUBTITLE_STYLES["大字描边"]
    head = ("[Script Info]\nTitle: hunjian\nScriptType: v4.00+\n"
            f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Default,Microsoft YaHei,{st['size']},{st['color']},&H00FFFFFF,&H00000000,{st.get('back', '&H64000000')},{st['bold']},0,0,0,100,100,0,0,{st.get('border_style', 1)},{st['outline']},0,{st['align']},24,24,{st['margin_v']},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = []
    for s, e, t in cues:
        t = str(t).replace("\n", "\\N").strip()
        if not t: continue
        if st.get("karaoke") and len(t) > 1:
            per = max(8, int((e - s) * 100 / len(t)))
            t = "".join(f"{{\\k{per}}}{ch}" for ch in t)
        lines.append(f"Dialogue: 0,{_ass_time(s)},{_ass_time(e)},Default,,0,0,0,,{t}")
    Path(path).write_text(head + "\n".join(lines) + "\n", encoding="utf-8")
    return path

def get_transcript(path, opts=None):
    """逐字稿：优先字幕文件，否则 SenseVoice 转写并做错字校正。返回 [(start,end,text)]。"""
    opts = opts or {}
    srt = opts.get("srt_path") or ""
    if srt and Path(srt).exists():
        return [(float(s), float(e), str(t)) for s, e, t in parse_subtitles(srt)]
    info = probe(path)
    cues = asr_sentences(path, info)
    return [(float(s), float(e), _fix_caption_text(str(t))) for s, e, t in cues if str(t).strip()]

def _norm_cues(raw):
    cues = []
    for c in raw or []:
        if isinstance(c, dict):
            s, e, t = c.get("start", 0), c.get("end", 0), c.get("text", "")
        else:
            s, e, t = c[0], c[1], c[2]
        s, e, t = float(s), float(e), str(t).strip()
        if e > s and t: cues.append((s, e, t))
    return sorted(cues)

def _burn_ass(path, cues, opts, out, style_name=None):
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    ass = TMP / f"style_{int(time.time()*1000)}.ass"
    write_ass(cues, ass, style_name or opts.get("preset") or opts.get("subtitle_style") or "大字描边", w, h)
    vf = ratio_filter(opts.get("ratio", "9:16")) + f",ass='{_esc(str(ass))}'"
    run(["ffmpeg", "-y", "-i", str(path), "-vf", vf, "-c:v", "libx264", "-crf", "23",
         "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
         "-movflags", "+faststart", str(out)])
    return out

def op_subtitle_style(path, opts):
    """字幕样式预设：转写/字幕文件按样式烧录（大字描边/逐字高亮等）。"""
    cues = _norm_cues(opts.get("cues")) or get_transcript(path, opts)
    if not cues: raise ValueError("没有可用字幕：请填字幕文件，或确认语音模型就绪且素材有人声")
    style = opts.get("preset") or opts.get("subtitle_style") or opts.get("param") or "大字描边"
    if style not in SUBTITLE_STYLES:
        raise ValueError(f"没有这个字幕样式：{style}。可选：{'、'.join(SUBTITLE_STYLES)}")
    out = OUT / f"{int(time.time())}_subtitle_style.mp4"
    print(f"字幕样式「{style}」：共 {len(cues)} 条", flush=True)
    return [str(_burn_ass(path, cues, opts, out, style))]

def op_caption_edit(path, opts):
    """字幕编辑导出：编辑窗口改好的 cues 导出 SRT，并按样式烧录成片。"""
    cues = _norm_cues(opts.get("cues"))
    if not cues: raise ValueError("字幕是空的，先在字幕编辑窗口转写并保留至少一条")
    out_srt = OUT / f"{int(time.time())}_{Path(path).stem[:24]}_edited.srt"
    out_srt.write_text("\n\n".join(f"{i}\n{fmt_srt_time(s)} --> {fmt_srt_time(e)}\n{t}"
                                    for i, (s, e, t) in enumerate(cues, 1)) + "\n", encoding="utf-8")
    files = [str(out_srt)]
    if opts.get("burn", True):
        out = OUT / f"{int(time.time())}_caption_edit.mp4"
        files.append(str(_burn_ass(path, cues, opts, out)))
    print(f"字幕编辑导出：{len(cues)} 条", flush=True)
    return files

def op_transcript_clip(path, opts):
    """逐字稿剪辑：可视选句（cues 已选句，或 selected_indices+转写）剪成一条。"""
    info = probe(path); dur = info["duration"]
    cues = _norm_cues(opts.get("cues"))
    if not cues:
        all_cues = get_transcript(path, opts)
        idx = opts.get("selected_indices") or []
        cues = [all_cues[i] for i in idx if 0 <= int(i) < len(all_cues)]
    if not cues: raise ValueError("没有选中任何句子，先在逐字稿窗口勾选要保留的句子")
    pad = max(0.0, min(float(opts.get("pad") or 0.15), 2.0))
    ranges = _merge_ranges([(max(0.0, s - pad), min(dur, e + pad)) for s, e, _ in cues], gap=0.3)
    ranges = [(a, b) for a, b in ranges if b - a >= 0.3]
    if not ranges: raise ValueError("选中句子的时间与视频时长对不上")
    burn = bool(opts.get("auto_subtitle", True))
    seq = [(path, a, b, (" ".join(t for s, e, t in cues if s < b and e > a)[:60] if burn else "")) for a, b in ranges]
    out = OUT / f"{int(time.time())}_transcript_clip.mp4"
    print(f"逐字稿剪辑：选 {len(cues)} 句，合并 {len(ranges)} 段", flush=True)
    return [str(_export_seq(seq, opts, out))]

_FILLERS = ["嗯", "啊", "呃", "哦", "那个", "就是说", "然后呢", "对吧", "你知道吗"]
def op_filler_cut(path, opts):
    """智能剪口头禅：按逐字稿定位嗯/啊/那个等填充词并剪掉。"""
    info = probe(path); dur = info["duration"]
    cues = get_transcript(path, opts)
    if not cues: raise ValueError("没有逐字稿，无法定位口头禅（请填字幕文件或确认语音模型就绪）")
    cuts = []
    for s, e, t in cues:
        if e - s <= 0: continue
        for f in _FILLERS:
            start = 0
            while True:
                i = t.find(f, start)
                if i < 0: break
                a = s + (e - s) * i / max(1, len(t)); b = s + (e - s) * (i + len(f)) / max(1, len(t))
                cuts.append((max(0.0, a - 0.03), min(dur, b + 0.03))); start = i + len(f)
    if not cuts: raise ValueError("逐字稿里没找到口头禅，这条素材不用剪")
    cuts = _merge_ranges(cuts, gap=0.05)
    keep = []; cur = 0.0
    for a, b in cuts:
        if a - cur >= 0.25: keep.append((cur, a))
        cur = max(cur, b)
    if dur - cur >= 0.25: keep.append((cur, dur))
    if not keep: raise ValueError("剪完不剩内容了，口头禅占比太高")
    out = OUT / f"{int(time.time())}_filler_cut.mp4"
    print(f"剪口头禅：去掉 {len(cuts)} 处，保留 {len(keep)} 段", flush=True)
    return [str(_export_seq([(path, a, b, "") for a, b in keep], opts, out))]

# ---- 时间轴 / 工程 / AI 指令 ----
def _norm_timeline(tl, base=None):
    if isinstance(tl, list): tl = {"clips": tl}
    tl = dict(tl or {})
    clips = []
    for c in tl.get("clips") or []:
        if not isinstance(c, dict): continue
        f = c.get("file") or c.get("path") or c.get("src") or ""
        if not f: continue
        p = Path(f)
        if not p.is_absolute() and base is not None and (Path(base) / p).exists(): p = Path(base) / p
        if not p.exists(): raise ValueError(f"时间轴素材不存在：{f}")
        info = probe(str(p))
        start = max(0.0, float(c.get("start") or c.get("in") or 0))
        end = c.get("end") or c.get("out")
        dur = c.get("duration") or c.get("seconds")
        end = float(end) if end else min(info["duration"], start + float(dur)) if dur else info["duration"]
        end = min(end, info["duration"])
        if end - start < 0.2: raise ValueError(f"片段太短：{p.name} {start}-{end}秒")
        clips.append({"file": str(p), "start": start, "end": end,
                      "text": str(c.get("text") or c.get("subtitle") or ""),
                      "color": str(c.get("color") or c.get("color_preset") or ""),
                      "speed": float(c.get("speed") or 1.0), "volume": float(c.get("volume", 1.0))})
    if not clips: raise ValueError("时间轴是空的，至少加一个片段")
    texts = []
    for t in tl.get("texts") or []:
        if isinstance(t, dict) and str(t.get("text") or "").strip():
            texts.append({"text": str(t["text"]).strip(), "start": float(t.get("start") or 0),
                          "end": float(t.get("end") or 3), "pos": str(t.get("pos") or "bottom"),
                          "size": int(float(t.get("size") or 48))})
    audios, stickers = [], []
    for a in tl.get("audios") or []:
        if isinstance(a, dict) and (a.get("file") or a.get("path")):
            f = a.get("file") or a.get("path"); pp = Path(f)
            if not pp.is_absolute() and base is not None and (Path(base) / pp).exists(): pp = Path(base) / pp
            if pp.exists():
                audios.append({"file": str(pp), "start": float(a.get("start") or 0),
                               "volume": float(a.get("volume") or 0.4)})
    for s in tl.get("stickers") or []:
        if isinstance(s, dict) and (s.get("file") or s.get("path")):
            f = s.get("file") or s.get("path"); pp = Path(f)
            if not pp.is_absolute() and base is not None and (Path(base) / pp).exists(): pp = Path(base) / pp
            if pp.exists():
                stickers.append({"file": str(pp), "start": float(s.get("start") or 0),
                                 "end": float(s.get("end") or 9999), "pos": str(s.get("pos") or "右下"),
                                 "scale": float(s.get("scale") or 0.25)})
    return {"clips": clips, "texts": texts, "audios": audios, "stickers": stickers,
            "opts": dict(tl.get("opts") or {})}

def _load_timeline(opts, items=None):
    if opts.get("timeline"): return _norm_timeline(opts["timeline"])
    path = opts.get("project_path") or opts.get("image_path") or ""
    if path and Path(path).suffix.lower() == ".json" and Path(path).exists():
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except Exception:
            raise ValueError("AI 指令文件不是有效的 JSON，请在图片/音频文件栏填指令 JSON 路径")
        if isinstance(data, dict) and data.get("commands"):
            return _run_ai_commands(data["commands"], opts, base=Path(path).parent)
        return _norm_timeline(data, base=Path(path).parent)
    if items:
        return _norm_timeline({"clips": [{"file": it["path"]} for it in items]})
    raise ValueError("没有时间轴：请在时间轴编辑窗口加片段，或填写工程 JSON 路径")

def op_timeline_render(items, opts):
    """可编辑时间轴导出：片段排序/起止/文字/调色/变速/音量 + 文字轨。"""
    tl = _load_timeline(opts, items)
    o = dict(opts); o.update({k: v for k, v in tl["opts"].items() if v not in ("", None)})
    pieces = []
    for c in tl["clips"]:
        co = dict(o); co["subtitle"] = c["text"]
        if c["color"]: co["color_preset"] = c["color"]
        piece = _seg(c["file"], c["start"], c["end"], co, "tl")
        if abs(c["speed"] - 1.0) > 0.01 or abs(c["volume"] - 1.0) > 0.01:
            sp = max(0.25, min(4.0, c["speed"]))
            atempo = sp
            chain = []
            while atempo > 2.0: chain.append("atempo=2.0"); atempo /= 2.0
            while atempo < 0.5: chain.append("atempo=0.5"); atempo /= 0.5
            chain.append(f"atempo={atempo:.3f}")
            af = ",".join(chain + [f"volume={max(0.0, min(2.0, c['volume'])):.2f}", "aresample=48000"])
            outp = TMP / f"tl_sp_{int(time.time()*1000)}.mp4"
            run(["ffmpeg", "-y", "-i", str(piece), "-vf", f"setpts=PTS/{sp:.3f},fps=30,format=yuv420p",
                 "-af", af, "-c:v", "libx264", "-crf", "23", "-preset", "veryfast",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(outp)])
            piece = outp
        pieces.append(piece)
    out = OUT / f"{int(time.time())}_timeline.mp4"
    concat_files(pieces, out, o)
    if tl["texts"]:
        filters = []
        for i, t in enumerate(tl["texts"]):
            tf = TMP / f"tl_text_{int(time.time()*1000)}_{i}.txt"; tf.write_text(t["text"], encoding="utf-8")
            y = "80" if t["pos"] == "top" else "(h-text_h)/2" if t["pos"] == "center" else "h-170"
            filters.append(f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize={t['size']}:"
                           f"fontcolor=white:borderw=3:bordercolor=black:x=(w-text_w)/2:y={y}:"
                           f"enable='between(t,{t['start']:.2f},{t['end']:.2f})'")
        out2 = OUT / f"{int(time.time())}_timeline_text.mp4"
        run(["ffmpeg", "-y", "-i", str(out), "-vf", ",".join(filters), "-c:v", "libx264", "-crf", "23",
             "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out2)])
        out = out2
    out = _timeline_overlays(out, tl, o)
    total = sum((c["end"] - c["start"]) / max(0.25, c["speed"]) for c in tl["clips"])
    print(f"时间轴导出：{len(tl['clips'])} 个片段，文字轨 {len(tl['texts'])} 条，约 {total:.1f} 秒", flush=True)
    return [str(out)]

def project_dict(tl, name="未命名工程"):
    return {"app": "hunjian", "kind": "project", "version": 1, "name": name,
            "clips": tl["clips"], "texts": tl["texts"], "audios": tl.get("audios") or [],
            "stickers": tl.get("stickers") or [], "opts": tl.get("opts") or {}}

def op_project_save(items, opts):
    """保存剪辑工程 JSON（素材+参数+时间轴+文字轨）。"""
    tl = _load_timeline(opts, items)
    name = str(opts.get("project_name") or opts.get("subtitle") or "未命名工程")
    dest = opts.get("project_path") or ""
    out = Path(dest) if dest and dest.lower().endswith(".json") else OUT / f"{int(time.time())}_{name}.hunjian.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(project_dict(tl, name), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"工程已保存：{out.name}（{len(tl['clips'])} 个片段）", flush=True)
    return [str(out)]

def op_project_export(items, opts):
    """导出 EditGraph 式 JSON（节点+连线），供 AI 工具读取剪辑结构。"""
    tl = _load_timeline(opts, items)
    nodes, edges, cursor = [], [], 0.0
    for i, c in enumerate(tl["clips"]):
        dur = (c["end"] - c["start"]) / max(0.25, c["speed"])
        nodes.append({"id": f"clip_{i+1}", "type": "clip", "file": c["file"], "in": c["start"],
                      "out": c["end"], "timeline_start": round(cursor, 3), "duration": round(dur, 3),
                      "text": c["text"], "color": c["color"], "speed": c["speed"], "volume": c["volume"]})
        if i: edges.append({"from": f"clip_{i}", "to": f"clip_{i+1}", "type": "sequence"})
        cursor += dur
    for i, t in enumerate(tl["texts"]):
        nodes.append({"id": f"text_{i+1}", "type": "text", **t})
        edges.append({"from": f"text_{i+1}", "to": "output", "type": "overlay"})
    nodes.append({"id": "output", "type": "output", "duration": round(cursor, 3), "opts": tl.get("opts") or {}})
    graph = {"app": "hunjian", "kind": "edit_graph", "version": 1, "nodes": nodes, "edges": edges}
    out = OUT / f"{int(time.time())}_edit_graph.json"
    out.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"EditGraph 已导出：{len(nodes)} 个节点，总时长约 {cursor:.1f} 秒", flush=True)
    return [str(out)]

def _run_ai_commands(commands, opts, base=None):
    """AI 结构化指令：add_clip/cut/remove/move/text/color/speed/volume/transition/ratio/music。"""
    clips, texts, extra = [], [], {}
    audios, stickers = [], []
    for cmd in commands or []:
        if not isinstance(cmd, dict): continue
        kind = str(cmd.get("type") or cmd.get("cmd") or "").strip()
        if kind in ("add_clip", "add", "clip"):
            clips.append({"file": cmd.get("file") or cmd.get("path") or "", "start": cmd.get("start", 0),
                          "end": cmd.get("end"), "duration": cmd.get("duration"),
                          "text": cmd.get("text", ""), "color": cmd.get("color", ""),
                          "speed": cmd.get("speed", 1.0), "volume": cmd.get("volume", 1.0)})
        elif kind in ("cut", "trim"):
            i = int(cmd.get("index", 0))
            if 0 <= i < len(clips):
                if cmd.get("start") is not None: clips[i]["start"] = cmd["start"]
                if cmd.get("end") is not None: clips[i]["end"] = cmd["end"]
        elif kind in ("remove", "delete"):
            i = int(cmd.get("index", -1))
            if 0 <= i < len(clips): clips.pop(i)
        elif kind == "move":
            a, b = int(cmd.get("from", 0)), int(cmd.get("to", 0))
            if 0 <= a < len(clips):
                clips.insert(max(0, min(b, len(clips) - 1)), clips.pop(a))
        elif kind in ("text", "add_text"):
            texts.append({"text": cmd.get("text", ""), "start": cmd.get("start", 0),
                          "end": cmd.get("end", 3), "pos": cmd.get("pos", "bottom"), "size": cmd.get("size", 48)})
        elif kind == "color":
            i = cmd.get("index")
            if i is None: extra["color_preset"] = cmd.get("preset") or cmd.get("value") or ""
            elif 0 <= int(i) < len(clips): clips[int(i)]["color"] = cmd.get("preset") or cmd.get("value") or ""
        elif kind == "speed":
            i = int(cmd.get("index", 0))
            if 0 <= i < len(clips): clips[i]["speed"] = cmd.get("value", 1.0)
        elif kind == "volume":
            i = int(cmd.get("index", 0))
            if 0 <= i < len(clips): clips[i]["volume"] = cmd.get("value", 1.0)
        elif kind == "transition": extra["transition"] = cmd.get("value") or "fade"
        elif kind == "ratio": extra["ratio"] = cmd.get("value") or "9:16"
        elif kind == "subtitle_style": extra["subtitle_style"] = cmd.get("value") or "大字描边"
        elif kind in ("music", "add_music"):
            extra["music_file"] = cmd.get("file") or ""; extra["bgvol"] = cmd.get("volume", 0.3)
        elif kind in ("add_audio_track", "audio_track"):
            audios.append({"file": cmd.get("file") or "", "start": cmd.get("start", 0),
                           "volume": cmd.get("volume", 0.4)})
        elif kind in ("add_sticker", "sticker"):
            stickers.append({"file": cmd.get("file") or "", "start": cmd.get("start", 0),
                             "end": cmd.get("end", 9999), "pos": cmd.get("pos", "右下"),
                             "scale": cmd.get("scale", 0.25)})
        elif kind in ("export", "render"):
            pass
        else:
            raise ValueError(f"不认识的 AI 指令：{kind}（支持 add_clip/cut/remove/move/text/color/speed/volume/transition/ratio/music）")
    return _norm_timeline({"clips": clips, "texts": texts, "audios": audios,
                           "stickers": stickers, "opts": extra}, base=base)

def op_ai_commands(items, opts):
    """AI 指令合成：JSON 命令清单批量执行后导出（可含配乐）。"""
    cmds = opts.get("commands")
    base = None
    if not cmds:
        path = opts.get("image_path") or opts.get("project_path") or ""
        if not path or not Path(path).exists():
            raise ValueError("请在图片/音频文件栏填写 AI 指令 JSON 路径（{\"commands\":[...]}）")
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        cmds = data.get("commands") if isinstance(data, dict) else data
        base = Path(path).parent
    tl = _run_ai_commands(cmds, opts, base=base)
    o = dict(opts); o["timeline"] = tl
    files = op_timeline_render([], o)
    music = tl["opts"].get("music_file") or ""
    if music:
        mp = Path(music)
        if not mp.is_absolute() and base is not None and (base / mp).exists(): mp = base / mp
        if mp.exists():
            mo = dict(o); mo["image_path"] = str(mp); mo["bgvol"] = tl["opts"].get("bgvol", 0.3)
            files = op_auto_music(files[0], mo)
    print(f"AI 指令合成：执行 {len(cmds)} 条指令", flush=True)
    return files

# ---- 预设包 ----
BUILTIN_PRESETS = [
    {"name": "带货爆款", "desc": "鲜艳+大字描边+叠化", "color": "vivid", "subtitle_style": "大字描边", "transition": "dissolve", "ratio": "9:16"},
    {"name": "电影质感", "desc": "电影感+极简小字", "color": "电影感", "subtitle_style": "极简小字", "transition": "fade", "ratio": "16:9"},
    {"name": "清新日常", "desc": "日系清新+粉色少女字幕", "color": "日系清新", "subtitle_style": "粉色少女", "transition": "fade", "ratio": "9:16"},
    {"name": "港风故事", "desc": "港风复古+黄字黑边", "color": "港风复古", "subtitle_style": "黄字黑边", "transition": "fade", "ratio": "4:5"},
    {"name": "黑金高级", "desc": "黑金+底部黑条", "color": "黑金高级", "subtitle_style": "底部黑条", "transition": "dissolve", "ratio": "9:16"},
]
def list_presets():
    out = list(BUILTIN_PRESETS)
    d = BASE / "presets"
    if d.is_dir():
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8-sig"))
                for p in (data if isinstance(data, list) else [data]):
                    if isinstance(p, dict) and p.get("name"): out.append(p)
            except Exception:
                continue
    return out

def op_preset_apply(items, opts):
    """预设包一键套用：调色+字幕样式+转场+比例组合（presets 目录可放自定义 JSON）。"""
    name = _preset(opts, "带货爆款")
    preset = next((p for p in list_presets() if p.get("name") == name), None)
    if not preset:
        raise ValueError(f"没有这个预设：{name}。可选：{'、'.join(p['name'] for p in list_presets())}")
    if not items: raise ValueError("先导入素材")
    o = dict(opts)
    o["ratio"] = preset.get("ratio") or o.get("ratio", "9:16")
    o["color_preset"] = preset.get("color") or "none"
    o["transition"] = preset.get("transition") or "none"
    pieces = []
    for it in items:
        info = probe(it["path"])
        end = min(info["duration"], float(opts.get("total_max") or info["duration"]))
        piece = _seg(it["path"], 0, end, dict(o, subtitle=""), "preset")
        try:
            cues = get_transcript(it["path"], opts)
            cues = [(s, min(e, end), t) for s, e, t in cues if s < end]
            if cues:
                styled = TMP / f"preset_sub_{int(time.time()*1000)}.mp4"
                _burn_ass(piece, cues, o, styled, preset.get("subtitle_style") or "大字描边")
                piece = styled
        except Exception:
            pass
        pieces.append(piece)
    out = OUT / f"{int(time.time())}_preset.mp4"
    print(f"预设「{name}」套用完成：{len(pieces)} 条素材", flush=True)
    return [str(concat_files(pieces, out, o))]

# ---- Motion 预设 / 特效 ----
def _motion_base(path, opts, fc, name):
    info = probe(path); dur = info["duration"]
    end = min(dur, float(opts.get("total_max") or dur)) if float(opts.get("total_max") or 0) > 0 else dur
    if end < 0.5: end = dur
    out = OUT / f"{int(time.time())}_{name}.mp4"
    cmd = ["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(path), "-filter_complex", fc,
           "-map", "[vout]"]
    if info.get("has_audio"):
        cmd += ["-map", "0:a:0", "-af", f"apad=whole_dur={end:.3f},atrim=0:{end:.3f},aresample=48000"]
    else:
        cmd += ["-f", "lavfi", "-t", f"{end:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-map", "1:a:0"]
    cmd += ["-t", f"{end:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    run(cmd); return [str(out)]

def op_motion_floating(path, opts):
    """浮空影片框：羽化边缘画中画浮在模糊背景上。"""
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    fw, fh = int(w * 0.84) // 2 * 2, int(h * 0.84) // 2 * 2
    feather = 42
    fc = (f"[0:v]split[bg][fg];"
          f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24,eq=brightness=-0.08[b];"
          f"[fg]scale={fw}:{fh}:force_original_aspect_ratio=increase,crop={fw}:{fh},format=yuva420p,"
          f"geq=lum='p(X,Y)':cb='p(X,Y)':cr='p(X,Y)':a='255*min(1\\,min(min(X\\,W-X)\\,min(Y\\,H-Y))/{feather})',fps=30[f];"
          f"[b][f]overlay=(W-w)/2:(H-h)/2,fps=30,setsar=1,format=yuv420p[vout]")
    print("浮空影片框：羽化边缘画中画", flush=True)
    return _motion_base(path, opts, fc, "motion_floating")

def op_motion_perspective(path, opts):
    """直式透视环绕：透视倾斜+缓慢横移环绕感（2.5D 近似）。"""
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    sw, sh = int(w * 1.25) // 2 * 2, int(h * 1.25) // 2 * 2
    dx = int(w * 0.10)
    fc = (f"[0:v]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},"
          f"perspective=x0={dx}:y0=0:x1={sw-dx}:y1=0:x2=0:y2={sh}:x3={sw}:y3={sh}:sense=destination,"
          f"crop={w}:{h}:x='(in_w-out_w)/2+sin(t*0.7)*{max(6, w//36)}':y='(in_h-out_h)/2',"
          f"fps=30,setsar=1,format=yuv420p[vout]")
    print("直式透视环绕：透视+环绕横移", flush=True)
    return _motion_base(path, opts, fc, "motion_perspective")

def op_motion_dual_panel(path, opts):
    """双面板背景场景：主片居中，两片大型直式影片框在后方。"""
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    pw = w // 2; fw = int(w * 0.66) // 2 * 2; fh = int(h * 0.88) // 2 * 2
    fc = (f"[0:v]split=3[l][r][m];"
          f"[l]scale={pw}:{h}:force_original_aspect_ratio=increase,crop={pw}:{h},boxblur=14,eq=brightness=-0.12[lp];"
          f"[r]scale={pw}:{h}:force_original_aspect_ratio=increase,crop={pw}:{h},hflip,boxblur=14,eq=brightness=-0.12[rp];"
          f"[lp][rp]hstack=inputs=2[bg];"
          f"[m]scale={fw}:{fh}:force_original_aspect_ratio=increase,crop={fw}:{fh},"
          f"pad={fw+8}:{fh+8}:4:4:white[f];"
          f"[bg][f]overlay=(W-w)/2:(H-h)/2,fps=30,setsar=1,format=yuv420p[vout]")
    print("双面板背景：主片+双直式面板", flush=True)
    return _motion_base(path, opts, fc, "motion_dual_panel")

def op_lower_third(path, opts):
    """人名条：底部半透明条+名字+副标题（字幕文字栏写 名字|副标题）。"""
    text = (opts.get("subtitle") or opts.get("param") or "主讲人|AI批量混剪").strip()
    name, _, sub = text.partition("|")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    nf = TMP / f"lt_name_{int(time.time()*1000)}.txt"; nf.write_text(name.strip(), encoding="utf-8")
    vf = ratio_filter(opts.get("ratio", "9:16"))
    vf += f",drawbox=x=36:y=h-220:w={min(w-72, 520)}:h=118:color=black@0.55:t=fill"
    vf += f",drawbox=x=36:y=h-220:w=8:h=118:color=0xff5c8a:t=fill"
    vf += f",drawtext={_font_arg()}textfile='{_esc(str(nf))}':expansion=none:fontsize=44:fontcolor=white:x=64:y=h-204"
    if sub.strip():
        sf = TMP / f"lt_sub_{int(time.time()*1000)}.txt"; sf.write_text(sub.strip(), encoding="utf-8")
        vf += f",drawtext={_font_arg()}textfile='{_esc(str(sf))}':expansion=none:fontsize=30:fontcolor=0xffd9e6:x=64:y=h-146"
    out = OUT / f"{int(time.time())}_lower_third.mp4"
    run(["ffmpeg", "-y", "-i", str(path), "-vf", vf, "-c:v", "libx264", "-crf", "23",
         "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(out)])
    print(f"人名条：{name.strip()}", flush=True)
    return [str(out)]

def op_keyframe_motion(path, opts):
    """关键帧运镜：推近/拉远/左移/右移（参数栏填，默认推近）。"""
    mode = (opts.get("param") or opts.get("preset") or "推近").strip()
    info = probe(path); dur = info["duration"]
    end = min(dur, float(opts.get("total_max") or dur)) if float(opts.get("total_max") or 0) > 0 else dur
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    frames = max(30, int(end * 30))
    if mode in ("拉远", "zoom_out"):
        z = f"zoompan=z='max(1.45-0.45*on/{frames},1)':d=1:s={w}x{h}:fps=30"
    elif mode in ("左移", "pan_left", "右移", "pan_right"):
        sw = int(w * 1.3) // 2 * 2
        direction = "-" if mode in ("左移", "pan_left") else "+"
        z = (f"scale={sw}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:"
             f"x='(in_w-out_w)/2{direction}(in_w-out_w)/2*(t/{end:.2f}-0.5)*2':y='(in_h-out_h)/2',fps=30")
    else:
        z = f"zoompan=z='min(1+0.45*on/{frames},1.45)':d=1:s={w}x{h}:fps=30"
    fc = f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},{z},setsar=1,format=yuv420p[vout]" \
        if "zoompan" in z else f"[0:v]{z},setsar=1,format=yuv420p[vout]"
    print(f"关键帧运镜：{mode}", flush=True)
    return _motion_base(path, opts, fc, "keyframe_motion")

def op_color_preset(path, opts):
    """调色预设：电影感/日系清新/港风/胶片/黑金等一键套用。"""
    name = _preset(opts, "电影感") if not opts.get("color_preset") else opts.get("color_preset")
    if name not in COLOR_PRESETS:
        raise ValueError(f"没有这个调色预设：{name}。可选：{'、'.join(k for k in COLOR_PRESETS if not k.isascii())}")
    o = dict(opts); o["color_preset"] = name; o["subtitle"] = ""
    info = probe(path)
    out = OUT / f"{int(time.time())}_color_preset.mp4"
    print(f"调色预设「{name}」", flush=True)
    return [str(export_segment(path, 0, info["duration"], o, out))]

def op_speed(path, opts):
    """变速：参数栏填倍速（0.5 慢动作 / 2 快进），音画同步。"""
    try: sp = float(opts.get("param") or opts.get("speed") or opts.get("preset") or 1.5)
    except Exception: raise ValueError("倍速要填数字，如 0.5、1.5、2")
    sp = max(0.25, min(4.0, sp))
    info = probe(path)
    piece = _seg(path, 0, info["duration"], dict(opts, subtitle=""), "speed")
    atempo = sp; chain = []
    while atempo > 2.0: chain.append("atempo=2.0"); atempo /= 2.0
    while atempo < 0.5: chain.append("atempo=0.5"); atempo /= 0.5
    chain.append(f"atempo={atempo:.3f}")
    out = OUT / f"{int(time.time())}_speed.mp4"
    run(["ffmpeg", "-y", "-i", str(piece), "-vf", f"setpts=PTS/{sp:.3f},fps=30,format=yuv420p",
         "-af", ",".join(chain + ["aresample=48000"]), "-c:v", "libx264", "-crf", "23",
         "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
         "-movflags", "+faststart", str(out)])
    print(f"变速 {sp} 倍：{info['duration']:.1f}秒 -> {info['duration']/sp:.1f}秒", flush=True)
    return [str(out)]

def op_stabilize(path, opts):
    """画面防抖：deshake 稳定手持晃动。"""
    o = dict(opts); o["subtitle"] = ""
    piece = _seg(path, 0, probe(path)["duration"], o, "stab")
    out = OUT / f"{int(time.time())}_stabilize.mp4"
    run(["ffmpeg", "-y", "-i", str(piece), "-vf", "deshake=x=-1:y=-1:w=-1:h=-1:edge=mirror,fps=30,format=yuv420p",
         "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "copy", "-movflags", "+faststart", str(out)])
    print("画面防抖完成", flush=True)
    return [str(out)]

def op_audio_denoise(path, opts):
    """人声降噪：去底噪+高通，人声更干净。"""
    if not probe(path).get("has_audio"): raise ValueError("这个素材没有音频轨")
    out = OUT / f"{int(time.time())}_denoise.mp4"
    run(["ffmpeg", "-y", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
         "-af", "highpass=f=80,afftdn=nf=-25,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
         "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)])
    print("人声降噪完成", flush=True)
    return [str(out)]

def op_lut_apply(path, opts):
    """LUT 调色：图片/音频文件栏填 .cube 文件套用。"""
    lut = opts.get("image_path") or ""
    if not lut or not Path(lut).exists() or Path(lut).suffix.lower() != ".cube":
        raise ValueError("请在图片/音频文件栏选择 .cube LUT 文件")
    o = dict(opts); o["subtitle"] = ""
    piece = _seg(path, 0, probe(path)["duration"], o, "lut")
    out = OUT / f"{int(time.time())}_lut.mp4"
    run(["ffmpeg", "-y", "-i", str(piece), "-vf", f"lut3d='{_esc(str(Path(lut).resolve()))}',format=yuv420p",
         "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "copy", "-movflags", "+faststart", str(out)])
    print(f"LUT 调色：{Path(lut).name}", flush=True)
    return [str(out)]

def op_auto_music(path, opts):
    """自动配乐：音乐文件/文件夹自动混入，人声时自动压低（闪避）。"""
    src = opts.get("music_file") or opts.get("image_path") or opts.get("music_dir") or ""
    music = None
    if src and Path(src).is_file() and Path(src).suffix.lower() in (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".mp4", ".mov", ".mkv", ".webm"):
        try:
            if probe(src).get("has_audio"): music = Path(src)
        except Exception: pass
    if not music and opts.get("music_dir"): src = opts.get("music_dir")
    elif src and Path(src).is_dir():
        cands = [p for p in sorted(Path(src).iterdir()) if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")]
        if cands: music = cands[0]
    if not music: raise ValueError("请在图片/音频文件栏选择音乐文件，或填音乐文件夹")
    info = probe(path); dur = info["duration"]
    vol = max(0.0, min(1.5, float(opts.get("bgvol") or 0.3)))
    out = OUT / f"{int(time.time())}_auto_music.mp4"
    if info.get("has_audio"):
        fc = (f"[1:a]aloop=loop=-1:size=2e9,atrim=0:{dur:.3f},volume={vol:.2f},"
              f"afade=t=out:st={max(0, dur-1.5):.2f}:d=1.5[bg];"
              f"[0:a]asplit=2[main][sc];[bg][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[duck];"
              f"[main][duck]amix=inputs=2:duration=first:dropout_transition=0,aresample=48000[aout]")
        run(["ffmpeg", "-y", "-i", str(path), "-i", str(music), "-filter_complex", fc,
             "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
             "-ar", "48000", "-ac", "2", "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out)])
    else:
        run(["ffmpeg", "-y", "-i", str(path), "-stream_loop", "-1", "-i", str(music),
             "-map", "0:v:0", "-map", "1:a:0", "-af", f"volume={vol:.2f},atrim=0:{dur:.3f},aresample=48000",
             "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-t", f"{dur:.3f}",
             "-movflags", "+faststart", str(out)])
    print(f"自动配乐：{music.name}（音量 {vol}，人声闪避）", flush=True)
    return [str(out)]

# ================= Editkin 全功能补齐（原生实现，简体中文） =================
# 对照 Editkin 0.15 源码目录盘点后补齐的可做功能：转场大全/文字动画/贴纸/
# 画中画/画布填充/波形/音量包络/变速曲线/滤镜大全/字幕动画/导出规格/
# 批量导出/卡点/音效/音乐循环/播客剪辑/模板/素材体检/自动调色/白平衡/
# 封面/形状蒙版/画面降噪/放大/补帧/变声/音频特效/拼图/区域马赛克/
# 进度条/前后对比/倒放/旋转翻转。未复制 Editkin 代码。

def _preset(opts, default=""):
    v = str(opts.get("preset") or opts.get("param") or "").strip()
    return default if v in ("", "默认") else v

def _cap_end(path, opts):
    dur = probe(path)["duration"]
    cap = float(opts.get("total_max") or 0)
    end = min(dur, cap) if cap > 0 else dur
    return dur, max(0.5, end)

def _apply_vf(path, opts, vf, name, af=None):
    """单素材滤镜导出：按比例裁切后套 vf（vf 可为完整 filter_complex 含 [vout]）。"""
    info = probe(path); dur, end = _cap_end(path, opts)
    out = OUT / f"{int(time.time())}_{name}.mp4"
    base_af = af or f"apad=whole_dur={end:.3f},atrim=0:{end:.3f},aresample=48000"
    cmd = ["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(path)]
    if not info.get("has_audio"):
        cmd += ["-f", "lavfi", "-t", f"{end:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    if "[vout]" in vf:
        cmd += ["-filter_complex", vf, "-map", "[vout]"]
    else:
        cmd += ["-vf", ratio_filter(opts.get("ratio", "9:16")) + ("," + vf if vf else ""), "-map", "0:v:0"]
    if info.get("has_audio"):
        cmd += ["-map", "0:a:0", "-af", base_af]
    else:
        cmd += ["-map", "1:a:0"]
    cmd += ["-t", f"{end:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(out)]
    run(cmd); return [str(out)]

TRANSITIONS = {
    "淡入淡出": "fade", "叠化": "dissolve", "黑场过渡": "fadeblack", "白场过渡": "fadewhite",
    "左滑": "slideleft", "右滑": "slideright", "上滑": "slideup", "下滑": "slidedown",
    "左擦除": "wipeleft", "右擦除": "wiperight", "上擦除": "wipeup", "下擦除": "wipedown",
    "圆形打开": "circleopen", "圆形关闭": "circleclose", "圆形裁切": "circlecrop",
    "矩形裁切": "rectcrop", "像素化": "pixelize", "模糊过渡": "hblur", "缩放进入": "zoomin",
    "对角左上": "diagtl", "对角右上": "diagtr", "对角左下": "diagbl", "对角右下": "diagbr",
    "平滑左移": "smoothleft", "平滑右移": "smoothright", "平滑上移": "smoothup", "平滑下移": "smoothdown",
    "横向展开": "horzopen", "横向合拢": "horzclose", "纵向展开": "vertopen", "纵向合拢": "vertclose",
    "覆盖左移": "coverleft", "覆盖右移": "coverright", "揭开左移": "revealleft", "揭开右移": "revealright",
    "径向擦除": "radial", "灰度淡入": "fadegrays", "挤压横向": "squeezeh", "挤压纵向": "squeezev",
}

def op_transition_pack(items, opts):
    """转场大全：多条素材按所选转场拼接（38 种）。参数栏可填转场秒数。"""
    if len(items) < 2: raise ValueError("转场至少要 2 条素材")
    name = _preset(opts, "淡入淡出"); trans = TRANSITIONS.get(name, name if name in TRANSITIONS.values() else "fade")
    try: td = max(0.1, min(2.0, float(opts.get("param") or 0.5)))
    except Exception: td = 0.5
    seg_dur = max(1.0, float(opts.get("dur_max") or 3))
    pieces = []
    for it in items[:12]:
        info = probe(it["path"]); end = min(info["duration"], seg_dur + td)
        pieces.append(_seg(it["path"], 0, end, dict(opts, subtitle=""), "trans"))
    durs = [float(probe(p)["duration"]) for p in pieces]
    cmd = ["ffmpeg", "-y"]
    for p in pieces: cmd += ["-i", str(p)]
    vf, af = [], []; offset = durs[0] - td
    vf.append(f"[0:v][1:v]xfade=transition={trans}:duration={td}:offset={offset:.3f}[vx1]")
    af.append(f"[0:a][1:a]acrossfade=d={td}:c1=qsin:c2=qsin[ax1]")
    for i in range(2, len(pieces)):
        offset += durs[i - 1] - td
        vf.append(f"[vx{i-1}][{i}:v]xfade=transition={trans}:duration={td}:offset={offset:.3f}[vx{i}]")
        af.append(f"[ax{i-1}][{i}:a]acrossfade=d={td}:c1=qsin:c2=qsin[ax{i}]")
    out = OUT / f"{int(time.time())}_transition.mp4"
    run(cmd + ["-filter_complex", ";".join(vf + af), "-map", f"[vx{len(pieces)-1}]",
               "-map", f"[ax{len(pieces)-1}]", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
               "-movflags", "+faststart", str(out)])
    print(f"转场大全：{name}，{len(pieces)} 条素材拼接", flush=True)
    return [str(out)]

TEXT_ANIMS = ["淡入淡出", "上浮入场", "打字机", "逐字出现", "缩放弹入", "左滑入场", "描边闪烁", "底部升起"]

def _ass_anim_text(text, anim, dur):
    t = text.replace("\\", "").replace("{", "").replace("}", "")
    if anim == "淡入淡出": return r"{\fad(400,400)}" + t
    if anim == "上浮入场": return r"{\move(360,900,360,760,0,600)\fad(300,300)}" + t
    if anim == "左滑入场": return r"{\move(-200,760,360,760,0,500)\fad(200,300)}" + t
    if anim == "底部升起": return r"{\move(360,1320,360,1080,0,600)\fad(200,300)}" + t
    if anim == "缩放弹入": return r"{\fscx20\fscy20\t(0,350,\fscx110\fscy110)\t(350,500,\fscx100\fscy100)\fad(100,300)}" + t
    if anim == "描边闪烁": return r"{\bord6\t(0,500,\bord1)\t(500,1000,\bord6)\fad(200,300)}" + t
    if anim in ("打字机", "逐字出现"):
        per = max(6, int(dur * 70 / max(1, len(t))))
        return "".join(r"{\alpha&HFF&\t(%d,%d,\alpha&H00&)}%s" % (i * per * 10, i * per * 10 + 120, ch)
                       for i, ch in enumerate(t))
    return t

def op_text_animation(path, opts):
    """文字动画：标题文字动画入场（参数栏填文字，预设选动画）。"""
    anim = _preset(opts, "淡入淡出")
    text = str(opts.get("subtitle") or opts.get("param") or "精彩标题").strip() or "精彩标题"
    if anim in TEXT_ANIMS and text == anim: text = "精彩标题"
    dur, end = _cap_end(path, opts)
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    ass = TMP / f"tanm_{int(time.time()*1000)}.ass"
    head = ("[Script Info]\nScriptType: v4.00+\n" f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Microsoft YaHei,64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,4,0,5,24,24,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    body = f"Dialogue: 0,{_ass_time(0)},{_ass_time(end)},Default,,0,0,0,,{_ass_anim_text(text, anim, end)}\n"
    ass.write_text(head + body, encoding="utf-8")
    print(f"文字动画：{anim}「{text}」", flush=True)
    return _apply_vf(path, opts, f"ass='{_esc(str(ass))}'", "text_anim")

def _overlay_pos(pos):
    return {"左上": "24:24", "右上": "W-w-24:24", "左下": "24:H-h-24", "右下": "W-w-24:H-h-24",
            "居中": "(W-w)/2:(H-h)/2", "顶部居中": "(W-w)/2:24", "底部居中": "(W-w)/2:H-h-24"}.get(pos, "W-w-24:H-h-24")

def op_sticker_overlay(path, opts):
    """贴纸水印：图片贴到画面角落（图片栏选图，预设选位置，参数填宽度占比%）。"""
    img = opts.get("image_path") or ""
    if not img or not Path(img).exists(): raise ValueError("请在图片/音频文件栏选择贴纸图片")
    pos = _preset(opts, "右下")
    try: pct = max(5, min(80, float(opts.get("param") or 22)))
    except Exception: pct = 22
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); sw = int(w * pct / 100)
    info = probe(path); dur, end = _cap_end(path, opts)
    fc = (f"[0:v]{ratio_filter(opts.get('ratio', '9:16'))}[bg];"
          f"[1:v]scale={sw}:-1,format=rgba,colorchannelmixer=aa=0.92[st];"
          f"[bg][st]overlay={_overlay_pos(pos)}:format=auto,fps=30,format=yuv420p[vout]")
    out = OUT / f"{int(time.time())}_sticker.mp4"
    cmd = ["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(path), "-loop", "1", "-i", str(img),
           "-filter_complex", fc, "-map", "[vout]"]
    if info.get("has_audio"): cmd += ["-map", "0:a:0", "-af", f"apad=whole_dur={end:.3f},atrim=0:{end:.3f},aresample=48000"]
    else: cmd += ["-f", "lavfi", "-t", f"{end:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-map", "2:a:0"]
    cmd += ["-t", f"{end:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    run(cmd); print(f"贴纸水印：{pos}，宽 {pct:.0f}%", flush=True)
    return [str(out)]

def op_pip_overlay(items, opts):
    """画中画：第二条素材小窗叠到主画面（预设选位置）。"""
    if len(items) < 2: raise ValueError("画中画至少要 2 条素材（主画面+小窗）")
    main, sub = items[0]["path"], items[1]["path"]
    pos = _preset(opts, "右下")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); sw = int(w * 0.36)
    dur, end = _cap_end(main, opts)
    fc = (f"[0:v]{ratio_filter(opts.get('ratio', '9:16'))}[bg];"
          f"[1:v]scale={sw}:-2,pad=iw+8:ih+8:4:4:white[fg];"
          f"[bg][fg]overlay={_overlay_pos(pos)}:format=auto,fps=30,format=yuv420p[vout]")
    out = OUT / f"{int(time.time())}_pip.mp4"
    run(["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(main),
         "-stream_loop", "-1", "-i", str(sub), "-filter_complex", fc,
         "-map", "[vout]", "-map", "0:a:0", "-af", f"apad=whole_dur={end:.3f},atrim=0:{end:.3f},aresample=48000",
         "-t", f"{end:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)])
    print(f"画中画：小窗在{pos}", flush=True)
    return [str(out)]

def op_canvas_fill(path, opts):
    """画布填充：横竖转换时背景填充方式（模糊/纯色/镜像/黑边/放大裁切）。"""
    mode = _preset(opts, "模糊背景")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    if mode == "模糊背景":
        fc = (f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24[bg];"
              f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30,format=yuv420p[vout]")
        return _apply_vf(path, opts, fc, "canvas_blur")
    if mode == "镜像填充":
        fc = (f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},hflip,boxblur=12[bg];"
              f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30,format=yuv420p[vout]")
        return _apply_vf(path, opts, fc, "canvas_mirror")
    color = {"纯色填充": "0x222233", "白边填充": "white", "黑边填充": "black"}.get(mode)
    if color:
        vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:{color},fps=30,format=yuv420p[vout]"
        return _apply_vf(path, opts, f"[0:v]{vf}", "canvas_pad")
    print("画布填充：放大裁切", flush=True)
    return _apply_vf(path, opts, "", "canvas_crop")

def op_audio_waveform(path, opts):
    """音频波形图：把声音画成波形视频（线条/柱状/频谱）。"""
    mode = _preset(opts, "线条波形")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    dur, end = _cap_end(path, opts)
    if mode == "频谱柱状":
        fc = f"[0:a]showspectrum=s={w}x{h}:mode=combined:color=intensity:scale=log,format=yuv420p[vout]"
    elif mode == "柱状波形":
        fc = f"[0:a]showwaves=s={w}x{h//2}:mode=cline:colors=0xff8fb8,pad={w}:{h}:0:(oh-ih)/2:0x1a1a2e,format=yuv420p[vout]"
    else:
        fc = f"[0:a]showwaves=s={w}x{h//2}:mode=line:colors=0x5ec8e8,pad={w}:{h}:0:(oh-ih)/2:0x1a1a2e,format=yuv420p[vout]"
    out = OUT / f"{int(time.time())}_waveform.mp4"
    run(["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(path), "-filter_complex", fc,
         "-map", "[vout]", "-map", "0:a:0", "-af", f"apad=whole_dur={end:.3f},atrim=0:{end:.3f},aresample=48000",
         "-t", f"{end:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)])
    print(f"音频波形图：{mode}", flush=True)
    return [str(out)]

def op_volume_envelope(path, opts):
    """音量包络：音量随时间变化曲线。"""
    mode = _preset(opts, "淡入淡出"); dur, end = _cap_end(path, opts)
    afs = {
        "淡入淡出": f"afade=t=in:d=1,afade=t=out:st={max(0, end-1):.2f}:d=1",
        "开头渐强": "volume='min(1,t/3)':eval=frame",
        "结尾渐弱": f"volume='max(0.1,1-max(0,t-{max(0, end-3):.2f})/3)':eval=frame",
        "中间压低": f"volume='if(between(t,{end*0.35:.2f},{end*0.65:.2f}),0.35,1)':eval=frame",
        "呼吸起伏": "volume='0.75+0.25*sin(2*PI*t/4)':eval=frame",
        "整体放大": "volume=1.6,alimiter=limit=0.95",
        "整体减小": "volume=0.5",
    }
    af = afs.get(mode, afs["淡入淡出"]) + f",apad=whole_dur={end:.3f},atrim=0:{end:.3f},aresample=48000"
    print(f"音量包络：{mode}", flush=True)
    return _apply_vf(path, opts, "", "volume_env", af=af)

def _atempo_chain(sp):
    chain = []
    while sp > 2.0: chain.append("atempo=2.0"); sp /= 2.0
    while sp < 0.5: chain.append("atempo=0.5"); sp /= 0.5
    chain.append(f"atempo={sp:.3f}")
    return ",".join(chain)

def op_speed_curve(path, opts):
    """变速曲线：分段变速（先慢后快/中间慢动作等），音画同步。"""
    mode = _preset(opts, "中间慢动作"); dur, end = _cap_end(path, opts)
    curves = {"先慢后快": [0.6, 1.0, 1.6], "先快后慢": [1.6, 1.0, 0.6],
              "中间慢动作": [1.2, 0.4, 1.2], "中间快进": [0.8, 2.2, 0.8],
              "顿挫卡点": [2.0, 0.5, 2.0], "全程慢动作": [0.5, 0.5, 0.5], "全程快进": [2.0, 2.0, 2.0]}
    speeds = curves.get(mode, curves["中间慢动作"])
    pieces = []; third = end / 3
    for i, sp in enumerate(speeds):
        piece = _seg(path, i * third, min(end, (i + 1) * third), dict(opts, subtitle=""), "curve")
        outp = TMP / f"curve_sp_{int(time.time()*1000)}_{i}.mp4"
        run(["ffmpeg", "-y", "-i", str(piece), "-vf", f"setpts=PTS/{sp:.3f},fps=30,format=yuv420p",
             "-af", _atempo_chain(sp) + ",aresample=48000", "-c:v", "libx264", "-crf", "23",
             "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(outp)])
        pieces.append(outp)
    out = OUT / f"{int(time.time())}_speed_curve.mp4"
    concat_files(pieces, out, opts)
    print(f"变速曲线：{mode}（{speeds}）", flush=True)
    return [str(out)]

FILTER_PACK = {
    "冷白皮": "eq=brightness=.06:saturation=.92,colorbalance=bs=.06:rs=-.03",
    "暖黄氛围": "colorbalance=rs=.16:gs=.06:bs=-.16,eq=saturation=1.1",
    "青蓝冷调": "colorbalance=bs=.14:rs=-.08,eq=contrast=1.05",
    "梦幻柔光": "gblur=sigma=1.2,eq=brightness=.05:saturation=1.05",
    "高饱和": "eq=saturation=1.6:contrast=1.08",
    "低饱和高级灰": "eq=saturation=.55:contrast=1.05:brightness=.02",
    "锐化清晰": "unsharp=5:5:1.2:5:5:0.6",
    "暗角聚焦": "vignette=PI/3.5",
    "老电影": "hue=s=.35,noise=alls=14:allf=t,vignette=PI/4,eq=contrast=1.1",
    "负片反转": "negate",
    "浮雕": "edgedetect=mode=colormix:high=0.2",
    "鱼眼": "lenscorrection=cx=0.5:cy=0.5:k1=-0.35:k2=0.1",
    "镜像": "hflip",
    "上下翻转": "vflip",
    "旋转90度": "transpose=1",
    "旋转270度": "transpose=2",
    "黑白": "hue=s=0",
    "怀旧棕褐": "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
    "霓虹描边": "edgedetect=mode=colormix:high=0.05,eq=saturation=1.8",
    "像素风": "scale=iw/12:ih/12:flags=neighbor,scale=iw*12:ih*12:flags=neighbor",
}

def op_filter_pack(path, opts):
    """滤镜大全：20 种一键滤镜。"""
    name = _preset(opts, "冷白皮")
    vf = FILTER_PACK.get(name)
    if not vf: raise ValueError(f"没有这个滤镜：{name}。可选：{'、'.join(FILTER_PACK)}")
    print(f"滤镜大全：{name}", flush=True)
    return _apply_vf(path, opts, vf, "filter")

def op_subtitle_animation(path, opts):
    """字幕动画：字幕带动画入场烧录（淡入/上浮/逐字/弹入）。"""
    anim = _preset(opts, "淡入淡出")
    cues = get_transcript(path, opts)
    if not cues: raise ValueError("没识别到字幕，先给字幕文件或换有口播的素材")
    dur, end = _cap_end(path, opts)
    cues = [(s, min(e, end), t) for s, e, t in cues if s < end]
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    ass = TMP / f"subanim_{int(time.time()*1000)}.ass"
    head = ("[Script Info]\nScriptType: v4.00+\n" f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Microsoft YaHei,52,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,4,0,2,24,24,80,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = []
    for s, e, t in cues:
        a = anim if anim in TEXT_ANIMS else "淡入淡出"
        lines.append(f"Dialogue: 0,{_ass_time(s)},{_ass_time(e)},Default,,0,0,0,,{_ass_anim_text(t, a, e - s)}")
    ass.write_text(head + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"字幕动画：{anim}，{len(cues)} 句", flush=True)
    return _apply_vf(path, opts, f"ass='{_esc(str(ass))}'", "sub_anim")

EXPORT_PRESETS = {
    "抖音竖屏1080": (1080, 1920, 30, "18", "mp4"), "快手竖屏": (1080, 1920, 30, "20", "mp4"),
    "小红书3比4": (1080, 1440, 30, "20", "mp4"), "B站横屏1080": (1920, 1080, 30, "18", "mp4"),
    "4K超清": (2160, 3840, 30, "16", "mp4"), "720小文件": (720, 1280, 30, "28", "mp4"),
    "方形1比1": (1080, 1080, 30, "20", "mp4"), "60帧流畅": (1080, 1920, 60, "18", "mp4"),
}

def op_export_preset(path, opts):
    """导出规格：按平台规格转码（分辨率/帧率/码率）；含 GIF/仅音频/封面。"""
    name = _preset(opts, "抖音竖屏1080"); dur, end = _cap_end(path, opts)
    if name == "GIF动图":
        out = OUT / f"{int(time.time())}_export.gif"
        run(["ffmpeg", "-y", "-ss", "0", "-to", f"{min(end, 15):.2f}", "-i", str(path),
             "-vf", "fps=12,scale=480:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse", str(out)])
        print("导出规格：GIF动图", flush=True); return [str(out)]
    if name == "仅音频MP3":
        out = OUT / f"{int(time.time())}_export.mp3"
        run(["ffmpeg", "-y", "-i", str(path), "-vn", "-c:a", "libmp3lame", "-b:a", "192k", str(out)])
        print("导出规格：仅音频MP3", flush=True); return [str(out)]
    if name == "封面图":
        out = OUT / f"{int(time.time())}_cover.jpg"
        run(["ffmpeg", "-y", "-ss", f"{min(1.0, end / 2):.2f}", "-i", str(path), "-frames:v", "1",
             "-vf", ratio_filter(opts.get("ratio", "9:16")), "-q:v", "2", str(out)])
        print("导出规格：封面图", flush=True); return [str(out)]
    spec = EXPORT_PRESETS.get(name)
    if not spec: raise ValueError(f"没有这个规格：{name}。可选：{'、'.join(list(EXPORT_PRESETS) + ['GIF动图', '仅音频MP3', '封面图'])}")
    w, h, fps, crf, ext = spec
    out = OUT / f"{int(time.time())}_export.{ext}"
    info = probe(path)
    cmd = ["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(path),
           "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps},format=yuv420p",
           "-map", "0:v:0"]
    if info.get("has_audio"): cmd += ["-map", "0:a:0", "-af", "aresample=48000"]
    cmd += ["-c:v", "libx264", "-crf", crf, "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    run(cmd); print(f"导出规格：{name} {w}x{h} {fps}fps", flush=True)
    return [str(out)]

def op_batch_export(items, opts):
    """批量导出：每条素材一次导出多比例版本。"""
    mode = _preset(opts, "竖屏+横屏+方形")
    ratios = {"竖屏+横屏+方形": ["9:16", "16:9", "1:1"], "只竖屏": ["9:16"],
              "竖屏+小红书": ["9:16", "4:5"], "全比例": ["9:16", "16:9", "1:1", "4:5"]}.get(mode, ["9:16", "16:9", "1:1"])
    outs = []
    for it in items[:10]:
        dur, end = _cap_end(it["path"], opts)
        for r in ratios:
            out = OUT / f"{int(time.time())}_{Path(it['path']).stem[:16]}_{r.replace(':', 'x')}.mp4"
            export_segment(it["path"], 0, end, dict(opts, ratio=r, subtitle=""), out)
            outs.append(str(out))
    print(f"批量导出：{len(items[:10])} 条 × {len(ratios)} 比例 = {len(outs)} 个文件", flush=True)
    return outs

def op_beat_montage(items, opts):
    """卡点混剪：按 BPM 节拍网格切镜头拼接（预设选 BPM）。"""
    bpm_name = _preset(opts, "120BPM")
    try: bpm = float(re.sub(r"[^0-9.]", "", bpm_name) or 120)
    except Exception: bpm = 120
    bpm = max(60, min(180, bpm)); beat = 60.0 / bpm
    total = max(6.0, float(opts.get("total_min") or 15)); total = min(total, 60)
    pieces = []; cursor = {}; t = 0.0; i = 0
    while t < total:
        it = items[i % len(items)]; src = it["path"]; info = probe(src)
        st = cursor.get(src, 0.0)
        if st + beat * 2 > info["duration"]: st = 0.0
        cursor[src] = st + beat * 2
        pieces.append(_seg(src, st, min(info["duration"], st + beat * 2), dict(opts, subtitle=""), "beat"))
        t += beat * 2; i += 1
        if i > 60: break
    out = OUT / f"{int(time.time())}_beat.mp4"
    concat_files(pieces, out, dict(opts, transition="none"))
    print(f"卡点混剪：{bpm:.0f}BPM，每 {beat*2:.2f} 秒一切，共 {len(pieces)} 镜", flush=True)
    return [str(out)]

def op_sfx_pack(path, opts):
    """音效添加：合成音效混入（叮/扫过/鼓点/点击/弹出），参数填出现秒数。"""
    name = _preset(opts, "叮咚提示")
    try: at = max(0.0, float(opts.get("param") or 0.5))
    except Exception: at = 0.5
    dur, end = _cap_end(path, opts)
    gens = {
        "叮咚提示": "sine=frequency=1320:duration=0.6",
        "扫过音效": "anoisesrc=duration=0.8:color=pink:amplitude=0.5",
        "鼓点": "sine=frequency=90:duration=0.5",
        "点击音": "sine=frequency=2200:duration=0.12",
        "弹出音": "sine=frequency=660:duration=0.35",
        "成功音": "sine=frequency=880:duration=0.8",
    }
    gen = gens.get(name, gens["叮咚提示"])
    delay = int(at * 1000)
    fc = (f"[1:a]afade=t=out:st=0.3:d=0.4,adelay={delay}|{delay},volume=0.7[sfx];"
          f"[0:a][sfx]amix=inputs=2:duration=first:dropout_transition=0,aresample=48000[aout]")
    out = OUT / f"{int(time.time())}_sfx.mp4"
    run(["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(path),
         "-f", "lavfi", "-i", gen, "-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]",
         "-vf", ratio_filter(opts.get("ratio", "9:16")), "-t", f"{end:.3f}",
         "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)])
    print(f"音效添加：{name} 在 {at:.1f} 秒", flush=True)
    return [str(out)]

def op_loop_music(path, opts):
    """音乐循环：背景音乐循环铺满整条+淡入淡出（图片栏选音乐）。"""
    music = opts.get("image_path") or ""
    if not music or not Path(music).exists() or _is_image(music):
        raise ValueError("请在图片/音频文件栏选择音乐文件（mp3/wav等，不是图片）")
    dur, end = _cap_end(path, opts)
    fc = (f"[0:v]{ratio_filter(opts.get('ratio', '9:16'))}[vout];"
          f"[1:a]atrim=0:{end:.3f},afade=t=in:d=1,afade=t=out:st={max(0, end-1.5):.2f}:d=1.5,volume=0.35[bg];"
          f"[0:a][bg]amix=inputs=2:duration=first:dropout_transition=0,aresample=48000[aout]")
    out = OUT / f"{int(time.time())}_loop_music.mp4"
    run(["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(path),
         "-stream_loop", "-1", "-i", str(music), "-filter_complex", fc,
         "-map", "[vout]", "-map", "[aout]",
         "-t", f"{end:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)])
    print("音乐循环：已铺满整条并淡入淡出", flush=True)
    return [str(out)]

def op_podcast_cut(path, opts):
    """播客剪辑：剪静音+剪口头禅+响度统一一条龙。"""
    o = dict(opts); files = None
    try: files = op_silence_cut(path, o)
    except Exception as e: print(f"播客剪辑：静音剪除跳过（{e}）", flush=True)
    src = files[0] if files else path
    try: files = op_filler_cut(src, o); src = files[0]
    except Exception as e: print(f"播客剪辑：口头禅剪除跳过（{e}）", flush=True)
    out = OUT / f"{int(time.time())}_podcast.mp4"
    run(["ffmpeg", "-y", "-i", str(src), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
         "-movflags", "+faststart", str(out)])
    print("播客剪辑：静音/口头禅/响度处理完成", flush=True)
    return [str(out)]

TEMPLATES = {
    "带货口播": {"ratio": "9:16", "color": "vivid", "style": "大字描边", "transition": "dissolve"},
    "探店美食": {"ratio": "9:16", "color": "暖阳午后", "style": "黄字黑边", "transition": "fade"},
    "旅行vlog": {"ratio": "16:9", "color": "日系清新", "style": "极简小字", "transition": "fade"},
    "知识分享": {"ratio": "9:16", "color": "清透人像", "style": "底部黑条", "transition": "fade"},
    "产品展示": {"ratio": "1:1", "color": "黑金高级", "style": "极简小字", "transition": "dissolve"},
    "情感故事": {"ratio": "4:5", "color": "港风复古", "style": "粉色少女", "transition": "fade"},
    "电影短片": {"ratio": "16:9", "color": "电影感", "style": "极简小字", "transition": "fadeblack"},
    "日常记录": {"ratio": "9:16", "color": "奶油柔光", "style": "粉色少女", "transition": "fade"},
}

def op_template_apply(items, opts):
    """模板套用：短视频/长视频模板一键成片（比例+调色+字幕+转场）。"""
    name = _preset(opts, "带货口播"); tpl = TEMPLATES.get(name)
    if not tpl: raise ValueError(f"没有这个模板：{name}。可选：{'、'.join(TEMPLATES)}")
    o = dict(opts); o["ratio"] = tpl["ratio"]; o["color_preset"] = tpl["color"]
    trans = tpl["transition"]
    pieces = []
    for it in items[:10]:
        dur, end = _cap_end(it["path"], opts)
        piece = _seg(it["path"], 0, end, dict(o, subtitle=""), "tpl")
        try:
            cues = [(s, min(e, end), t) for s, e, t in get_transcript(it["path"], opts) if s < end]
            if cues:
                styled = TMP / f"tpl_sub_{int(time.time()*1000)}.mp4"
                _burn_ass(piece, cues, o, styled, tpl["style"]); piece = styled
        except Exception: pass
        pieces.append(piece)
    out = OUT / f"{int(time.time())}_template.mp4"
    if len(pieces) > 1 and trans in ("fade", "dissolve"):
        concat_files(pieces, out, dict(o, transition=trans))
    elif len(pieces) > 1:
        oo = dict(o); oo["preset"] = next((k for k, v in TRANSITIONS.items() if v == trans), "淡入淡出")
        oo["dur_max"] = 999
        fake = [{"path": str(p)} for p in pieces]
        return op_transition_pack(fake, oo)
    else:
        shutil.copy2(pieces[0], out)
    print(f"模板套用：{name}（{tpl['ratio']}）", flush=True)
    return [str(out)]

def op_media_info(items, opts):
    """素材体检：批量检测时长/分辨率/帧率/音量并出报告。"""
    rows = []
    for it in items[:50]:
        p = it["path"]; info = probe(p)
        vol = ""
        try:
            r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-i", str(p), "-af", "volumedetect", "-f", "null", "-"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
            m = re.search(r"mean_volume:\s*([-\d.]+) dB", r.stderr or "")
            if m: vol = m.group(1) + "dB"
        except Exception: pass
        rows.append({"file": Path(p).name, "duration": round(info["duration"], 2),
                     "width": info["width"], "height": info["height"], "fps": info["fps"],
                     "has_audio": info["has_audio"], "mean_volume": vol,
                     "bit_rate_kbps": int(info["bit_rate"] / 1000)})
    out = OUT / f"{int(time.time())}_素材体检.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    txt = OUT / f"{int(time.time())}_素材体检.txt"
    lines = ["素材体检报告", "=" * 40]
    for r in rows:
        lines.append(f"{r['file']}  {r['duration']}秒  {r['width']}x{r['height']}  {r['fps']}fps  "
                     f"音频{'有' if r['has_audio'] else '无'}  平均音量{r['mean_volume'] or '未知'}  {r['bit_rate_kbps']}kbps")
    txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"素材体检：{len(rows)} 条素材报告已生成", flush=True)
    return [str(txt), str(out)]

def _frame_avg_rgb(path, t=1.0):
    raw = TMP / f"avg_{int(time.time()*1000)}.ppm"
    run(["ffmpeg", "-y", "-ss", str(t), "-i", str(path), "-frames:v", "1",
         "-vf", "scale=64:64", str(raw)])
    data = raw.read_bytes()
    # 解析 P6 PPM
    parts = data.split(b"\n", 3)
    pix = parts[3] if len(parts) > 3 else b""
    n = max(1, len(pix) // 3)
    r = sum(pix[0::3]) / n; g = sum(pix[1::3]) / n; b = sum(pix[2::3]) / n
    return r, g, b

def op_auto_color(path, opts):
    """自动调色：分析画面平均亮度/色彩自动校正曝光与饱和。"""
    r, g, b = _frame_avg_rgb(path)
    lum = (r + g + b) / 3
    bright = max(-0.18, min(0.18, (128 - lum) / 700))
    sat = 1.12 if max(r, g, b) - min(r, g, b) < 28 else 1.02
    vf = f"eq=brightness={bright:.3f}:contrast=1.06:saturation={sat:.2f},colorbalance=rs={(g-r)/900:.3f}:bs={(g-b)/900:.3f}"
    print(f"自动调色：平均亮度 {lum:.0f}，亮度校正 {bright:+.3f}", flush=True)
    return _apply_vf(path, opts, vf, "auto_color")

def op_white_balance(path, opts):
    """白平衡校正：灰世界自动校正偏色（或选冷/暖）。"""
    mode = _preset(opts, "自动校正")
    if mode == "偏冷修正":
        vf = "colorbalance=rs=.10:bs=-.10"
    elif mode == "偏暖修正":
        vf = "colorbalance=rs=-.10:bs=.10"
    else:
        r, g, b = _frame_avg_rgb(path)
        vf = f"colorbalance=rs={max(-.25, min(.25, (g-r)/500)):.3f}:gs=0:bs={max(-.25, min(.25, (g-b)/500)):.3f}"
        print(f"白平衡：平均 RGB {r:.0f}/{g:.0f}/{b:.0f} 自动校正", flush=True)
    return _apply_vf(path, opts, vf, "white_balance")

def op_cover_make(path, opts):
    """封面制作：抽帧+大标题+描边出封面图（参数填标题）。"""
    title = str(opts.get("subtitle") or opts.get("param") or "精彩内容").strip() or "精彩内容"
    style = _preset(opts, "大字标题")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    dur, end = _cap_end(path, opts)
    tf = TMP / f"cover_{int(time.time()*1000)}.txt"; tf.write_text(title, encoding="utf-8")
    size = 92 if style == "大字标题" else 64
    y = "(h-text_h)/2" if style != "底部标题" else "h-260"
    vf = (ratio_filter(opts.get("ratio", "9:16")) +
          f",drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize={size}:fontcolor=white:"
          f"borderw=6:bordercolor=black:x=(w-text_w)/2:y={y}")
    out = OUT / f"{int(time.time())}_cover.jpg"
    run(["ffmpeg", "-y", "-ss", f"{min(1.0, end/2):.2f}", "-i", str(path), "-frames:v", "1",
         "-vf", vf, "-q:v", "2", str(out)])
    print(f"封面制作：「{title}」", flush=True)
    return [str(out)]

def op_mask_shape(path, opts):
    """形状蒙版：圆形/圆角/电影黑边等形状裁切+模糊背景。"""
    mode = _preset(opts, "圆形蒙版")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    if mode == "电影黑边":
        bar = int(h * 0.11)
        vf = f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill"
        return _apply_vf(path, opts, vf, "mask_cinema")
    if mode == "左右竖条":
        bar = int(w * 0.12)
        vf = f"drawbox=x=0:y=0:w={bar}:h=ih:color=black:t=fill,drawbox=x=iw-{bar}:y=0:w={bar}:h=ih:color=black:t=fill"
        return _apply_vf(path, opts, vf, "mask_bars")
    if mode == "圆角矩形":
        expr = "if(lt(abs(X-W/2),W/2-90)*lt(abs(Y-H/2),H/2-90),255,if(lt(pow(abs(X-W/2)-(W/2-90),2)+pow(abs(Y-H/2)-(H/2-90),2),8100),255,0))"
    else:  # 圆形蒙版
        expr = "if(lt(pow(X-W/2,2)+pow(Y-H/2,2),pow(min(W,H)/2-20,2)),255,0)"
    fc = (f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24[bg];"
          f"[b]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},format=rgba,"
          f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{expr}'[fg];"
          f"[bg][fg]overlay=0:0,fps=30,format=yuv420p[vout]")
    print(f"形状蒙版：{mode}", flush=True)
    return _apply_vf(path, opts, fc, "mask_shape")

def op_video_denoise(path, opts):
    """画面降噪：去除噪点雪花（轻/中/强）。"""
    mode = _preset(opts, "中等降噪")
    vf = {"轻度降噪": "hqdn3d=2:1.5:3:2.25", "中等降噪": "hqdn3d=5:4:7:5",
          "强力降噪": "hqdn3d=10:8:14:10,unsharp=5:5:0.6"}.get(mode, "hqdn3d=5:4:7:5")
    print(f"画面降噪：{mode}", flush=True)
    return _apply_vf(path, opts, vf, "vdenoise")

def op_upscale(path, opts):
    """清晰放大：放大到 1080 宽+锐化（非 AI 超分）。"""
    mode = _preset(opts, "放大到1080")
    tw = {"放大到720": 720, "放大到1080": 1080, "放大到1440": 1440}.get(mode, 1080)
    info = probe(path); dur, end = _cap_end(path, opts)
    out = OUT / f"{int(time.time())}_upscale.mp4"
    cmd = ["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(path),
           "-vf", f"scale={tw}:-2:flags=lanczos,unsharp=5:5:0.9:5:5:0.4,fps=30,format=yuv420p",
           "-map", "0:v:0"]
    if info.get("has_audio"): cmd += ["-map", "0:a:0", "-af", "aresample=48000"]
    cmd += ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    run(cmd); print(f"清晰放大：宽 {tw}px", flush=True)
    return [str(out)]

def op_frame_interpolate(path, opts):
    """补帧流畅：插帧到 60fps。"""
    mode = _preset(opts, "补到60帧"); fps = 60 if "60" in mode else 48
    print(f"补帧流畅：{fps}fps", flush=True)
    return _apply_vf(path, opts, f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1", "interp")

def op_voice_change(path, opts):
    """变声：萝莉/大叔/机器人/电话音。"""
    mode = _preset(opts, "萝莉音"); dur, end = _cap_end(path, opts)
    afs = {"萝莉音": "asetrate=48000*1.35,aresample=48000,atempo=0.74",
           "大叔音": "asetrate=48000*0.72,aresample=48000,atempo=1.39",
           "机器人": "afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75,aresample=48000",
           "电话音": "highpass=f=400,lowpass=f=3000,aresample=48000",
           "回声": "aecho=0.8:0.85:60:0.4,aresample=48000"}
    af = afs.get(mode, afs["萝莉音"]) + f",apad=whole_dur={end:.3f},atrim=0:{end:.3f}"
    print(f"变声：{mode}", flush=True)
    return _apply_vf(path, opts, "", "voice", af=af)

def op_audio_effect(path, opts):
    """音频特效：混响/空旷/浴室/收音机。"""
    mode = _preset(opts, "混响"); dur, end = _cap_end(path, opts)
    afs = {"混响": "aecho=0.8:0.9:1000:0.3",
           "空旷大厅": "aecho=0.8:0.9:1000|1800:0.3|0.25",
           "浴室": "aecho=0.8:0.88:60:0.4",
           "收音机": "highpass=f=300,lowpass=f=4000,acompressor",
           "低音增强": "bass=g=8:f=110",
           "高音明亮": "treble=g=6:f=6000"}
    af = afs.get(mode, afs["混响"]) + f",aresample=48000,apad=whole_dur={end:.3f},atrim=0:{end:.3f}"
    print(f"音频特效：{mode}", flush=True)
    return _apply_vf(path, opts, "", "audio_fx", af=af)

def op_contact_sheet(items, opts):
    """素材拼图：多条素材抽帧拼成一张预览图。"""
    frames = []
    for it in items[:16]:
        info = probe(it["path"])
        f = TMP / f"sheet_{int(time.time()*1000)}_{len(frames)}.jpg"
        run(["ffmpeg", "-y", "-ss", f"{min(1.0, info['duration']/2):.2f}", "-i", str(it["path"]),
             "-frames:v", "1", "-vf", "scale=360:640:force_original_aspect_ratio=increase,crop=360:640", "-q:v", "3", str(f)])
        frames.append(f)
    if not frames: raise ValueError("没有素材")
    cols = 4 if len(frames) > 4 else len(frames); rows = math.ceil(len(frames) / cols)
    cmd = ["ffmpeg", "-y"]
    for f in frames: cmd += ["-i", str(f)]
    ins = "".join(f"[{i}:v]" for i in range(len(frames)))
    layout = "|".join(f"{(i % cols) * 364}_{(i // cols) * 644}" for i in range(len(frames)))
    fc = f"{ins}xstack=inputs={len(frames)}:layout={layout}[vout]"
    out = OUT / f"{int(time.time())}_contact_sheet.jpg"
    run(cmd + ["-filter_complex", fc, "-map", "[vout]", "-frames:v", "1", "-q:v", "2", str(out)])
    print(f"素材拼图：{len(frames)} 张拼成预览图", flush=True)
    return [str(out)]

def op_region_mosaic(path, opts):
    """区域马赛克：遮挡画面某区域（上/中/下/全屏模糊）。"""
    mode = _preset(opts, "底部区域")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    regions = {"顶部区域": (0, 0, w, h // 4), "中间区域": (0, h * 3 // 8, w, h // 4),
               "底部区域": (0, h * 3 // 4, w, h // 4), "全屏模糊": (0, 0, w, h)}
    x, y, rw, rh = regions.get(mode, regions["底部区域"])
    if mode == "全屏模糊":
        return _apply_vf(path, opts, "boxblur=18", "mosaic")
    fc = (f"[0:v]{ratio_filter(opts.get('ratio', '9:16'))},split[a][b];"
          f"[b]crop={rw}:{rh}:{x}:{y},scale=iw/16:ih/16:flags=neighbor,scale={rw}:{rh}:flags=neighbor[mos];"
          f"[a][mos]overlay={x}:{y},fps=30,format=yuv420p[vout]")
    print(f"区域马赛克：{mode}", flush=True)
    return _apply_vf(path, opts, fc, "mosaic")

def op_progress_bar(path, opts):
    """进度条：底部播放进度条+百分比区域。"""
    mode = _preset(opts, "粉色进度条"); dur, end = _cap_end(path, opts)
    color = {"粉色进度条": "0xff8fb8", "蓝色进度条": "0x5ec8e8", "白色进度条": "white"}.get(mode, "0xff8fb8")
    vf = (f"drawbox=x=0:y=ih-14:w=iw:h=14:color=black@0.45:t=fill,"
          f"drawbox=x=0:y=ih-14:w='iw*t/{end:.2f}':h=14:color={color}:t=fill")
    print(f"进度条：{mode}", flush=True)
    return _apply_vf(path, opts, vf, "progress")

def op_compare_split(items, opts):
    """前后对比：两条素材左右分屏对比（参数填左/右标签）。"""
    if len(items) < 2: raise ValueError("前后对比要 2 条素材")
    w, h = RATIOS.get(opts.get("ratio", "16:9"), (1280, 720))
    hw = w // 2; dur, end = _cap_end(items[0]["path"], opts)
    fc = (f"[0:v]scale={hw}:{h}:force_original_aspect_ratio=increase,crop={hw}:{h},fps=30[l];"
          f"[1:v]scale={hw}:{h}:force_original_aspect_ratio=increase,crop={hw}:{h},fps=30[r];"
          f"[l][r]hstack=inputs=2,format=yuv420p[vout]")
    out = OUT / f"{int(time.time())}_compare.mp4"
    run(["ffmpeg", "-y", "-ss", "0", "-to", f"{end:.3f}", "-i", str(items[0]["path"]),
         "-stream_loop", "-1", "-i", str(items[1]["path"]), "-filter_complex", fc,
         "-map", "[vout]", "-map", "0:a:0", "-af", f"apad=whole_dur={end:.3f},atrim=0:{end:.3f},aresample=48000",
         "-t", f"{end:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)])
    print("前后对比：左右分屏完成", flush=True)
    return [str(out)]

def op_reverse_video(path, opts):
    """倒放：画面和声音一起倒放。"""
    dur, end = _cap_end(path, opts)
    print("倒放：生成中", flush=True)
    return _apply_vf(path, opts, "reverse", "reverse", af=f"areverse,aresample=48000,apad=whole_dur={end:.3f},atrim=0:{end:.3f}")

def op_rotate_flip(path, opts):
    """旋转翻转：90/180/270 度与镜像。"""
    mode = _preset(opts, "旋转90度")
    vf = {"旋转90度": "transpose=1", "旋转180度": "hflip,vflip", "旋转270度": "transpose=2",
          "水平镜像": "hflip", "垂直翻转": "vflip"}.get(mode, "transpose=1")
    print(f"旋转翻转：{mode}", flush=True)
    return _apply_vf(path, opts, vf, "rotate")

# ================= GitHub 热门剪辑项目功能接入（原生实现） =================
# 选型（2026-12-15 GitHub API 实查 star）：HyperFrames 105338 Apache-2.0、
# OpenCut 100487 MIT、OpenMontage 88072 AGPL-3.0（只借鉴流水线思路，不抄代码）、
# Remotion 79581（专有许可，只借鉴数据驱动思路）、LosslessCut 47109 GPL-2.0（不抄）、
# Concat 27452 AGPL-3.0（不抄）、AutoClip 24205 MIT、Shotcut 15951 GPL-3.0（不抄）、
# MoviePy 15314 MIT、auto-editor 6440 Unlicense、Kdenlive 6311 GPL-3.0（不抄）、
# PySceneDetect 5834 BSD-3-Clause、Editly 5679 MIT。
# 已有功能不重复做：静音剪除/字幕/转场/调色/时间轴/无损快剪/长视频切片等。
# 本批补缺口：爆款切片包、静止画面剪除、工程清单导出、章节标记、画面示波器、数据批量模板。


def op_viral_clips(path, opts):
    """爆款切片包（AutoClip 式）：长视频按音量峰值+镜头密度+钩子/价格句打分，
    切 output_count 条并按分排序，每条配封面图，附发布文案.txt（标题/评分/话题）。"""
    info = probe(path); dur = info["duration"]
    if dur < 6: raise ValueError("素材太短（不足6秒），切不出爆款片段")
    count = max(1, min(20, int(float(opts.get("output_count") or 5))))
    lo = max(5.0, float(opts.get("dur_min") or 15)); hi = max(lo, float(opts.get("dur_max") or 45))
    hi = min(hi, dur); lo = min(lo, hi); target = (lo + hi) / 2
    levels = _audio_levels(path)
    cuts = []
    try: cuts = scene_cuts(path)
    except Exception: pass
    sentences = []
    try: sentences = asr_sentences(path, info)
    except Exception: pass
    def score(a, b):
        vol = peak = 0.0
        if levels:
            seg = levels[int(a / 0.5):max(int(a / 0.5) + 1, int(b / 0.5))]
            if seg: vol = sum(seg) / len(seg); peak = max(seg)
        shot = sum(1 for c in cuts if a < c < b)
        hook = sum(1 for s, e, t in sentences if s < b and e > a and (_is_hook(t) or _is_price(t)))
        talk = sum(1 for s, e, t in sentences if s < b and e > a)
        return vol * 40 + peak * 35 + min(shot, 10) * 1.2 + hook * 8 + min(talk, 8) * 0.8
    cands = []
    t = 0.0
    while t + lo <= dur + 0.01:
        b = min(dur, t + target); cands.append((score(t, b), round(t, 3), round(b, 3))); t += 2.0
    if not cands: cands = [(score(0, dur), 0.0, dur)]
    cands.sort(reverse=True); chosen = []
    for sc, a, b in cands:
        if any(not (b <= x[1] or a >= x[2]) for x in chosen): continue
        chosen.append((sc, a, b))
        if len(chosen) >= count: break
    stamp = int(time.time()); files = []; lines = []
    for i, (sc, a, b) in enumerate(chosen, 1):
        title = ""
        for s, e, tx in sentences:
            if s < b and e > a and tx.strip():
                title = _fix_caption_text(tx)[:28]; break
        if not title: title = f"{Path(path).stem} 精彩片段{i}"
        o = dict(opts); o["subtitle"] = title
        out = OUT / f"{stamp}_viral_{i:02d}_score{int(round(sc))}.mp4"
        export_segment(path, a, b, o, out); files.append(str(out))
        cover = OUT / f"{stamp}_viral_{i:02d}_cover.jpg"
        try:
            run(["ffmpeg", "-y", "-ss", str(a + min(1.0, (b - a) / 4)), "-i", str(path),
                 "-frames:v", "1", "-vf", ratio_filter(opts.get("ratio", "9:16")) +
                 subtitle_filter(title, dict(opts, subpos="center", subsize=64)),
                 "-q:v", "3", str(cover)])
            files.append(str(cover))
        except Exception as e:
            print(f"封面{i}生成失败（不影响视频）：{e}", flush=True)
        lines.append(f"第{i}条 评分{sc:.1f} {a:.1f}-{b:.1f}秒\n标题：{title}\n"
                     f"文案：{title}，看到最后有惊喜！\n话题：#短视频 #精彩片段 #必看\n文件：{out.name}\n")
        print(f"爆款切片{i}：评分{sc:.1f} {a:.1f}-{b:.1f}秒 {title}", flush=True)
    txt = OUT / f"{stamp}_viral_发布文案.txt"
    txt.write_text("\n".join(lines), encoding="utf-8"); files.append(str(txt))
    return files

def op_motion_cut(path, opts):
    """静止画面剪除（auto-editor 式）：freezedetect 找静止段并剪掉，保留前后余量。"""
    info = probe(path); dur = info["duration"]
    try: freeze_sec = max(0.5, float(opts.get("param") or opts.get("preset") or 2))
    except Exception: freeze_sec = 2.0
    r = subprocess.run([_ffmpeg_bin(), "-nostdin", "-i", str(path),
                        "-vf", f"freezedetect=n=-60dB:d={freeze_sec}", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL, timeout=900, creationflags=_NW, startupinfo=_SI)
    frozen = []; start = None
    for line in (r.stderr or "").splitlines():
        m = re.search(r"freeze_start:\s*([\d.]+)", line)
        if m: start = float(m.group(1))
        m = re.search(r"freeze_end:\s*([\d.]+)", line)
        if m and start is not None: frozen.append((start, float(m.group(1)))); start = None
    if start is not None: frozen.append((start, dur))
    margin = 0.3; keep = []; cur = 0.0
    for a, b in frozen:
        a2, b2 = a + margin, b - margin
        if b2 - a2 < 0.5: continue
        if a2 > cur + 0.2: keep.append((cur, a2))
        cur = max(cur, b2)
    if cur < dur - 0.2: keep.append((cur, dur))
    if not frozen or not keep or len(keep) == 1 and keep[0][0] <= 0.01 and keep[0][1] >= dur - 0.01:
        print("没检测到可剪的静止画面，原样导出", flush=True)
        out = OUT / f"{int(time.time())}_motion_cut.mp4"
        o = dict(opts); o["subtitle"] = ""
        return [str(export_segment(path, 0, dur, o, out))]
    pieces = []
    for a, b in keep:
        o = dict(opts); o["subtitle"] = ""
        pieces.append(_seg(path, a, b, o, "motion"))
    out = OUT / f"{int(time.time())}_motion_cut.mp4"
    concat_files(pieces, out, opts)
    print(f"静止画面剪除：剪掉{len(frozen)}段静止，保留{len(keep)}段，"
          f"{dur:.1f}秒→{sum(b-a for a,b in keep):.1f}秒", flush=True)
    return [str(out)]

def _chapter_points(path, opts):
    info = probe(path); dur = info["duration"]; pts = [0.0]
    try: pts += [c for c in scene_cuts(path) if 1 < c < dur - 1]
    except Exception: pass
    if len(pts) < 3:
        try:
            for a, b in silence_intervals(path):
                if 1 < b < dur - 1: pts.append(b)
        except Exception: pass
    pts = sorted(set(round(p, 3) for p in pts))
    merged = []
    for p in pts:
        if not merged or p - merged[-1] >= 3: merged.append(p)
    return info, merged[:100]

def op_chapters(path, opts):
    """章节标记（LosslessCut/PySceneDetect 式）：按镜头/停顿生成章节并嵌入MP4。"""
    info, pts = _chapter_points(path, opts); dur = info["duration"]
    meta = [";FFMETADATA1"]
    for i, a in enumerate(pts):
        b = pts[i + 1] if i + 1 < len(pts) else dur
        meta += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={int(a*1000)}",
                 f"END={int(b*1000)}", f"title=第{i+1}章 {int(a//60):02d}:{int(a%60):02d}"]
    mf = TMP / _uniq("chapters", ".txt"); mf.write_text("\n".join(meta), encoding="utf-8")
    stamp = int(time.time()); out = OUT / f"{stamp}_chapters.mp4"
    run(["ffmpeg", "-y", "-i", str(path), "-i", str(mf), "-map_metadata", "1",
         "-map_chapters", "1", "-c", "copy", "-movflags", "+faststart", str(out)])
    txt = OUT / f"{stamp}_chapters.txt"
    txt.write_text("\n".join(f"{int(a//60):02d}:{int(a%60):02d} 第{i+1}章"
                             for i, a in enumerate(pts)), encoding="utf-8")
    print(f"章节标记：共{len(pts)}章，已嵌入视频", flush=True)
    return [str(out), str(txt)]

def op_timeline_export(items, opts):
    """导出工程清单（auto-editor/LosslessCut 式）：EDL+FCPXML+章节表，可导入剪辑软件。"""
    if not items: raise ValueError("没有素材")
    stamp = int(time.time()); rows = []; cursor = 0.0
    for it in items:
        info = probe(it["path"]); dur = info["duration"]
        try: cuts = [0.0] + [c for c in scene_cuts(it["path"]) if 1 < c < dur - 1] + [dur]
        except Exception: cuts = [0.0, dur]
        for a, b in zip(cuts, cuts[1:]):
            if b - a < 0.5: continue
            rows.append((it["path"], a, b, cursor)); cursor += b - a
    def tc(sec, fps=25):
        f = int(round(sec * fps)); return (f"{f//(fps*3600):02d}:{f//(fps*60)%60:02d}:"
                                            f"{f//fps%60:02d}:{f%fps:02d}")
    edl = OUT / f"{stamp}_timeline.edl"
    lines = ["TITLE: hunjian", "FCM: NON-DROP FRAME", ""]
    for i, (p, a, b, cur) in enumerate(rows, 1):
        lines += [f"{i:03d}  AX       V     C        {tc(a)} {tc(b)} {tc(cur)} {tc(cur+b-a)}",
                  f"* FROM CLIP NAME: {Path(p).name}"]
    edl.write_text("\n".join(lines), encoding="utf-8")
    import xml.sax.saxutils as _sx
    clips = []
    for i, (p, a, b, cur) in enumerate(rows, 1):
        clips.append(f'<asset-clip name="{_sx.escape(Path(p).stem)}" offset="{cur:.3f}s" '
                     f'start="{a:.3f}s" duration="{b-a:.3f}s" src="file://{_sx.escape(str(Path(p).resolve()))}"/>')
    fcpxml = OUT / f"{stamp}_timeline.fcpxml"
    fcpxml.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<fcpxml version="1.10"><library>'
                      f'<event name="hunjian"><project name="hunjian"><sequence duration="{cursor:.3f}s">'
                      f'<spine>{"".join(clips)}</spine></sequence></project></event></library></fcpxml>',
                      encoding="utf-8")
    txt = OUT / f"{stamp}_timeline.txt"
    txt.write_text("\n".join(f"{i}. {Path(p).name} {a:.2f}-{b:.2f}秒 → 时间轴{cur:.2f}秒"
                             for i, (p, a, b, cur) in enumerate(rows, 1)), encoding="utf-8")
    print(f"工程清单：{len(rows)}个片段，EDL/FCPXML/清单已导出", flush=True)
    return [str(edl), str(fcpxml), str(txt)]

def op_scopes(path, opts):
    """画面示波器（Shotcut/Kdenlive 式，ffmpeg原生）：直方图/矢量图/波形监看。"""
    mode = _preset(opts, "直方图")
    scope = {"直方图": "histogram", "矢量图": "vectorscope", "波形监看": "waveform"}.get(mode, "histogram")
    vf = (f"[0:v]split[a][b];[a]{ratio_filter(opts.get('ratio','9:16'))}[main];"
          f"[b]scale=320:240,format=yuv420p,{scope},scale=360:240,format=yuv420p[scope];"
          f"[main][scope]overlay=W-w-20:H-h-20[vout]")
    print(f"画面示波器：{mode}", flush=True)
    return _apply_vf(path, opts, vf, "scopes")

def op_data_template(items, opts):
    """数据批量模板（HyperFrames/Remotion 式）：CSV/JSON 每行生成一条标题/价格视频。
    图片/音频文件栏填 .csv 或 .json，列名 title/text/price/subtitle 任一。"""
    src = str(opts.get("image_path") or "").strip()
    if not src or not Path(src).exists():
        raise ValueError("请在图片/音频文件栏选择 CSV 或 JSON 数据文件（每行一条：title,price）")
    rows = []
    if Path(src).suffix.lower() == ".json":
        data = json.loads(Path(src).read_text(encoding="utf-8-sig"))
        rows = data if isinstance(data, list) else data.get("rows") or []
    else:
        import csv as _csv, io as _io
        text = Path(src).read_text(encoding="utf-8-sig", errors="replace")
        rows = list(_csv.DictReader(_io.StringIO(text)))
        if rows and None in rows[0]: rows = []
        if not rows:
            rows = [{"title": ln.strip()} for ln in text.splitlines() if ln.strip()]
    rows = [r for r in rows if isinstance(r, dict)][:100]
    if not rows: raise ValueError("数据文件里没有可用行")
    if not items: raise ValueError("先导入一条底图视频素材")
    path = items[0]["path"]; dur = probe(path)["duration"]
    seg = max(2.0, min(dur, float(opts.get("dur_max") or 5)))
    stamp = int(time.time()); files = []
    for i, r in enumerate(rows, 1):
        title = str(r.get("title") or r.get("text") or r.get("name") or f"第{i}条").strip()
        price = str(r.get("price") or r.get("subtitle") or "").strip()
        label = title + (f"\n{price}" if price else "")
        o = dict(opts); o["subtitle"] = label; o["subpos"] = "center"; o["subsize"] = 64
        out = OUT / f"{stamp}_data_{i:02d}.mp4"
        export_segment(path, 0, seg, o, out); files.append(str(out))
        print(f"数据模板{i}/{len(rows)}：{title} {price}", flush=True)
    return files


# ================= Editkin 对照补齐（原生实现，不抄 GPL 代码） =================
def op_qc_report(path, opts):
    """成片质检（Editkin 美学审查同类）：黑场/静止/静音/响度/规格检测出报告。"""
    info = probe(path); dur = info["duration"]; issues = []
    def detect(vf=None, af=None):
        cmd = [_ffmpeg_bin(), "-nostdin", "-i", str(path)]
        if vf: cmd += ["-vf", vf]
        if af: cmd += ["-af", af]
        cmd += ["-f", "null", "-"]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", stdin=subprocess.DEVNULL, timeout=900,
                           creationflags=_NW, startupinfo=_SI)
        return r.stderr or ""
    black = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", detect(vf="blackdetect=d=0.5:pix_th=0.10"))
    if black: issues.append(f"黑场{len(black)}段：" + "、".join(f"{float(a):.1f}-{float(b):.1f}秒" for a, b in black[:10]))
    frozen = re.findall(r"freeze_start:\s*([\d.]+)", detect(vf="freezedetect=n=-60dB:d=2"))
    if frozen: issues.append(f"静止画面{len(frozen)}处，起始：" + "、".join(f"{float(x):.1f}秒" for x in frozen[:10]))
    if info.get("has_audio"):
        sil = silence_intervals(path)
        long_sil = [(a, b) for a, b in sil if b - a >= 2]
        if long_sil: issues.append(f"长静音{len(long_sil)}段：" + "、".join(f"{a:.1f}-{b:.1f}秒" for a, b in long_sil[:10]))
        loud = detect(af="loudnorm=print_format=json")
        m = re.search(r'"input_i"\s*:\s*"(-?[\d.]+)"', loud)
        if m:
            v = float(m.group(1))
            issues.append(f"整体响度{v:.1f} LUFS" + ("（偏小，建议响度统一）" if v < -20 else "（偏大，可能爆音）" if v > -10 else "（正常）"))
    else:
        issues.append("没有音频轨")
    if info["width"] and info["height"] and min(info["width"], info["height"]) < 720:
        issues.append(f"分辨率偏低：{info['width']}x{info['height']}")
    if not issues: issues.append("未发现明显问题，可以发布")
    stamp = int(time.time()); txt = OUT / f"{stamp}_质检报告.txt"
    txt.write_text(f"成片质检：{Path(path).name}\n时长{dur:.1f}秒 {info['width']}x{info['height']} "
                   f"{info['fps']}fps\n\n" + "\n".join(f"- {x}" for x in issues), encoding="utf-8")
    print("质检完成：" + "；".join(issues), flush=True)
    return [str(txt)]

def op_preset_preview(path, opts):
    """预设预览图（Editkin 预设画廊同类）：一帧套全部调色预设拼预览图。"""
    presets = [(k, v) for k, v in COLOR_PRESETS.items() if not k.isascii()][:9]
    if not presets: raise ValueError("没有可用调色预设")
    info = probe(path); t = min(1.0, info["duration"] / 3)
    cols = 3; rows = math.ceil(len(presets) / cols)
    fc = [f"[0:v]split={len(presets)}" + "".join(f"[s{i}]" for i in range(len(presets)))]
    for i, (name, vf) in enumerate(presets):
        tf = TMP / _uniq("pv", ".txt"); tf.write_text(name, encoding="utf-8")
        fc.append(f"[s{i}]scale=360:240:force_original_aspect_ratio=increase,crop=360:240,{vf},"
                  f"drawtext={_font_arg()}textfile='{_esc(str(tf))}':expansion=none:fontsize=28:"
                  f"fontcolor=white:borderw=2:bordercolor=black:x=12:y=h-text_h-12[v{i}]")
    layout = "|".join(f"{(i % cols) * 360}_{(i // cols) * 240}" for i in range(len(presets)))
    fc.append("".join(f"[v{i}]" for i in range(len(presets))) +
              f"xstack=inputs={len(presets)}:layout={layout}[vout]")
    out = OUT / f"{int(time.time())}_preset_preview.jpg"
    run(["ffmpeg", "-y", "-ss", str(t), "-i", str(path), "-filter_complex", ";".join(fc),
         "-map", "[vout]", "-frames:v", "1", "-q:v", "3", str(out)])
    print(f"预设预览图：{len(presets)}种调色", flush=True)
    return [str(out)]

def op_expression_motion(path, opts):
    """表达式动画（Editkin 表达式同类）：呼吸缩放/摇摆/弹跳/漂移公式运镜。"""
    mode = _preset(opts, "呼吸缩放"); dur, end = _cap_end(path, opts)
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    expr = {
        "呼吸缩放": f"scale=w='iw*(1+0.04*sin(2*PI*t/3))':h='ih*(1+0.04*sin(2*PI*t/3))':eval=frame,crop={w}:{h}",
        "左右摇摆": f"crop={w}:{h}:x='(in_w-out_w)/2+30*sin(2*PI*t/2)':y='(in_h-out_h)/2'",
        "弹跳入场": f"crop={w}:{h}:x='(in_w-out_w)/2':y='(in_h-out_h)/2-40*exp(-3*t)*abs(sin(6*t))'",
        "缓慢漂移": f"crop={w}:{h}:x='(in_w-out_w)*(0.5+0.3*sin(2*PI*t/8))':y='(in_h-out_h)/2'",
    }.get(mode)
    if not expr: expr = f"crop={w}:{h}"
    vf = f"scale={int(w*1.2)}:{int(h*1.2)}:force_original_aspect_ratio=increase,{expr},fps=30,setsar=1,format=yuv420p"
    print(f"表达式动画：{mode}", flush=True)
    return _apply_vf(path, opts, vf, "expression")

def op_mask_feather(path, opts):
    """羽化蒙版（Editkin 蒙版工作室同类）：圆形/圆角羽化边缘，背景模糊。"""
    mode = _preset(opts, "圆形羽化"); w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    if mode == "圆角羽化":
        alpha = (f"geq=lum='p(X,Y)':a='255*clip((min(min(X,W-X),min(Y,H-Y))-20)/60,0,1)'")
    else:
        alpha = (f"geq=lum='p(X,Y)':a='255*clip((min(W,H)*0.46-hypot(X-W/2,Y-H/2))/60,0,1)'")
    vf = (f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
          f"boxblur=24[bg];[b]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
          f"format=rgba,{alpha}[fg];[bg][fg]overlay=0:0,fps=30,format=yuv420p[vout]")
    print(f"羽化蒙版：{mode}", flush=True)
    return _apply_vf(path, opts, vf, "mask_feather")

def op_track_mosaic(path, opts):
    """跟踪马赛克（Editkin 运动跟踪替代）：参数填 起x,起y,终x,终y（0-1比例），
    马赛克块随时间从起点移到终点。"""
    nums = [float(x) for x in re.findall(r"[\d.]+", str(opts.get("param") or ""))]
    x0, y0, x1, y1 = (nums + [0.3, 0.3, 0.7, 0.3])[:4]
    dur, end = _cap_end(path, opts); w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    bw, bh = int(w * 0.28), int(h * 0.18)
    vf = (f"[0:v]{ratio_filter(opts.get('ratio','9:16'))},split[a][b];"
          f"[b]crop={bw}:{bh}:x='(in_w-{bw})*({x0}+({x1}-{x0})*t/{end:.2f})':"
          f"y='(in_h-{bh})*({y0}+({y1}-{y0})*t/{end:.2f})',scale={bw//12}:{bh//12},"
          f"scale={bw}:{bh}:flags=neighbor[mos];"
          f"[a][mos]overlay=x='(W-{bw})*({x0}+({x1}-{x0})*t/{end:.2f})':"
          f"y='(H-{bh})*({y0}+({y1}-{y0})*t/{end:.2f})':eval=frame[vout]")
    print("跟踪马赛克：起点→终点移动遮挡", flush=True)
    return _apply_vf(path, opts, vf, "track_mosaic")

def op_dof_blur(path, opts):
    """景深虚化（Editkin 2.5D/景深同类）：中心清晰、四周虚化。"""
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    vf = (f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
          f"boxblur=18[bg];[b]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
          f"format=rgba,geq=lum='p(X,Y)':a='255*clip((min(W,H)*0.42-hypot(X-W/2,Y-H/2))/90,0,1)'[fg];"
          f"[bg][fg]overlay=0:0,fps=30,format=yuv420p[vout]")
    print("景深虚化：中心清晰四周虚化", flush=True)
    return _apply_vf(path, opts, vf, "dof")

def op_hdr_sdr(path, opts):
    """HDR转SDR（Editkin HDR/OCIO 替代）：tonemap 色调映射，普通视频自动校正。"""
    vf = "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
    try:
        return _apply_vf(path, opts, vf, "hdr_sdr")
    except Exception as e:
        print(f"HDR映射失败，改自动校正：{e}", flush=True)
        return op_auto_color(path, opts)

def op_music_master(path, opts):
    """音乐母带（Editkin 音乐母带同类）：响度标准化+限幅，防爆音。"""
    info = probe(path)
    if not info.get("has_audio"): raise ValueError("这个素材没有音频轨")
    dur, end = _cap_end(path, opts)
    af = "loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.95,aresample=48000"
    return _apply_vf(path, opts, "", "music_master", af=af)

def op_agent_config(items, opts):
    """AI助手配置包（Editkin MCP/Agent 同类）：导出指令JSON+说明，粘给AI即可批量剪。"""
    stamp = int(time.time())
    cfg = {"说明": "把本文件和素材文件夹一起发给AI助手，按commands逐条执行",
           "素材": [it["path"] for it in items or []],
           "commands": [{"op": "silence_cut"}, {"op": "caption_fix"},
                        {"op": "viral_clips", "output_count": 5}, {"op": "qc_report"}],
           "可用操作": sorted(NEW_OPS.keys())}
    out = OUT / f"{stamp}_AI助手配置包.json"
    out.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    txt = OUT / f"{stamp}_AI助手说明.txt"
    txt.write_text("1. 打开 Claude Desktop / Codex 等 AI 助手\n"
                   "2. 把 AI助手配置包.json 发给它，说：按 commands 顺序处理素材\n"
                   "3. 成品在软件 outputs 文件夹，先看质检报告再发布\n", encoding="utf-8")
    print("AI助手配置包已导出", flush=True)
    return [str(out), str(txt)]

def op_particles(path, opts):
    """星光粒子（Editkin 粒子同类）：画面叠加飘落星光。"""
    mode = _preset(opts, "星光飘落"); w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    dur, end = _cap_end(path, opts)
    vf = (f"[0:v]{ratio_filter(opts.get('ratio','9:16'))}[main];"
          f"nullsrc=s={w//3}x{h//3}:r=15:d={end:.2f},geq=lum='if(gt(random(1),0.9985),255,0)':"
          f"cb=128:cr=128,boxblur=1,scale={w}:{h},fps=30,format=gray[stars];"
          f"[main][stars]blend=all_mode=screen:all_opacity=0.85,format=yuv420p[vout]")
    print(f"星光粒子：{mode}", flush=True)
    return _apply_vf(path, opts, vf, "particles")


NEW_OPS = {
    "transition_pack": ("items", op_transition_pack), "text_animation": ("path", op_text_animation),
    "sticker_overlay": ("path", op_sticker_overlay), "pip_overlay": ("items", op_pip_overlay),
    "canvas_fill": ("path", op_canvas_fill), "audio_waveform": ("path", op_audio_waveform),
    "volume_envelope": ("path", op_volume_envelope), "speed_curve": ("path", op_speed_curve),
    "filter_pack": ("path", op_filter_pack), "subtitle_animation": ("path", op_subtitle_animation),
    "export_preset": ("path", op_export_preset), "batch_export": ("items", op_batch_export),
    "beat_montage": ("items", op_beat_montage), "sfx_pack": ("path", op_sfx_pack),
    "loop_music": ("path", op_loop_music), "podcast_cut": ("path", op_podcast_cut),
    "template_apply": ("items", op_template_apply), "media_info": ("items", op_media_info),
    "auto_color": ("path", op_auto_color), "white_balance": ("path", op_white_balance),
    "cover_make": ("path", op_cover_make), "mask_shape": ("path", op_mask_shape),
    "video_denoise": ("path", op_video_denoise), "upscale": ("path", op_upscale),
    "frame_interpolate": ("path", op_frame_interpolate), "voice_change": ("path", op_voice_change),
    "audio_effect": ("path", op_audio_effect), "contact_sheet": ("items", op_contact_sheet),
    "region_mosaic": ("path", op_region_mosaic), "progress_bar": ("path", op_progress_bar),
    "compare_split": ("items", op_compare_split), "reverse_video": ("path", op_reverse_video),
    "rotate_flip": ("path", op_rotate_flip),
    "viral_clips": ("path", op_viral_clips), "motion_cut": ("path", op_motion_cut),
    "chapters": ("path", op_chapters), "timeline_export": ("items", op_timeline_export),
    "scopes": ("path", op_scopes), "data_template": ("items", op_data_template),
    "qc_report": ("path", op_qc_report), "preset_preview": ("path", op_preset_preview),
    "expression_motion": ("path", op_expression_motion), "mask_feather": ("path", op_mask_feather),
    "track_mosaic": ("path", op_track_mosaic), "dof_blur": ("path", op_dof_blur),
    "hdr_sdr": ("path", op_hdr_sdr), "music_master": ("path", op_music_master),
    "agent_config": ("items", op_agent_config), "particles": ("path", op_particles),
}

def _timeline_overlays(out, tl, opts):
    """时间轴多轨：音频轨（配乐/音效定时混入）+ 贴纸轨（图片定时叠加）。"""
    audios = tl.get("audios") or []; stickers = tl.get("stickers") or []
    if not audios and not stickers: return out
    dur = probe(out)["duration"]
    cmd = ["ffmpeg", "-y", "-i", str(out)]
    for a in audios: cmd += ["-i", str(a["file"])]
    for s in stickers: cmd += ["-loop", "1", "-i", str(s["file"])]
    fc = []; vlab = "0:v"
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    for i, s in enumerate(stickers):
        idx = 1 + len(audios) + i; sw = int(w * float(s.get("scale") or 0.25))
        fc.append(f"[{idx}:v]scale={sw}:-1,format=rgba[st{i}]")
        fc.append(f"[{vlab}][st{i}]overlay={_overlay_pos(str(s.get('pos') or '右下'))}:"
                  f"enable='between(t,{float(s.get('start') or 0):.2f},{float(s.get('end') or dur):.2f})'[vo{i}]")
        vlab = f"vo{i}"
    if vlab != "0:v": fc.append(f"[{vlab}]format=yuv420p[vout]"); vlab = "[vout]"
    else: vlab = "0:v"
    alab = "0:a"
    if audios:
        parts = ["[0:a]aresample=48000[amain]"]
        for i, a in enumerate(audios):
            delay = int(float(a.get("start") or 0) * 1000)
            parts.append(f"[{1+i}:a]aresample=48000,volume={float(a.get('volume') or 0.4):.2f},"
                         f"adelay={delay}|{delay}[aa{i}]")
        ins = "[amain]" + "".join(f"[aa{i}]" for i in range(len(audios)))
        parts.append(f"{ins}amix=inputs={1+len(audios)}:duration=first:dropout_transition=0[aout]")
        fc += parts; alab = "[aout]"
    out2 = OUT / f"{int(time.time())}_timeline_tracks.mp4"
    cmd += ["-filter_complex", ";".join(fc), "-map", vlab, "-map", alab,
            "-t", f"{dur:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(out2)]
    run(cmd)
    print(f"时间轴多轨：音频轨 {len(audios)} 条，贴纸轨 {len(stickers)} 条", flush=True)
    return out2


def do_op(payload):
    opts = payload.get("options", {}); _set_out(opts); op = opts.get("op") or ""; items = payload.get("items", [])
    if op == "image_to_video": return op_image_video(opts.get("image_path") or "", opts)
    if op == "long_image": return op_long_image(opts.get("image_path") or "", opts)
    if op == "text_video": return op_text_video(opts)
    if op == "subtitle_convert": return op_subtitle_convert(opts)
    if not items and opts.get("op") not in ("image_effect","image_convert","image_crop_ratio","image_text","text_merge_split","subtitle_convert","subtitle_shift","classify","image_grid_split","image_grid_join","bilingual","storyboard_folders","simple_synth","config_render","topic_video","timeline_render","project_save","project_export","ai_commands"): raise ValueError("没有素材")
    path = items[0]["path"] if items else ""
    if op == "extract_audio": return op_extract_audio(path, opts)
    if op == "extract_frames": return op_extract_frames(path, opts)
    if op == "convert": return op_convert(path, opts)
    if op == "scene_split": return op_scene_split(path, opts)
    if op == "silence_split": return op_silence_split(path, opts)
    if op == "fixed_slice": return op_fixed_slice(path, opts)
    if op == "subtitle_burn": return op_subtitle_burn(path, opts)
    if op == "subtitle_slice": return op_subtitle_slice(path, opts)
    if op == "audio_normalize": return op_audio_normalize(path, opts)
    if op == "chroma_overlay": return op_chroma_overlay(path, opts.get("image_path") or opts.get("srt_path") or "", opts)
    if op == "image_effect": return op_image_effect(opts.get("image_path") or "", opts)
    if op == "video_split_modes": return op_split_modes(path, opts, False)
    if op == "audio_split_modes": return op_split_modes(path, opts, True)
    if op == "classify": return op_classify(opts.get("image_path") or str(Path(path).parent), opts)
    if op == "image_convert": return op_image_convert(opts.get("image_path") or "", opts)
    if op == "image_crop_ratio": return op_image_crop_ratio(opts.get("image_path") or "", opts)
    if op == "image_text": return op_image_text(opts.get("image_path") or "", opts)
    if op == "subtitle_convert": return op_subtitle_convert(opts.get("srt_path") or "", opts)
    if op == "live_slice": return op_live_slice(path, opts)
    if op == "loop_synth": return op_loop_synth(path, opts)
    if op == "audio_process": return op_audio_process(path, opts)
    if op == "text_merge_split": return op_text_merge_split(opts)
    if op == "add_audio": return op_add_audio(path, opts.get("image_path") or "", opts)
    if op == "subtitle_shift": return op_subtitle_shift(opts.get("srt_path") or "", opts)
    if op == "inventory": return op_inventory(items, opts)
    if op == "subtitle_extract": return op_subtitle_extract(path, opts)
    if op == "allocate": return op_allocate(opts.get("image_path") or str(Path(path).parent), opts)
    if op == "image_grid_split": return op_image_grid_split(opts.get("image_path") or "", opts)
    if op == "image_grid_join": return op_image_grid_join(opts)
    if op == "video_crop_modes": return op_video_crop_modes(path, opts)
    if op == "smart_ratio": return op_smart_ratio(path, opts)
    if op == "frame_template": return op_frame_template(path, opts)
    if op == "same_frame": return op_same_frame(path, opts)
    if op == "split_screen": return op_split_screen(items, opts)
    if op == "three_screen": return op_three_screen(items, opts)
    if op == "storyboard": return op_storyboard(items, opts)
    if op == "independent": return op_independent(items, opts)
    if op == "multi_process": return op_multi_process(path, opts)
    if op == "mv_make": return op_mv_make(items, opts)
    if op == "overlay_blend": return op_overlay_blend(path, opts)
    if op == "spoken_insert": return op_spoken_insert(path, opts)
    if op == "video_correct": return op_video_correct(path, opts)
    if op == "audio_mix": return op_audio_mix(items, opts)
    if op == "replace_insert":
        subs = opts.get("sub_paths") or ([opts["image_path"]] if opts.get("image_path") else [])
        if not subs: raise ValueError("请选择副视频/图片")
        count = max(1, int(opts.get("output_count") or 1)); outs = []
        for mi, it in enumerate(items):
            for n in range(count):
                o2 = dict(opts)
                # 多条时副素材轮换、抽取起点错开，避免条条一模一样
                o2["sub_start"] = float(opts.get("sub_start") or 0) + n * (float(opts.get("sub_len") or 2) + float(opts.get("sub_gap") or 0))
                outs += op_replace_insert(it["path"], subs[(mi + n) % len(subs)], o2)
        return outs
    if op == "subtitle_mix": return op_subtitle_mix(items, opts)
    if op == "storyboard_folders": return op_storyboard_folders(opts)
    if op == "simple_synth": return op_simple_synth(opts)
    if op == "updown_screen": return op_updown_screen(items, opts)
    if op == "spoken_edit": return op_spoken_edit(path, opts)
    if op == "leftright_screen": return op_leftright_screen(items, opts)
    if op == "cycle_display2": return op_cycle_display2(items, opts)
    if op == "quick_synth2": return op_quick_synth2(items, opts)
    if op == "audio_highlight": return op_audio_highlight(path, opts)
    if op == "cycle_display": return op_cycle_display(path, opts)
    if op == "quick_synth": return op_quick_synth(items, opts)
    if op == "same_order": return op_same_order(items, opts)
    if op == "single_mix": return op_single_mix(path, opts)
    if op == "bilingual": return op_bilingual(opts)
    if op == "draft_manifest": return op_draft_manifest(items, opts)
    if op == "silence_cut": return op_silence_cut(path, opts)
    if op == "subtitle_clip": return op_subtitle_clip(path, opts)
    if op == "auto_highlight": return op_auto_highlight(path, opts)
    if op == "lossless_trim": return op_lossless_trim(path, opts)
    if op == "caption_fix": return op_caption_fix(path, opts)
    if op == "config_render": return op_config_render(items, opts)
    if op == "topic_video": return op_topic_video(items, opts)
    if op == "timeline_render": return op_timeline_render(items, opts)
    if op == "project_save": return op_project_save(items, opts)
    if op == "project_export": return op_project_export(items, opts)
    if op == "ai_commands": return op_ai_commands(items, opts)
    if op == "preset_apply": return op_preset_apply(items, opts)
    if op == "caption_edit": return op_caption_edit(path, opts)
    if op == "transcript_clip": return op_transcript_clip(path, opts)
    if op == "filler_cut": return op_filler_cut(path, opts)
    if op == "subtitle_style": return op_subtitle_style(path, opts)
    if op == "motion_floating": return op_motion_floating(path, opts)
    if op == "motion_perspective": return op_motion_perspective(path, opts)
    if op == "motion_dual_panel": return op_motion_dual_panel(path, opts)
    if op == "lower_third": return op_lower_third(path, opts)
    if op == "keyframe_motion": return op_keyframe_motion(path, opts)
    if op == "color_preset": return op_color_preset(path, opts)
    if op == "speed": return op_speed(path, opts)
    if op == "stabilize": return op_stabilize(path, opts)
    if op == "audio_denoise": return op_audio_denoise(path, opts)
    if op == "lut_apply": return op_lut_apply(path, opts)
    if op == "auto_music": return op_auto_music(path, opts)
    if op in NEW_OPS:
        kind, fn = NEW_OPS[op]
        return fn(items, opts) if kind == "items" else fn(path, opts)
    if op == "compress":
        o = dict(opts); o["quality"] = "small"; return [str(export_segment(path, 0, probe(path)["duration"], o, OUT / f"{int(time.time())}_compress.mp4"))]
    raise ValueError(f"未实现的操作：{op}")

def do_export(payload):
    opts = payload.get("options", {}); _set_out(opts); mode = opts.get("mode", "split"); items = prepare_items(payload.get("items", []), opts)
    if not items and opts.get("op") not in ("image_effect","image_convert","image_crop_ratio","image_text","text_merge_split","subtitle_convert","subtitle_shift","classify","image_grid_split","image_grid_join","bilingual"): raise ValueError("没有素材")
    stamp = int(time.time()); results = []
    if mode == "batch_mix": return batch_mix(items, opts)
    if mode == "grid":
        return [str(export_grid(items, opts))]
    seg_files = []
    for idx, it in enumerate(items):
        info = probe(it["path"]); segs = it.get("segments") or [[0, info["duration"]]]
        for j, seg in enumerate(segs):
            s, e = float(seg[0]), float(seg[1] or info["duration"])
            out = OUT / f"{stamp}_{idx+1:02d}_{j+1:02d}_{Path(it['path']).stem[:24]}.mp4"
            export_segment(it["path"], s, e, opts, out); seg_files.append(out)
            if mode == "split": results.append(str(out))
    if mode == "concat":
        loop = max(1, int(opts.get("loop") or 1)); files = seg_files * loop
        out = OUT / f"{stamp}_concat.mp4"; concat_files(files, out, opts); return [str(out)]
    return results

HTML = r"""<!doctype html><meta charset=utf-8><title>AI可视化批量剪辑</title>
<style>
*{box-sizing:border-box}body{font-family:"Microsoft YaHei",system-ui;background:#edf1f4;color:#333;margin:0;height:100vh;display:flex;flex-direction:column;overflow:hidden}
.topbar{height:96px;background:#111;color:#fff;display:flex;align-items:center;padding:0 18px;gap:28px;flex:none}
.brand{display:flex;align-items:center;gap:12px;min-width:300px}.mark{width:64px;height:64px;border-radius:8px;background:#fff;color:#d60000;display:flex;align-items:center;justify-content:center;font-size:34px;font-weight:900;border:3px solid #d60000}.brand b{font-size:18px}.brand span{display:block;color:#ddd;font-size:13px;margin-top:4px}
.nav{margin-left:auto;display:flex;gap:42px;align-items:flex-end;height:100%}.nav button{background:none;border:0;color:#fff;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:6px;font-size:16px;padding:12px 4px}.nav i{font-style:normal;color:#0097ff;font-size:42px;line-height:1}.nav button:hover{color:#7fd0ff}
.tabs{display:flex;gap:18px;padding:14px 48px 10px;background:#edf1f4;flex:none;flex-wrap:wrap}.tabs button{border:1px solid #b9c4cc;background:#d7dde1;color:#333;padding:8px 18px;cursor:pointer;font-size:16px}.tabs button.active{background:#00b7c8;color:#fff;border-color:#00b7c8}.tabs button.hot{background:#e8f8fa;color:#1593a3;border-color:#9fd8de}
.cards{padding:8px 16px 14px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;overflow:auto;flex:none;max-height:46vh;width:100%;box-sizing:border-box}
.fncard{min-width:0;position:relative;border:1px solid #d8e2e8;background:#fff;min-height:112px;display:flex;align-items:center;gap:18px;padding:18px 20px;cursor:pointer;text-align:left}.fncard:nth-child(-n+4){background:#dff7f7;border-color:#9fd8de}.fncard:hover{border-color:#00b7c8}.fncard.active{outline:3px solid #00b7c8}.fncard .ic{font-size:38px;color:#9aa3a8;width:48px;text-align:center}.fncard b{font-size:24px;color:#0799ad;font-weight:600}.fncard span{display:block;color:#8a9299;font-size:15px;margin-top:6px}.fncard em{position:absolute;right:12px;top:8px;color:#ffb400;font-style:normal;font-size:22px}
.work{flex:1;display:grid;grid-template-columns:1fr 360px;gap:12px;padding:0 18px 10px;min-height:0}.leftbox,.panel{background:#fff;border:1px solid #d8e2e8;display:flex;flex-direction:column;min-height:0}.importbar{display:flex;gap:8px;padding:10px;border-bottom:1px solid #e3e9ed}.importbar input{flex:1}.hint{padding:7px 12px;color:#7a858d;font-size:13px}.preview{overflow:auto;padding:10px;background:#f7f9fa;flex:1}.mgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}.mcard{background:#fff;border:1px solid #d8e2e8;padding:9px}video{width:100%;height:200px;background:#000}.thumbs{display:grid;grid-template-columns:repeat(8,1fr);gap:3px;margin:8px 0}.thumbs img{width:100%;height:40px;object-fit:cover;cursor:pointer}.chip{display:inline-block;background:#e6f4f7;padding:3px 7px;border-radius:999px;margin:2px}.small{color:#7a858d;font-size:12px}
input,select,textarea{background:#fff;color:#333;border:1px solid #c8d2d9;border-radius:3px;padding:7px}.panel{padding:12px;overflow:auto}.panel h3{font-size:15px;color:#0799ad;margin:8px 0}.row{display:grid;grid-template-columns:92px 1fr;gap:7px;align-items:center;margin:7px 0}.row label{font-size:13px;color:#555}button.primary{background:#00b7c8!important;color:#fff!important;border-color:#00b7c8!important}.importbar button,.panel button,.bottom button{background:#eef3f6;color:#333;border:1px solid #c8d2d9;padding:8px 12px;cursor:pointer}
.notice{background:#d9dee2;color:#555;font-size:14px;padding:8px 18px;flex:none}.bottom{height:118px;background:#edf1f4;display:grid;grid-template-columns:1fr 360px;gap:14px;padding:10px 18px;flex:none}.logbox{background:#eef3f6;border:1px solid #d8e2e8;padding:8px;position:relative}.logbox b{color:#1593a3}.logbox button{position:absolute;right:8px;bottom:8px}#msg{color:#007bff;font-size:14px;display:block;margin-top:8px;white-space:pre-wrap}.biggo{background:#222;color:#fff;border:0;font-size:42px;font-weight:700;cursor:pointer}.biggo:hover{background:#00b7c8}
.modalbg{display:none;position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:50;align-items:center;justify-content:center}.modalbg.show{display:flex}.modal{background:#f4f6f8;width:min(1180px,96vw);max-height:92vh;overflow:auto;border:1px solid #9fb0ba;box-shadow:0 8px 30px rgba(0,0,0,.35)}.mtitle{background:#eef3f6;border-bottom:1px solid #d8e2e8;padding:10px 14px;display:flex;justify-content:space-between;align-items:center}.mtabs{display:flex;gap:4px;padding:8px 12px 0;flex-wrap:wrap}.mtabs button{border:1px solid #c8d2d9;background:#e8edf0;padding:6px 12px;cursor:pointer}.mtabs button.active{background:#fff;color:#0799ad;border-bottom-color:#fff}.msec{display:none;padding:12px 16px}.msec.show{display:block}.mrow{display:flex;align-items:center;gap:8px;margin:8px 0;flex-wrap:wrap}.mrow label{min-width:86px;color:#444}.mrow input[type=text]{flex:1;min-width:220px}.mrow input[type=number]{width:76px}.mfoot{display:flex;gap:14px;align-items:center;padding:12px 16px;border-top:1px solid #d8e2e8}.mfoot button{padding:10px 34px;font-size:16px;background:#fff;border:1px solid #b9c4cc;cursor:pointer}.mfoot .go{background:#00b7c8;color:#fff;border-color:#00b7c8}
@media(max-width:700px){.cards{grid-template-columns:repeat(2,minmax(0,1fr));padding:8px 10px}.tabs{padding:10px 16px}.nav{gap:16px}.brand{min-width:220px}.work{grid-template-columns:1fr}.panel{max-height:260px}.bottom{grid-template-columns:1fr 260px}}
</style>
<div class=topbar><div class=brand><div class=mark>◎</div><div><b>AI可视化批量剪辑 v5.33</b><span>本地处理 · 素材不上传</span><span>唐易式布局 · 智能混剪</span></div></div><div class=nav><button onclick="pickfolderNative()"><i>▶</i>素材剪辑</button><button onclick="gotoCards()"><i>▦</i>模块功能</button><button onclick="pickfileNative()"><i>＋</i>添加其他</button><button onclick="gotoPanel()"><i>⚙</i>视频处理</button><button onclick="exp()"><i>▣</i>导出文件名</button></div></div>
<div class=tabs><button class=hot onclick="setTab('mix',this)">合成与混剪</button><button onclick="setTab('split',this)">分割与裁剪</button><button onclick="setTab('sub',this)">配音与字幕</button><button onclick="setTab('pic',this)">图文与切片</button><button onclick="setTab('grid',this)">宫格与其他</button><button onclick="setTab('light',this)">轻量辅助</button><button class=active onclick="setTab('all',this)">通用功能</button><button onclick="setTab('hot',this)">高亮关键词</button></div>
<div class=mcards>
<button class=fncard data-cat="mix all hot" onclick="openOp('multi_process',this)"><span class=ic>♛</span><span><b>视频多项处理</b><span>针对单视频批量处理</span></span><em>★</em></button>
<button class=fncard data-cat="mix all hot" onclick="openOp('quick_synth',this)"><span class=ic>▣</span><span><b>快速合成</b><span>视频多模式快速合成</span></span><em>★</em></button>
<button class=fncard data-cat="mix all hot" onclick="openOp('storyboard',this)"><span class=ic>☰</span><span><b>有序分镜组合</b><span>按前后逻辑合成视频</span></span><em>★</em></button>
<button class=fncard data-cat="mix all hot" onclick="openSmart(this)"><span class=ic>✂</span><span><b>简易混剪</b><span>多视频抽取混剪合成</span></span><em>★</em></button>
<button class=fncard data-cat="mix all hot" onclick="setMode('batch_mix',this);document.getElementById('unordered').checked=true"><span class=ic>☰</span><span><b>无序混剪与合成</b><span>随机合成素材</span></span><em>★</em></button>
<button class=fncard data-cat="mix all hot" onclick="openOp('independent',this)"><span class=ic>☰</span><span><b>独立剪辑</b><span>子目录独立混剪合成</span></span><em>★</em></button>
<button class=fncard data-cat="grid all hot" onclick="openOp('split_screen',this)"><span class=ic>▥</span><span><b>并列双屏</b><span>视频左右拼接</span></span><em>★</em></button>
<button class=fncard data-cat="sub all hot" onclick="openOp('spoken_insert',this)"><span class=ic>◉</span><span><b>口播素材剪辑</b><span>口播与场景素材剪辑</span></span><em>★</em></button>
<button class=fncard data-cat="sub all hot" onclick="openOp('subtitle_slice',this)"><span class=ic>A</span><span><b>字幕卡点混剪</b><span>一句话一个镜头</span></span><em>★</em></button>
<button class=fncard data-cat="pic all" onclick="openOp('chroma_overlay',this)"><span class=ic>◎</span><span><b>抠像叠加</b><span>抠像叠加其他素材上</span></span></button>
<button class=fncard data-cat="mix all" onclick="openOp('overlay_blend',this)"><span class=ic>▭</span><span><b>叠化融合</b><span>视频叠化背景之上</span></span></button>
<button class=fncard data-cat="mix all" onclick="openMode('concat',this)"><span class=ic>▶</span><span><b>简易合成</b><span>多视频合成一起</span></span></button>
<button class=fncard data-cat="mix all" onclick="openOp('single_mix',this)"><span class=ic>▦</span><span><b>替换插入混剪</b><span>间隔插入其他视频</span></span></button>
<button class=fncard data-cat="light all" onclick="openOp('cycle_display',this)"><span class=ic>▭</span><span><b>素材循环展示</b><span>显示三个画面展示位置</span></span></button>
<button class=fncard data-cat="grid all" onclick="openOp('three_screen',this)"><span class=ic>▤</span><span><b>上下分屏</b><span>视频上下拼接</span></span></button>
<button class=fncard data-cat="light all" onclick="openOp('inventory',this)"><span class=ic>≣</span><span><b>全自动盘点</b><span>盘点视频批量制作</span></span></button>
<button class=fncard data-cat="mix all" onclick="openOp('same_order',this)"><span class=ic>☰</span><span><b>有序混剪与合成</b><span>按顺序混剪或合成</span></span></button>
<button class=fncard data-cat="mix all" onclick="setOp('storyboard',this);document.getElementById('unordered').checked=true"><span class=ic>☰</span><span><b>无序分镜组合</b><span>文件夹乱序合成</span></span></button>
<button class=fncard data-cat="mix all" onclick="openOp('loop_synth',this)"><span class=ic>↻</span><span><b>视频循环合成</b><span>视频循环到指定时长</span></span></button>
<button class=fncard data-cat="sub all" onclick="openOp('audio_mix',this)"><span class=ic>♫</span><span><b>音频混剪合成</b><span>多个音频顺序随机组合</span></span></button>
<button class=fncard data-cat="split" onclick="openMode('split',this)"><span class=ic>✂</span><span><b>批量分割</b><span>按片段批量导出</span></span></button>
<button class=fncard data-cat="split" onclick="openOp('scene_split',this)"><span class=ic>▦</span><span><b>镜头拆分</b><span>按镜头自动切分</span></span></button>
<button class=fncard data-cat="split" onclick="openOp('silence_split',this)"><span class=ic>♫</span><span><b>停顿分割</b><span>按语气停顿切分</span></span></button>
<button class=fncard data-cat="split" onclick="openOp('video_crop_modes',this)"><span class=ic>▣</span><span><b>视频裁剪</b><span>多模式裁剪画面</span></span></button>
<button class=fncard data-cat="sub" onclick="openOp('subtitle_burn',this)"><span class=ic>A</span><span><b>字幕烧录</b><span>SRT字幕烧进画面</span></span></button>
<button class=fncard data-cat="sub" onclick="openOp('extract_audio',this)"><span class=ic>♫</span><span><b>提取音频</b><span>从视频提取声音</span></span></button>
<button class=fncard data-cat="pic" onclick="openOp('image_to_video',this)"><span class=ic>▣</span><span><b>图片转视频</b><span>图片生成动态视频</span></span></button>
<button class=fncard data-cat="pic" onclick="openOp('live_slice',this)"><span class=ic>▶</span><span><b>直播切片整理</b><span>整理直播切片素材</span></span></button>
<button class=fncard data-cat="grid" onclick="openMode('grid',this)"><span class=ic>▦</span><span><b>多屏拼接</b><span>多画面同屏展示</span></span></button>
<button class=fncard data-cat="light" onclick="openOp('draft_manifest',this)"><span class=ic>☰</span><span><b>草稿清单</b><span>导出剪辑清单</span></span></button>
</div>
<div class=work><section class=leftbox><div class=importbar><input id=folder placeholder="选好的素材文件夹会显示在这里"><button onclick="pickfolderNative()" class=primary>选择文件夹导入</button><input id=folderpick type=file webkitdirectory multiple accept="video/*,.mp4,.mov,.mkv,.webm,.avi,.m4v" style="display:none" onchange=pickfolder(this)></div><div class=hint>先点上面功能卡，再导入素材。点缩略图设起点，Shift+点设终点，再点“添加片段”；不添加片段时默认整段导出。</div><main class=preview><div id=list class=mgrid></div></main></section>
<aside class=panel><h3>导出参数</h3>
<div class=row><label>剪辑模式</label><select id=mode><option value=split>批量分割导出</option><option value=concat>片段拼接成片</option><option value=batch_mix>批量混剪</option><option value=grid>多屏拼接</option></select></div>
<div class=row><label>时长抽取</label><select id=duration_mode><option value=manual>手动时长</option><option value=random>随机时长抽取</option><option value=percent>百分比抽取</option><option value=fixed>固定时长抽取</option><option value=smart>智能选段</option></select></div>
<div class=row><label>时长下限</label><input id=dur_min type=number value=1.5 step=.1></div><div class=row><label>时长上限</label><input id=dur_max type=number value=2 step=.1></div><div class=row><label>百分比</label><input id=percent type=number value=30></div>
<div class=row><label>起点策略</label><select id=start_strategy><option value=random>随机起点</option><option value=zero>从0秒裁剪</option><option value=front>前部分随机</option></select></div>
<div class=row><label>成片数</label><input id=output_count type=number value=3></div><div class=row><label>每条片段</label><input id=segments_per_output type=number value=3></div><div class=row><label>无序混剪</label><input id=unordered type=checkbox></div><div class=row><label>智能去重</label><input id=smart_dedupe type=checkbox checked></div><div class=row><label>钩子优先</label><input id=hook_first type=checkbox checked></div>
<div class=row><label>画面比例</label><select id=ratio><option>9:16</option><option>16:9</option><option>1:1</option><option>4:5</option><option>original</option></select></div>
<div class=row><label>填充方式</label><select id=fill><option value=crop>裁切填充</option><option value=pad>黑边填充</option><option value=blur>原视频虚化填充</option><option value=color>颜色填充</option></select></div>
<div class=row><label>质量</label><select id=quality><option value=standard>标准质量</option><option value=high>高保真</option><option value=fast>最快编码</option><option value=small>体积优先</option></select></div>
<div class=row><label>码率模式</label><select id=clarity_mode><option value=dynamic>动态码率</option><option value=fixed>固定码率</option></select></div><div class=row><label>CRF</label><input id=crf type=number value=23></div><div class=row><label>码率kb/s</label><input id=bitrate_kbps type=number value=4000></div>
<div class=row><label>字幕文案</label><input id=subtitle placeholder="字幕文案"></div><div class=row><label>末帧停留</label><input id=freeze type=number value=0 step=.5></div><div class=row><label>淡入淡出</label><input id=fade type=number value=0 step=.1></div><div class=row><label>循环次数</label><input id=loop type=number value=1></div><div class=row><label>分屏列数</label><input id=grid_cols type=number value=0></div>
<h3>模块参数</h3><div class=row><label>全部模块</label><select id=op><option value=extract_audio>提取音频</option><option value=extract_frames>提取图片帧</option><option value=convert>格式转换</option><option value=scene_split>镜头拆分</option><option value=silence_split>语气停顿分割</option><option value=fixed_slice>固定时长切片</option><option value=subtitle_burn>SRT字幕烧录</option><option value=subtitle_slice>字幕卡点切片</option><option value=subtitle_convert>字幕格式互转</option><option value=audio_normalize>音频响度统一</option><option value=compress>素材压缩</option><option value=image_to_video>图片转视频</option><option value=long_image>长图转视频</option><option value=text_video>滚动文字视频</option><option value=chroma_overlay>绿幕抠像叠加</option><option value=image_effect>图片动态效果</option><option value=video_split_modes>视频多模式分割</option><option value=audio_split_modes>音频多模式分割</option><option value=classify>横竖屏分类</option><option value=image_convert>图片格式转换</option><option value=image_crop_ratio>图片转比例裁剪</option><option value=image_text>图片加文字</option><option value=live_slice>直播切片整理</option><option value=loop_synth>视频循环合成</option><option value=audio_process>音频处理响度</option><option value=text_merge_split>文本拆分</option><option value=add_audio>单素材加音频</option><option value=subtitle_shift>字幕时间插入偏移</option><option value=inventory>盘点合成</option><option value=subtitle_extract>本地字幕提取</option><option value=allocate>文件分类分配</option><option value=image_grid_split>图片宫格分割</option><option value=image_grid_join>图片宫格拼接</option><option value=video_crop_modes>视频裁剪</option><option value=smart_ratio>智能转比例</option><option value=frame_template>镜头拆帧模板</option><option value=same_frame>同帧卡点</option><option value=split_screen>多分屏</option><option value=three_screen>三屏拼接</option><option value=storyboard>分镜组合</option><option value=independent>独立剪辑</option><option value=multi_process>视频多功能处理</option><option value=mv_make>歌单MV制作</option><option value=overlay_blend>叠化融合</option><option value=spoken_insert>口播素材插入</option><option value=video_correct>视频画面校正</option><option value=audio_mix>音频混剪合成</option><option value=audio_highlight>取音频高潮</option><option value=cycle_display>素材循环展示</option><option value=quick_synth>快速合成</option><option value=same_order>同次序合成</option><option value=single_mix>视频单独混剪</option><option value=bilingual>双语字幕合并</option><option value=draft_manifest>草稿清单导出</option></select></div><div class=row><label>文件路径</label><span style="display:flex;gap:6px"><input id=op_path placeholder="点右边选文件" style="flex:1"><button onclick="pickfileNative()">选文件</button></span></div><div class=row><label>输出格式</label><input id=op_format placeholder="mp4/vtt/ass"></div><div class=row><label>秒数</label><input id=op_seconds type=number value=5></div><div class=row><label>字幕留白</label><input id=op_pad type=number value=0.2 step=.1></div><div class=row><label>执行模块</label><button onclick=runop()>执行所选模块</button></div>
</aside></div>
<div class=notice>AI可视化批量剪辑是一款本地全自动剪辑软件，素材只在本机处理；请遵守法律法规与平台规则。</div>
<div class=bottom><div class=logbox><b>运行日志</b><div id=msg style='white-space:pre-line;max-height:120px;overflow:auto'>等待导入素材</div><button onclick="document.getElementById('msg').textContent=''">清空</button></div><button class=biggo onclick=exp()>可视化批量剪辑</button></div>

<div class=modalbg id=modalbg><div class=modal><div class=mtitle><b id=mtitle>简易混剪</b><button onclick="closeModal()">✕</button></div>
<div class=mtabs><button class=active onclick="mTab('main',this)">主设置</button><button onclick="mTab('add',this)">添加其他</button><button onclick="mTab('sub',this)">字幕设置</button><button onclick="mTab('exp',this)">导出设置</button></div>
<div class="msec show" id=msec-main>
<div class=mrow><label>素材目录：</label><input type=text id=m_folder><button onclick="pickInto('m_folder')">选择目录</button><button onclick="openDir('m_folder')">打开目录</button><span>素材总数：<b id=m_count>0</b></span><select id=m_norepeat><option>随机不重复</option><option>随机使用</option><option>顺序使用</option></select><label style=min-width:auto><input type=checkbox id=m_subfolder checked> 加载下一级文件夹</label></div>
<div class=mrow><label>混剪设置</label><label style=min-width:auto><input type=radio name=m_segmode value=range checked> 自定义时长 随机</label><input type=number id=m_seg_min value=2 step=.1> 秒到 <input type=number id=m_seg_max value=3 step=.1> 秒之间 <label style=min-width:auto><input type=radio name=m_segmode value=percent> 抽取单个片段的</label><input type=number id=m_percent value=20> %时长 <label style=min-width:auto><input type=checkbox id=m_start0> 从头0秒随机抽取</label><label style=min-width:auto><input type=checkbox id=m_front> 从中前部随机抽取</label></div>
<div class=mrow><label>时长模式</label><label style=min-width:auto><input type=radio name=m_durmode value=total checked> 生成单个视频时长：随机</label><input type=number id=m_total_min value=30> 秒到 <input type=number id=m_total_max value=60> 秒之间 <label style=min-width:auto><input type=checkbox checked> 裁剪超出时长部分</label></div>
<div class=mrow><label></label><label style=min-width:auto><input type=radio name=m_durmode value=count> 每次使用</label><input type=number id=m_each_count value=10> 个素材合成 <label style=min-width:auto><input type=radio name=m_durmode value=all> 每次所有素材合成</label><label style=min-width:auto>前几个素材顺序</label><input type=number id=m_front_order value=3> 后面素材全部乱序</div>
<div class=mrow><label>智能增强</label><label style=min-width:auto><input type=checkbox id=m_skip_silence> 跳过静音段</label><label style=min-width:auto><input type=checkbox id=m_scene_snap> 镜头切点对齐</label><label style=min-width:auto><input type=checkbox id=m_beat_sync> 节拍卡点</label><label style=min-width:auto><input type=checkbox id=m_loudnorm> 响度统一</label><label style=min-width:auto><input type=checkbox id=m_quality_gate checked> 质量门槛</label><label style=min-width:auto><input type=checkbox id=m_vary checked> 每条差异化</label><label>调色</label><select id=m_color><option value=none>原色</option><option value=vivid>鲜艳</option><option value=warm>暖色</option><option value=cool>冷色</option><option value=soft>柔和</option><option value=bw>黑白</option></select></div><div class=mrow><label>专属设置</label><span id=m_special>按当前功能参数导出</span></div><div class=mrow><label>素材使用</label><label style=min-width:auto><input type=checkbox id=m_noreuse> 素材不重复使用</label><label style=min-width:auto><input type=checkbox id=m_stoponce> 素材使用1次后就停止</label><label style=min-width:auto><input type=checkbox id=m_smart> 智能选段（避黑屏/静止）</label></div>
</div>
<div class=msec id=msec-add>
<div class=mrow><label style=min-width:auto><input type=checkbox id=m_audio_on> 替换音频</label><label>音频目录：</label><input type=text id=m_audio_dir><button onclick="pickInto('m_audio_dir')">选择目录</button><button onclick="openDir('m_audio_dir')">打开目录</button></div>
<div class=mrow><label style=min-width:auto><input type=checkbox id=m_intro_on> 加片头</label><label>片头目录：</label><input type=text id=m_intro_dir><button onclick="pickInto('m_intro_dir')">选择目录</button><button onclick="openDir('m_intro_dir')">打开目录</button></div>
<div class=mrow><label style=min-width:auto><input type=checkbox id=m_outro_on> 加片尾</label><label>片尾目录：</label><input type=text id=m_outro_dir><button onclick="pickInto('m_outro_dir')">选择目录</button><button onclick="openDir('m_outro_dir')">打开目录</button></div>
<div class=mrow><label style=min-width:auto><input type=checkbox id=m_music_on> 加背景音乐</label><label>音乐目录：</label><input type=text id=m_music_dir><button onclick="pickInto('m_music_dir')">选择目录</button><button onclick="openDir('m_music_dir')">打开目录</button></div>
<div class=mrow><label>背景音量</label><input type=number id=m_bgvol value=0.3 step=.1> 倍 <label style=min-width:auto><input type=checkbox> 背景音淡入淡出</label><label>前景音量</label><input type=number id=m_fgvol value=1 step=.1> 倍 <label style=min-width:auto><input type=checkbox> 前景音淡入淡出</label></div>
<div class=mrow><label>左右翻转</label><select id=m_flip><option value=none>不翻转</option><option value=flip>左右翻转</option><option value=random>随机左右翻转</option><option value=interval>间隔左右翻转</option></select><span>随机间隔</span><input type=number value=2> - <input type=number value=3> 秒</div>
</div>
<div class=msec id=msec-sub>
<div class=mrow><label>字幕文案</label><input type=text id=m_subtitle placeholder="要烧进画面的字幕文案"></div>
<div class=mrow><label>字幕预设</label><select id=m_subpreset onchange="applySubPreset(this)"><option value=default>默认白字</option><option value=big>大字描边</option><option value=yellow>黄字黑边</option><option value=small>底部小字</option></select></div><div class=mrow><label>字幕大小</label><input type=number id=m_subsize value=65><label>字幕颜色</label><input type=color id=m_subcolor value="#ffffff"><label>描边大小</label><input type=number id=m_subborder value=3><label>位置</label><select id=m_subpos><option value=bottom>居中下</option><option value=left>左下</option><option value=center>居中</option></select></div>
<div class=mrow><label>SRT文件</label><input type=text id=m_srt placeholder="点右边选 SRT"><button onclick="pickFileInto('m_srt')">选文件</button></div>
</div>
<div class=msec id=msec-exp>
<div class=mrow><label>清晰度</label><label style=min-width:auto><input type=radio name=m_clarity value=fixed> 固定码率：</label><input type=number id=m_bitrate value=5000> kb/s <label style=min-width:auto><input type=radio name=m_clarity value=dynamic checked> 动态码率：</label><input type=number id=m_crf value=23> (0-51) 推荐23 <label>转场效果</label><select id=m_transition><option value=none>无转场</option><option value=fade>淡入淡出</option><option value=dissolve>叠化</option><option value=slideleft>左滑</option><option value=wipeleft>擦除</option></select><label style=min-width:auto><input type=checkbox> 极速模式</label></div>
<div class=mrow><label>导出分辨率</label><select id=m_res><option value="9:16">高清 1080*1920 竖版</option><option value="16:9">高清 1920*1080 横版</option><option value="1:1">1080*1080 方版</option><option value="original">按素材原尺寸</option></select><label>导出文件名</label><select><option>按第一个素材文件名</option><option>按时间命名</option></select></div>
<div class=mrow><label>保存目录</label><input type=text id=m_outdir placeholder="不填则保存到软件 outputs 文件夹"><button onclick="pickInto('m_outdir')">选择目录</button><button onclick="openDir('m_outdir')">打开目录</button><label>线程数</label><input type=number value=3></div>
<div class=mrow><label>生成数量</label><input type=number id=m_gen value=5></div>
</div>
<div class=mfoot><button class=go id=m_start_btn onclick="modalStart()">开始</button><button onclick="closeModal()">停止</button><div id=m_log style="flex:1;white-space:pre-line;max-height:90px;overflow:auto;font-size:13px;color:#333">运行日志：点开始后按上面设置自动导出，成片在保存目录。</div></div>
</div></div>
<script>

let modalKind={type:'mode',value:'batch_mix',smart:false};
function applySubPreset(sel){let v=sel.value;if(v=='big'){$('m_subsize').value=72;$('m_subcolor').value='#ffffff';$('m_subborder').value=5}else if(v=='yellow'){$('m_subsize').value=60;$('m_subcolor').value='#ffff00';$('m_subborder').value=4}else if(v=='small'){$('m_subsize').value=36;$('m_subcolor').value='#ffffff';$('m_subborder').value=2}else{$('m_subsize').value=46;$('m_subcolor').value='#ffffff';$('m_subborder').value=3}}
function gotoCards(){let el=document.querySelector('.cards'); if(el){el.scrollIntoView({behavior:'smooth',block:'start'});} let t=document.querySelector('.tabs button'); if(t) setCat('all',t);} function gotoPanel(){let el=document.querySelector('.panel'); if(el){el.scrollIntoView({behavior:'smooth',block:'start'});}} function mTab(k,b){document.querySelectorAll('.mtabs button').forEach(x=>x.classList.remove('active'));b.classList.add('active');document.querySelectorAll('.msec').forEach(x=>x.classList.remove('show'));$('msec-'+k).classList.add('show')}
function openModal(title){window._opname=title;$('mtitle').textContent='AI可视化批量剪辑 - '+title;let sp={'字幕卡点混剪':'一句字幕一个镜头，字幕在字幕设置页签填写','替换插入混剪':'间隔插入其他视频，插入素材在添加其他页签选片头/片尾目录','并列双屏':'视频左右拼接，分屏数在主面板宫格列数调整','上下分屏':'视频上下拼接，分屏数在主面板宫格列数调整','抠像叠加':'抠像叠加其他素材上，背景素材在添加其他页签选择','视频循环合成':'视频循环到指定时长，用时长模式设定总时长','全自动盘点':'盘点视频批量制作，按素材顺序逐条合成','音频混剪合成':'多个音频顺序随机组合，音频目录在添加其他页签选择','口播素材剪辑':'口播与场景素材剪辑，智能选段默认开启','独立剪辑':'子目录独立混剪合成，每个素材单独出片','素材循环展示':'显示多个画面展示位置，按宫格合成'};$('m_special').textContent=sp[title]||'按当前功能参数导出';$('m_folder').value=$('folder').value;$('m_count').textContent=items.length;$('modalbg').classList.add('show')}
function closeModal(){$('modalbg').classList.remove('show')}
async function pickInto(id){try{let r=await fetch('/api/pick-folder');let j=await r.json();if(j.folder){$(id).value=j.folder;if(id=='m_folder'){$('folder').value=j.folder;await scan();$('m_count').textContent=items.length;}}}catch(e){$('m_hint').textContent='本机窗口没打开，可手动填路径'}}
async function pickFileInto(id){try{let r=await fetch('/api/pick-file?kind=srt');let j=await r.json();if(j.file)$(id).value=j.file;}catch(e){}}
async function openDir(id){let v=$(id).value;if(!v)return;await fetch('/api/open-folder?path='+encodeURIComponent(v))}
function openMode(v,b){setMode(v,b);modalKind={type:'mode',value:v,smart:false};openModal(b.querySelector('b').textContent)}
function openSmart(b){setSmart(b);modalKind={type:'mode',value:'batch_mix',smart:true};openModal(b.querySelector('b').textContent)}
function openOp(v,b){setOp(v,b);modalKind={type:'op',value:v,smart:false};openModal(b.querySelector('b').textContent)}
async function modalStart(){
  if($('m_folder').value && $('m_folder').value!=$('folder').value){$('folder').value=$('m_folder').value;await scan();}
  if(!items.length && $('folder').value){await scan();}
  $('dur_min').value=$('m_seg_min').value;$('dur_max').value=$('m_seg_max').value;$('percent').value=$('m_percent').value;
  let segmode=document.querySelector('input[name=m_segmode]:checked').value;
  $('duration_mode').value=$('m_smart').checked?'smart':(segmode=='percent'?'percent':'random');
  $('start_strategy').value=$('m_start0').checked?'zero':($('m_front').checked?'front':'random');
  let durmode=document.querySelector('input[name=m_durmode]:checked').value;let avg=(+$('m_seg_min').value+ +$('m_seg_max').value)/2||2.5;
  if(durmode=='total')$('segments_per_output').value=Math.max(1,Math.round(((+$('m_total_min').value+ +$('m_total_max').value)/2)/avg));
  else if(durmode=='count')$('segments_per_output').value=$('m_each_count').value;
  else $('segments_per_output').value=Math.max(1,items.length);
  $('output_count').value=$('m_gen').value;$('unordered').checked=$('m_norepeat').value!='顺序使用';
  $('clarity_mode').value=document.querySelector('input[name=m_clarity]:checked').value;$('bitrate_kbps').value=$('m_bitrate').value;$('crf').value=$('m_crf').value;
  $('ratio').value=$('m_res').value;$('subtitle').value=$('m_subtitle').value;
  window._outdir=$('m_outdir').value;window._mixopts={total_duration:0,total_min:(durmode=='total'?+$('m_total_min').value:0),total_max:(durmode=='total'?+$('m_total_max').value:0),front_order:(durmode=='all'?+$('m_front_order').value:0),no_repeat:$('m_noreuse').checked||$('m_norepeat').value=='随机不重复',stop_once:$('m_stoponce').checked,intro_on:$('m_intro_on').checked,intro_dir:$('m_intro_dir').value,outro_on:$('m_outro_on').checked,outro_dir:$('m_outro_dir').value,music_on:$('m_music_on').checked,music_dir:$('m_music_dir').value,audio_on:$('m_audio_on').checked,audio_dir:$('m_audio_dir').value,bgvol:+$('m_bgvol').value,flip:$('m_flip').value,transition:$('m_transition').value,subsize:+$('m_subsize').value,subcolor:$('m_subcolor').value,subborder:+$('m_subborder').value,subpos:$('m_subpos').value,skip_silence:$('m_skip_silence').checked,scene_snap:$('m_scene_snap').checked,beat_sync:$('m_beat_sync').checked,loudnorm:$('m_loudnorm').checked,color_preset:$('m_color').value,quality_gate:$('m_quality_gate').checked,vary_outputs:$('m_vary').checked};
  let btn=$('m_start_btn');btn.disabled=true;btn.textContent='导出中…';
  try{if(modalKind.type=='op'){await runop();}else{$('mode').value=modalKind.value;await exp();}}finally{btn.disabled=false;btn.textContent='开始';}
}
let items=[]; const $=id=>document.getElementById(id);
function setTab(cat,b){document.querySelectorAll('.tabs button').forEach(x=>x.classList.remove('active'));b.classList.add('active');document.querySelectorAll('.fncard').forEach(c=>{c.style.display=(cat=='all'||(c.dataset.cat||'').split(' ').includes(cat))?'flex':'none'})}
function setMode(v,b){$('mode').value=v;document.querySelectorAll('.fncard').forEach(x=>x.classList.remove('active'));b.classList.add('active')}
function setSmart(b){$('mode').value='batch_mix';$('duration_mode').value='smart';$('smart_dedupe').checked=true;$('hook_first').checked=true;document.querySelectorAll('.fncard').forEach(x=>x.classList.remove('active'));b.classList.add('active')}
function setOp(v,b){$('op').value=v;document.querySelectorAll('.fncard').forEach(x=>x.classList.remove('active'));b.classList.add('active')}
async function pickfolderNative(){$('msg').textContent='正在打开文件夹窗口...'; try{let r=await fetch('/api/pick-folder'); let j=await r.json(); if(j.cancelled){$('msg').textContent='已取消选择';return} if(j.error){$('msg').textContent='本机窗口没打开，改用备用选择方式'; document.getElementById('folderpick').click(); return} $('folder').value=j.folder; $('msg').textContent='正在读取素材...'; await scan(); if(items.length)$('msg').textContent='已导入 '+items.length+' 个素材，直接读原文件夹，没有复制';}catch(e){document.getElementById('folderpick').click()}}
async function pickfileNative(){let op=$('op').value; let kind=(op=='subtitle_burn'||op=='subtitle_slice'||op=='subtitle_convert'||op=='subtitle_shift'||op=='bilingual')?'srt':((op=='image_to_video'||op=='long_image'||op=='image_convert'||op=='image_crop_ratio'||op=='image_text'||op=='image_effect'||op=='chroma_overlay')?'image':'all'); try{let r=await fetch('/api/pick-file?kind='+kind); let j=await r.json(); if(j.cancelled)return; if(j.error){$('msg').textContent='选文件窗口没打开，可手动填路径'; return} $('op_path').value=j.file;}catch(e){$('msg').textContent='选文件窗口没打开，可手动填路径'}}
async function pickfolder(inp){let files=[...inp.files].filter(f=>/\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(f.name)); if(!files.length){$('msg').textContent='选的文件夹里没有视频';return} let session='imp'+Date.now(); let folder=''; for(let i=0;i<files.length;i++){let f=files[i]; $('msg').textContent='正在导入 '+(i+1)+'/'+files.length+'：'+f.name; let rel=f.webkitRelativePath||f.name; let r=await fetch('/api/upload?session='+session+'&rel='+encodeURIComponent(rel),{method:'POST',body:f}); let j=await r.json(); if(j.error){$('msg').textContent=j.error;return} folder=j.folder;} $('folder').value=folder; await scan();}
async function scan(){let r=await fetch('/api/scan?folder='+encodeURIComponent($('folder').value));let j=await r.json(); if(j.error){$('msg').textContent=j.error;return} if(!j.items.length){$('msg').textContent='没导入到素材，检查文件夹里有没有 mp4/mov 视频';return} items=j.items.map(x=>({...x,segments:[],start:0,end:x.duration||0})); render();}
function fmt(s){return (+s).toFixed(1)+'s'}
function render(){$('list').innerHTML=items.map((x,i)=>`<section class=mcard><b>${x.name}</b><div class=small>${fmt(x.duration)} · ${x.width}x${x.height} · ${x.fps}fps</div><video controls src="/file?path=${encodeURIComponent(x.path)}"></video><div class=thumbs>${Array.from({length:16},(_,k)=>{let t=x.duration*k/15;return `<img title="${fmt(t)}" src="/thumb?path=${encodeURIComponent(x.path)}&t=${t}" onclick="pick(${i},${t},event)">`}).join('')}</div><div>起点 <input type=number step=.1 value=${x.start} onchange="items[${i}].start=+this.value"> 终点 <input type=number step=.1 value=${x.end} onchange="items[${i}].end=+this.value"> <button onclick="add(${i})">添加片段</button> <button onclick="items[${i}].segments=[];render()">清空</button></div><div>${x.segments.map(s=>`<span class=chip>${fmt(s[0])}-${fmt(s[1])}</span>`).join('')}</div></section>`).join('')}
function pick(i,t,e){if(e.shiftKey)items[i].end=t;else items[i].start=t;render()}
function add(i){items[i].segments.push([items[i].start,items[i].end]);render()}
function logLine(t){let d=new Date();let now=d.getHours()+'时'+String(d.getMinutes()).padStart(2,'0')+'分'+String(d.getSeconds()).padStart(2,'0')+'秒';let line=now+' ['+(window._opname||'混剪')+'] '+t;['msg','m_log'].forEach(id=>{let el=$(id);if(el){el.textContent=(el.textContent?el.textContent+'\n':'')+line;el.scrollTop=el.scrollHeight;}});} async function exp(){let total=+$('output_count').value||1;let mode=$('mode').value;if((mode=='batch_mix'||mode=='smart_mix')&&total>1){let all=[];for(let i=1;i<=total;i++){$('output_count').value=1;window._mixopts=window._mixopts||{};window._mixopts.seed=Date.now()+i*7919;let j=await expOnce();if(j.error){logLine('导出第：'+i+'个视频失败：'+j.error);break;}all=all.concat(j.files);logLine('导出第：'+i+'个视频成功');}$('output_count').value=total;if(all.length)$('msg').innerHTML+='\n'+all.map(f=>`<a href="/file?path=${encodeURIComponent(f)}" download>下载 ${f.split('/').pop()}</a>`).join(' ');return;}await expOnce();}
async function expOnce(){logLine('开始导出，请稍候…');let payload={items:items.map(x=>({path:x.path,segments:x.segments})),options:{...(window._mixopts||{}),output_dir:window._outdir||'',mode:$('mode').value,ratio:$('ratio').value,quality:$('quality').value,subtitle:$('subtitle').value,freeze:+$('freeze').value,fade:+$('fade').value,loop:+$('loop').value,duration_mode:$('duration_mode').value,dur_min:+$('dur_min').value,dur_max:+$('dur_max').value,percent:+$('percent').value,start_strategy:$('start_strategy').value,output_count:+$('output_count').value,segments_per_output:+$('segments_per_output').value,unordered:$('unordered').checked,smart_dedupe:$('smart_dedupe').checked,hook_first:$('hook_first').checked,fill:$('fill').value,blur:20,fill_color:'black',clarity_mode:$('clarity_mode').value,crf:+$('crf').value,bitrate_kbps:+$('bitrate_kbps').value,grid_cols:+$('grid_cols').value}};let r=await fetch('/api/export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});let j=await r.json();if(j.error){logLine('导出失败：'+j.error);}else{j.files.forEach(f=>logLine('合成成功：'+f.split('/').pop()));$('msg').innerHTML+='\n'+j.files.map(f=>`<a href="/file?path=${encodeURIComponent(f)}" download>下载 ${f.split('/').pop()}</a>`).join(' ');}return j;}
async function runop(){$('msg').textContent='模块执行中...';let op=$('op').value;let payload={items:items.map(x=>({path:x.path,segments:x.segments})),options:{op:op,ratio:$('ratio').value,quality:$('quality').value,subtitle:$('subtitle').value,image_path:$('op_path').value,srt_path:$('op_path').value,format:$('op_format').value||'mp4',seconds:+$('op_seconds').value,pad:+$('op_pad').value,parts:4,percent:80,speed:1}};let r=await fetch('/api/op',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});let j=await r.json();if(j.error){logLine('导出失败：'+j.error);}else{j.files.forEach(f=>logLine('合成成功：'+f.split('/').pop()));$('msg').innerHTML+='\n'+j.files.map(f=>`<a href="/file?path=${encodeURIComponent(f)}" download>下载 ${f.split('/').pop()}</a>`).join(' ');}return j;}
</script>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        try:
            b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError): pass
    def send_file(self, path, ctype="application/octet-stream"):
        p = Path(path)
        if not p.exists(): self.send_error(404); return
        size = p.stat().st_size; start, end = 0, size - 1; rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng)
            if m: start = int(m.group(1)); end = int(m.group(2) or end)
        self.send_response(206 if rng else 200); self.send_header("Content-Type", ctype); self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Length", str(end-start+1))
        if rng: self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with p.open("rb") as f:
            f.seek(start); remain = end-start+1
            while remain > 0:
                chunk = f.read(min(1024*256, remain));
                if not chunk: break
                self.wfile.write(chunk); remain -= len(chunk)
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        try:
            if u.path == "/": b = HTML.encode(); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            elif u.path == "/api/scan": self.send_json({"items": scan(q.get("folder", [""])[0])})
            elif u.path == "/api/open-folder":
                fp = q.get("path", [""])[0]
                try:
                    if hasattr(os, "startfile"): os.startfile(fp)
                    else: subprocess.Popen(["xdg-open", fp])
                    self.send_json({"ok": True})
                except Exception as e: self.send_json({"error": str(e)})
                return
            if u.path == "/api/pick-folder":
                try: self.send_json(pick_folder_native())
                except Exception as e: self.send_json({"error": str(e)})
            elif u.path == "/api/pick-file":
                try: self.send_json(pick_file_native(q.get("kind", ["all"])[0]))
                except Exception as e: self.send_json({"error": str(e)})
            elif u.path == "/thumb": self.send_file(thumb(q["path"][0], float(q.get("t", [0])[0])), "image/jpeg")
            elif u.path == "/file": self.send_file(q["path"][0], "video/mp4")
            else: self.send_error(404)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError): pass
        except Exception as e: self.send_json({"error": str(e)}, 500)
    def do_POST(self):
        try:
            u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query); n = int(self.headers.get("Content-Length") or 0)
            if u.path == "/api/upload":
                session = re.sub(r"[^A-Za-z0-9_-]", "", q.get("session", ["imp"])[0]) or "imp"
                rel = q.get("rel", ["video.mp4"])[0].replace("\\", "/")
                parts = [x for x in rel.split("/") if x and x not in (".", "..")]
                dest = IMPORTS / session
                for part in parts[:-1]: dest = dest / part
                dest.mkdir(parents=True, exist_ok=True)
                target = dest / (parts[-1] if parts else "video.mp4")
                with target.open("wb") as f:
                    remain = n
                    while remain > 0:
                        chunk = self.rfile.read(min(1024 * 256, remain))
                        if not chunk: break
                        f.write(chunk); remain -= len(chunk)
                self.send_json({"folder": str(IMPORTS / session), "file": str(target)}); return
            payload = json.loads(self.rfile.read(n) or b"{}")
            if u.path == "/api/export": self.send_json({"files": do_export(payload)})
            elif u.path == "/api/op": self.send_json({"files": do_op(payload)})
            else: self.send_error(404)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError): pass
        except Exception as e: self.send_json({"error": str(e)}, 500)

class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address): pass

if __name__ == "__main__":
    print("请双击 start.bat 打开软件")
