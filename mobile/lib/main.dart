// AI批量混剪手机端：液态玻璃皮肤 + 卡密登录 + 混剪/工具功能。
import 'dart:io';
import 'dart:ui';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:gal/gal.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher/url_launcher.dart';

import 'core_logic.dart';
import 'pipeline.dart';
import 'services.dart';
import 'tools.dart';

void main() => runApp(const HunjianApp());

// ---------- 液态玻璃主题（与 boli 同语言：蓝灰渐变+磨砂玻璃+高光边） ----------
const _ink = Color(0xFF1E2A3A);
const _accent = Color(0xFF2E7CF6);

BoxDecoration glassCard({double radius = 20}) => BoxDecoration(
      color: Colors.white.withValues(alpha: 0.55),
      borderRadius: BorderRadius.circular(radius),
      border: Border.all(color: Colors.white.withValues(alpha: 0.75)),
      boxShadow: [
        BoxShadow(
            color: const Color(0xFF7FA8D9).withValues(alpha: 0.18),
            blurRadius: 18,
            offset: const Offset(0, 6)),
      ],
    );

class Glass extends StatelessWidget {
  final Widget child;
  final EdgeInsets padding;
  const Glass(
      {super.key, required this.child, this.padding = const EdgeInsets.all(16)});
  @override
  Widget build(BuildContext context) => ClipRRect(
        borderRadius: BorderRadius.circular(20),
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 14, sigmaY: 14),
          child: Container(
              decoration: glassCard(), padding: padding, child: child),
        ),
      );
}

class GlassBackground extends StatelessWidget {
  final Widget child;
  const GlassBackground({super.key, required this.child});
  @override
  Widget build(BuildContext context) => Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xFFDCE9F7), Color(0xFFEAF1FA), Color(0xFFF3E9F2)],
          ),
        ),
        child: Stack(children: [
          Positioned(
              top: -60,
              right: -40,
              child: _blob(const Color(0xFF9CC4F2), 220)),
          Positioned(
              bottom: 40,
              left: -70,
              child: _blob(const Color(0xFFF2C4D8), 200)),
          child,
        ]),
      );
  Widget _blob(Color c, double s) => Container(
        width: s,
        height: s,
        decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: c.withValues(alpha: 0.35)),
      );
}

class HunjianApp extends StatelessWidget {
  const HunjianApp({super.key});
  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'AI批量混剪',
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(
            seedColor: _accent, brightness: Brightness.light),
        scaffoldBackgroundColor: Colors.transparent,
        textTheme: const TextTheme(bodyMedium: TextStyle(color: _ink)),
        inputDecorationTheme: InputDecorationTheme(
          filled: true,
          fillColor: Colors.white.withValues(alpha: 0.6),
          border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide:
                  BorderSide(color: Colors.white.withValues(alpha: 0.8))),
          enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide:
                  BorderSide(color: Colors.white.withValues(alpha: 0.8))),
        ),
        filledButtonTheme: FilledButtonThemeData(
          style: FilledButton.styleFrom(
            backgroundColor: _accent,
            foregroundColor: Colors.white,
            shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(16)),
          ),
        ),
        chipTheme: ChipThemeData(
          backgroundColor: Colors.white.withValues(alpha: 0.55),
          selectedColor: _accent.withValues(alpha: 0.85),
          labelStyle: const TextStyle(color: _ink),
          shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(999)),
          side: BorderSide(color: Colors.white.withValues(alpha: 0.8)),
        ),
        dialogTheme: DialogThemeData(
          backgroundColor: Colors.white.withValues(alpha: 0.92),
          shape:
              RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
        ),
      ),
      home: const HomePage(),
    );
  }
}

class HomePage extends StatefulWidget {
  const HomePage({super.key});
  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  final _materials = <MaterialInfo>[];
  final _pipeline = MixPipeline();
  LicenseInfo? _lic;
  String _savedKey = '';
  bool _checking = true;
  bool _busy = false;
  bool _showKey = false;
  double _fraction = 0;
  String _stage = '';
  String? _banner;
  List<String> _outputs = [];

  double _totalMin = 60, _totalMax = 118, _durMin = 2.0, _durMax = 3.0;
  int _count = 5;
  ExportSpec _spec = exportSpecs[0];
  String _transition = 'fade';
  String _filter = 'none';
  final _priceCtrl = TextEditingController();
  final _sellingCtrl = TextEditingController();
  final _keyCtrl = TextEditingController();

