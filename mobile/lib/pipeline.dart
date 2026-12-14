// 手机端混剪流水线：探测 -> 抽音频 -> 静音图 -> 转写(whisper tiny 端侧)
// -> 整句入池 -> 组装 -> 逐段渲染(1080x1920/30fps/字幕/呼吸间隙) -> 拼接。
// 转写不可用时降级为静音切句组装，并在结果里明说 degraded=true。
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:ffmpeg_kit_flutter_new/ffmpeg_kit.dart';
import 'package:ffmpeg_kit_flutter_new/ffprobe_kit.dart';
import 'package:ffmpeg_kit_flutter_new/return_code.dart';
import 'package:path_provider/path_provider.dart';
import 'package:whisper_ggml/whisper_ggml.dart';

import 'core_logic.dart';

class MaterialInfo {
  final String path;
  final String name;
  double duration = 0;
  int width = 0, height = 0;
  MaterialInfo(this.path, this.name);
}

class MixProgress {
  final String stage;
  final double fraction; // 0..1
  MixProgress(this.stage, this.fraction);
}

class MixResult {
  final List<String> outputs;
  final bool degraded; // true=无转写降级组装
  final List<String> notes;
  MixResult(this.outputs, this.degraded, this.notes);
}

Future<MaterialInfo> probeMaterial(String path, String name) async {
  final info = MaterialInfo(path, name);
  final session = await FFprobeKit.getMediaInformation(path);
  final mi = session.getMediaInformation();
  if (mi != null) {
    info.duration = double.tryParse(mi.getDuration() ?? '') ?? 0;
    for (final s in mi.getStreams()) {
      final w = s.getWidth(), h = s.getHeight();
      if (w != null && h != null && w > 0) {
        info.width = w;
        info.height = h;
        break;
      }
    }
  }
  return info;
}

Future<bool> _runFfmpeg(String cmd) async {
  final session = await FFmpegKit.execute(cmd);
  final rc = await session.getReturnCode();
  return ReturnCode.isSuccess(rc);
}

String _q(String p) => "'${p.replaceAll("'", "'\\''")}'";

/// 静音图：10ms 窗 RMS，自适应阈值（移植 core2._silence_map）。
/// 输入 16kHz 16bit 单声道 WAV 文件字节。
List<(double, double)> silenceMap(Uint8List wav) {
  // 跳过 WAV 头找 data 块
  var offset = 44;
  for (var i = 12; i + 8 < wav.length; i++) {
    if (wav[i] == 0x64 && wav[i + 1] == 0x61 && wav[i + 2] == 0x74 && wav[i + 3] == 0x61) {
      offset = i + 8;
      break;
    }
  }
  final bd = ByteData.sublistView(wav);
  final nSamples = (wav.length - offset) ~/ 2;
  const sr = 16000, win = sr ~/ 100;
  final rms = <double>[];
  for (var i = 0; i + win <= nSamples; i += win) {
    var sum = 0.0;
    for (var j = 0; j < win; j++) {
      final v = bd.getInt16(offset + (i + j) * 2, Endian.little) / 32768.0;
      sum += v * v;
    }
    rms.add(sqrt(sum / win));
  }
  if (rms.isEmpty) return [];
  final sorted = [...rms]..sort();
  final floor = sorted[(sorted.length * 0.2).floor()];
  final thr = max(0.004, floor * 2.2);
  final ivs = <(double, double)>[];
  int? start;
  for (var i = 0; i < rms.length; i++) {
    if (rms[i] < thr && start == null) {
      start = i;
    } else if (rms[i] >= thr && start != null) {
      if (i - start >= 8) ivs.add((start * 0.01, i * 0.01));
      start = null;
    }
  }
  if (start != null && rms.length - start >= 8) {
    ivs.add((start * 0.01, rms.length * 0.01));
  }
  return ivs;
}

(double, String) snapStart(double t, List<(double, double)> ivs) {
  (double, double)? best;
  for (final iv in ivs) {
    if (iv.$2 <= t + 0.08 && t - iv.$2 <= 0.9) best = iv;
  }
  if (best != null) return (max(0.0, max(best.$1, best.$2 - 0.08)), 'silence');
  return (max(0.0, t - 0.12), 'token');
}

