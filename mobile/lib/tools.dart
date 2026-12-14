// 手机端工具功能（ffmpeg 原生实现）：替换插入/静音剪除/字幕烧录/
// 长视频切片/主题成片/转场/滤镜/导出规格。全部本地处理，素材不出手机。
import 'dart:io';
import 'dart:math';

import 'package:ffmpeg_kit_flutter_new/ffmpeg_kit.dart';
import 'package:ffmpeg_kit_flutter_new/return_code.dart';
import 'package:path_provider/path_provider.dart';

import 'pipeline.dart' show MaterialInfo, probeMaterial, findCjkFont, silenceMap;

typedef ToolProgress = void Function(String stage, double fraction);

String _q(String p) => "'${p.replaceAll("'", "'\\''")}'";

Future<bool> _ff(String cmd) async {
  final s = await FFmpegKit.execute(cmd);
  return ReturnCode.isSuccess(await s.getReturnCode());
}

Future<Directory> _workDir(String tag) async {
  final tmp = await getTemporaryDirectory();
  final d = Directory(
      '${tmp.path}/hunjian_${tag}_${DateTime.now().millisecondsSinceEpoch}');
  await d.create(recursive: true);
  return d;
}

/// 导出规格
class ExportSpec {
  final String label;
  final int w, h;
  const ExportSpec(this.label, this.w, this.h);
}

const exportSpecs = [
  ExportSpec('9:16 竖屏', 1080, 1920),
  ExportSpec('16:9 横屏', 1920, 1080),
  ExportSpec('1:1 方形', 1080, 1080),
  ExportSpec('3:4 竖屏', 1080, 1440),
];

/// 转场（xfade 名称，中文标签）
const transitions = <String, String>{
  'none': '无转场（直切）',
  'fade': '淡入淡出',
  'dissolve': '溶解',
  'wipeleft': '左擦除',
  'wiperight': '右擦除',
  'slideleft': '左滑',
  'slideright': '右滑',
  'circleopen': '圆形展开',
  'radial': '径向',
  'smoothleft': '平滑左移',
};

/// 滤镜（ffmpeg vf 片段）
const filters = <String, String>{
  'none': '',
  '鲜艳': 'eq=saturation=1.35:contrast=1.05',
  '清新': 'eq=saturation=1.1:brightness=0.03,hue=h=5',
  '暖阳': 'eq=saturation=1.2,colorbalance=rs=0.12:gs=0.04:bs=-0.12',
  '冷调': 'eq=saturation=0.95,colorbalance=rs=-0.08:bs=0.14',
  '复古': 'eq=saturation=0.75:contrast=1.08,colorbalance=rs=0.1:bs=-0.08',
  '黑白': 'hue=s=0,eq=contrast=1.1',
  '胶片': 'eq=saturation=0.9:contrast=1.12,noise=alls=6:allf=t',
  '锐化': 'unsharp=5:5:0.8:5:5:0.4',
  '柔光': 'gblur=sigma=1.2,eq=brightness=0.02:saturation=1.05',
};

String _scaleVf(ExportSpec spec, String filter) {
  var vf =
      'scale=${spec.w}:${spec.h}:force_original_aspect_ratio=increase,crop=${spec.w}:${spec.h}';
  final f = filters[filter] ?? '';
  if (f.isNotEmpty) vf += ',$f';
  return '$vf,fps=30,setsar=1,format=yuv420p';
}

const _enc =
    '-c:v libx264 -profile:v high -preset veryfast -crf 23 -pix_fmt yuv420p -r 30 '
    '-c:a aac -b:a 160k -ar 48000 -ac 2 -movflags +faststart';

