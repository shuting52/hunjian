#!/usr/bin/env python3
import hashlib, json, math, os, random, re, subprocess, sys, tempfile, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
CACHE = BASE / "cache"; OUT = BASE / "outputs"; TMP = BASE / "tmp"
for d in (CACHE, OUT, TMP): d.mkdir(parents=True, exist_ok=True)
FONT_CANDIDATES = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/msyhbd.ttc", "/System/Library/Fonts/PingFang.ttc"]
FONT = next((f for f in FONT_CANDIDATES if Path(f).exists()), FONT_CANDIDATES[0])
def _esc(p): return p.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
RATIOS = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (1080, 1080), "4:5": (864, 1080)}
QUALITY = {"high": ("18", "medium"), "standard": ("23", "medium"), "fast": ("28", "veryfast"), "small": ("30", "medium")}

def run(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout)[-3000:])
    return p.stdout

def probe(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration,bit_rate:stream=codec_type,width,height,r_frame_rate:stream_tags=rotate:stream_side_data=rotation", "-of", "json", str(path)])
    data = json.loads(out)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    fps = 30.0
    try:
        n, d = v.get("r_frame_rate", "30/1").split("/"); fps = float(n) / float(d or 1)
    except Exception: pass
    return {"path": str(path), "name": Path(path).name, "duration": float(data.get("format", {}).get("duration") or 0), "width": int(v.get("width") or 0), "height": int(v.get("height") or 0), "fps": round(fps, 3), "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])), "bit_rate": int(float(data.get("format", {}).get("bit_rate") or 0)), "rotation": int((v.get("tags") or {}).get("rotate") or 0)}

def numeric_key(p):
    nums = "".join(re.findall(r"\d+", Path(p).stem))
    return (int(nums) if nums else 10**18, str(p).lower())

def scan(folder):
    root = Path(folder).expanduser()
    if not root.exists(): raise FileNotFoundError(f"文件夹不存在：{root}")
    files = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXT]
    files = sorted(files, key=lambda p: (numeric_key(p.parent.name), numeric_key(p.name)))[:300]
    items = []
    for p in files:
        try:
            info = probe(p); info["category"] = p.parent.name if p.parent != root else "根目录"; items.append(info)
        except Exception as e: items.append({"path": str(p), "name": p.name, "category": p.parent.name, "error": str(e)[:200]})
    return items

def thumb(path, t):
    key = hashlib.sha1(f"{path}|{t:.2f}".encode()).hexdigest()
    out = CACHE / f"{key}.jpg"
    if not out.exists():
        run(["ffmpeg", "-y", "-ss", str(max(0, t)), "-i", str(path), "-frames:v", "1", "-vf", "scale=240:-1", "-q:v", "4", str(out)])
    return out

def ratio_filter(ratio):
    if ratio not in RATIOS: return "fps=30,setsar=1,format=yuv420p"
    w, h = RATIOS[ratio]
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,setsar=1,format=yuv420p"

def subtitle_filter(text):
    if not text.strip(): return ""
    tf = TMP / f"sub_{int(time.time()*1000)}.txt"; tf.write_text(text.strip(), encoding="utf-8")
    return f",drawtext=fontfile='{_esc(FONT)}':textfile='{tf}':fontsize=46:fontcolor=white:borderw=3:bordercolor=black:x=(w-text_w)/2:y=h-130"

def _color_arg(value, default="black"):
    v = str(value or "").strip()
    if not v: return default
    if v.startswith("#") and len(v) == 7: return "0x" + v[1:]
    return v

def export_segment(path, start, end, opts, out):
    info = probe(path); dur = max(0.2, end - start); freeze = float(opts.get("freeze") or 0); fade = float(opts.get("fade") or 0)
    total = dur + freeze
    fill = opts.get("fill", "crop")
    suffix = subtitle_filter(opts.get("subtitle", ""))
    if freeze > 0: suffix += f",tpad=stop_mode=clone:stop_duration={freeze}"
    if fade > 0: suffix += f",fade=t=in:st=0:d={fade},fade=t=out:st={max(0,total-fade):.3f}:d={fade}"
    crf, preset = QUALITY.get(opts.get("quality", "standard"), QUALITY["standard"])
    if opts.get("clarity_mode") == "dynamic" and str(opts.get("crf", "")).strip() != "": crf = str(max(0, min(51, int(float(opts["crf"])))))
    cmd = ["ffmpeg", "-y", "-ss", str(start), "-to", str(end), "-i", str(path)]
    next_idx = 1
    bg_idx = None
    if fill in ("image", "video") and opts.get("ratio") in RATIOS:
        bg = opts.get("bg_path") or opts.get("image_path") or ""
        if not bg or not Path(bg).exists(): raise ValueError("背景填充选了图片/视频背景时，请填写存在的背景路径")
        if fill == "image": cmd += ["-loop", "1", "-i", str(bg)]
        else: cmd += ["-stream_loop", "-1", "-i", str(bg)]
        bg_idx = next_idx; next_idx += 1
    voice_idx = None
    if opts.get("voice_file"):
        cmd += ["-stream_loop", "-1", "-i", str(opts["voice_file"])]; voice_idx = next_idx; next_idx += 1
    silent_idx = None
    if voice_idx is None and not info["has_audio"] and not opts.get("mute"):
        cmd += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]; silent_idx = next_idx; next_idx += 1
    pip = max(10.0, min(float(opts.get("pip_pct") or 100), 100.0)) / 100.0
    if fill in ("blur", "image", "video") and opts.get("ratio") in RATIOS:
        w, h = RATIOS[opts["ratio"]]; fw, fh = max(2, int(w * pip)), max(2, int(h * pip))
        if fill == "blur":
            fc = f"[0:v]split=2[bgsrc][fgsrc];[bgsrc]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},gblur=sigma=20[bg];[fgsrc]scale={fw}:{fh}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30,setsar=1,format=yuv420p{suffix}[vout]"
        else:
            fc = f"[{bg_idx}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,setsar=1[bg];[0:v]scale={fw}:{fh}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30,setsar=1,format=yuv420p{suffix}[vout]"
        cmd += ["-filter_complex", fc, "-map", "[vout]"]
    else:
        if fill in ("pad", "color") and opts.get("ratio") in RATIOS:
            w, h = RATIOS[opts["ratio"]]; color = _color_arg(opts.get("fill_color"), "black") if fill == "color" else "black"
            fw, fh = max(2, int(w * pip)), max(2, int(h * pip))
            vf = f"scale={fw}:{fh}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:{color},fps=30,setsar=1,format=yuv420p"
        else:
            vf = ratio_filter(opts.get("ratio", "9:16"))
        cmd += ["-vf", vf + suffix, "-map", "0:v:0"]
    if opts.get("mute"):
        cmd += ["-an"]
    elif voice_idx is not None:
        if opts.get("voice_mode") == "mix" and info["has_audio"]:
            cmd += ["-filter_complex", f"[0:a]aresample=48000,volume=0.3[orig];[{voice_idx}:a]{voice_af(opts)}[voice];[orig][voice]amix=inputs=2:duration=longest:dropout_transition=0,apad=whole_dur={total:.3f},atrim=0:{total:.3f}[aout]", "-map", "[aout]"] if fill not in ("blur", "image", "video") else ["-map", f"{voice_idx}:a:0", "-af", f"{voice_af(opts)},apad=whole_dur={total:.3f},atrim=0:{total:.3f}"]
        else:
            cmd += ["-map", f"{voice_idx}:a:0", "-af", f"{voice_af(opts)},apad=whole_dur={total:.3f},atrim=0:{total:.3f}"]
    elif info["has_audio"]:
        cmd += ["-map", "0:a:0", "-af", f"apad=whole_dur={total:.3f},atrim=0:{total:.3f},aresample=48000"]
    else:
        cmd += ["-map", f"{silent_idx}:a:0"]
    cmd += ["-t", f"{total:.3f}", "-c:v", "libx264", "-preset", preset]
    if opts.get("clarity_mode") == "fixed": cmd += ["-b:v", f"{int(float(opts.get('bitrate_kbps') or 4000))}k"]
    else: cmd += ["-crf", crf]
    if not opts.get("mute"): cmd += ["-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
    cmd += ["-movflags", "+faststart", str(out)]
    run(cmd); return out

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
def voice_pool(opts):
    folder = opts.get("voice_dir") or ""
    if not folder: return []
    root = Path(folder).expanduser()
    if not root.exists(): raise ValueError(f"配音文件夹不存在：{root}")
    files = sorted([p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXT], key=numeric_key)
    if not files: raise ValueError("配音文件夹里没有音频文件（mp3/wav/m4a/aac/flac/ogg）")
    if opts.get("voice_rule") != "sequential":
        rng = random.Random(int(opts.get("seed") or 20261203) + 31); rng.shuffle(files)
    return [str(p) for p in files]

def voice_af(opts):
    parts = ["aresample=48000"]
    pitch = max(-12.0, min(float(opts.get("voice_pitch") or 0), 12.0))
    if pitch:
        factor = 2 ** (pitch / 12.0)
        parts += [f"asetrate=48000*{factor:.4f}", "aresample=48000", f"atempo={1/factor:.4f}"]
    speed = max(0.5, min(float(opts.get("voice_speed") or 1), 2.0))
    if speed != 1: parts.append(f"atempo={speed:.3f}")
    vol = max(0.0, min(float(opts.get("voice_volume") if opts.get("voice_volume") not in (None, "") else 1), 2.0))
    if vol != 1: parts.append(f"volume={vol:.3f}")
    return ",".join(parts)

def concat_files(files, out, opts):
    lst = TMP / f"concat_{int(time.time()*1000)}.txt"
    lst.write_text("".join(f"file '{Path(f).resolve()}'\n" for f in files), encoding="utf-8")
    crf, preset = QUALITY.get(opts.get("quality", "standard"), QUALITY["standard"])
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:v", "libx264", "-crf", crf, "-preset", preset, "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)])
    return out

