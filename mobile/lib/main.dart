import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:gal/gal.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher/url_launcher.dart';

import 'core_logic.dart';
import 'pipeline.dart';
import 'services.dart';

void main() => runApp(const HunjianApp());

class HunjianApp extends StatelessWidget {
  const HunjianApp({super.key});
  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: '混剪',
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFFE63B2E)),
        useMaterial3: true,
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
  bool _licensed = false;
  bool _busy = false;
  double _fraction = 0;
  String _stage = '';
  String? _banner;
  List<String> _outputs = [];

  double _totalMin = 60, _totalMax = 118, _durMin = 2.0, _durMax = 3.0;
  int _count = 5;
  final _priceCtrl = TextEditingController();
  final _sellingCtrl = TextEditingController();
  final _keyCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _init();
  }

  Future<void> _init() async {
    final prefs = await SharedPreferences.getInstance();
    final key = prefs.getString('license_key') ?? '';
    if (key.isNotEmpty) {
      final (ok, _) = await checkKey(key);
      if (mounted) setState(() => _licensed = ok);
    }
    final update = await checkUpdate();
    if (update != null && mounted) _showUpdate(update);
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
    if (key.isEmpty) return;
    setState(() => _busy = true);
    final (ok, msg) = await activateKey(key);
    if (ok) {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('license_key', key);
    }
    if (mounted) {
      setState(() {
        _busy = false;
        _licensed = ok;
        _banner = ok ? null : msg;
      });
    }
  }

  Future<void> _pickMaterials() async {
    final result = await FilePicker.platform.pickFiles(
      type: FileType.video,
      allowMultiple: true,
    );
    if (result == null) return;
    setState(() => _busy = true);
    for (final f in result.files) {
      if (f.path == null) continue;
      final info = await probeMaterial(f.path!, f.name);
      _materials.add(info);
    }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _startMix() async {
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
    final opts = AssembleOpts()
      ..totalMin = _totalMin
      ..totalMax = _totalMax
      ..durMin = _durMin
      ..durMax = _durMax
      ..priceText = _priceCtrl.text.trim()
      ..sellingText = _sellingCtrl.text.trim();
    try {
      final result = await _pipeline.run(_materials, opts, _count, (p) {
        if (mounted) {
          setState(() {
            _stage = p.stage;
            _fraction = p.fraction;
          });
        }
      });
      // 导出到相册
      var saved = 0;
      for (final out in result.outputs) {
        try {
          await Gal.putVideo(out, album: '混剪成品');
          saved++;
        } catch (_) {}
      }
      if (mounted) {
        setState(() {
          _outputs = result.outputs;
          _banner = [
            '出片 ${result.outputs.length} 条，已存相册 $saved 条',
            if (result.degraded) '降级模式：无转写，静音切句组装（价格/钩子判断不生效）',
            ...result.notes,
          ].join('\n');
        });
      }
    } catch (e) {
      if (mounted) setState(() => _banner = '失败：$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _numField(String label, double value, ValueChanged<double> onChanged) {
    return SizedBox(
      width: 110,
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

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('混剪 · 手机版 v$appVersion')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (!_licensed) ...[
            const Text('输入卡密激活（一卡一机，换机先解绑）',
                style: TextStyle(fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            Row(children: [
              Expanded(
                child: TextField(
                  controller: _keyCtrl,
                  decoration: const InputDecoration(
                      hintText: '卡密', border: OutlineInputBorder(), isDense: true),
                ),
              ),
              const SizedBox(width: 8),
              FilledButton(
                  onPressed: _busy ? null : _activate, child: const Text('激活')),
            ]),
            const SizedBox(height: 16),
          ],
          if (_banner != null)
            Card(
              color: Theme.of(context).colorScheme.surfaceContainerHighest,
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Text(_banner!),
              ),
            ),
          const SizedBox(height: 8),
          Row(children: [
            const Text('素材', style: TextStyle(fontWeight: FontWeight.bold)),
            const Spacer(),
            FilledButton.icon(
              onPressed: _busy ? null : _pickMaterials,
              icon: const Icon(Icons.video_library),
              label: const Text('导入视频'),
            ),
          ]),
          if (_materials.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 12),
              child: Text('还没导入素材。选同款多条带货视频，混剪效果最好。'),
            ),
          for (var i = 0; i < _materials.length; i++)
            ListTile(
              dense: true,
              leading: const Icon(Icons.movie),
              title: Text(_materials[i].name, overflow: TextOverflow.ellipsis),
              subtitle: Text(
                  '${_materials[i].duration.toStringAsFixed(1)}秒 · ${_materials[i].width}x${_materials[i].height}'),
              trailing: IconButton(
                icon: const Icon(Icons.close),
                onPressed: _busy
                    ? null
                    : () => setState(() => _materials.removeAt(i)),
              ),
            ),
          const Divider(),
          const Text('设置', style: TextStyle(fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          Wrap(spacing: 12, runSpacing: 8, children: [
            _numField('成品最短(秒)', _totalMin, (v) => _totalMin = v),
            _numField('成品最长(秒)', _totalMax, (v) => _totalMax = v),
            _numField('每段最短(秒)', _durMin, (v) => _durMin = v),
            _numField('每段最长(秒)', _durMax, (v) => _durMax = v),
            SizedBox(
              width: 110,
              child: TextFormField(
                initialValue: '$_count',
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(labelText: '生成条数', isDense: true),
                onChanged: (v) => _count = int.tryParse(v) ?? 5,
              ),
            ),
          ]),
          const SizedBox(height: 12),
          TextField(
            controller: _priceCtrl,
            decoration: const InputDecoration(
                labelText: '价格（素材没价格句时补句用，如 29.8元）',
                border: OutlineInputBorder(),
                isDense: true),
          ),
          const SizedBox(height: 8),
          TextField(
            controller: _sellingCtrl,
            decoration: const InputDecoration(
                labelText: '卖点（补句用，可空）',
                border: OutlineInputBorder(),
                isDense: true),
          ),
          const SizedBox(height: 16),
          if (_busy) ...[
            LinearProgressIndicator(value: _fraction == 0 ? null : _fraction),
            const SizedBox(height: 8),
            Text(_stage),
            const SizedBox(height: 8),
          ],
          FilledButton.icon(
            onPressed: (_busy || !_licensed) ? null : _startMix,
            icon: const Icon(Icons.auto_awesome),
            label: Text(_licensed ? '开始混剪' : '激活后可用'),
            style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(52)),
          ),
          if (_outputs.isNotEmpty) ...[
            const SizedBox(height: 16),
            const Text('成品（已存相册「混剪成品」）',
                style: TextStyle(fontWeight: FontWeight.bold)),
            for (final o in _outputs)
              ListTile(
                dense: true,
                leading: const Icon(Icons.check_circle, color: Colors.green),
                title: Text(o.split(Platform.pathSeparator).last),
                subtitle: Text(
                    '${(File(o).lengthSync() / 1024 / 1024).toStringAsFixed(1)} MB · 1080x1920'),
              ),
          ],
          const SizedBox(height: 24),
          const Text(
            '说明：手机本地剪辑，素材不出手机。首次使用下载语音模型约75MB；'
            '转写在手机上跑，长素材会慢、发热，属正常。导出1080x1920竖屏。',
            style: TextStyle(fontSize: 12, color: Colors.grey),
          ),
        ],
      ),
    );
  }
}