/// 多段拼接（带可选转场/滤镜/规格）。segments: (文件, 起, 止)
Future<String> concatSegments(
  List<(String, double, double)> segments,
  ExportSpec spec,
  String transition,
  String filter,
  ToolProgress progress,
) async {
  final work = await _workDir('concat');
  final parts = <String>[];
  final durs = <double>[];
  for (var i = 0; i < segments.length; i++) {
    final (path, st, en) = segments[i];
    final dur = max(0.3, en - st);
    durs.add(dur);
    final part = '${work.path}/p$i.mp4';
    final ok = await _ff('-y -v error -ss ${st.toStringAsFixed(3)} '
        '-i ${_q(path)} -t ${dur.toStringAsFixed(3)} '
        '-vf "${_scaleVf(spec, filter)}" '
        '-af "aresample=48000,apad,atrim=end=${dur.toStringAsFixed(3)},asetpts=PTS-STARTPTS" '
        '$_enc ${_q(part)}');
    if (!ok) throw Exception('第 ${i + 1} 段处理失败');
    parts.add(part);
    progress('处理片段 ${i + 1}/${segments.length}', (i + 1) / segments.length * 0.7);
  }
  final out = '${work.path}/out.mp4';
  if (parts.length == 1 || transition == 'none') {
    final list = File('${work.path}/list.txt');
    await list.writeAsString(
        parts.map((f) => "file '${f.replaceAll("'", "'\\''")}'").join('\n'));
    final ok = await _ff(
        '-y -v error -f concat -safe 0 -i ${_q(list.path)} -c copy ${_q(out)}');
    if (!ok) throw Exception('拼接失败');
  } else {
    // xfade 链 + acrossfade
    const td = 0.4;
    final inputs = parts.map((p) => '-i ${_q(p)}').join(' ');
    final fc = StringBuffer();
    var vLabel = '[0:v]';
    var aLabel = '[0:a]';
    var offset = durs[0] - td;
    for (var i = 1; i < parts.length; i++) {
      final vOut = i == parts.length - 1 ? '[vout]' : '[vx$i]';
      final aOut = i == parts.length - 1 ? '[aout]' : '[ax$i]';
      fc.write('$vLabel[$i:v]xfade=transition=$transition:duration=$td:'
          'offset=${offset.toStringAsFixed(3)}$vOut;');
      fc.write('${aLabel}[$i:a]acrossfade=d=$td$aOut;');
      vLabel = vOut;
      aLabel = aOut;
      offset += durs[i] - td;
    }
    final graph = fc.toString().replaceAll(RegExp(r';$'), '');
    final ok = await _ff('-y -v error $inputs -filter_complex "$graph" '
        '-map "[vout]" -map "[aout]" $_enc ${_q(out)}');
    if (!ok) throw Exception('转场拼接失败，可改无转场重试');
  }
  progress('完成', 1.0);
  return out;
}

/// 替换插入：主视频中间一段替换为副视频（或插入副视频）
Future<String> replaceInsert(
  MaterialInfo main,
  MaterialInfo sub,
  double insertAt,
  bool replace,
  ExportSpec spec,
  String transition,
  String filter,
  ToolProgress progress,
) async {
  final at = insertAt.clamp(0.5, max(0.6, main.duration - 0.5));
  final segs = <(String, double, double)>[
    (main.path, 0, at),
    (sub.path, 0, sub.duration),
    if (replace)
      (main.path, min(main.duration - 0.3, at + sub.duration), main.duration)
    else
      (main.path, at, main.duration),
  ].where((s) => s.$3 - s.$2 > 0.3).toList();
  return concatSegments(segs, spec, transition, filter, progress);
}

/// 静音剪除：去掉长静音段
Future<String> silenceCut(
  MaterialInfo m,
  ExportSpec spec,
  String filter,
  ToolProgress progress,
) async {
  final work = await _workDir('sil');
  final wav = '${work.path}/a.wav';
  progress('分析静音…', 0.1);
  if (!await _ff(
      '-y -v error -i ${_q(m.path)} -vn -ac 1 -ar 16000 -c:a pcm_s16le ${_q(wav)}')) {
    throw Exception('抽音频失败，文件可能无音轨');
  }
  final ivs = silenceMap(await File(wav).readAsBytes());
  final spans = <(double, double)>[];
  var cursor = 0.0;
  for (final iv in ivs) {
    if (iv.$2 - iv.$1 >= 0.7) {
      if (iv.$1 - cursor > 0.3) spans.add((cursor, iv.$1));
      cursor = max(cursor, iv.$2 - 0.15);
    }
  }
  if (m.duration - cursor > 0.3) spans.add((cursor, m.duration));
  if (spans.isEmpty) throw Exception('没找到可剪的静音段');
  progress('保留 ${spans.length} 段，拼接中…', 0.3);
  return concatSegments(
      spans.map((s) => (m.path, s.$1, s.$2)).toList(),
      spec,
      'none',
      filter,
      (s, f) => progress(s, 0.3 + f * 0.7));
}