def export_grid(items, opts):
    chosen = []
    for it in items[:16]:
        segs = it.get("segments") or [[0, min(8, probe(it["path"])["duration"] or 8)]]
        chosen.append((it["path"], float(segs[0][0]), float(segs[0][1])))
    if not chosen: raise ValueError("没有可合成的素材")
    if len(chosen) == 1: return export_segment(chosen[0][0], chosen[0][1], chosen[0][2], opts, OUT / f"grid_{int(time.time())}.mp4")
    cols = int(opts.get("grid_cols") or math.ceil(math.sqrt(len(chosen)))); cols = max(1, min(len(chosen), cols)); rows = math.ceil(len(chosen) / cols)
    W, H = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); cw, ch = W // cols, H // rows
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

def prepare_items(items, opts):
    rng = random.Random(int(opts.get("seed") or 20261203))
    prepared = []
    for it in items:
        info = probe(it["path"]); segs = it.get("segments") or []
        if opts.get("duration_mode") in ("random", "percent", "fixed") and not segs: segs = [auto_segment(info, opts, rng)]
        prepared.append({**it, "segments": segs, "category": it.get("category") or Path(it["path"]).parent.name})
    if opts.get("unordered"): rng.shuffle(prepared)
    return prepared

def batch_mix(items, opts):
    rng = random.Random(int(opts.get("seed") or 20261203) + 7)
    count = max(1, int(opts.get("output_count") or 1)); per = max(1, int(opts.get("segments_per_output") or 3))
    pool = []
    for it in items:
        info = probe(it["path"]); segs = it.get("segments") or [auto_segment(info, opts, rng)]
        for seg in segs: pool.append((it["path"], float(seg[0]), float(seg[1])))
    if opts.get("unordered"): rng.shuffle(pool)
    if not pool: raise ValueError("没有可用片段")
    results = []; stamp = int(time.time()); voices = voice_pool(opts); vcount = 0
    for n in range(count):
        chosen = [pool[(n * per + k) % len(pool)] for k in range(per)]
        files = []
        for k, (path, s, e) in enumerate(chosen):
            o = dict(opts)
            if voices: o["voice_file"] = voices[vcount % len(voices)]; vcount += 1
            out = TMP / f"mix_{stamp}_{n}_{k}.mp4"; export_segment(path, s, e, o, out); files.append(out)
        final = OUT / f"{stamp}_mix_{n+1:02d}.mp4"; concat_files(files, final, opts); results.append(str(final))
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
    if not image or not Path(image).exists(): raise ValueError("请填写存在的图片路径")
    dur = float(opts.get("seconds") or 5); out = OUT / f"{int(time.time())}_image_video.mp4"; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    motion = opts.get("motion") or "static"
    if opts.get("dur_random"):
        lo = float(opts.get("dur_min") or 2); hi = float(opts.get("dur_max") or 3)
        dur = random.Random(int(opts.get("seed") or 20261203)).uniform(min(lo, hi), max(lo, hi))
    frames = max(1, int(round(dur * 30)))
    speed = max(1.0, min(float(opts.get("motion_speed") or 5), 10.0)); rate = 0.0003 * speed
    fit = opts.get("fit") or "crop"
    if motion == "random":
        motion = random.Random(int(opts.get("seed") or 20261203) + 7).choice(["zoom_in", "zoom_out", "pan_lr", "pan_rl", "pan_tb", "pan_bt", "shake_lr", "shake_ud", "heartbeat"])
    if motion == "static":
        if fit == "stretch": vf = f"scale={w}:{h},fps=30,format=yuv420p"
        elif fit == "original": vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:{_color_arg(opts.get('fill_color'), 'black')},fps=30,format=yuv420p"
        else: vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,format=yuv420p"
        vf += subtitle_filter(opts.get("subtitle", ""))
        run(["ffmpeg", "-y", "-loop", "1", "-i", str(image), "-t", str(dur), "-vf", vf, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-pix_fmt", "yuv420p", str(out)])
    else:
        cx = "iw/2-(iw/zoom/2)"; cy = "ih/2-(ih/zoom/2)"; d1 = max(1, frames - 1)
        moves = {
            "zoom_in": (f"min(1+{rate}*on,1.5)", cx, cy), "zoom_out": (f"max(1.5-{rate}*on,1)", cx, cy),
            "fast_zoom_in": (f"min(1+{rate*4}*on,1.8)", cx, cy), "fast_zoom_out": (f"max(1.8-{rate*4}*on,1)", cx, cy),
            "pan_lr": ("1.2", f"(iw-iw/zoom)*on/{d1}", cy), "pan_rl": ("1.2", f"(iw-iw/zoom)*(1-on/{d1})", cy),
            "pan_tb": ("1.2", cx, f"(ih-ih/zoom)*on/{d1}"), "pan_bt": ("1.2", cx, f"(ih-ih/zoom)*(1-on/{d1})"),
            "pan_dr": ("1.2", f"(iw-iw/zoom)*on/{d1}", f"(ih-ih/zoom)*on/{d1}"), "pan_dl": ("1.2", f"(iw-iw/zoom)*(1-on/{d1})", f"(ih-ih/zoom)*on/{d1}"),
            "pan_ur": ("1.2", f"(iw-iw/zoom)*on/{d1}", f"(ih-ih/zoom)*(1-on/{d1})"), "pan_ul": ("1.2", f"(iw-iw/zoom)*(1-on/{d1})", f"(ih-ih/zoom)*(1-on/{d1})"),
            "shake_lr": ("1.15", f"{cx}+sin(on*0.8)*{2*speed}", cy), "shake_ud": ("1.15", cx, f"{cy}+sin(on*0.8)*{2*speed}"),
            "heartbeat": ("1+0.06*abs(sin(on*0.25))", cx, cy),
            "vibration": ("1.1", f"{cx}+(mod(on,2)*2-1)*3", f"{cy}+(mod(on+1,2)*2-1)*3"),
        }
        if motion not in moves: raise ValueError(f"不支持的图片运镜：{motion}")
        z, x, y = moves[motion]
        if fit == "stretch": pre = f"scale=2560:{max(2, int(2560 * h / w))}"
        elif fit == "original": pre = f"scale=2560:{max(2, int(2560 * h / w))}:force_original_aspect_ratio=decrease,pad=2560:{max(2, int(2560 * h / w))}:(ow-iw)/2:(oh-ih)/2:{_color_arg(opts.get('fill_color'), 'black')}"
        else: pre = "scale=2560:-1"
        vf = f"{pre},zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps=30,format=yuv420p" + subtitle_filter(opts.get("subtitle", ""))
        run(["ffmpeg", "-y", "-i", str(image), "-vf", vf, "-t", str(dur), "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-pix_fmt", "yuv420p", str(out)])
    return [str(out)]

def op_long_image(image, opts):
    dur = float(opts.get("seconds") or 8); out = OUT / f"{int(time.time())}_long_image.mp4"; w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    vf = f"scale={w}:-1,crop={w}:{h}:0:'(in_h-{h})*t/{dur}',fps=30,format=yuv420p"
    run(["ffmpeg", "-y", "-loop", "1", "-i", str(image), "-t", str(dur), "-vf", vf, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-pix_fmt", "yuv420p", str(out)]); return [str(out)]

def op_scene_split(path, opts):
    info = probe(path); outtxt = run(["ffprobe", "-v", "error", "-show_entries", "frame=pts_time", "-of", "csv=p=0", "-f", "lavfi", f"movie='{path}',select='gt(scene,{float(opts.get('scene_threshold') or 0.35)})'"])
    cuts = [0.0] + [float(x) for x in outtxt.split() if x.replace('.', '', 1).isdigit()] + [info["duration"]]
    cuts = sorted(set(round(x, 3) for x in cuts if 0 <= x <= info["duration"]))
    files = []
    for i in range(len(cuts)-1):
        if cuts[i+1] - cuts[i] < 0.3: continue
        out = OUT / f"{int(time.time())}_scene_{i+1:02d}.mp4"; export_segment(path, cuts[i], cuts[i+1], opts, out); files.append(str(out))
    return files or [str(export_segment(path, 0, info["duration"], opts, OUT / f"{int(time.time())}_scene_01.mp4"))]

def op_fixed_slice(path, opts):
    info = probe(path); step = float(opts.get("seconds") or 15); files = []; t = 0; i = 1
    while t < info["duration"]:
        out = OUT / f"{int(time.time())}_slice_{i:02d}.mp4"; export_segment(path, t, min(info["duration"], t+step), opts, out); files.append(str(out)); t += step; i += 1
    return files

def op_silence_split(path, opts):
    p = subprocess.run(["ffmpeg", "-i", str(path), "-af", f"silencedetect=noise={opts.get('noise') or '-35dB'}:d={opts.get('silence_seconds') or 0.6}", "-f", "null", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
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
    if not srt or not Path(srt).exists():
        same = Path(path).with_suffix(".srt")
        if same.exists(): srt = str(same)
    if not srt or not Path(srt).exists(): raise ValueError("请填写存在的SRT字幕路径，或把同名SRT放在视频同一文件夹")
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
    if not cues:
        for line in text.splitlines():
            m = re.match(r"\[(\d+),(\d+)\](.*)", line.strip())
            if m:
                body = re.sub(r"<[^>]+>", "", m.group(3)).strip()
                if body: cues.append((int(m.group(1)) / 1000, (int(m.group(1)) + int(m.group(2))) / 1000, body))
    if not cues and Path(path).suffix.lower() == ".txt":
        parts = [p.strip() for p in re.split(r"\n+|(?<=[。！？；.!?;])", text) if p.strip()]
        cues = [(i * 2.0, i * 2.0 + 2.0, p) for i, p in enumerate(parts)]
    if not cues: raise ValueError("字幕文件里没有可识别的字幕条目（支持SRT/VTT/KRC/TXT）")
    return cues

def _fmt_ts(sec, comma=True):
    ms = int(round(sec * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{',' if comma else '.'}{ms:03d}"

def op_subtitle_convert(opts):
    src = opts.get("srt_path") or ""
    if not src or not Path(src).exists(): raise ValueError("请填写存在的字幕路径（SRT/VTT）")
    fmt = (opts.get("format") or "vtt").lower().strip(".")
    if fmt not in ("srt", "vtt", "ass", "ssa", "lrc", "txt"): raise ValueError("字幕目标格式只支持 srt/vtt/ass/ssa/lrc/txt")
    cues = parse_subtitles(src); out = OUT / f"{int(time.time())}_{Path(src).stem[:24]}.{fmt}"
    if fmt == "srt": txt = "\n\n".join(f"{i+1}\n{_fmt_ts(s)} --> {_fmt_ts(e)}\n{t}" for i, (s, e, t) in enumerate(cues)) + "\n"
    elif fmt == "vtt": txt = "WEBVTT\n\n" + "\n\n".join(f"{_fmt_ts(s, False)} --> {_fmt_ts(e, False)}\n{t}" for s, e, t in cues) + "\n"
    elif fmt == "txt": txt = "\n".join(t for _, _, t in cues) + "\n"
    elif fmt == "lrc":
        def lts(sec):
            cs = int(round(sec * 100)); m, cs = divmod(cs, 6000); s, cs = divmod(cs, 100); return f"[{m:02d}:{s:02d}.{cs:02d}]"
        txt = "\n".join(f"{lts(s)}{t}" for s, e, t in cues) + "\n"
    elif fmt == "ssa":
        def sts(sec):
            cs = int(round(sec * 100)); hh, cs = divmod(cs, 360000); m, cs = divmod(cs, 6000); s, cs = divmod(cs, 100); return f"{hh}:{m:02d}:{s:02d}.{cs:02d}"
        head = "[Script Info]\nTitle: converted\nScriptType: v4.00\nPlayResX: 720\nPlayResY: 1280\n\n[V4 Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, TertiaryColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, AlphaLevel, Encoding\nStyle: Default,Microsoft YaHei,48,16777215,65535,0,0,-1,0,1,3,0,2,20,20,60,0,1\n\n[Events]\nFormat: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        txt = head + "\n".join(f"Dialogue: Marked=0,{sts(s)},{sts(e)},Default,,0,0,0,,{t}" for s, e, t in cues) + "\n"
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
    vf = f"drawtext=fontfile='{_esc(FONT)}':textfile='{tf}':fontsize=54:fontcolor=white:borderw=3:x='w-mod(t*120\\,w+text_w)':y=(h-text_h)/2"
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r=30:d={dur}", "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)]); return [str(out)]

def sample_pixel_color(path, x, y, t):
    info = probe(path); x = max(0, min(int(x), max(0, info["width"] - 2))) // 2 * 2; y = max(0, min(int(y), max(0, info["height"] - 2))) // 2 * 2
    p = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(max(0.0, float(t))), "-i", str(path), "-frames:v", "1", "-vf", f"crop=2:2:{x}:{y},scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0 or len(p.stdout) < 3: raise ValueError("取色失败：请检查取色坐标和时间点")
    r, g, b = p.stdout[0], p.stdout[1], p.stdout[2]
    return f"0x{r:02X}{g:02X}{b:02X}"

def op_chromakey(path, opts):
    bg = opts.get("bg_path") or opts.get("image_path") or ""
    if not bg or not Path(bg).exists(): raise ValueError("绿幕抠像请填写存在的背景图片或背景视频路径")
    info = probe(path); dur = min(info["duration"] or 5, float(opts.get("seconds") or info["duration"] or 5))
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    if str(opts.get("sample_x") or "").strip() != "" and str(opts.get("sample_y") or "").strip() != "":
        color = sample_pixel_color(path, opts["sample_x"], opts["sample_y"], opts.get("sample_t") or 0.1)
    else:
        color = _color_arg(opts.get("key_color"), "0x00FF00")
    similarity = max(0.01, min(float(opts.get("similarity") or 0.13), 1.0)); blend = max(0.0, min(float(opts.get("blend") or 0.1), 1.0))
    opacity = max(0.0, min(float(opts.get("opacity") if opts.get("opacity") not in (None, "") else 1), 1.0))
    scale_pct = max(10.0, min(float(opts.get("scale_pct") or 100), 200.0)); fw, fh = max(2, int(w * scale_pct / 100)), max(2, int(h * scale_pct / 100))
    ox = int(float(opts.get("offset_x") or 0)); oy = int(float(opts.get("offset_y") or 0))
    pos = f"{ox}:{oy}" if opts.get("anchor") == "topleft" else f"(W-w)/2+{ox}:(H-h)/2+{oy}"
    is_image = Path(bg).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp")
    cmd = ["ffmpeg", "-y"]
    if is_image: cmd += ["-loop", "1", "-i", str(bg)]
    else: cmd += ["-stream_loop", "-1", "-i", str(bg)]
    cmd += ["-i", str(path)]
    fc = f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,setsar=1[bg];[1:v]chromakey={color}:{similarity}:{blend},format=yuva420p,colorchannelmixer=aa={opacity},scale={fw}:{fh}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay={pos},fps=30,setsar=1,format=yuv420p[vout]"
    cmd += ["-filter_complex", fc, "-map", "[vout]"]
    if info["has_audio"]: cmd += ["-map", "1:a:0", "-af", f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},aresample=48000"]
    else: cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-map", "2:a:0"]
    out = OUT / f"{int(time.time())}_chromakey.mp4"
    cmd += ["-t", f"{dur:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    run(cmd); return [str(out)]

def op_text_subtitle(path, opts):
    text = (opts.get("subtitle") or opts.get("text") or "").strip()
    if not text: raise ValueError("请在字幕文案框填写要烧录的文案（不需要SRT文件）")
    info = probe(path); dur = info["duration"]
    if dur <= 0: raise ValueError("素材时长读不到，无法自动排字幕时间")
    lines = [l.strip() for l in re.split(r"\n+", text) if l.strip()]
    if len(lines) == 1: lines = [s.strip() for s in re.split(r"(?<=[。！？；.!?;])", lines[0]) if s.strip()]
    if not lines: raise ValueError("文案为空")
    weights = [max(4, len(l)) for l in lines]; total_w = sum(weights); t = 0.0; cues = []
    for i, line in enumerate(lines):
        seg = dur * weights[i] / total_w
        if i == len(lines) - 1: e = dur
        else: e = min(dur, t + max(0.6, seg))
        cues.append((t, e, line)); t = e
    srt = TMP / f"auto_{int(time.time()*1000)}.srt"
    srt.write_text("\n\n".join(f"{i+1}\n{_fmt_ts(s)} --> {_fmt_ts(e)}\n{txt}" for i, (s, e, txt) in enumerate(cues)) + "\n", encoding="utf-8")
    o = dict(opts); o["srt_path"] = str(srt)
    files = op_subtitle_burn(path, o)
    keep = OUT / f"{int(time.time())}_auto_subtitle.srt"; keep.write_text(srt.read_text(encoding="utf-8"), encoding="utf-8")
    return files + [str(keep)]

def op_voice_assign(path, opts):
    voices = voice_pool(opts)
    if not voices: raise ValueError("请填写配音文件夹路径（里面放多个配音音频，会随机轮转选用）")
    info = probe(path); out = OUT / f"{int(time.time())}_voice.mp4"
    o = dict(opts); o["voice_file"] = voices[0]
    export_segment(path, 0, info["duration"], o, out)
    return [str(out)]

def _split_ranges(dur, opts, rng):
    mode = opts.get("split_mode") or "fixed"; n = max(1, int(float(opts.get("n1") or 3)))
    if mode == "equal":
        step = dur / n; return [(i * step, min(dur, (i + 1) * step)) for i in range(n)]
    if mode == "random":
        lo = float(opts.get("dur_min") or 1.5); hi = float(opts.get("dur_max") or 2.0); out = []; t = 0.0
        while t < dur: seg = rng.uniform(min(lo, hi), max(lo, hi)); out.append((t, min(dur, t + seg))); t += seg
        return out
    if mode == "trim_random":
        lo = float(opts.get("dur_min") or 0); hi = float(opts.get("dur_max") or 0)
        if lo == 0 and hi == 0: return [(0, dur)]
        head = rng.uniform(min(lo, hi), max(lo, hi)); tail = rng.uniform(min(lo, hi), max(lo, hi))
        return [(min(head, dur * 0.9), max(min(head, dur * 0.9) + 0.2, dur - tail))]
    if mode == "start_take":
        s = float(opts.get("n2") or 0); take = float(opts.get("seconds") or 5); return [(min(s, dur), min(dur, s + take))]
    if mode == "tail_seconds":
        take = float(opts.get("seconds") or 5); return [(max(0, dur - take), dur)]
    if mode == "head_pct":
        pct = max(1, min(float(opts.get("n1") or 30), 100)); return [(0, dur * pct / 100)]
    if mode == "tail_pct":
        pct = max(1, min(float(opts.get("n1") or 30), 100)); return [(dur * (1 - pct / 100), dur)]
    step = float(opts.get("seconds") or 15); out = []; t = 0.0
    while t < dur: out.append((t, min(dur, t + step))); t += step
    return out

def op_video_split(path, opts):
    info = probe(path); rng = random.Random(int(opts.get("seed") or 20261203))
    if (opts.get("split_mode") or "") == "size_mb":
        mb = float(opts.get("n1") or 10); br = info["bit_rate"] or 4000000; step = max(1.0, mb * 8 * 1024 * 1024 / br)
        o = dict(opts); o["split_mode"] = "fixed"; o["seconds"] = step; ranges = _split_ranges(info["duration"], o, rng)
    else:
        ranges = _split_ranges(info["duration"], opts, rng)
    files = []
    for i, (s, e) in enumerate(ranges):
        if e - s < 0.2: continue
        out = OUT / f"{int(time.time())}_vsplit_{i+1:03d}.mp4"; export_segment(path, s, e, opts, out); files.append(str(out))
    if not files: raise ValueError("没有可切的片段")
    return files

def op_audio_split(path, opts):
    info = probe(path); rng = random.Random(int(opts.get("seed") or 20261203)); ranges = _split_ranges(info["duration"], opts, rng); files = []
    for i, (s, e) in enumerate(ranges):
        if e - s < 0.1: continue
        out = OUT / f"{int(time.time())}_asplit_{i+1:03d}.mp3"
        run(["ffmpeg", "-y", "-ss", str(s), "-to", str(e), "-i", str(path), "-vn", "-c:a", "libmp3lame", "-q:a", "2", str(out)]); files.append(str(out))
    if not files: raise ValueError("没有可切的音频片段")
    return files

def _copy_to(src, folder):
    folder.mkdir(parents=True, exist_ok=True); dst = folder / Path(src).name
    if dst.exists(): dst = folder / f"{Path(src).stem}_{int(time.time()*1000)}{Path(src).suffix}"
    dst.write_bytes(Path(src).read_bytes()); return str(dst)

def op_classify(items, opts):
    base = OUT / f"classify_{int(time.time())}"; files = []
    for it in items:
        info = probe(it["path"])
        if opts.get("split_mode") == "resolution": key = f"{info['width']}x{info['height']}"
        else: key = "竖屏" if info["height"] > info["width"] else ("横屏" if info["width"] > info["height"] else "方形")
        files.append(_copy_to(it["path"], base / key))
    return files

def op_distribute(items, opts):
    base = OUT / f"distribute_{int(time.time())}"; mode = opts.get("split_mode") or "even_n"; n = max(1, int(float(opts.get("n1") or 3))); files = []
    if mode == "per_folder_count":
        for i, it in enumerate(items): files.append(_copy_to(it["path"], base / f"folder_{i // n + 1:02d}"))
    elif mode == "per_folder_duration":
        target = float(opts.get("seconds") or 60); folder_i = 1; acc = 0.0
        for it in items:
            files.append(_copy_to(it["path"], base / f"folder_{folder_i:02d}")); acc += probe(it["path"])["duration"]
            if acc >= target: folder_i += 1; acc = 0.0
    elif mode == "same_format":
        for it in items: files.append(_copy_to(it["path"], base / Path(it["path"]).suffix.lower().strip(".")))
    else:
        for i, it in enumerate(items): files.append(_copy_to(it["path"], base / f"folder_{i % n + 1:02d}"))
    return files

def op_image_convert(image, opts):
    if not image or not Path(image).exists(): raise ValueError("请填写存在的图片路径")
    fmt = (opts.get("format") or "png").lower().strip("."); out = OUT / f"{int(time.time())}_{Path(image).stem[:24]}.{fmt}"
    run(["ffmpeg", "-y", "-i", str(image), str(out)]); return [str(out)]

def op_image_ratio(image, opts):
    if not image or not Path(image).exists(): raise ValueError("请填写存在的图片路径")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); fmt = (opts.get("format") or "png").lower().strip(".")
    out = OUT / f"{int(time.time())}_imgratio.{fmt}"
    vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:{_color_arg(opts.get('fill_color'), 'black')}"
    run(["ffmpeg", "-y", "-i", str(image), "-vf", vf, str(out)]); return [str(out)]

def op_image_crop(image, opts):
    if not image or not Path(image).exists(): raise ValueError("请填写存在的图片路径")
    w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); fmt = (opts.get("format") or "png").lower().strip(".")
    out = OUT / f"{int(time.time())}_imgcrop.{fmt}"
    run(["ffmpeg", "-y", "-i", str(image), "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", str(out)]); return [str(out)]

def op_image_text(image, opts):
    if not image or not Path(image).exists(): raise ValueError("请填写存在的图片路径")
    text = opts.get("subtitle") or Path(image).stem; fmt = (opts.get("format") or "png").lower().strip(".")
    out = OUT / f"{int(time.time())}_imgtext.{fmt}"
    pos = opts.get("split_mode") or "bottom"
    y = "30" if pos == "top" else ("(h-text_h)/2" if pos == "center" else "h-text_h-30")
    tf = TMP / f"imgtxt_{int(time.time()*1000)}.txt"; tf.write_text(text, encoding="utf-8")
    run(["ffmpeg", "-y", "-i", str(image), "-vf", f"drawtext=fontfile='{_esc(FONT)}':textfile='{tf}':fontsize=48:fontcolor=white:borderw=3:bordercolor=black:x=(w-text_w)/2:y={y}", str(out)]); return [str(out)]

def op_grid_image(items, opts):
    n = max(2, min(int(float(opts.get("n1") or 4)), 9)); chosen = items[:n]
    if len(chosen) < 2: raise ValueError("宫格图至少需要2个素材")
    cols = int(math.ceil(math.sqrt(len(chosen)))); rows = int(math.ceil(len(chosen) / cols))
    w, h = RATIOS.get(opts.get("ratio", "1:1"), (1080, 1080)); cw, ch = w // cols, h // rows
    cmd = ["ffmpeg", "-y"]; filters = []
    for i, it in enumerate(chosen):
        cmd += ["-ss", "0.5", "-i", str(it["path"])]
        filters.append(f"[{i}:v]scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch}[v{i}]")
    layout = "|".join(f"{(i%cols)*cw}_{(i//cols)*ch}" for i in range(len(chosen)))
    filters.append("".join(f"[v{i}]" for i in range(len(chosen))) + f"xstack=inputs={len(chosen)}:layout={layout}[v]")
    out = OUT / f"{int(time.time())}_grid.jpg"
    cmd += ["-filter_complex", ";".join(filters), "-map", "[v]", "-frames:v", "1", str(out)]
    run(cmd); return [str(out)]

def op_video_crop(path, opts):
    mode = opts.get("split_mode") or "ratio"; info = probe(path); out = OUT / f"{int(time.time())}_crop.mp4"
    if mode == "center_pct":
        pct = max(10, min(float(opts.get("n1") or 80), 100)) / 100
        vf = f"crop=iw*{pct}:ih*{pct}:(iw-ow)/2:(ih-oh)/2,fps=30,format=yuv420p"
    elif mode == "edge_pct":
        pct = max(0, min(float(opts.get("n1") or 10), 45)) / 100
        vf = f"crop=iw*(1-2*{pct}):ih*(1-2*{pct}):iw*{pct}:ih*{pct},fps=30,format=yuv420p"
    elif mode == "box":
        x = int(float(opts.get("offset_x") or 0)); y = int(float(opts.get("offset_y") or 0)); bw = int(float(opts.get("n1") or info["width"])); bh = int(float(opts.get("n2") or info["height"]))
        vf = f"crop={bw}:{bh}:{x}:{y},fps=30,format=yuv420p"
    else:
        vf = ratio_filter(opts.get("ratio", "9:16"))
    run(["ffmpeg", "-y", "-i", str(path), "-vf", vf, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)]); return [str(out)]

def op_smart_ratio(path, opts):
    info = probe(path); w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280)); dur = info["duration"] or 5
    speed = max(1.0, min(float(opts.get("motion_speed") or 5), 10.0))
    vf = f"scale={int(w*1.2)}:{int(h*1.2)}:force_original_aspect_ratio=increase,crop={w}:{h}:x='(in_w-out_w)*(0.5+0.5*sin(t*{speed/5}*0.5))':y='(in_h-out_h)/2',fps=30,format=yuv420p"
    out = OUT / f"{int(time.time())}_smartratio.mp4"
    run(["ffmpeg", "-y", "-i", str(path), "-vf", vf, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)]); return [str(out)]