(double, String) snapEnd(
    double t, List<(double, double)> ivs, double dur, double? nextStart) {
  var cap = dur;
  if (nextStart != null) cap = min(cap, nextStart - 0.05);
  for (final iv in ivs) {
    if (iv.$1 >= t - 0.15 && iv.$1 - t <= 0.9) {
      return (min(cap, iv.$1 + min(0.20, max(0.08, (iv.$2 - iv.$1) / 2))), 'silence');
    }
  }
  return (min(cap, t + 0.18), 'token');
}

String? findCjkFont() {
  const candidates = [
    '/system/fonts/NotoSansCJK-Regular.ttc',
    '/system/fonts/NotoSansSC-Regular.otf',
    '/system/fonts/DroidSansFallback.ttf',
    '/System/Library/Fonts/PingFang.ttc',
    '/System/Library/Fonts/STHeiti Light.ttc',
  ];
  for (final c in candidates) {
    if (File(c).existsSync()) return c;
  }
  return null;
}

class MixPipeline {
  final _whisper = WhisperController();
  bool _modelReady = false;
  String? lastDegradeReason;

  Future<bool> ensureModel(void Function(String) log) async {
    if (_modelReady) return true;
    try {
      log('下载语音模型 tiny（约75MB，仅首次）…');
      await _whisper.downloadModel(WhisperModel.tiny);
      _modelReady = true;
      return true;
    } catch (e) {
      lastDegradeReason = '语音模型下载失败：$e';
      return false;
    }
  }

  /// 为一条素材建句池。转写失败返回降级池（静音切句、无文本）。
  Future<(List<Unit>, bool)> buildPoolFor(
      MaterialInfo m, Directory work, void Function(String) log) async {
    final wav = '${work.path}/audio_${m.name.hashCode.abs()}.wav';
    final ok = await _runFfmpeg(
        '-y -v error -i ${_q(m.path)} -vn -ac 1 -ar 16000 -c:a pcm_s16le ${_q(wav)}');
    if (!ok || !File(wav).existsSync()) {
      throw Exception('素材 ${m.name} 抽音频失败，文件可能损坏或无音轨');
    }
    final ivs = silenceMap(await File(wav).readAsBytes());
    final dur = m.duration;

    if (await ensureModel(log)) {
      try {
        log('转写 ${m.name}…');
        final result = await _whisper.transcribe(
          model: WhisperModel.tiny,
          audioPath: wav,
          lang: 'zh',
          withSegments: true,
          keepModelLoaded: true,
        );
        final segs = result?.transcription.segments ?? [];
        final units = <Unit>[];
        for (var i = 0; i < segs.length; i++) {
          final seg = segs[i];
          final text = norm(seg.text.trim());
          if (clean(text).length < 4) continue;
          // 长段按句号拆，时间按字数比例分
          final parts = text
              .split(RegExp(r'(?<=[。！？；;])'))
              .where((p) => clean(p).length >= 4)
              .toList();
          final segStart = seg.fromTs.inMilliseconds / 1000.0;
          final segEnd = seg.toTs.inMilliseconds / 1000.0;
          final totalChars = parts.fold(0, (a, p) => a + p.length);
          var cursor = segStart;
          for (final part in parts) {
            final share = totalChars == 0
                ? (segEnd - segStart)
                : (segEnd - segStart) * part.length / totalChars;
            final rawEnd = cursor + share;
            final nextStart =
                i + 1 < segs.length ? segs[i + 1].fromTs.inMilliseconds / 1000.0 : null;
            final (st, b1) = snapStart(cursor, ivs);
            final (en, b2) = snapEnd(rawEnd, ivs, dur, nextStart);
            if (en - st >= 0.6 && sentenceComplete(part)) {
              units.add(Unit(m.path, st, en, part,
                  (b1 == 'silence' && b2 == 'silence') ? 'silence' : 'token'));
            }
            cursor = rawEnd;
          }
        }
        if (units.isNotEmpty) return (units, false);
        lastDegradeReason = '素材 ${m.name} 转写无可用整句';
      } catch (e) {
        lastDegradeReason = '转写失败：$e';
      }
    }
    // 降级：静音间语音段切句，无文本，组装时按卖点段处理
    log('降级模式：${lastDegradeReason ?? "无转写"}，改用静音切句组装');
    final units = <Unit>[];
    var cursor = 0.0;
    final spans = <(double, double)>[];
    for (final iv in ivs) {
      if (iv.$1 - cursor >= 0.8) spans.add((cursor, iv.$1));
      cursor = max(cursor, iv.$2);
    }
    if (dur - cursor >= 0.8) spans.add((cursor, dur));
    for (final sp in spans) {
      var s = sp.$1;
      while (sp.$2 - s > 3.4) {
        units.add(Unit(m.path, s, s + 2.8, '', 'degrade'));
        s += 2.8;
      }
      if (sp.$2 - s >= 0.8) units.add(Unit(m.path, s, sp.$2, '', 'degrade'));
    }
    return (units, true);
  }

