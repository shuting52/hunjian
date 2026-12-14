// 桌面 core2.py 核心逻辑的 Dart 移植（手机版 v0.1）。
// 口径与桌面一致：整句入池、价格句只进尾区、结尾促单动作句、
// 条内去重、钩子完整句、切点落静音、段间呼吸间隙。
import 'dart:math';

const priceWords = [
  '价格', '什么价', '价位', '到手价', '到手', '券后', '优惠', '划算', '太香',
  '两位数', '个位数', '包邮', '运费险', '赠品', '还送', '送你', '限时',
  '活动价', '原价', '现价', '直降', '立减', '满减', '折扣', '便宜',
  '性价比', '福利', '补贴'
];
final priceNumRe = RegExp(r'\d+(?:\.\d+)?\s*(?:元|块钱|块|毛)');
const actionCta = [
  '下单', '拍下', '直接拍', '赶紧拍', '快拍', '拍几', '多拍', '拍就行',
  '点开链接', '点链接', '点下方', '点开', '带走', '带回家', '入手',
  '购买', '囤', '去抢', '快抢', '领券', '领优惠', '冲'
];
const evidenceWords = [
  '实测', '测试', '演示', '对比', '看看效果', '打开看看', '试一下', '试给你看',
  '亲测', '用了一年', '用了半年', '回购', '检测', '报告', '认证', '专利',
  '证明', '实验', '倒水', '摔', '砸', '弯折', '对折', '浸泡', '计时', '测温',
  '称重', '量一下', '连续播放', '连续使用', '跑了', '戴着', '用了', '体验',
  '感受', '一整天', '一整夜', '整整', '足足', '亲身体验', '上手'
];
const painWords = [
  '烦', '麻烦', '担心', '害怕', '受不了', '难受', '问题', '毛病', '坏了',
  '漏水', '漏', '烫', '发热', '发烫', '开裂', '断裂', '断了', '容易断',
  '异味', '臭', '脏', '油腻', '粘', '卡', '慢', '耗电', '伤', '疼', '累',
  '吵', '占地方', '不好用', '不方便', '智商税', '踩坑', '被坑', '浪费',
  '后悔', '普通', '以前', '原来', '总是', '经常', '每次', '老是', '动不动',
  '没办法', '怎么办'
];
const hookWords = [
  '为什么', '是不是', '有没有', '难道', '千万别', '不要再', '别再', '注意',
  '警告', '秘密', '真相', '没想到', '居然', '竟然', '原来', '如果你',
  '假如你', '家里有', '还在', '还在用', '看看', '听好', '记住', '划重点',
  '重点来了', '谁懂', '救命', '绝了', '离谱'
];
const audienceWords = [
  '宝妈', '妈妈', '姐妹', '女生', '男生', '学生', '上班族', '打工人', '租房',
  '宿舍', '老人', '爸妈', '孩子', '宝宝', '家庭', '家里', '厨房', '办公室',
  '出差', '旅行', '健身', '开车', '司机', '精致', '懒人', '新手', '小白',
  '年轻人', '中年', '宠物'
];
const sceneWords = [
  '早上', '晚上', '睡前', '出门', '回家', '上班', '下班', '做饭', '洗澡',
  '运动', '通勤', '旅行', '出差', '宿舍', '办公室', '厨房', '浴室', '卧室',
  '车里', '户外', '冬天', '夏天', '换季'
];
const topicWords = <String, List<String>>{
  '外观': ['颜值', '好看', '颜色', '配色', '外观', '设计', '高级感', '质感', '小巧', '轻薄', '便携', 'ins'],
  '工艺': ['材质', '材料', '不锈钢', '硅胶', '编织', '加固', '加厚', '加粗', '纯手工', '工艺', '成分', '配料', '食品级', '316', '304', '陶瓷', '钛'],
  '功能': ['功能', '模式', '档位', '智能', '自动', '一键', '快速', '速热', '速冷', '保温', '保冷', '续航', '防水', '防漏', '密封', '降噪', '大容量', '容量', '功率'],
  '场景': sceneWords,
  '人群': audienceWords,
  '方法': ['方法', '步骤', '先', '然后', '接着', '打开', '按下', '旋转', '拧开', '插上', '充电', '清洗', '拆洗', '安装'],
  '背书': ['认证', '检测', '报告', '专利', '品牌', '旗舰店', '工厂', '源头', '质保', '售后', '销量', '回购', '好评'],
  '耐用': ['耐用', '耐造', '结实', '不易', '不会', '不断', '不裂', '不漏', '防摔', '抗摔', '寿命', '用几年', '万次', '千次'],
};
const condStart = ['如果', '假如', '要是', '只要', '除非', '虽然', '尽管', '无论', '就算', '一旦'];
const pronounStart = ['它', '这个', '这款', '这条', '这种', '这样', '这下', '那它', '他', '她'];
const contStart = [
  '但', '可是', '但是', '不过', '而', '却', '还是', '而且', '所以', '因为',
  '只要', '无论', '就算', '如果', '特别', '趁着', '除了', '除非', '虽然',
  '尽管', '既然', '以免', '为了', '还', '也', '就', '都'
];
const incompleteEnd = [
  '的', '就', '才', '便', '会', '能', '可', '要', '把', '被', '在', '和', '与',
  '对', '向', '从', '由', '比', '像', '是', '上', '整', '这', '那', '它', '次',
  '什么', '还', '也', '都', '更', '最', '太', '很', '让', '跟', '往', '朝',
  '沿', '已经', '正在', '将要', '可以', '能够', '应该', '需要', '想要', '觉得'
];
const angles = <String, List<String>>{
  '痛点型': ['hook', 'pain', 'selling', 'evidence', 'selling', 'evidence'],
  '演示型': ['hook', 'evidence', 'selling', 'evidence', 'selling', 'evidence'],
  '对比型': ['hook', 'pain', 'evidence', 'selling', 'pain', 'selling'],
  '三理由型': ['hook', 'selling', 'selling', 'selling', 'evidence'],
  '打消顾虑型': ['hook', 'pain', 'evidence', 'selling', 'evidence', 'selling'],
  '场景型': ['hook', 'selling', 'evidence', 'selling', 'pain', 'evidence'],
};