def op_subtitle_remix(items, opts):
    srt = opts.get("srt_path") or ""
    if not srt or not Path(srt).exists(): raise ValueError("字幕卡点混剪请填写存在的SRT路径")
    cues = parse_subtitles(srt); rng = random.Random(int(opts.get("seed") or 20261203))
    pool = list(items)
    if opts.get("split_mode") == "random": rng.shuffle(pool)
    files = []
    for i, (s, e, txt) in enumerate(cues):
        it = pool[i % len(pool)]; info = probe(it["path"]); seg = max(0.3, e - s); start = rng.uniform(0, max(0, info["duration"] - seg)) if info["duration"] > seg else 0
        o = dict(opts); o["subtitle"] = txt
        out = TMP / f"sremix_{int(time.time()*1000)}_{i}.mp4"; export_segment(it["path"], start, min(info["duration"], start + seg), o, out); files.append(out)
    final = OUT / f"{int(time.time())}_subtitle_remix.mp4"; concat_files(files, final, opts); return [str(final)]

def _group_by_category(items):
    groups = {}
    for it in items: groups.setdefault(it.get("category") or Path(it["path"]).parent.name, []).append(it)
    return [groups[k] for k in sorted(groups)]

def op_storyboard(items, opts):
    groups = _group_by_category(items); rng = random.Random(int(opts.get("seed") or 20261203))
    if opts.get("split_mode") == "random": rng.shuffle(groups)
    files = []
    for gi, group in enumerate(groups):
        it = group[0]; info = probe(it["path"]); segs = it.get("segments") or [auto_segment(info, opts, rng)]
        out = TMP / f"story_{int(time.time()*1000)}_{gi}.mp4"; export_segment(it["path"], float(segs[0][0]), float(segs[0][1]), opts, out); files.append(out)
    final = OUT / f"{int(time.time())}_storyboard.mp4"; concat_files(files, final, opts); return [str(final)]