  Future<String> renderOne(
    List<Unit> seq,
    Directory work,
    int index,
    void Function(double) onFrac,
  ) async {
    const w = 1080, h = 1920, gap = 0.18;
    final font = findCjkFont();
    final segDir = Directory('${work.path}/segs_$index');
    await segDir.create(recursive: true);
    final segFiles = <String>[];
    for (var k = 0; k < seq.length; k++) {
      final u = seq[k];
      final dur = max(0.2, u.dur);
      final g = k < seq.length - 1 ? gap : 0.0;
      final segDur = dur + g;
      var vf = 'scale=$w:$h:force_original_aspect_ratio=increase,crop=$w:$h';
      const sticker = {
        'hook': '注意看', 'evidence': '实测', 'price': '划算',
        'cta': '别错过', 'pain': '痛点'
      };
      if (font != null && sticker.containsKey(u.slot)) {
        final tf = File('${segDir.path}/stk_$k.txt');
        await tf.writeAsString(sticker[u.slot]!);
        vf += ",drawtext=fontfile='${font.replaceAll(':', '\\:')}':"
            "textfile='${tf.path.replaceAll(':', '\\:')}':"
            'fontsize=48:fontcolor=white:borderw=2:bordercolor=black@0.6:'
            'box=1:boxcolor=0xE63B2E@0.85:boxborderw=10:x=18:y=18';
      }
      if (font != null && u.text.isNotEmpty) {
        final chunks = subtitleChunks(u.text, dur);
        for (var ci = 0; ci < chunks.length; ci++) {
          final (part, cs, ce) = chunks[ci];
          final tf = File('${segDir.path}/sub_${k}_$ci.txt');
          await tf.writeAsString(part);
          vf += ",drawtext=fontfile='${font.replaceAll(':', '\\:')}':"
              "textfile='${tf.path.replaceAll(':', '\\:')}':"
              'fontsize=56:fontcolor=white:borderw=3:bordercolor=black@0.85:'
              'x=(w-text_w)/2:y=h-text_h-192:'
              "enable='between(t\\,${cs.toStringAsFixed(2)}\\,${ce.toStringAsFixed(2)})'";
        }
      }
      vf += ',fps=30,setsar=1,format=yuv420p,'
          'tpad=stop_mode=clone:stop_duration=${(g + 0.3).toStringAsFixed(2)},'
          'trim=end=${segDur.toStringAsFixed(3)},setpts=PTS-STARTPTS';
      final af = 'aresample=48000,'
          'afade=t=in:d=0.02,afade=t=out:st=${max(0.0, dur - 0.03).toStringAsFixed(3)}:d=0.03,'
          'apad=whole_dur=${segDur.toStringAsFixed(3)},'
          'atrim=end=${segDur.toStringAsFixed(3)},asetpts=PTS-STARTPTS';
      final seg = '${segDir.path}/seg_${k.toString().padLeft(3, '0')}.mkv';
      // 输入只读本段 dur，间隙由 apad/tpad 补（桌面 v5.74 残字修复口径）
      final ok = await _runFfmpeg(
          '-y -v error -ss ${u.start.toStringAsFixed(3)} -i ${_q(u.src)} '
          '-t ${dur.toStringAsFixed(3)} -vf "$vf" -af "$af" '
          '-c:v libx264 -profile:v high -preset veryfast -crf 23 '
          '-pix_fmt yuv420p -r 30 -c:a pcm_s16le -ar 48000 -ac 2 '
          '-t ${segDur.toStringAsFixed(3)} ${_q(seg)}');
      if (!ok) throw Exception('第 ${k + 1} 段渲染失败');
      segFiles.add(seg);
      onFrac((k + 1) / seq.length);
    }
    final listFile = File('${segDir.path}/list.txt');
    await listFile.writeAsString(
        segFiles.map((f) => "file '${f.replaceAll("'", "'\\''")}'").join('\n'));
    final out = '${work.path}/mix_${index + 1}.mp4';
    final ok = await _runFfmpeg(
        '-y -v error -f concat -safe 0 -i ${_q(listFile.path)} '
        '-c:v libx264 -profile:v high -preset veryfast -crf 23 -pix_fmt yuv420p -r 30 '
        '-c:a aac -b:a 160k -ar 48000 -ac 2 -movflags +faststart ${_q(out)}');
    if (!ok) throw Exception('拼接导出失败');
    return out;
  }