String clean(String t) => t.replaceAll(RegExp(r'\s'), '');
String norm(String t) => t
    .replaceAll('现身', '线身')
    .replaceAll('整页', '整夜')
    .replaceAll('捐流', '涓流');

bool hasPrice(String text) {
  final t = text.replaceAll('打折扣', '');
  return priceNumRe.hasMatch(t) || priceWords.any(t.contains);
}

bool hasActionCta(String text) {
  if (actionCta.any(text.contains)) return true;
  return RegExp(r'(?<![没几])拍(?!照|摄|打)').hasMatch(text);
}

bool danglingCondition(String text) {
  final t = clean(norm(text)).replaceAll(RegExp(r'^[，。、：:；;。！？!?]+|[，。、：:；;。！？!?]+$'), '');
  if (!condStart.any(t.startsWith)) return false;
  final raw = norm(text);
  if (raw.contains('，') || raw.contains(',')) {
    final tail = raw.split(RegExp(r'[，,]')).last;
    return clean(tail).replaceAll(RegExp(r'[。！？!?]'), '').length < 4;
  }
  return t.length < 16;
}

bool sentenceComplete(String s) {
  final t = clean(norm(s));
  if (t.length < 4) return false;
  final core = t.replaceAll(RegExp(r'[，。、：:；;。！？!?]+$'), '');
  if (core.isEmpty) return false;
  if ('的了把被让给和与或但'.contains(core[0])) return false;
  if (contStart.any(core.startsWith) && core.length < 10 && !t.contains('，')) {
    return false;
  }
  if (danglingCondition(s)) return false;
  const okEnd = [
    '好看', '耐看', '难看', '好用', '耐用', '值得买', '备用', '试试', '看看',
    '冲', '囤', '走', '好', '行', '对', '香', '值', '绝', '棒', '强', '快',
    '久', '稳', '轻', '薄', '大', '小', '多', '少'
  ];
  if (core.endsWith('的') && core.contains('是')) {
    // 是…的 结构完整
  } else if (okEnd.any(core.endsWith)) {
    // 完整收尾
  } else if (incompleteEnd.any(core.endsWith)) {
    return false;
  }
  if (RegExp(r'(你你|我我|他他|她她|是是|的的|了了|在在)').hasMatch(core)) {
    return false;
  }
  const legalDup = {
    '试试', '看看', '慢慢', '轻轻', '好好', '天天', '次次', '人人', '家家',
    '刚刚', '明明', '偏偏', '渐渐', '偷偷', '悄悄', '稳稳', '牢牢', '紧紧',
    '满满', '足足', '整整'
  };
  for (final m in RegExp(r'(.{2})\1').allMatches(core)) {
    if (!legalDup.contains(m.group(1))) return false;
  }
  return true;
}