def op_folder_composite(items, opts):
    results = []
    for gi, group in enumerate(_group_by_category(items)):
        files = []
        for it in group:
            info = probe(it["path"]); out = TMP / f"fc_{int(time.time()*1000)}_{len(files)}.mp4"; export_segment(it["path"], 0, info["duration"], opts, out); files.append(out)
        final = OUT / f"{int(time.time())}_folder_{gi+1:02d}.mp4"; concat_files(files, final, opts); results.append(str(final))
    return results

def op_same_order(items, opts):
    groups = _group_by_category(items)
    if len(groups) < 2: raise ValueError("同次序合成需要至少2个子文件夹的素材")
    count = min(len(g) for g in groups); results = []
    for pos in range(count):
        files = []
        for g in groups:
            info = probe(g[pos]["path"]); out = TMP / f"so_{int(time.time()*1000)}_{pos}_{len(files)}.mp4"; export_segment(g[pos]["path"], 0, info["duration"], opts, out); files.append(out)
        final = OUT / f"{int(time.time())}_sameorder_{pos+1:02d}.mp4"; concat_files(files, final, opts); results.append(str(final))
    return results

def op_process(path, opts):
    info = probe(path); vf = []
    speed = max(0.25, min(float(opts.get("voice_speed") or 1), 4.0))
    if opts.get("split_mode") == "flip_h": vf.append("hflip")
    elif opts.get("split_mode") == "flip_v": vf.append("vflip")
    elif opts.get("split_mode") == "rotate90": vf.append("transpose=1")
    if opts.get("n1") not in (None, ""): vf.append(f"eq=brightness={max(-1,min(float(opts['n1']),1))}:contrast={max(0,min(float(opts.get('n2') or 1),2))}:saturation={max(0,min(float(opts.get('scale_pct') or 100)/100,3))}")
    if opts.get("denoise"): vf.append("hqdn3d")
    if opts.get("sharpen"): vf.append("unsharp=5:5:1.0:5:5:0.0")
    lut = opts.get("bg_path") or ""
    if lut and Path(lut).exists() and Path(lut).suffix.lower() == ".cube": vf.append(f"lut3d='{_esc(lut)}'")
    if speed != 1: vf.append(f"setpts=PTS/{speed}")
    vf.append("fps=30,format=yuv420p")
    af = f"atempo={min(2.0, max(0.5, speed))},aresample=48000" if speed != 1 else "aresample=48000"
    out = OUT / f"{int(time.time())}_process.mp4"
    bgm = opts.get("voice_dir") or ""
    if bgm and Path(bgm).is_file():
        run(["ffmpeg", "-y", "-i", str(path), "-stream_loop", "-1", "-i", str(bgm), "-filter_complex", f"[0:v]{','.join(vf)}[v];[0:a]{af},volume=0.7[a0];[1:a]aresample=48000,volume=0.3[a1];[a0][a1]amix=inputs=2:duration=first[a]", "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)])
    else:
        run(["ffmpeg", "-y", "-i", str(path), "-vf", ",".join(vf), "-af", af, "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)])
    return [str(out)]

def op_compress_target(path, opts):
    info = probe(path); mb = float(opts.get("n1") or 10); dur = info["duration"] or 1
    kbps = max(100, int(mb * 8 * 1024 / dur) - 128)
    o = dict(opts); o["clarity_mode"] = "fixed"; o["bitrate_kbps"] = kbps
    out = OUT / f"{int(time.time())}_compress_target.mp4"; export_segment(path, 0, dur, o, out); return [str(out)]

def op_live_slice(path, opts):
    srt = opts.get("srt_path") or ""
    if not srt or not Path(srt).exists():
        same = Path(path).with_suffix(".srt")
        if same.exists(): srt = str(same)
    if not srt or not Path(srt).exists(): raise ValueError("直播切片请填写存在的SRT路径")
    cues = parse_subtitles(srt); gap = float(opts.get("pad") or 0.5); min_len = float(opts.get("seconds") or 10); keyword = (opts.get("split_mode") or "").strip()
    segs = []
    for s, e, txt in cues:
        if segs and s - segs[-1][1] < gap: segs[-1] = (segs[-1][0], e, segs[-1][2] + txt)
        else: segs.append((s, e, txt))
    merged = []
    for seg in segs:
        if merged and merged[-1][1] - merged[-1][0] < min_len: merged[-1] = (merged[-1][0], seg[1], merged[-1][2] + seg[2])
        else: merged.append(seg)
    files = []
    for i, (s, e, txt) in enumerate(merged):
        if keyword and keyword in txt: continue
        out = OUT / f"{int(time.time())}_live_{i+1:03d}.mp4"; export_segment(path, s, e, opts, out); files.append(str(out))
    if not files: raise ValueError("没有符合条件的切片")
    return files

def op_loop(items, opts):
    target = float(opts.get("seconds") or 30); files = []; acc = 0.0; i = 0
    while acc < target and i < 200:
        it = items[i % len(items)]; info = probe(it["path"]); take = min(info["duration"], target - acc)
        out = TMP / f"loop_{int(time.time()*1000)}_{i}.mp4"; export_segment(it["path"], 0, take, opts, out); files.append(out); acc += take; i += 1
    final = OUT / f"{int(time.time())}_loop.mp4"; concat_files(files, final, opts); return [str(final)]

def op_keyword_insert(path, opts):
    srt = opts.get("srt_path") or ""
    if not srt or not Path(srt).exists():
        same = Path(path).with_suffix(".srt")
        if same.exists(): srt = str(same)
    insert = opts.get("bg_path") or opts.get("image_path") or ""; keyword = (opts.get("split_mode") or "").strip()
    if not srt or not Path(srt).exists(): raise ValueError("口播插入请填写存在的SRT路径")
    if not insert or not Path(insert).exists(): raise ValueError("口播插入请填写存在的插入素材路径")
    if not keyword: raise ValueError("口播插入请在模式框填写关键词")
    cues = parse_subtitles(srt); hits = [(s, e) for s, e, txt in cues if keyword in txt]
    if not hits: raise ValueError(f"SRT里没有关键词：{keyword}")
    info = probe(path); w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    enable = "+".join(f"between(t,{s:.2f},{e:.2f})" for s, e in hits)
    is_image = Path(insert).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp")
    cmd = ["ffmpeg", "-y", "-i", str(path)]
    if is_image: cmd += ["-loop", "1", "-i", str(insert)]
    else: cmd += ["-stream_loop", "-1", "-i", str(insert)]
    fc = f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30[bg];[1:v]scale={w//2}:{h//2}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2:enable='{enable}',fps=30,format=yuv420p[v]"
    out = OUT / f"{int(time.time())}_keyword_insert.mp4"
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "0:a:0", "-t", f"{info['duration']:.3f}", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)]
    run(cmd); return [str(out)]

def op_fix_rotation(path, opts):
    out = OUT / f"{int(time.time())}_fixed.mp4"
    run(["ffmpeg", "-y", "-i", str(path), "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,fps=30,format=yuv420p", "-c:v", "libx264", "-crf", "23", "-preset", "medium", "-c:a", "aac", str(out)]); return [str(out)]

def op_audio_process(path, opts):
    mode = opts.get("split_mode") or "volume"; fmt = (opts.get("format") or "mp3").lower().strip(".")
    if mode == "silence_remove": af = "silenceremove=start_periods=1:start_threshold=-40dB:stop_periods=-1:stop_threshold=-40dB,aresample=48000"
    elif mode == "denoise": af = "afftdn,aresample=48000"
    elif mode == "speed": af = f"atempo={max(0.5,min(float(opts.get('voice_speed') or 1),2.0))},aresample=48000"
    else: af = f"volume={max(0,min(float(opts.get('voice_volume') or 1),3))},aresample=48000"
    out = OUT / f"{int(time.time())}_audioprocess.{fmt}"
    run(["ffmpeg", "-y", "-i", str(path), "-vn", "-af", af, str(out)]); return [str(out)]

def op_audio_remix(opts):
    voices = voice_pool(opts)
    if not voices: raise ValueError("音频混剪请填写音频文件夹路径")
    target = float(opts.get("seconds") or 30); files = []; acc = 0.0; i = 0
    while acc < target and i < 100:
        v = voices[i % len(voices)]; d = probe(v)["duration"] or 3; take = min(d, target - acc)
        out = TMP / f"aremix_{int(time.time()*1000)}_{i}.mp3"; run(["ffmpeg", "-y", "-ss", "0", "-t", str(take), "-i", v, "-c:a", "libmp3lame", "-q:a", "2", str(out)]); files.append(out); acc += take; i += 1
    lst = TMP / f"aremix_{int(time.time()*1000)}.txt"; lst.write_text("".join(f"file '{Path(f).resolve()}'\n" for f in files), encoding="utf-8")
    final = OUT / f"{int(time.time())}_audio_remix.mp3"; run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-q:a", "2", str(final)]); return [str(final)]

def op_audio_clip(path, opts):
    s = float(opts.get("n2") or 0); e = float(opts.get("seconds") or 5)
    out = OUT / f"{int(time.time())}_audioclip.mp3"
    run(["ffmpeg", "-y", "-ss", str(s), "-t", str(max(0.1, e - s)), "-i", str(path), "-vn", "-c:a", "libmp3lame", "-q:a", "2", str(out)])
    files = [str(out)]
    same = Path(path).with_suffix(".srt")
    if same.exists():
        cues = [(max(0, a - s), b - s, t) for a, b, t in parse_subtitles(str(same)) if b > s and a < e]
        if cues:
            srt_out = OUT / f"{int(time.time())}_audioclip.srt"
            srt_out.write_text("\n\n".join(f"{i+1}\n{_fmt_ts(a)} --> {_fmt_ts(b)}\n{t}" for i, (a, b, t) in enumerate(cues)) + "\n", encoding="utf-8"); files.append(str(srt_out))
    return files

def op_text_splitmerge(opts):
    mode = opts.get("split_mode") or "split"
    if mode == "merge":
        folder = opts.get("voice_dir") or opts.get("image_path") or ""
        if not folder or not Path(folder).exists(): raise ValueError("文本合并请填写文本文件夹路径")
        texts = []
        for p in sorted(Path(folder).rglob("*.txt"), key=numeric_key): texts.append(p.read_text(encoding="utf-8", errors="ignore"))
        out = OUT / f"{int(time.time())}_merged.txt"; out.write_text("\n".join(texts), encoding="utf-8"); return [str(out)]
    text = (opts.get("subtitle") or "").strip()
    if not text: raise ValueError("文本拆分请在字幕文案框填写文本")
    parts = [p.strip() for p in re.split(r"\n+|(?<=[。！？；.!?;])", text) if p.strip()]
    base = OUT / f"textsplit_{int(time.time())}"; base.mkdir(parents=True, exist_ok=True); files = []
    for i, part in enumerate(parts):
        f = base / f"{i+1:03d}.txt"; f.write_text(part, encoding="utf-8"); files.append(str(f))
    return files

def op_fast_concat(items, opts):
    lst = TMP / f"fast_{int(time.time()*1000)}.txt"; lst.write_text("".join(f"file '{Path(it['path']).resolve()}'\n" for it in items), encoding="utf-8")
    out = OUT / f"{int(time.time())}_fast_concat.mp4"
    try:
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])
    except Exception:
        files = []
        for it in items:
            info = probe(it["path"]); f = TMP / f"fc2_{int(time.time()*1000)}.mp4"; export_segment(it["path"], 0, info["duration"], opts, f); files.append(f)
        concat_files(files, out, opts)
    return [str(out)]

def op_single_remix(path, opts):
    info = probe(path); rng = random.Random(int(opts.get("seed") or 20261203))
    ranges = _split_ranges(info["duration"], dict(opts, split_mode=opts.get("split_mode") or "random"), rng)
    if len(ranges) > 1:
        head, rest = ranges[0], ranges[1:]; rng.shuffle(rest); ranges = [head] + rest
    target = float(opts.get("seconds") or 0); files = []; acc = 0.0
    for i, (s, e) in enumerate(ranges):
        if target and acc >= target: break
        take_e = e if not target else min(e, s + (target - acc))
        out = TMP / f"single_{int(time.time()*1000)}_{i}.mp4"; export_segment(path, s, take_e, opts, out); files.append(out); acc += take_e - s
    final = OUT / f"{int(time.time())}_single_remix.mp4"; concat_files(files, final, opts); return [str(final)]

def op_mv(opts):
    audio = opts.get("voice_dir") or ""
    if not audio or not Path(audio).is_file(): raise ValueError("歌单MV请在配音文件夹框填写MP3文件路径（同名LRC放同一文件夹）")
    lrc = Path(audio).with_suffix(".lrc")
    if not lrc.exists(): raise ValueError("MP3同文件夹下没有同名LRC歌词文件")
    cues = []
    for line in lrc.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"\[(\d+):(\d+)[.:](\d+)\](.*)", line.strip())
        if m: cues.append((int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 100, m.group(4).strip()))
    if not cues: raise ValueError("LRC里没有可识别的歌词时间")
    dur = probe(audio)["duration"]
    srt = TMP / f"mv_{int(time.time()*1000)}.srt"
    lines = []
    for i, (s, txt) in enumerate(cues):
        e = cues[i + 1][0] if i + 1 < len(cues) else dur
        if txt: lines.append(f"{len(lines)+1}\n{_fmt_ts(s)} --> {_fmt_ts(e)}\n{txt}")
    srt.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
    image = opts.get("image_path") or opts.get("bg_path") or ""
    if image and Path(image).exists():
        base_files = op_image_video(image, dict(opts, seconds=dur, motion=opts.get("motion") or "zoom_in"))
        base = base_files[0]
    else:
        base = str(OUT / f"{int(time.time())}_mv_base.mp4")
        w, h = RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r=30:d={dur}", "-c:v", "libx264", "-pix_fmt", "yuv420p", base])
    with_audio = OUT / f"{int(time.time())}_mv_audio.mp4"
    run(["ffmpeg", "-y", "-i", base, "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0", "-t", f"{dur:.3f}", "-c:v", "copy", "-c:a", "aac", str(with_audio)])
    return op_subtitle_burn(str(with_audio), dict(opts, srt_path=str(srt)))

