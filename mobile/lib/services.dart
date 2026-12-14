// 卡密系统（与桌面版同一套）：服务端 https://license.chengshuting.eu.cc
// 六档：1小时/1天/1个月/1季度/1年/永久。只含验卡逻辑，不含后台密码。
// 接口：POST /activate /check /unbind {key, machine}
// 返回 {ok, info:{tier,tier_label,permanent,remaining_seconds,expires}} 或 {ok:false,error}
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:device_info_plus/device_info_plus.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

const appVersion = '0.2.0';
const licenseServer = 'https://license.chengshuting.eu.cc';
// 老卡过渡：主服说卡密无效时再试旧服（与桌面版双服过渡一致）
const licenseBackupServer =
    'https://1550807331-be0wfgadnb.ap-guangzhou.tencentscf.com';

class LicenseInfo {
  final bool ok;
  final String message;
  final String tier;
  final String tierLabel;
  final bool permanent;
  final int? remainingSeconds;
  final String expires;
  const LicenseInfo({
    required this.ok,
    this.message = '',
    this.tier = '',
    this.tierLabel = '',
    this.permanent = false,
    this.remainingSeconds,
    this.expires = '',
  });

  String get remainingText {
    if (permanent) return '永久有效';
    final s = remainingSeconds;
    if (s == null) return expires.isEmpty ? '' : '到期：$expires';
    if (s <= 0) return '已到期';
    if (s < 3600) return '剩 ${(s / 60).ceil()} 分钟';
    if (s < 86400) return '剩 ${(s / 3600).toStringAsFixed(1)} 小时';
    return '剩 ${(s / 86400).ceil()} 天';
  }

  bool get expiringSoon =>
      !permanent && remainingSeconds != null && remainingSeconds! <= 3 * 86400;
}

/// 设备码：Android ID / iOS identifierForVendor 哈希；拿不到用持久化 UUID。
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
      raw =
          '${DateTime.now().microsecondsSinceEpoch}-${identityHashCode(Object())}';
      await prefs.setString('device_uuid', raw);
    }
  }
  return sha256
      .convert(utf8.encode('hunjian-mobile:$raw'))
      .toString()
      .substring(0, 16)
      .toUpperCase();
}

Future<LicenseInfo> _call(String server, String path, String key) async {
  final resp = await http
      .post(Uri.parse('$server$path'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({'key': key, 'machine': await machineCode()}))
      .timeout(const Duration(seconds: 10));
  final data = jsonDecode(resp.body) as Map<String, dynamic>;
  if (data['ok'] == true) {
    final info = (data['info'] as Map<String, dynamic>?) ?? {};
    return LicenseInfo(
      ok: true,
      message: '验证通过',
      tier: (info['tier'] ?? '').toString(),
      tierLabel: (info['tier_label'] ?? '').toString(),
      permanent: info['permanent'] == true,
      remainingSeconds: (info['remaining_seconds'] as num?)?.toInt(),
      expires: (info['expires'] ?? '').toString(),
    );
  }
  return LicenseInfo(
      ok: false, message: (data['error'] ?? '验证失败').toString());
}

Future<LicenseInfo> _licenseCall(String path, String key) async {
  try {
    final r = await _call(licenseServer, path, key);
    if (r.ok) return r;
    if (r.message.contains('无效')) {
      try {
        final b = await _call(licenseBackupServer, path, key);
        if (b.ok) return b;
      } catch (_) {}
    }
    return r;
  } catch (_) {
    return const LicenseInfo(
        ok: false, message: '连接不上云验证服务器，请检查网络后重试');
  }
}

Future<LicenseInfo> activateKey(String key) => _licenseCall('/activate', key);
Future<LicenseInfo> checkKey(String key) => _licenseCall('/check', key);
Future<LicenseInfo> unbindKey(String key) => _licenseCall('/unbind', key);

/// 错误原因 → 弹窗标题+正文（写清怎么办）
(String, String) licenseErrorAdvice(String msg) {
  if (msg.contains('连接不上') || msg.contains('网络')) {
    return ('连接失败', '连不上验证服务器，请检查网络（WiFi/流量）后重试。\n\n$msg');
  }
  if (msg.contains('禁用')) {
    return ('卡密已被禁用', '这张卡已被卖家禁用，无法使用。\n请联系卖家确认或更换新卡。');
  }
  if (msg.contains('过期') || msg.contains('到期')) {
    return ('卡密已到期', '这张卡已到期。\n请购买续费卡密，输入新卡即可继续使用。');
  }
  if (msg.contains('其他设备') ||
      msg.contains('已绑定') ||
      msg.contains('另一台')) {
    return ('卡密已绑定其他设备',
        '一卡一机，这张卡已绑在别的设备上。\n请先在原设备点「设备解绑」，再在这台手机激活。');
  }
  return ('卡密错误',
      '卡密无效，请检查是否输错（建议复制粘贴，注意不要带空格）。\n确认无误仍失败，请联系卖家。\n\n服务器提示：$msg');
}

class UpdateInfo {
  final String latestVersion;
  final String downloadUrl;
  final List<String> changelog;
  final bool forceUpdate;
  UpdateInfo(
      this.latestVersion, this.downloadUrl, this.changelog, this.forceUpdate);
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
      final resp =
          await http.get(Uri.parse(url)).timeout(const Duration(seconds: 3));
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
