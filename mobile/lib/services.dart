// 卡密校验（复用桌面 license-server 接口）+ 更新检测（mobile_update.json）。
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:device_info_plus/device_info_plus.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

const appVersion = '0.1.0';
const licenseServer =
    'https://1550807331-be0wfgadnb.ap-guangzhou.tencentscf.com';

Future<String> machineCode() async {
  var raw = '';
  try {
    final info = DeviceInfoPlugin();
    if (Platform.isAndroid) {
      final a = await info.androidInfo;
      raw = a.id;
    } else if (Platform.isIOS) {
      final i = await info.iosInfo;
      raw = i.identifierForVendor ?? '';
    }
  } catch (_) {}
  if (raw.isEmpty) {
    final prefs = await SharedPreferences.getInstance();
    raw = prefs.getString('device_uuid') ?? '';
    if (raw.isEmpty) {
      raw = DateTime.now().microsecondsSinceEpoch.toString();
      await prefs.setString('device_uuid', raw);
    }
  }
  return sha256.convert(utf8.encode(raw)).toString().substring(0, 16).toUpperCase();
}

Future<(bool, String)> _licenseCall(String path, String key) async {
  try {
    final resp = await http
        .post(Uri.parse('$licenseServer$path'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'key': key, 'machine': await machineCode()}))
        .timeout(const Duration(seconds: 8));
    final data = jsonDecode(resp.body) as Map<String, dynamic>;
    if (data['ok'] == true) return (true, '验证通过');
    return (false, (data['error'] ?? '验证失败').toString());
  } catch (_) {
    return (false, '连接不上云验证服务器，请检查网络');
  }
}

Future<(bool, String)> activateKey(String key) => _licenseCall('/activate', key);
Future<(bool, String)> checkKey(String key) => _licenseCall('/check', key);
Future<(bool, String)> unbindKey(String key) => _licenseCall('/unbind', key);

class UpdateInfo {
  final String latestVersion;
  final String downloadUrl;
  final List<String> changelog;
  final bool forceUpdate;
  UpdateInfo(this.latestVersion, this.downloadUrl, this.changelog, this.forceUpdate);
}

const _updateUrls = [
  'https://raw.githubusercontent.com/shuting52/hunjian/main/mobile_update.json',
  'https://cdn.jsdelivr.net/gh/shuting52/hunjian@main/mobile_update.json',
  'https://ghproxy.net/https://raw.githubusercontent.com/shuting52/hunjian/main/mobile_update.json',
];

List<int> _verParts(String v) =>
    RegExp(r'\d+').allMatches(v).map((m) => int.parse(m.group(0)!)).toList();

bool isNewer(String latest, String current) {
  final a = _verParts(latest), b = _verParts(current);
  for (var i = 0; i < a.length || i < b.length; i++) {
    final x = i < a.length ? a[i] : 0;
    final y = i < b.length ? b[i] : 0;
    if (x != y) return x > y;
  }
  return false;
}

/// 查到新版返回 UpdateInfo；无新版/网络失败返回 null（静默，不阻塞使用）。
Future<UpdateInfo?> checkUpdate() async {
  for (final url in _updateUrls) {
    try {
      final resp = await http
          .get(Uri.parse(url))
          .timeout(const Duration(seconds: 3));
      if (resp.statusCode != 200) continue;
      final data = jsonDecode(resp.body) as Map<String, dynamic>;
      final latest = (data['latest_version'] ?? '').toString();
      if (latest.isEmpty || !isNewer(latest, appVersion)) return null;
      return UpdateInfo(
        latest,
        (data['download_url'] ?? '').toString(),
        ((data['changelog'] as List?) ?? []).map((e) => e.toString()).toList(),
        data['force_update'] == true,
      );
    } catch (_) {
      continue;
    }
  }
  return null;
}