def op_asr_subtitle(path, opts):
    venv_py = Path.home() / "workspace/tools/whisper-venv/bin/python"
    if not venv_py.exists(): raise ValueError("本机没有本地语音识别环境（whisper-venv），无法离线提取字幕；唐易此功能走云端识别")
    script = TMP / f"asr_{int(time.time()*1000)}.py"
    script.write_text("import sys\nfrom faster_whisper import WhisperModel\nm=WhisperModel('tiny', device='cpu', compute_type='int8')\nsegs,_=m.transcribe(sys.argv[1])\ndef ts(x):\n ms=int(round(x*1000)); h,ms=divmod(ms,3600000); mi,ms=divmod(ms,60000); s,ms=divmod(ms,1000); return f'{h:02d}:{mi:02d}:{s:02d},{ms:03d}'\nwith open(sys.argv[2],'w',encoding='utf-8') as f:\n for i,s in enumerate(segs): f.write(f'{i+1}\\n{ts(s.start)} --> {ts(s.end)}\\n{s.text.strip()}\\n\\n')\n", encoding="utf-8")
    srt = OUT / f"{int(time.time())}_asr.srt"
    run([str(venv_py), str(script), str(path), str(srt)])
    files = [str(srt)]
    if opts.get("split_mode") == "burn": files += op_subtitle_burn(path, dict(opts, srt_path=str(srt)))
    return files