/// 字幕生成烧录：whisper 转写在 pipeline 里；这里支持手动文案逐句烧录
/// （无转写时把卖点文案分句轮显），有 segments 时按时间烧录。
Future<String> burnSubtitle(
  MaterialInfo m,
  List<(String, double, double)> cues,
  ExportSpec spec,
  String filter,
  ToolProgress progress,
) async {
  final font = findCjkFont();
  if (font == null) throw Exception('手机上没找到中文字体，无法烧录字幕');
  final work = await _workDir('sub');
  var vf = _scaleVf(spec, filter);
  final fs = (spec.w / 1080 * 56).round();
  for (var i = 0; i < cues.length; i++) {
    final (text, st, en) = cues[i];
    if (text.trim().isEmpty) continue;
    final tf = File('${work.path}/c$i.txt');
    await tf.writeAsString(text.trim());
    vf += ",drawtext=fontfile='${font.replaceAll(':', '\\:')}':"
        "textfile='${tf.path.replaceAll(':', '\\:')}':"
        'fontsize=$fs:fontcolor=white:borderw=3:bordercolor=black@0.85:'
        'x=(w-text_w)/2:y=h-text_h-${(spec.h * 0.1).round()}:'
        "enable='between(t\\,${st.toStringAsFixed(2)}\\,${en.toStringAsFixed(2)})'";
  }
  progress('烧录字幕…', 0.3);
  final out = '${work.path}/out.mp4';
  final ok = await _ff('-y -v error -i ${_q(m.path)} -vf "$vf" '
      '-af "aresample=48000" $_enc ${_q(out)}');
  if (!ok) throw Exception('字幕烧录失败');
  progress('完成', 1.0);
  return out;
}

/// 长视频切片：按每片秒数切成多条
Future<List<String>> autoHighlight(
  MaterialInfo m,
  double clipSeconds,
  ExportSpec spec,
  String filter,
  ToolProgress progress,
) async {
  final work = await _workDir('clip');
  final outs = <String>[];
  final n = max(1, (m.duration / clipSeconds).ceil());
  for (var i = 0; i < n; i++) {
    final st = i * clipSeconds;
    final dur = min(clipSeconds, m.duration - st);
    if (dur < 1) break;
    final out = '${work.path}/clip_${i + 1}.mp4';
    final ok = await _ff('-y -v error -ss ${st.toStringAsFixed(2)} '
        '-i ${_q(m.path)} -t ${dur.toStringAsFixed(2)} '
        '-vf "${_scaleVf(spec, filter)}" -af "aresample=48000" '
        '$_enc ${_q(out)}');
    if (!ok) throw Exception('第 ${i + 1} 片切失败');
    outs.add(out);
    progress('切片 ${i + 1}/$n', (i + 1) / n);
  }
  return outs;
}

/// 主题成片：多素材按主题文案顺序拼接+标题字幕+转场滤镜
Future<String> topicVideo(
  List<MaterialInfo> materials,
  String title,
  ExportSpec spec,
  String transition,
  String filter,
  ToolProgress progress,
) async {
  final segs =
      materials.map((m) => (m.path, 0.0, m.duration)).toList();
  final joined = await concatSegments(
      segs, spec, transition, filter, (s, f) => progress(s, f * 0.8));
  if (title.trim().isEmpty) return joined;
  final info = await probeMaterial(joined, 'topic');
  progress('加主题标题…', 0.85);
  return burnSubtitle(
      info, [(title.trim(), 0, min(4.0, info.duration))], spec, 'none',
      (s, f) => progress(s, 0.85 + f * 0.15));
}