  Future<MixResult> run(
    List<MaterialInfo> materials,
    AssembleOpts opts,
    int count,
    void Function(MixProgress) progress,
  ) async {
    final tmp = await getTemporaryDirectory();
    final work = Directory(
        '${tmp.path}/hunjian_${DateTime.now().millisecondsSinceEpoch}');
    await work.create(recursive: true);
    final pool = <Unit>[];
    var degraded = false;
    for (var i = 0; i < materials.length; i++) {
      progress(MixProgress('分析素材 ${i + 1}/${materials.length}：${materials[i].name}',
          0.05 + 0.35 * i / materials.length));
      final (units, deg) = await buildPoolFor(
          materials[i], work, (s) => progress(MixProgress(s, 0.1)));
      pool.addAll(units);
      degraded = degraded || deg;
    }
    if (pool.length < 3) {
      throw Exception('可用片段太少（${pool.length} 段），换素材或检查音轨');
    }
    final rng = Random();
    final unitUse = <String, int>{};
    final hookUse = <String, int>{};
    final angleNames = angles.keys.toList();
    final outputs = <String>[];
    final notes = <String>[];
    for (var i = 0; i < count; i++) {
      final target = opts.totalMin +
          rng.nextDouble() * max(1.0, opts.totalMax - opts.totalMin);
      final angle = angleNames[i % angleNames.length];
      final result = assemble(pool, opts, rng, target, angle, unitUse, hookUse);
      if (result.seq.length < 3) {
        notes.add('第 ${i + 1} 条组装失败：片段不足');
        continue;
      }
      for (final u in result.seq) {
        unitUse[u.key] = (unitUse[u.key] ?? 0) + 1;
      }
      if (result.seq.isNotEmpty && result.seq.first.text.isNotEmpty) {
        final hk = clean(result.seq.first.text);
        final key = hk.substring(0, min(14, hk.length));
        hookUse[key] = (hookUse[key] ?? 0) + 1;
      }
      if (result.notes.isNotEmpty) {
        notes.add('第 ${i + 1} 条（$angle）：${result.notes.join(", ")}');
      }
      progress(MixProgress('渲染第 ${i + 1}/$count 条（$angle，约${result.plannedDur.toStringAsFixed(0)}秒）',
          0.45 + 0.5 * i / count));
      final out = await renderOne(result.seq, work, i, (f) {
        progress(MixProgress('渲染第 ${i + 1}/$count 条',
            0.45 + 0.5 * (i + f) / count));
      });
      outputs.add(out);
    }
    if (outputs.isEmpty) throw Exception('一条都没出成：${notes.join("；")}');
    progress(MixProgress('完成', 1.0));
    return MixResult(outputs, degraded, notes);
  }
}