def op_subtitle_shift(opts):
    src = opts.get("srt_path") or ""
    if not src or not Path(src).exists(): raise ValueError("请填写存在的字幕路径（SRT/VTT）")
    shift = float(opts.get("seconds") or 0)
    cues = parse_subtitles(src)
    out = OUT / f"{int(time.time())}_shifted.srt"
    out.write_text("\n\n".join(f"{i+1}\n{_fmt_ts(max(0, a+shift))} --> {_fmt_ts(max(0, b+shift))}\n{t}" for i, (a, b, t) in enumerate(cues)) + "\n", encoding="utf-8")
    return [str(out)]

def op_add_audio(path, opts):
    audio = opts.get("voice_dir") or opts.get("image_path") or ""
    if not audio or not Path(audio).is_file(): raise ValueError("单素材加音频请在配音文件夹框填写音频文件路径")
    out = OUT / f"{int(time.time())}_add_audio.mp4"
    run(["ffmpeg", "-y", "-i", str(path), "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-shortest", str(out)])
    return [str(out)]

def op_inventory(items, opts):
    files = []
    for i, it in enumerate(items):
        info = probe(it["path"]); out = TMP / f"inv_{int(time.time()*1000)}_{i}.mp4"; export_segment(it["path"], 0, info["duration"], opts, out); files.append(out)
    final = OUT / f"{int(time.time())}_inventory.mp4"; concat_files(files, final, opts); return [str(final)]