  bool get _licensed => _lic?.ok == true;

  @override
  void initState() {
    super.initState();
    _init();
  }

  Future<void> _init() async {
    final prefs = await SharedPreferences.getInstance();
    _savedKey = prefs.getString('license_key') ?? '';
    if (_savedKey.isNotEmpty) {
      final r = await checkKey(_savedKey);
      if (mounted) {
        setState(() => _lic = r.ok ? r : null);
        if (r.ok && r.expiringSoon) _showRenewWarning(r);
        if (!r.ok) _showLicenseError(r.message);
      }
    }
    if (mounted) setState(() => _checking = false);
    final update = await checkUpdate();
    if (update != null && mounted) _showUpdate(update);
  }

  void _showLicenseError(String msg) {
    final (title, body) = licenseErrorAdvice(msg);
    showDialog(
      context: context,
      builder: (_) => AlertDialog(
        icon: const Icon(Icons.warning_amber_rounded,
            color: Colors.orange, size: 36),
        title: Text(title),
        content: Text(body),
        actions: [
          FilledButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('知道了')),
        ],
      ),
    );
  }

  void _showRenewWarning(LicenseInfo r) {
    showDialog(
      context: context,
      builder: (_) => AlertDialog(
        icon: const Icon(Icons.schedule, color: Colors.orange, size: 36),
        title: const Text('卡密即将到期'),
        content: Text(
            '你的${r.tierLabel.isEmpty ? '' : '「${r.tierLabel}」'}卡${r.remainingText}，到期后将无法使用。\n请提前购买续费卡密，输入新卡即可续上。'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('知道了')),
          FilledButton(
            onPressed: () {
              Navigator.pop(context);
              setState(() => _lic = null);
            },
            child: const Text('立即续费（输入新卡）'),
          ),
        ],
      ),
    );
  }

  void _showUpdate(UpdateInfo u) {
    showDialog(
      context: context,
      barrierDismissible: !u.forceUpdate,
      builder: (_) => AlertDialog(
        title: Text('发现新版本 v${u.latestVersion}'),
        content: Text(u.changelog.isEmpty
            ? '有新版本可用，建议更新。'
            : u.changelog.map((e) => '• $e').join('\n')),
        actions: [
          if (!u.forceUpdate)
            TextButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('稍后再说')),
          FilledButton(
            onPressed: () async {
              if (u.downloadUrl.isNotEmpty) {
                await launchUrl(Uri.parse(u.downloadUrl),
                    mode: LaunchMode.externalApplication);
              }
              if (mounted && !u.forceUpdate) Navigator.pop(context);
            },
            child: const Text('立即更新'),
          ),
        ],
      ),
    );
  }

  Future<void> _activate() async {
    final key = _keyCtrl.text.trim();
    if (key.isEmpty) {
      _showLicenseError('卡密不能为空，请先输入卡密');
      return;
    }
    setState(() => _busy = true);
    final r = await activateKey(key);
    if (r.ok) {
      _savedKey = key;
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('license_key', key);
    }
    if (mounted) {
      setState(() {
        _busy = false;
        _lic = r.ok ? r : null;
        _banner = r.ok
            ? '激活成功：${r.tierLabel}卡，${r.remainingText}'
            : null;
      });
      if (!r.ok) _showLicenseError(r.message);
      if (r.ok && r.expiringSoon) _showRenewWarning(r);
    }
  }

  Future<void> _unbind() async {
    if (_savedKey.isEmpty) return;
    final yes = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('设备解绑'),
        content: const Text('解绑后这台手机将退出激活，卡密可绑到其他设备。\n解绑扣 1 小时时长，每月最多 10 次。确定解绑？'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('取消')),
          FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('确定解绑')),
        ],
      ),
    );
    if (yes != true) return;
    setState(() => _busy = true);
    final r = await unbindKey(_savedKey);
    if (mounted) {
      setState(() => _busy = false);
      if (r.ok) {
        final prefs = await SharedPreferences.getInstance();
        await prefs.remove('license_key');
        setState(() {
          _lic = null;
          _savedKey = '';
          _banner = '已解绑，可在其他设备激活';
        });
      } else {
        _showLicenseError(r.message);
      }
    }
  }

  Future<void> _pickMaterials() async {
    final result = await FilePicker.platform
        .pickFiles(type: FileType.video, allowMultiple: true);
    if (result == null) return;
    setState(() => _busy = true);
    for (final f in result.files) {
      if (f.path == null) continue;
      _materials.add(await probeMaterial(f.path!, f.name));
    }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _saveOutputs(List<String> outs, String note) async {
    var saved = 0;
    for (final o in outs) {
      try {
        await Gal.putVideo(o, album: '混剪成品');
        saved++;
      } catch (_) {}
    }
    if (mounted) {
      setState(() {
        _outputs = outs;
        _banner = '$note，出片 ${outs.length} 条，已存相册 $saved 条';
      });
    }
  }

  void _progress(String stage, double f) {
    if (mounted) {
      setState(() {
        _stage = stage;
        _fraction = f;
      });
    }
  }

  Future<void> _runTool(Future<List<String>> Function() job, String note) async {
    if (!_licensed) {
      _showLicenseError('请先输入卡密激活');
      return;
    }
    if (_materials.isEmpty) {
      setState(() => _banner = '先导入素材视频');
      return;
    }
    setState(() {
      _busy = true;
      _banner = null;
      _outputs = [];
      _fraction = 0;
      _stage = '准备中…';
    });
    try {
      final outs = await job();
      await _saveOutputs(outs, note);
    } catch (e) {
      if (mounted) setState(() => _banner = '失败：$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _startMix() async {
    final opts = AssembleOpts()
      ..totalMin = _totalMin
      ..totalMax = _totalMax
      ..durMin = _durMin
      ..durMax = _durMax
      ..priceText = _priceCtrl.text.trim()
      ..sellingText = _sellingCtrl.text.trim();
    await _runTool(() async {
      final result = await _pipeline.run(_materials, opts, _count,
          (p) => _progress(p.stage, p.fraction));
      if (result.degraded && mounted) {
        setState(() => _banner = '降级模式：无转写，静音切句组装');
      }
      return result.outputs;
    }, '简易混剪完成');
  }

  Widget _numField(String label, double value, ValueChanged<double> onChanged) {
    return SizedBox(
      width: 108,
      child: TextFormField(
        initialValue: value.toStringAsFixed(value % 1 == 0 ? 0 : 2),
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        decoration: InputDecoration(labelText: label, isDense: true),
        onChanged: (v) {
          final d = double.tryParse(v);
          if (d != null) onChanged(d);
        },
      ),
    );
  }

  Widget _chips<T>(List<(T, String)> items, T current, ValueChanged<T> onPick) {
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final (v, label) in items)
          ChoiceChip(
            label: Text(label),
            selected: v == current,
            onSelected: _busy ? null : (_) => setState(() => onPick(v)),
          ),
      ],
    );
  }

  Widget _toolBtn(String label, IconData icon, VoidCallback? onTap) {
    return SizedBox(
      width: 104,
      child: OutlinedButton(
        onPressed: (_busy || !_licensed) ? null : onTap,
        style: OutlinedButton.styleFrom(
          backgroundColor: Colors.white.withValues(alpha: 0.55),
          side: BorderSide(color: Colors.white.withValues(alpha: 0.85)),
          shape:
              RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
          padding: const EdgeInsets.symmetric(vertical: 12),
        ),
        child: Column(children: [
          Icon(icon, color: _accent),
          const SizedBox(height: 4),
          Text(label, style: const TextStyle(color: _ink, fontSize: 13)),
        ]),
      ),
    );
  }

  String get _maskedKey {
    final k = _savedKey;
    if (k.length <= 8) return '***';
    return '${k.substring(0, 4)}***${k.substring(k.length - 4)}';
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: GlassBackground(
        child: SafeArea(
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Row(children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(14),
                  child: Image.asset('assets/app_icon.png',
                      width: 52, height: 52, fit: BoxFit.cover),
                ),
                const SizedBox(width: 12),
                const Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('AI批量混剪',
                          style: TextStyle(
                              fontSize: 22,
                              fontWeight: FontWeight.bold,
                              color: _ink)),
                      Text('手机端 v$appVersion · 素材不出手机',
                          style: TextStyle(color: Colors.black54)),
                    ],
                  ),
                ),
              ]),
              const SizedBox(height: 16),
              if (_checking)
                const Glass(child: Text('正在验证卡密…'))
              else if (!_licensed)
                Glass(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('卡密登录',
                          style: TextStyle(
                              fontSize: 17, fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      const Text('一卡一机：1小时/1天/1个月/1季度/1年/永久',
                          style: TextStyle(color: Colors.black54)),
                      const SizedBox(height: 12),
                      TextField(
                        controller: _keyCtrl,
                        obscureText: !_showKey,
                        autocorrect: false,
                        enableSuggestions: false,
                        decoration: InputDecoration(
                          hintText: '输入卡密',
                          prefixIcon: const Icon(Icons.key),
                          suffixIcon: IconButton(
                            icon: Icon(_showKey
                                ? Icons.visibility_off
                                : Icons.visibility),
                            onPressed: () =>
                                setState(() => _showKey = !_showKey),
                          ),
                        ),
                      ),
                      const SizedBox(height: 12),
                      FilledButton(
                        onPressed: _busy ? null : _activate,
                        style: FilledButton.styleFrom(
                            minimumSize: const Size.fromHeight(50)),
                        child: Text(_busy ? '验证中…' : '激活登录'),
                      ),
                    ],
                  ),
                )
              else
                Glass(
                  child: Row(children: [
                    const Icon(Icons.verified, color: Colors.green),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        '${_lic!.tierLabel.isEmpty ? '卡密' : '${_lic!.tierLabel}卡'} · ${_lic!.remainingText}\n$_maskedKey',
                        style: TextStyle(
                            color: _lic!.expiringSoon
                                ? Colors.red
                                : _ink,
                            fontWeight: FontWeight.w600),
                      ),
                    ),
                    TextButton(
                        onPressed: _busy ? null : _unbind,
                        child: const Text('设备解绑')),
                  ]),
                ),
              if (_banner != null) ...[
                const SizedBox(height: 12),
                Glass(child: Text(_banner!)),
              ],
              const SizedBox(height: 16),
              Glass(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(children: [
                      const Text('素材',
                          style: TextStyle(
                              fontSize: 17, fontWeight: FontWeight.bold)),
                      const Spacer(),
                      FilledButton.icon(
                        onPressed: _busy ? null : _pickMaterials,
                        icon: const Icon(Icons.video_library),
                        label: const Text('导入视频（可多选）'),
                      ),
                    ]),
                    if (_materials.isEmpty)
                      const Padding(
                        padding: EdgeInsets.symmetric(vertical: 10),
                        child: Text('还没导入素材。选同款多条带货视频，混剪效果最好。'),
                      ),
                    for (var i = 0; i < _materials.length; i++)
                      ListTile(
                        dense: true,
                        leading: const Icon(Icons.movie),
                        title: Text(_materials[i].name,
                            overflow: TextOverflow.ellipsis),
                        subtitle: Text(
                            '${_materials[i].duration.toStringAsFixed(1)}秒 · ${_materials[i].width}x${_materials[i].height}'),
                        trailing: IconButton(
                          icon: const Icon(Icons.close),
                          onPressed: _busy
                              ? null
                              : () =>
                                  setState(() => _materials.removeAt(i)),
                        ),
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 16),
              Glass(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('导出规格',
                        style: TextStyle(fontWeight: FontWeight.bold)),
                    const SizedBox(height: 8),
                    _chips(exportSpecs.map((s) => (s, s.label)).toList(),
                        _spec, (v) => _spec = v),
                    const SizedBox(height: 12),
                    const Text('转场',
                        style: TextStyle(fontWeight: FontWeight.bold)),
                    const SizedBox(height: 8),
                    _chips(
                        transitions.entries
                            .map((e) => (e.key, e.value))
                            .toList(),
                        _transition,
                        (v) => _transition = v),
                    const SizedBox(height: 12),
                    const Text('滤镜',
                        style: TextStyle(fontWeight: FontWeight.bold)),
                    const SizedBox(height: 8),
                    _chips(
                        filters.keys
                            .map((k) => (k, k == 'none' ? '原片' : k))
                            .toList(),
                        _filter,
                        (v) => _filter = v),
                  ],
                ),
              ),
              const SizedBox(height: 16),
              Glass(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('简易混剪设置',
                        style: TextStyle(
                            fontSize: 17, fontWeight: FontWeight.bold)),
                    const SizedBox(height: 10),
                    Wrap(spacing: 12, runSpacing: 8, children: [
                      _numField('成品最短(秒)', _totalMin, (v) => _totalMin = v),
                      _numField('成品最长(秒)', _totalMax, (v) => _totalMax = v),
                      _numField('每段最短(秒)', _durMin, (v) => _durMin = v),
                      _numField('每段最长(秒)', _durMax, (v) => _durMax = v),
                      SizedBox(
                        width: 108,
                        child: TextFormField(
                          initialValue: '$_count',
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(
                              labelText: '生成条数', isDense: true),
                          onChanged: (v) => _count = int.tryParse(v) ?? 5,
                        ),
                      ),
                    ]),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _priceCtrl,
                      decoration: const InputDecoration(
                          labelText: '价格（素材没价格句时补句用，如 29.8元）',
                          isDense: true),
                    ),
                    const SizedBox(height: 8),
                    TextField(
                      controller: _sellingCtrl,
                      decoration: const InputDecoration(
                          labelText: '卖点/主题标题（补句与主题成片用，可空）',
                          isDense: true),
                    ),
                    const SizedBox(height: 14),
                    FilledButton.icon(
                      onPressed: (_busy || !_licensed) ? null : _startMix,
                      icon: const Icon(Icons.auto_awesome),
                      label: Text(_licensed ? '开始混剪' : '激活后可用'),
                      style: FilledButton.styleFrom(
                          minimumSize: const Size.fromHeight(54)),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 16),
              Glass(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('工具',
                        style: TextStyle(
                            fontSize: 17, fontWeight: FontWeight.bold)),
                    const SizedBox(height: 4),
                    const Text('工具默认用第一条素材；替换插入用前两条',
                        style: TextStyle(color: Colors.black54)),
                    const SizedBox(height: 12),
                    Wrap(spacing: 10, runSpacing: 10, children: [
                      _toolBtn('替换插入', Icons.swap_horiz, () {
                        if (_materials.length < 2) {
                          setState(() => _banner = '替换插入需要至少 2 条素材');
                          return;
                        }
                        _runTool(
                            () async => [
                                  await replaceInsert(
                                      _materials[0],
                                      _materials[1],
                                      _materials[0].duration / 2,
                                      true,
                                      _spec,
                                      _transition,
                                      _filter,
                                      _progress)
                                ],
                            '替换插入完成');
                      }),
                      _toolBtn('静音剪除', Icons.volume_off, () {
                        _runTool(
                            () async => [
                                  await silenceCut(_materials[0], _spec,
                                      _filter, _progress)
                                ],
                            '静音剪除完成');
                      }),
                      _toolBtn('字幕烧录', Icons.subtitles, () {
                        final text = _sellingCtrl.text.trim().isEmpty
                            ? '好物推荐，别错过'
                            : _sellingCtrl.text.trim();
                        final dur = _materials[0].duration;
                        _runTool(
                            () async => [
                                  await burnSubtitle(
                                      _materials[0],
                                      [(text, 0, dur)],
                                      _spec,
                                      _filter,
                                      _progress)
                                ],
                            '字幕烧录完成');
                      }),
                      _toolBtn('长视频切片', Icons.content_cut, () {
                        _runTool(
                            () => autoHighlight(_materials[0], 60, _spec,
                                _filter, _progress),
                            '切片完成');
                      }),
                      _toolBtn('主题成片', Icons.movie_filter, () {
                        _runTool(
                            () async => [
                                  await topicVideo(
                                      _materials,
                                      _sellingCtrl.text.trim(),
                                      _spec,
                                      _transition,
                                      _filter,
                                      _progress)
                                ],
                            '主题成片完成');
                      }),
                    ]),
                  ],
                ),
              ),
              if (_busy) ...[
                const SizedBox(height: 16),
                Glass(
                  child: Column(children: [
                    LinearProgressIndicator(
                        value: _fraction == 0 ? null : _fraction),
                    const SizedBox(height: 8),
                    Text(_stage),
                  ]),
                ),
              ],
              if (_outputs.isNotEmpty) ...[
                const SizedBox(height: 16),
                Glass(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('成品（已存相册「混剪成品」）',
                          style: TextStyle(
                              fontSize: 17, fontWeight: FontWeight.bold)),
                      for (final o in _outputs)
                        ListTile(
                          dense: true,
                          leading: const Icon(Icons.check_circle,
                              color: Colors.green),
                          title: Text(o.split(Platform.pathSeparator).last),
                          subtitle: Text(
                              '${(File(o).lengthSync() / 1024 / 1024).toStringAsFixed(1)} MB'),
                        ),
                    ],
                  ),
                ),
              ],
              const SizedBox(height: 20),
              const Text(
                '说明：手机本地剪辑，素材不出手机。首次混剪下载语音模型约75MB；'
                '转写在手机上跑，长素材会慢、发热，属正常。',
                style: TextStyle(fontSize: 12, color: Colors.black54),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