Set<String> grams(String t) {
  final s = norm(t).replaceAll(RegExp(r'[^\w]'), '');
  return {for (var i = 0; i + 2 <= s.length; i++) s.substring(i, i + 2)};
}

double textSim(String a, String b) {
  final ga = grams(a), gb = grams(b);
  if (ga.isEmpty || gb.isEmpty) return 0;
  return ga.intersection(gb).length / ga.union(gb).length;
}

int commonSubstrLen(String a, String b) {
  String strip(String s) =>
      clean(norm(s)).replaceAll(RegExp(r'^[，。、：:；;。！？!?]+|[，。、：:；;。！？!?]+$'), '');
  final x = strip(a), y = strip(b);
  var best = 0;
  var prev = List<int>.filled(y.length + 1, 0);
  for (var i = 1; i <= x.length; i++) {
    final cur = List<int>.filled(y.length + 1, 0);
    for (var j = 1; j <= y.length; j++) {
      if (x[i - 1] == y[j - 1]) {
        cur[j] = prev[j - 1] + 1;
        if (cur[j] > best) best = cur[j];
      }
    }
    prev = cur;
  }
  return best;
}

double hookScore(String text) {
  final t = norm(text);
  var s = 0.0;
  if (t.contains('？') || t.contains('?')) s += 22;
  if (hookWords.any(t.contains)) s += 18;
  if (painWords.any(t.contains)) s += 16;
  if (RegExp(r'\d').hasMatch(t)) s += 8;
  if (audienceWords.any(t.contains)) s += 20;
  if (sceneWords.any(t.contains)) s += 10;
  if (t.contains('你')) s += 6;
  if (['大家好', '欢迎', '今天给大家介绍', '我是', '关注我'].any(t.contains)) s -= 30;
  final n = clean(t).length;
  if (n >= 10 && n <= 34) {
    s += 8;
  } else if (n > 60) {
    s -= 10;
  }
  return s;
}

Set<String> topicsOf(String text) {
  final t = norm(text);
  return {
    for (final e in topicWords.entries)
      if (e.value.any(t.contains)) e.key
  };
}

String classifySlot(String text) {
  final t = norm(text);
  if (hasPrice(t)) return 'price';
  if (hasActionCta(t) && !evidenceWords.any(t.contains)) return 'cta';
  final pain = painWords.any(t.contains);
  final evid = evidenceWords.any(t.contains);
  if (hookScore(t) >= 30 &&
      (pain || t.contains('？') || t.contains('?') || audienceWords.any(t.contains))) {
    return 'hook';
  }
  if (evid) return 'evidence';
  if (pain &&
      !topicWords.entries
          .where((e) => e.key != '场景')
          .any((e) => e.value.any(t.contains))) {
    return 'pain';
  }
  if (topicWords.values.any((ws) => ws.any(t.contains))) return 'selling';
  if (pain) return 'pain';
  if (hookScore(t) >= 18) return 'hook';
  return 'other';
}

class Unit {
  final String src;
  final double start;
  final double end;
  final String text;
  final String boundary; // silence / token / degrade
  late final String slot = text.isEmpty ? 'selling' : classifySlot(text);
  late final Set<String> topics = topicsOf(text);
  late final double hook = hookScore(text);
  late final bool pronoun = pronounStart.any(clean(text).startsWith);
  Unit(this.src, this.start, this.end, this.text, [this.boundary = 'silence']);
  double get dur => end - start;
  String get key => '$src@${start.toStringAsFixed(3)}';
}

class AssembleOpts {
  double totalMin = 60, totalMax = 118, durMin = 2.0, durMax = 3.0;
  String priceText = '', sellingText = '';
}

class AssembleResult {
  final List<Unit> seq;
  final String angle;
  final List<String> notes;
  AssembleResult(this.seq, this.angle, this.notes);
  double get plannedDur =>
      seq.fold(0.0, (a, u) => a + u.dur) + 0.18 * max(0, seq.length - 1);
}