def do_op(payload):
    opts = payload.get("options", {}); op = opts.get("op") or ""; items = payload.get("items", [])
    if op == "image_to_video": return op_image_video(opts.get("image_path") or "", opts)
    if op == "long_image": return op_long_image(opts.get("image_path") or "", opts)
    if op == "text_video": return op_text_video(opts)
    if op == "subtitle_convert": return op_subtitle_convert(opts)
    if op == "image_convert": return op_image_convert(opts.get("image_path") or "", opts)
    if op == "image_ratio": return op_image_ratio(opts.get("image_path") or "", opts)
    if op == "image_crop": return op_image_crop(opts.get("image_path") or "", opts)
    if op == "image_text": return op_image_text(opts.get("image_path") or "", opts)
    if op == "text_splitmerge": return op_text_splitmerge(opts)
    if op == "audio_remix": return op_audio_remix(opts)
    if op == "mv": return op_mv(opts)
    if op == "subtitle_shift": return op_subtitle_shift(opts)
    if not items: raise ValueError("没有素材")
    if op == "classify": return op_classify(items, opts)
    if op == "distribute": return op_distribute(items, opts)
    if op == "grid_image": return op_grid_image(items, opts)
    if op == "subtitle_remix": return op_subtitle_remix(items, opts)
    if op == "storyboard": return op_storyboard(items, opts)
    if op == "folder_composite": return op_folder_composite(items, opts)
    if op == "same_order": return op_same_order(items, opts)
    if op == "loop": return op_loop(items, opts)
    if op == "fast_concat": return op_fast_concat(items, opts)
    if op == "inventory": return op_inventory(items, opts)
    path = items[0]["path"]
    if op == "extract_audio": return op_extract_audio(path, opts)
    if op == "extract_frames": return op_extract_frames(path, opts)
    if op == "convert": return op_convert(path, opts)
    if op == "scene_split": return op_scene_split(path, opts)
    if op == "silence_split": return op_silence_split(path, opts)
    if op == "fixed_slice": return op_fixed_slice(path, opts)
    if op == "subtitle_burn": return op_subtitle_burn(path, opts)
    if op == "subtitle_slice": return op_subtitle_slice(path, opts)
    if op == "audio_normalize": return op_audio_normalize(path, opts)
    if op == "chromakey": return op_chromakey(path, opts)
    if op == "text_subtitle": return op_text_subtitle(path, opts)
    if op == "voice_assign": return op_voice_assign(path, opts)
    if op == "video_split": return op_video_split(path, opts)
    if op == "audio_split": return op_audio_split(path, opts)
    if op == "video_crop": return op_video_crop(path, opts)
    if op == "smart_ratio": return op_smart_ratio(path, opts)
    if op == "process": return op_process(path, opts)
    if op == "compress_target": return op_compress_target(path, opts)
    if op == "live_slice": return op_live_slice(path, opts)
    if op == "keyword_insert": return op_keyword_insert(path, opts)
    if op == "fix_rotation": return op_fix_rotation(path, opts)
    if op == "audio_process": return op_audio_process(path, opts)
    if op == "audio_clip": return op_audio_clip(path, opts)
    if op == "single_remix": return op_single_remix(path, opts)
    if op == "asr_subtitle": return op_asr_subtitle(path, opts)
    if op == "add_audio": return op_add_audio(path, opts)
    if op == "mute_video":
        o = dict(opts); o["mute"] = True; out = OUT / f"{int(time.time())}_mute.mp4"; export_segment(path, 0, probe(path)["duration"], o, out); return [str(out)]
    if op == "compress":
        o = dict(opts); o["quality"] = "small"; return [str(export_segment(path, 0, probe(path)["duration"], o, OUT / f"{int(time.time())}_compress.mp4"))]
    raise ValueError(f"未实现的操作：{op}")

def do_export(payload):
    opts = payload.get("options", {}); mode = opts.get("mode", "split"); items = prepare_items(payload.get("items", []), opts)
    if not items: raise ValueError("没有素材")
    stamp = int(time.time()); results = []
    if mode == "batch_mix": return batch_mix(items, opts)
    if mode == "grid":
        return [str(export_grid(items, opts))]
    seg_files = []; voices = voice_pool(opts); vcount = 0
    for idx, it in enumerate(items):
        info = probe(it["path"]); segs = it.get("segments") or [[0, info["duration"]]]
        for j, seg in enumerate(segs):
            s, e = float(seg[0]), float(seg[1] or info["duration"])
            o = dict(opts)
            if voices: o["voice_file"] = voices[vcount % len(voices)]; vcount += 1
            out = OUT / f"{stamp}_{idx+1:02d}_{j+1:02d}_{Path(it['path']).stem[:24]}.mp4"
            export_segment(it["path"], s, e, o, out); seg_files.append(out)
            if mode == "split": results.append(str(out))
    if mode == "concat":
        loop = max(1, int(opts.get("loop") or 1)); files = seg_files * loop
        out = OUT / f"{stamp}_concat.mp4"; concat_files(files, out, opts); return [str(out)]
    return results