/// 按角度组装一条（移植 core2.assemble 简化版：尾区先定、钩子完整、
/// 条内去重、价格/促单不进正文、钩子不放中段）。
AssembleResult assemble(
  List<Unit> pool,
  AssembleOpts opts,
  Random rng,
  double target,
  String angleName,
  Map<String, int> unitUse,
  Map<String, int> hookUse,
) {
  final notes = <String>[];
  final usedKeys = <String>{};
  final usedTexts = <String>[];
  final seq = <Unit>[];

  bool fresh(Unit u) {
    if (usedKeys.contains(u.key)) return false;
    for (final t in usedTexts) {
      if (u.text.isNotEmpty &&
          t.isNotEmpty &&
          (textSim(u.text, t) >= 0.60 || commonSubstrLen(u.text, t) >= 6)) {
        return false;
      }
    }
    return true;
  }

  void take(Unit u) {
    seq.add(u);
    usedKeys.add(u.key);
    usedTexts.add(u.text);
  }

  double score(Unit u, String want, Unit? prev) {
    var s = rng.nextDouble() * 6;
    if (u.slot == want) {
      s += 30;
    } else if (want == 'selling' && u.slot == 'evidence') {
      s += 14;
    } else if (want == 'evidence' && u.slot == 'selling') {
      s += 10;
    } else if (want == 'pain' && u.slot == 'hook') {
      s += 8;
    }
    s -= (unitUse[u.key] ?? 0) * 9;
    if (prev != null) {
      if (u.topics.isNotEmpty &&
          prev.topics.isNotEmpty &&
          u.topics.intersection(prev.topics).isEmpty) {
        s += 7;
      }
      if (u.slot == prev.slot) s -= 6;
      if (u.src != prev.src) s += 3;
    }
    if (u.boundary == 'silence') s += 4;
    if (u.dur >= opts.durMin * 0.8 && u.dur <= opts.durMax * 1.5) s += 5;
    return s;
  }

  Unit? pick(String want, Unit? prev) {
    List<Unit> cands(bool allowHook) => pool.where((u) {
          if (!fresh(u)) return false;
          if (u.slot == 'price' || u.slot == 'cta') return false;
          if (prev == null && u.pronoun) return false;
          if (prev != null && !allowHook && u.slot == 'hook') return false;
          return true;
        }).toList();
    var cs = cands(false);
    if (cs.isEmpty) cs = cands(true);
    if (cs.isEmpty) return null;
    cs.sort((a, b) => score(b, want, prev).compareTo(score(a, want, prev)));
    final top = cs.take(8).toList()..shuffle(rng);
    top.sort((a, b) => score(b, want, prev).compareTo(score(a, want, prev)));
    return top.first;
  }

  // 尾区先定：价格（带金额优先）+ 促单动作句，进已用账本
  final priceCands = pool.where((u) => u.slot == 'price' && fresh(u)).toList()
    ..sort((a, b) {
      int rank(Unit u) => priceNumRe.hasMatch(u.text)
          ? 0
          : (u.text.contains('价格') || u.text.contains('到手') ? 1 : 2);
      final r = rank(a).compareTo(rank(b));
      if (r != 0) return r;
      return (unitUse[a.key] ?? 0).compareTo(unitUse[b.key] ?? 0);
    });
  final priceU = priceCands.isEmpty ? null : priceCands.first;
  final ctaCands = pool
      .where((u) =>
          u.slot == 'cta' &&
          hasActionCta(u.text) &&
          fresh(u) &&
          (priceU == null ||
              (u.key != priceU.key &&
                  textSim(u.text, priceU.text) < 0.60 &&
                  commonSubstrLen(u.text, priceU.text) < 7)))
      .toList()
    ..sort((a, b) => (unitUse[a.key] ?? 0).compareTo(unitUse[b.key] ?? 0));
  final ctaU = ctaCands.isEmpty ? null : ctaCands.first;
  final tail = [if (priceU != null) priceU, if (ctaU != null) ctaU];
  for (final u in tail) {
    usedKeys.add(u.key);
    usedTexts.add(u.text);
  }
  if (priceU == null) notes.add('missing_price');
  if (ctaU == null) notes.add('missing_cta');
  final tailDur = tail.fold(0.0, (a, u) => a + u.dur);

  // 钩子：完整句、不悬空、非代词起头、非纯卖点罗列、批内不重样优先
  bool hookOk(Unit u) {
    if (u.pronoun || danglingCondition(u.text) || !sentenceComplete(u.text)) {
      return false;
    }
    if (u.dur > 6.5) return false;
    final t = u.text;
    return u.slot == 'hook' ||
        u.slot == 'pain' ||
        t.contains('？') ||
        t.contains('?') ||
        hookWords.any(t.contains) ||
        audienceWords.any(t.contains) ||
        painWords.any(t.contains);
  }

  final hookCands = pool.where((u) => fresh(u) && hookOk(u) && u.hook >= 24).toList()
    ..sort((a, b) {
      String hk(Unit u) => clean(u.text).substring(0, min(14, clean(u.text).length));
      final r = (hookUse[hk(a)] ?? 0).compareTo(hookUse[hk(b)] ?? 0);
      if (r != 0) return r;
      return (-a.hook + max(0, a.dur - 3.5) * 4)
          .compareTo(-b.hook + max(0, b.dur - 3.5) * 4);
    });
  Unit? hookU;
  if (hookCands.isNotEmpty) {
    String hk(Unit u) => clean(u.text).substring(0, min(14, clean(u.text).length));
    final freshHooks = hookCands.where((u) => (hookUse[hk(u)] ?? 0) == 0).toList();
    hookU = (freshHooks.isNotEmpty ? freshHooks : hookCands).first;
    take(hookU);
  } else {
    notes.add('missing_hook');
  }

  // 正文填充
  final slotCycle = (angles[angleName] ?? angles['痛点型']!).skip(1).toList();
  final bodyTarget = max(0.0, target - tailDur);
  var guard = 0;
  double seqDur() => seq.fold(0.0, (a, u) => a + u.dur);
  while (seqDur() < bodyTarget && guard++ < 200) {
    final pos = seqDur();
    var want = slotCycle.isEmpty
        ? 'selling'
        : slotCycle[(seq.length - 1).clamp(0, 1 << 30) % slotCycle.length];
    if (pos < 10 && want == 'pain' && seq.length >= 2) want = 'selling';
    final u = pick(want, seq.isEmpty ? null : seq.last);
    if (u == null) break;
    if (pos + u.dur > bodyTarget + 2.0 && pos >= bodyTarget - 4.0) {
      final shorts = pool
          .where((c) => fresh(c) && c.slot != 'price' && pos + c.dur <= bodyTarget + 1.0)
          .toList();
      if (shorts.isNotEmpty) {
        shorts.sort((a, b) =>
            score(b, want, seq.last).compareTo(score(a, want, seq.last)));
        take(shorts.first);
        continue;
      }
      if (pos >= opts.totalMin - tailDur) break;
    }
    take(u);
  }
  double total() =>
      seqDur() + tailDur + 0.18 * (seq.length + tail.length) + 1.0;
  while (opts.totalMax > 0 && total() > opts.totalMax && seq.length > 2) {
    final victim = seq.skip(1).reduce((a, b) => a.dur >= b.dur ? a : b);
    seq.remove(victim);
    usedKeys.remove(victim.key);
    usedTexts.remove(victim.text);
  }
  guard = 0;
  while (opts.totalMin > 0 && total() < opts.totalMin && guard++ < 60) {
    final u = pick('selling', seq.isEmpty ? null : seq.last);
    if (u == null) break;
    if (opts.totalMax > 0 && total() + u.dur > opts.totalMax) break;
    take(u);
  }
  return AssembleResult([...seq, ...tail], angleName, notes);
}

/// 自己的字幕分块：整句按字数比例分 1-3 块轮显（移植 _subtitle_chunks）。
List<(String, double, double)> subtitleChunks(String text, double segDur) {
  final t = clean(norm(text)).replaceAll(RegExp(r'^[，。、：:；;。！？!?]+|[，。、：:；;。！？!?]+$'), '');
  if (t.length < 4) return [];
  final n = t.length <= 14 ? 1 : (t.length <= 28 ? 2 : 3);
  final per = (t.length + n - 1) ~/ n;
  final out = <(String, double, double)>[];
  for (var i = 0; i < n; i++) {
    final end = min(t.length, (i + 1) * per);
    if (i * per >= end) break;
    final part = t.substring(i * per, end).replaceAll(RegExp(r'[，。、：:；;]'), '');
    if (part.isNotEmpty) {
      out.add((part, segDur * i / n, segDur * (i + 1) / n));
    }
  }
  return out;
}