HTML = r"""<!doctype html><meta charset=utf-8><title>AI可视化批量剪辑</title>
<style>body{font-family:system-ui;background:#111;color:#eee;margin:0}header{padding:14px 18px;background:#1b1b1b;display:flex;gap:10px;flex-wrap:wrap}input,select,textarea,button{padding:8px;border-radius:6px;border:1px solid #444;background:#222;color:#eee}button{background:#2563eb;border:0;cursor:pointer}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:14px;padding:14px}.card{background:#1d1d1d;border:1px solid #333;border-radius:10px;padding:10px}video{width:100%;height:220px;background:#000}.thumbs{display:grid;grid-template-columns:repeat(8,1fr);gap:3px;margin:8px 0}.thumbs img{width:100%;height:42px;object-fit:cover;cursor:pointer;border:2px solid transparent}.thumbs img.sel{border-color:#3b82f6}.chip{display:inline-block;background:#333;padding:3px 7px;border-radius:999px;margin:2px}.small{color:#aaa;font-size:12px}</style>
<header><input id=folder size=52 placeholder="素材文件夹路径"><button onclick=scan()>批量导入</button><select id=mode><option value=split>批量分割导出</option><option value=concat>片段拼接成片</option><option value=batch_mix>批量混剪</option><option value=grid>多屏拼接</option></select><select id=duration_mode><option value=manual>手动时长</option><option value=random>随机时长抽取</option><option value=percent>百分比抽取</option><option value=fixed>固定时长抽取</option></select><label>时长下限<input id=dur_min type=number value=1.5 step=.1 style=width:55px></label><label>上限<input id=dur_max type=number value=2 step=.1 style=width:55px></label><label>百分比<input id=percent type=number value=30 style=width:55px></label><select id=start_strategy><option value=random>随机起点</option><option value=zero>从0秒裁剪</option><option value=front>前部分随机</option></select><label>成片数<input id=output_count type=number value=3 style=width:50px></label><label>每条片段<input id=segments_per_output type=number value=3 style=width:50px></label><label><input id=unordered type=checkbox>无序</label><select id=ratio><option>9:16</option><option>16:9</option><option>1:1</option><option>4:5</option><option>original</option></select><select id=quality><option value=standard>标准质量</option><option value=high>高保真</option><option value=fast>最快编码</option><option value=small>体积优先</option></select><input id=subtitle placeholder="字幕文案"><label>末帧停留<input id=freeze type=number value=0 step=.5 style=width:60px></label><label>淡入淡出<input id=fade type=number value=0 step=.1 style=width:60px></label><label>循环<input id=loop type=number value=1 style=width:50px></label><select id=fill><option value=crop>裁切填充</option><option value=pad>黑边填充</option><option value=color>纯色填充</option><option value=blur>模糊背景填充</option><option value=image>图片背景填充</option><option value=video>视频背景填充</option></select><label>填充色<input id=fill_color value="#000000" style=width:75px></label><input id=bg_path placeholder="背景图/绿幕背景路径" size=22><select id=clarity_mode><option value=dynamic>动态码率</option><option value=fixed>固定码率</option></select><label>CRF<input id=crf type=number value=23 style=width:50px></label><label>码率kb/s<input id=bitrate_kbps type=number value=4000 style=width:70px></label><label>分屏列数<input id=grid_cols type=number value=0 style=width:50px></label><button onclick=exp()>开始批量导出</button><select id=op><option value=extract_audio>提取音频</option><option value=extract_frames>提取图片帧</option><option value=convert>格式转换</option><option value=scene_split>镜头拆分</option><option value=silence_split>语气停顿分割</option><option value=fixed_slice>固定时长切片</option><option value=subtitle_burn>SRT字幕烧录</option><option value=subtitle_slice>字幕卡点切片</option><option value=subtitle_convert>字幕格式互转</option><option value=audio_normalize>音频响度统一</option><option value=compress>素材压缩</option><option value=image_to_video>图片转视频</option><option value=long_image>长图转视频</option><option value=text_video>滚动文字视频</option><option value=chromakey>绿幕抠像</option><option value=text_subtitle>文案生成字幕(估时)</option><option value=voice_assign>随机配音</option><option value=video_split>视频分割(多模式)</option><option value=audio_split>音频分割</option><option value=mute_video>提取无声视频</option><option value=classify>横竖屏分类</option><option value=distribute>文件分类分配</option><option value=image_convert>图片格式转换</option><option value=image_ratio>图片转比例</option><option value=image_crop>图片裁剪</option><option value=image_text>图片加文字</option><option value=grid_image>图片宫格图</option><option value=video_crop>视频裁剪</option><option value=smart_ratio>智能转比例</option><option value=subtitle_remix>字幕卡点混剪</option><option value=storyboard>分镜组合</option><option value=folder_composite>每文件夹合成</option><option value=same_order>同次序合成</option><option value=process>多功能处理</option><option value=compress_target>按大小压缩</option><option value=live_slice>直播切片</option><option value=loop>循环合成</option><option value=keyword_insert>口播关键词插入</option><option value=fix_rotation>画面校正</option><option value=audio_process>音频处理</option><option value=audio_remix>音频混剪合成</option><option value=audio_clip>取音频片段</option><option value=text_splitmerge>文本拆分合并</option><option value=fast_concat>快速合成</option><option value=single_remix>单视频混剪</option><option value=mv>歌单MV</option><option value=asr_subtitle>语音识别提字幕</option><option value=subtitle_shift>字幕时间偏移</option><option value=add_audio>单素材加音频</option><option value=inventory>盘点合成</option></select><input id=split_mode placeholder="模式/关键词" size=16><label>参数1<input id=n1 type=number value=3 style=width:55px></label><label>参数2<input id=n2 type=number value=0 style=width:55px></label><label>画中画%<input id=pip_pct type=number value=100 style=width:55px></label><label><input id=mute type=checkbox>去声音</label><label><input id=denoise type=checkbox>降噪</label><label><input id=sharpen type=checkbox>锐化</label><input id=op_path placeholder="图片/SRT路径"><input id=op_format placeholder="格式mp4/vtt/ass" style=width:110px><label>秒数<input id=op_seconds type=number value=5 style=width:50px></label><label>字幕切片留白<input id=op_pad type=number value=0.2 step=.1 style=width:55px></label><select id=motion><option value=static>图片静止</option><option value=zoom_in>逐渐放大</option><option value=zoom_out>逐渐缩小</option><option value=fast_zoom_in>中心快速放大</option><option value=fast_zoom_out>中心快速缩小</option><option value=pan_lr>左到右移动</option><option value=pan_rl>右到左移动</option><option value=pan_tb>上到下移动</option><option value=pan_bt>下到上移动</option><option value=pan_dr>右下移动</option><option value=pan_dl>左下移动</option><option value=pan_ur>右上移动</option><option value=pan_ul>左上移动</option><option value=shake_lr>左右抖动</option><option value=shake_ud>上下抖动</option><option value=heartbeat>心跳</option><option value=vibration>震动</option><option value=random>随机效果</option></select><select id=fit><option value=crop>裁切适配</option><option value=stretch>拉伸适配</option><option value=original>原比例适配</option></select><label>运镜速度1-10<input id=motion_speed type=number value=5 min=1 max=10 style=width:50px></label><label><input id=dur_random type=checkbox>随机时长</label><label>抠像色<input id=key_color value="#00FF00" style=width:75px></label><label>取色X<input id=sample_x type=number style=width:50px></label><label>Y<input id=sample_y type=number style=width:50px></label><label>取色秒<input id=sample_t type=number value=0.1 step=.1 style=width:55px></label><label>抠像程度<input id=similarity type=number value=0.13 step=.01 style=width:55px></label><label>混合<input id=blend type=number value=0.1 step=.01 style=width:55px></label><label>不透明度<input id=opacity type=number value=1 step=.01 style=width:55px></label><label>缩放%<input id=scale_pct type=number value=100 style=width:55px></label><select id=anchor><option value=center>居中放置</option><option value=topleft>左上放置</option></select><label>偏移X<input id=offset_x type=number value=0 style=width:50px></label><label>Y<input id=offset_y type=number value=0 style=width:50px></label><input id=voice_dir placeholder="配音文件夹路径" size=20><select id=voice_mode><option value=replace>配音替换原声</option><option value=mix>配音混原声</option></select><select id=voice_rule><option value=random>配音随机不重复</option><option value=sequential>配音顺序使用</option></select><label>语速<input id=voice_speed type=number value=1 step=.1 style=width:50px></label><label>音调半音<input id=voice_pitch type=number value=0 step=1 style=width:55px></label><label>音量<input id=voice_volume type=number value=1 step=.1 style=width:50px></label><button onclick=runop()>执行模块</button><span id=msg></span></header>
<div class=small style=padding:8px 18px>操作：点缩略图设起点，Shift+点设终点，再点“添加片段”。不添加片段时默认整段导出。</div><main id=list class=grid></main>
<script>
let items=[]; const $=id=>document.getElementById(id);
async function scan(){let r=await fetch('/api/scan?folder='+encodeURIComponent($('folder').value));let j=await r.json(); if(j.error){$('msg').textContent=j.error;return} items=j.items.map(x=>({...x,segments:[],start:0,end:x.duration||0})); render();}
function fmt(s){return (+s).toFixed(1)+'s'}
function render(){$('list').innerHTML=items.map((x,i)=>`<section class=card><b>${x.name}</b><div class=small>${fmt(x.duration)} · ${x.width}x${x.height} · ${x.fps}fps</div><video controls src="/file?path=${encodeURIComponent(x.path)}"></video><div class=thumbs>${Array.from({length:16},(_,k)=>{let t=x.duration*k/15;return `<img title="${fmt(t)}" src="/thumb?path=${encodeURIComponent(x.path)}&t=${t}" onclick="pick(${i},${t},event)">`}).join('')}</div><div>起点 <input type=number step=.1 value=${x.start} onchange="items[${i}].start=+this.value"> 终点 <input type=number step=.1 value=${x.end} onchange="items[${i}].end=+this.value"> <button onclick="add(${i})">添加片段</button> <button onclick="items[${i}].segments=[];render()">清空</button></div><div>${x.segments.map(s=>`<span class=chip>${fmt(s[0])}-${fmt(s[1])}</span>`).join('')}</div></section>`).join('')}
function pick(i,t,e){if(e.shiftKey)items[i].end=t;else items[i].start=t;render()}
function add(i){items[i].segments.push([items[i].start,items[i].end]);render()}
async function exp(){$('msg').textContent='导出中...';let payload={items:items.map(x=>({path:x.path,segments:x.segments})),options:{mode:$('mode').value,ratio:$('ratio').value,quality:$('quality').value,subtitle:$('subtitle').value,freeze:+$('freeze').value,fade:+$('fade').value,loop:+$('loop').value,duration_mode:$('duration_mode').value,dur_min:+$('dur_min').value,dur_max:+$('dur_max').value,percent:+$('percent').value,start_strategy:$('start_strategy').value,output_count:+$('output_count').value,segments_per_output:+$('segments_per_output').value,unordered:$('unordered').checked,fill:$('fill').value,fill_color:$('fill_color').value,pip_pct:+$('pip_pct').value,mute:$('mute').checked,bg_path:$('bg_path').value,voice_dir:$('voice_dir').value,voice_mode:$('voice_mode').value,voice_rule:$('voice_rule').value,voice_speed:+$('voice_speed').value,voice_pitch:+$('voice_pitch').value,voice_volume:+$('voice_volume').value,clarity_mode:$('clarity_mode').value,crf:+$('crf').value,bitrate_kbps:+$('bitrate_kbps').value,grid_cols:+$('grid_cols').value}};let r=await fetch('/api/export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});let j=await r.json();$('msg').innerHTML=j.error?j.error:j.files.map(f=>`<a href="/file?path=${encodeURIComponent(f)}" download>${f.split('/').pop()}</a>`).join(' ')}
async function runop(){$('msg').textContent='模块执行中...';let op=$('op').value;let payload={items:items.map(x=>({path:x.path,segments:x.segments})),options:{op:op,ratio:$('ratio').value,quality:$('quality').value,subtitle:$('subtitle').value,image_path:$('op_path').value,srt_path:$('op_path').value,bg_path:$('bg_path').value||$('op_path').value,format:$('op_format').value||'mp4',seconds:+$('op_seconds').value,pad:+$('op_pad').value,motion:$('motion').value,fit:$('fit').value,motion_speed:+$('motion_speed').value,dur_random:$('dur_random').checked,dur_min:+$('dur_min').value,dur_max:+$('dur_max').value,key_color:$('key_color').value,sample_x:$('sample_x').value,sample_y:$('sample_y').value,sample_t:+$('sample_t').value,similarity:+$('similarity').value,blend:+$('blend').value,opacity:+$('opacity').value,scale_pct:+$('scale_pct').value,anchor:$('anchor').value,offset_x:+$('offset_x').value,offset_y:+$('offset_y').value,voice_dir:$('voice_dir').value,voice_mode:$('voice_mode').value,voice_rule:$('voice_rule').value,voice_speed:+$('voice_speed').value,voice_pitch:+$('voice_pitch').value,voice_volume:+$('voice_volume').value,fill:$('fill').value,fill_color:$('fill_color').value,split_mode:$('split_mode').value,n1:+$('n1').value,n2:+$('n2').value,pip_pct:+$('pip_pct').value,mute:$('mute').checked,denoise:$('denoise').checked,sharpen:$('sharpen').checked}};let r=await fetch('/api/op',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});let j=await r.json();$('msg').innerHTML=j.error?j.error:j.files.map(f=>`<a href="/file?path=${encodeURIComponent(f)}" download>${f.split('/').pop()}</a>`).join(' ')}
</script>"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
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
            elif u.path == "/thumb": self.send_file(thumb(q["path"][0], float(q.get("t", [0])[0])), "image/jpeg")
            elif u.path == "/file": self.send_file(q["path"][0], "video/mp4")
            else: self.send_error(404)
        except Exception as e: self.send_json({"error": str(e)}, 500)
    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0); payload = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/export": self.send_json({"files": do_export(payload)})
            elif self.path == "/api/op": self.send_json({"files": do_op(payload)})
            else: self.send_error(404)
        except Exception as e: self.send_json({"error": str(e)}, 500)

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"AI可视化批量剪辑：http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
