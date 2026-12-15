# -*- coding: utf-8 -*-
"""新核心 v5.89：二创式逻辑混剪（用户2026-12-11确认方案八条落地）。

链路：入池体检+整句打标 -> 定角度选段（三分区节奏）-> 音画同点切组装
-> 渲染后转写成片自检 -> 不过自动重拼 -> 补救链保证出片+质检报告明说。
与旧核心的根本区别：旧核心校验内部选段模型，本核心校验渲染成片本身；
坏句在入池时就被逐段转写核对挡掉，选段只服务叙事角度。
"""
import hashlib, json, math, os, random, re, shutil, struct, subprocess, threading, time, uuid, wave
from pathlib import Path

import app as _app

BASE = _app.BASE
class _DynDir:
    """目录动态代理：app.OUT随用户保存目录变化，import时抄死会写错文件夹。"""
    def __init__(self, name): self._name = name
    def _p(self): return getattr(_app, self._name)
    def __truediv__(self, o): return self._p() / o
    def __str__(self): return str(self._p())
    def __fspath__(self): return str(self._p())
    def mkdir(self, **kw): return self._p().mkdir(**kw)
    def exists(self): return self._p().exists()
CACHE = _DynDir("CACHE"); OUT = _DynDir("OUT"); TMP = _DynDir("TMP")
run = _app.run; probe = _app.probe

CORE_VERSION = "5.107c"

# ---------------- 词表（通用带货口径，不绑定单一产品） ----------------
PRICE_WORDS = ["价格", "什么价", "价位", "到手价", "到手", "券后", "优惠", "划算",
               "太香", "两位数", "个位数", "包邮", "运费险", "赠品", "还送", "送你",
               "限时", "活动价", "原价", "现价", "直降", "立减", "满减", "折扣",
               "便宜", "性价比", "福利", "补贴"]
PRICE_NUM_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:元|块钱|块|毛)")
# 真金额识别（阿拉伯+中文数字）：必须带货币单位才算金额，
# 「一价格/两位数/一块电池」这类不算；「一块/两块/九块」单字+块歧义大
# （量词），不认，靠「十九块/一百块/九块九/两块钱」等无歧义形态覆盖。
_CN_DIG = "零一二三四五六七八九"
_CN_NUM = f"[{_CN_DIG}两十百千万]+"
PRICE_AMOUNT_RE = re.compile(
    r"[¥￥]\s*\d+(?:\.\d+)?"
    r"|\d+(?:\.\d+)?\s*(?:元|块钱|块|毛)"
    r"|\d+\s*块\s*\d"
    rf"|{_CN_NUM}(?:点[{_CN_DIG}]+)?\s*(?:元|块钱)"
    rf"|{_CN_NUM}块[{_CN_DIG}](?:毛)?"
    rf"|[{_CN_DIG}两]*十[{_CN_DIG}]?\s*块"
    rf"|[{_CN_DIG}两]*[百千万][{_CN_DIG}十]*\s*块"
    rf"|[{_CN_DIG}两]+毛钱")
def has_amount(text):
    """有真金额（19.9元/十九块九/一百二十八元），只有价格词不算。"""
    return bool(PRICE_AMOUNT_RE.search(_norm(text or "")))
CTA_WORDS = ["下单", "拍下", "点开", "链接", "点下方", "带走", "带回家", "入手", "购买",
             "囤", "赶紧", "冲", "看看", "试试", "直接拍", "拍就行", "别错过", "错过", "手慢",
             "刷到", "收藏", "关注", "多拍", "多搞", "拍几", "领券", "领优惠"]
CTA_STRONG = ["下单", "拍下", "点开", "点下方", "带走", "入手", "购买", "囤",
              "赶紧", "别错过", "手慢", "多拍", "领券"]
# 促单动作词（v5.75）：结尾必须有动作句。"链接/看看/收藏/没几单"不算动作——
# v5.74把"链接没几单"判成促单放行，用户实测2条结尾无促单。
ACTION_CTA = ["下单", "拍下", "直接拍", "赶紧拍", "快拍", "拍几", "多拍", "拍就行",
              "点开链接", "点链接", "点下方", "点开", "带走", "带回家", "入手",
              "购买", "囤", "去抢", "快抢", "领券", "领优惠", "赶紧冲", "冲鸭"]
EVIDENCE_WORDS = ["实测", "测试", "演示", "对比", "看看效果", "打开看看", "试一下",
                  "试给你看", "亲测", "用了一年", "用了半年", "回购", "检测",
                  "报告", "认证", "专利", "证明", "实验", "倒水", "摔", "砸",
                  "弯折", "对折", "浸泡", "计时", "测温", "称重", "量一下",
                  "连续播放", "连续使用", "跑了", "戴着", "用了", "体验", "感受",
                  "一整天", "一整夜", "整整", "足足", "亲身体验", "上手"]
PAIN_WORDS = ["烦", "麻烦", "担心", "害怕", "受不了", "难受", "问题", "毛病",
              "坏了", "漏水", "漏", "烫", "发热", "发烫", "开裂", "断裂", "断了",
              "容易断", "异味", "臭", "脏", "油腻", "粘", "卡", "慢", "耗电",
              "伤", "疼", "累", "吵", "占地方", "不好用", "不方便", "智商税",
              "踩坑", "被坑", "浪费", "后悔", "普通", "以前", "原来", "总是",
              "经常", "每次", "老是", "动不动", "没办法", "怎么办"]
HOOK_WORDS = ["为什么", "是不是", "有没有", "难道", "千万别", "不要再", "别再",
              "注意", "警告", "秘密", "真相", "没想到", "居然", "竟然", "原来",
              "如果你", "假如你", "家里有", "还在", "还在用", "看看", "听好",
              "记住", "划重点", "重点来了", "谁懂", "救命", "绝了", "离谱"]
AUDIENCE_WORDS = ["宝妈", "妈妈", "姐妹", "女生", "男生", "学生", "上班族", "打工人",
                  "租房", "宿舍", "老人", "爸妈", "孩子", "宝宝", "家庭", "家里",
                  "厨房", "办公室", "出差", "旅行", "健身", "开车", "司机",
                  "精致", "懒人", "新手", "小白", "年轻人", "中年", "宠物"]
SCENE_WORDS = ["早上", "晚上", "睡前", "出门", "回家", "上班", "下班", "做饭",
               "洗澡", "运动", "通勤", "旅行", "出差", "宿舍", "办公室", "厨房",
               "浴室", "卧室", "车里", "户外", "冬天", "夏天", "换季"]
# 八大卖点维度（阿伟课）：外观/价格/工艺成分/功能/场景/人群/使用方法/背书
TOPIC_WORDS = {
    "外观": ["颜值", "好看", "颜色", "配色", "外观", "设计", "高级感", "质感", "小巧", "轻薄", "便携", "ins"],
    "工艺": ["材质", "材料", "不锈钢", "硅胶", "编织", "加固", "加厚", "加粗", "纯手工", "工艺", "成分", "配料", "食品级", "316", "304", "陶瓷", "钛"],
    "功能": ["功能", "模式", "档位", "智能", "自动", "一键", "快速", "速热", "速冷", "保温", "保冷", "续航", "防水", "防漏", "密封", "降噪", "大容量", "容量", "功率"],
    "场景": SCENE_WORDS,
    "人群": AUDIENCE_WORDS,
    "方法": ["方法", "步骤", "先", "然后", "接着", "打开", "按下", "旋转", "拧开", "插上", "充电", "清洗", "拆洗", "安装"],
    "背书": ["认证", "检测", "报告", "专利", "品牌", "旗舰店", "工厂", "源头", "质保", "售后", "销量", "回购", "好评"],
    "耐用": ["耐用", "耐造", "结实", "不易", "不会", "不断", "不裂", "不漏", "防摔", "抗摔", "寿命", "用几年", "万次", "千次"],
}
SENSITIVE_SCARCITY = ["抢疯了", "库存快没了", "库存不多", "最后一天", "仅剩", "马上没了",
                      "卖爆了", "爆单", "手慢无", "过了今天", "明天涨价", "马上恢复原价",
                      "没几单", "剩的不多", "快没了", "只剩"]
PROMISE_WORDS = ["包退", "包换", "不好用退", "不好用包退", "无理由退", "退货包运费", "假一赔"]
PRONOUN_START = ("它", "这个", "这款", "这条", "这种", "这样", "这下", "那它", "他", "她")
CONT_START = ("但", "可是", "但是", "不过", "而", "却", "还是", "而且", "所以", "因为",
              "只要", "无论", "就算", "如果", "特别", "趁着", "除了", "除非", "虽然",
              "尽管", "既然", "以免", "为了", "还", "也", "就", "都")
INCOMPLETE_END = ("的", "就", "才", "便", "会", "能", "可", "要", "把", "被", "在", "和",
                  "与", "对", "向", "从", "由", "比", "像", "是", "上", "整", "这", "那",
                  "它", "次", "什么",
                  "还", "也", "都", "更", "最", "太", "很", "让", "跟", "往", "朝", "沿",
                  "已经", "正在", "将要", "可以", "能够", "应该", "需要", "想要", "觉得")
NEG_FRAG_RE = re.compile(r"(?<![不容很更太非没])易(断|漏|坏|裂|碎|脏|粘)")

def _clean(t):
    return re.sub(r"\s", "", t or "")

def _norm(t):
    t = t or ""
    for a, b in [("现身", "线身"), ("整页", "整夜"), ("捐流", "涓流")]:
        t = t.replace(a, b)
    return t

def _grams(t, n=2):
    t = re.sub(r"[^\w]", "", _norm(t or ""))
    return {t[i:i+n] for i in range(max(0, len(t) - n + 1))}

def text_sim(a, b):
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)

def split_sentences(text):
    return [p for p in re.split(r"(?<=[。！？；;])", text or "") if p.strip()]

def has_price(text):
    t = (text or "").replace("打折扣", "")
    return has_amount(t) or any(w in t for w in PRICE_WORDS)

def has_cta(text):
    t = text or ""
    if "连接" in t and ("点" in t or "下方" in t):
        return True
    return any(w in t for w in CTA_WORDS)

COND_START = ("如果", "假如", "要是", "只要", "除非", "虽然", "尽管", "无论", "就算", "一旦")
def dangling_condition(text):
    """条件句悬空：以如果/只要等开头却没有下文（无逗号后分句或后分句太短）。
    v5.74实测"如果你经常边充边玩手机"单独成段、后面直接跳卖点。"""
    t = _clean(_norm(text)).strip("，。、：:；;。！？!?")
    if not t.startswith(COND_START):
        return False
    raw = _norm(text or "")
    if "，" in raw or "," in raw:
        tail = re.split(r"[，,]", raw)[-1]
        return len(_clean(tail).strip("。！？!?")) < 4
    return len(t) < 16

def common_substr_len(a, b):
    a = _clean(_norm(a)).strip("，。、：:；;。！？!?")
    b = _clean(_norm(b)).strip("，。、：:；;。！？!?")
    if not a or not b:
        return 0
    best = 0; prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i-1] == b[j-1]:
                cur[j] = prev[j-1] + 1
                best = max(best, cur[j])
        prev = cur
    return best

def has_action_cta(text):
    t = text or ""
    if any(w in t for w in ACTION_CTA):
        return True
    return bool(re.search(r"(?<![没几])拍(?!照|摄|打)", t))

def has_strong_cta(text):
    t = text or ""
    if "连接" in t and ("点" in t or "下方" in t):
        return True
    return any(w in t for w in CTA_STRONG)


# v5.76：价格邻近词与促单动作句一律只许尾区（性价比中段、拍几单后接卖点教训）
PRICE_NEIGHBOR = ["性价比", "价位", "划算", "便宜", "太香", "福利", "优惠", "包邮",
                  "运费险", "赠品", "限时", "活动价", "补贴", "到手", "什么价"]
# 同义簇：同簇紧邻/多次出现算重复（颜值配色簇、尾段卖点组复读教训）
SYN_CLUSTERS = {
    "外观颜值": ["颜值", "配色", "好看", "颜色", "高级感", "质感", "耐看"],
    "芯片协议": ["全协议", "智能芯片", "温控芯片", "芯片"],
    "接口耐用": ["接口加固", "加固接口", "万次对折", "千次弯折", "抗弯折", "弯折测试"],
    "线材规格": ["2米", "两米", "加长加粗", "编织线材", "加粗编织"],
    "自动断电": ["自动断电", "充满自动", "满电自动", "涓流"],
    "发热": ["发热", "发烫", "不烫", "不发热"],
}
def clusters_of(text):
    t = _norm(text or "")
    return {k for k, ws in SYN_CLUSTERS.items() if any(w in t for w in ws)}
def clauses_of(text):
    parts = re.split(r"[，。；;、：:！？!?]", _norm(text or ""))
    return [_clean(x) for x in parts if len(_clean(x)) >= 3]
def contains_price_cta(text):
    t = _norm(text or "")
    return has_price(t) or has_action_cta(t) or any(w in t for w in PRICE_NEIGHBOR)
def fragment_sentence(s):
    """碎片/切字句（v5.76）：接头就开裂/接口做工/随便扭/留下不一样/
    不会发热发 这类无完整主谓或词被切一半的，不入池、不当钩子。"""
    t = _clean(_norm(s)).strip("，。、：:；;。！？!?")
    if len(t) < 4:
        return True
    if re.search(r"(热|烫|凉|冷)发$", t) or re.search(r"不会发$", t):
        return True  # 发烫/发热被切掉尾字
    if t.endswith(("做工", "系列", "价位", "颜值", "配色", "外观", "材质", "功能", "模式")) and len(t) <= 10:
        return True  # 名词短语收尾、无谓语
    if re.match(r"^(和|跟|与).{0,6}(一样|不同|差不多)$", t):
        return True
    if re.match(r"^(随便|任意).{1,3}$", t):
        return True
    if "时候" in t and len(t) < 15:
        return True  # 时候分句单独成段听感半截
    if len(t) < 7 and not (has_action_cta(t) or has_price(t)):
        return True  # 过短独立句多为碎片（促单/价格短句除外）
    pred = ("是", "有", "能", "会", "可以", "不会", "不用", "直接", "就", "都", "还",
            "更", "很", "太", "不", "没", "让", "给", "把", "被", "来", "去", "到",
            "用", "充", "玩", "好", "香", "值", "稳", "快", "久", "大", "小", "多",
            "少", "强", "轻", "薄", "耐", "防", "抗", "值得", "适合", "支持", "激活")
    if len(t) <= 10 and not any(w in t for w in pred) \
            and not (has_action_cta(t) or has_price(t)) \
            and not any(w in t for w in HOOK_WORDS) \
            and not (len(t) >= 9 and any(any(w in t for w in ws) for ws in TOPIC_WORDS.values())):
        return True
    return False
def is_hook_sentence(text, hook_val=0):
    """钩子判定收紧（v5.76）：卖点罗列/碎片拼接/价格促单不算钩子。"""
    t = _norm(text or "")
    core = _clean(t).strip("，。、：:；;。！？!?")
    if len(core) < 7 or fragment_sentence(t) or contains_price_cta(t):
        return False
    if _clean(t).startswith(PRONOUN_START) or dangling_condition(t):
        return False
    if not sentence_complete(t):
        return False
    cls = clauses_of(t)
    topic_hits = sum(1 for ws in TOPIC_WORDS.values() if any(w in t for w in ws))
    strong = ("？" in t or "?" in t or any(w in t for w in HOOK_WORDS)
              or any(w in t for w in AUDIENCE_WORDS))
    pain_directed = (any(w in t for w in PAIN_WORDS)
                     and any(w in t for w in ("你", "家里", "经常", "总是", "每次", "别", "不要", "为什么", "是不是", "还在")))
    if len(cls) >= 3 and topic_hits >= 3 and not strong:
        return False  # 多分句卖点罗列起头
    return bool((strong or pain_directed) and hook_val >= 24)
STRONG_PRICE_WORDS = ["价格", "什么价", "价位", "到手", "性价比", "划算", "便宜", "太香", "优惠", "券后", "活动价", "原价", "现价"]
def has_strong_price(text):
    """强价格句 = 有真金额。只有价格词（这个价格太香了/到手很划算）不算，
    否则弱价格句会冒充价格句、成片无真金额且质检查不出
    （2026-12-14合成素材实锤：19.9元长句被时长否决后弱句顶上）。
    池里只有弱价格句时走 missing_price -> TTS补句（填了价/池里有金额
    就补真金额，都没有就出片并明说，不静默假装有价格）。"""
    return has_amount(text)
def pure_tail_unit(u):
    """尾区单元纯度：价格/促单子句之后不能再接卖点子句；
    卖点子句在价格之前可容忍（全滤掉会导致成片无价格句，v5.76验收实测）。
    时长上限：普通单元6.5秒；含真金额的放宽到8.5秒（=尾区组装总上限，
    单句本身不冲破尾区），不再一票否决长金额句。不截子句：单元是静音
    边界切的整句，硬截含金额子句易出半截话；>8.5秒的金额句仍不入尾，
    由 missing_price 的TTS补句兜底（金额从池里提取）。"""
    if u.dur > (8.5 if has_amount(u.text) else 6.5):
        return False
    seen_pc = False
    for c in clauses_of(u.text):
        if contains_price_cta(c):
            seen_pc = True
        elif seen_pc and len(c) >= 6 and is_selling_sentence(c):
            return False
    return True

def sentence_complete(s):
    """整句完整度（全篇口径）：句首碎词/句尾未完成/重复词/否定残缺都算半截。"""
    t = _clean(_norm(s))
    if len(t) < 4 or fragment_sentence(s):
        return False
    core = t.rstrip("，。、：:；;。！？!?")
    if not core:
        return False
    if core[0] in "的了把被让给和与或但":
        return False
    if core.startswith(CONT_START) and len(core) < 10 and "，" not in t:
        return False
    if dangling_condition(s):
        return False
    if core.endswith("的") and "是" in core:
        pass  # 是…的 结构完整
    elif core.endswith(("好看", "耐看", "难看", "好用", "耐用", "值得买", "备用", "试试", "看看", "冲", "囤", "走", "好", "行", "对", "香", "值", "绝", "棒", "强", "快", "久", "稳", "轻", "薄", "大", "小", "多", "少", "需要", "不要", "想要")):
        pass
    elif core.endswith(INCOMPLETE_END):
        return False
    for n in (4, 3):
        for i in range(len(core) - 2 * n + 1):
            if core[i:i+n] == core[i+n:i+2*n] and core[i:i+n] not in ("试试试试",):
                return False
    if NEG_FRAG_RE.search(t):
        return False
    # 相邻重复词（口吃式）：2字词连重复且非合法叠词
    for m in re.finditer(r"(.{2})\1", core):
        w = m.group(1)
        if w not in ("试试", "看看", "慢慢", "轻轻", "好好", "天天", "次次", "人人", "家家", "刚刚", "明明", "偏偏", "渐渐", "偷偷", "悄悄", "稳稳", "牢牢", "紧紧", "满满", "足足", "整整"):
            return False
    if re.search(r"(你你|我我|他他|她她|是是|的的|了了|在在)", core):
        return False
    return True

def is_price_sentence(s):
    return has_price(s)

def is_cta_sentence(s):
    """促单句：必须有动作词（拍/下单/点链接/带走/囤），稀缺话术不算。"""
    return has_action_cta(s or "")

def is_selling_sentence(s):
    t = s or ""
    if has_price(t) or has_strong_cta(t) or has_action_cta(t):
        return False
    return any(any(w in t for w in ws) for ws in TOPIC_WORDS.values()) or \
        any(w in t for w in PAIN_WORDS)

def classify_slot(text):
    """槽位：price/cta/hook/pain/evidence/selling/other。价格一票优先。"""
    t = _norm(text or "")
    if has_price(t):
        return "price"
    if has_action_cta(t) and not any(w in t for w in EVIDENCE_WORDS):
        return "cta"
    hook_s = hook_score(t)
    pain = any(w in t for w in PAIN_WORDS)
    evid = any(w in t for w in EVIDENCE_WORDS)
    if hook_s >= 30 and (pain or "？" in t or "?" in t or any(w in t for w in AUDIENCE_WORDS)):
        return "hook"
    if evid:
        return "evidence"
    if pain and not any(any(w in t for w in ws) for k, ws in TOPIC_WORDS.items() if k != "场景"):
        return "pain"
    if any(any(w in t for w in ws) for ws in TOPIC_WORDS.values()):
        return "selling"
    if pain:
        return "pain"
    if hook_s >= 18:
        return "hook"
    return "other"

def topics_of(text):
    t = _norm(text or "")
    return {k for k, ws in TOPIC_WORDS.items() if any(w in t for w in ws)}

def hook_score(text):
    """吸引力+定向力。吸引力：提问/痛点/数字/反差；定向力：点名人群/场景。"""
    t = _norm(text or "")
    s = 0.0
    if "？" in t or "?" in t: s += 22
    if any(w in t for w in HOOK_WORDS): s += 18
    if any(w in t for w in PAIN_WORDS): s += 16
    if re.search(r"\d", t): s += 8
    if any(w in t for w in AUDIENCE_WORDS): s += 20   # 定向力
    if any(w in t for w in SCENE_WORDS): s += 10      # 定向力
    if "你" in t: s += 6
    if any(w in t for w in ["大家好", "欢迎", "今天给大家介绍", "我是", "关注我"]): s -= 30
    n = len(_clean(t))
    if 10 <= n <= 34: s += 8
    elif n > 60: s -= 10
    return s

def audience_of(texts):
    cnt = {}
    for t in texts:
        for w in AUDIENCE_WORDS:
            if w in (t or ""):
                cnt[w] = cnt.get(w, 0) + 1
    if not cnt:
        return ""
    return max(cnt, key=lambda k: cnt[k])

# ---------------- 转写与波形实测 ----------------
_REC = None
def _recognizer():
    global _REC
    if _REC is not None:
        return _REC
    _REC = _app._asr_recognizer()
    return _REC

_PCM_FILE_LOCK = threading.RLock()  # ensure_verified持锁调用_decode_pcm，须可重入
def _decode_pcm(path):
    """解码16k单声道PCM（float列表）。切点以波形实测为准，不用ASR时间戳猜。
    缓存文件原子写入+加锁：并行核对同源时旧版多线程同时写同一wav会读到半成品；
    损坏缓存自动删掉重解，不毒化后续所有批次。"""
    key = hashlib.sha1(f"pcm2|{path}|{Path(path).stat().st_mtime}|{Path(path).stat().st_size}".encode()).hexdigest()
    wav = CACHE / f"core2_{key}.wav"
    for _try in range(2):
        if not wav.exists() or wav.stat().st_size <= 44:
            with _PCM_FILE_LOCK:
                if not wav.exists() or wav.stat().st_size <= 44:
                    _tmp = CACHE / f"core2_{key}_{uuid.uuid4().hex[:8]}.wav"
                    run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-vn", "-ar", "16000", "-ac", "1", str(_tmp)])
                    os.replace(_tmp, wav)
        try:
            w = wave.open(str(wav)); n = w.getnframes(); raw = w.readframes(n); w.close()
            if len(raw) < n * 2: raise ValueError("pcm cache truncated")
            return [v / 32768.0 for v in struct.unpack(f"<{n}h", raw[:n * 2])]
        except Exception:
            try: wav.unlink()
            except Exception: pass
            if _try == 1: raise
    return []

def _transcribe_samples(samples, sr=16000):
    rec = _recognizer()
    if rec is None or not samples:
        return [], []
    s = rec.create_stream(); s.accept_waveform(sr, samples); rec.decode_stream(s)
    return list(s.result.tokens), list(s.result.timestamps)

def _transcribe_long(samples, sr=16000):
    """长音频分段转写：SenseVoice整文件转写>60秒会丢尾部（实测成片尾部促单句整段消失）。
    按静音区间在约25秒处切段逐段转写，时间戳加偏移拼接。"""
    if len(samples) <= sr * 20:
        return _transcribe_samples(samples, sr)
    ivs, _, _ = _silence_map(samples, sr)
    cuts = [0.0]
    t = 18.0
    total = len(samples) / sr
    while t < total - 8:
        cand = [(abs((a + b) / 2 - t), (a + b) / 2) for a, b in ivs
                if abs((a + b) / 2 - t) < 6 and (a + b) / 2 > cuts[-1] + 8]
        cuts.append(min(cand)[1] if cand else t)
        t = cuts[-1] + 18.0
    cuts.append(total)
    toks_all, tss_all = [], []
    for a, b in zip(cuts, cuts[1:]):
        toks, tss = _transcribe_samples(samples[int(a * sr):int(b * sr)], sr)
        toks_all.extend(toks)
        tss_all.extend([x + a for x in tss])
    if total > 15:
        a = total - 15
        toks, tss = _transcribe_samples(samples[int(a * sr):], sr)
        last_ts = tss_all[-1] if tss_all else 0
        for tok, ts in zip(toks, tss):
            if ts + a > last_ts + 0.3:
                toks_all.append(tok); tss_all.append(ts + a)
    return toks_all, tss_all

def _silence_map(samples, sr=16000):
    """10ms窗RMS，自适应阈值（20分位*2.2，下限0.004）。返回静音区间表。"""
    win = sr // 100
    rms = []
    for i in range(0, len(samples) - win, win):
        seg = samples[i:i+win]
        rms.append(math.sqrt(sum(v*v for v in seg) / win))
    if not rms:
        return [], rms, 0.01
    srt = sorted(rms)
    floor = srt[int(len(srt) * 0.2)]
    thr = max(0.004, floor * 2.2)
    ivs = []; start = None
    for i, v in enumerate(rms):
        if v < thr and start is None:
            start = i
        elif v >= thr and start is not None:
            if i - start >= 8:  # >=80ms
                ivs.append((start * 0.01, i * 0.01))
            start = None
    if start is not None and len(rms) - start >= 8:
        ivs.append((start * 0.01, len(rms) * 0.01))
    return ivs, rms, thr

def _snap_start(t, ivs, dur):
    """起点：落在t之前最近静音区间内（区间末尾前0.06预卷），保证不切字头、
    也不把上一句尾字带进来。找不到静音标token（选段降权+核对收紧）。"""
    best = None
    for ss, se in ivs:
        if se <= t + 0.08 and t - se <= 0.9:
            best = (ss, se)
    if best is not None:
        ss, se = best
        return max(0.0, max(ss, se - 0.08)), "silence"
    return max(0.0, t - 0.12), "token"

def _snap_end(t, ivs, dur, next_start=None):
    """终点：落在t之后最近静音区间内（开头后留呼吸尾巴，不超过区间中点），
    绝不伸进下一句。找不到静音只给0.18尾巴并标token。"""
    cap = dur
    if next_start is not None:
        cap = min(cap, next_start - 0.05)
    for ss, se in ivs:
        if ss >= t - 0.15 and ss - t <= 0.9:
            return min(cap, ss + min(0.20, max(0.08, (se - ss) / 2))), "silence"
    return min(cap, t + 0.18), "token"

class Unit:
    __slots__ = ("src", "start", "end", "text", "slot", "topics", "hook", "pronoun",
                 "boundary", "verified", "dup_group", "source_kind", "idx")
    def __init__(self, src, start, end, text, boundary="silence", source_kind="orig"):
        self.src = str(src); self.start = float(start); self.end = float(end)
        self.text = _norm(text); self.slot = classify_slot(text)
        self.topics = topics_of(text); self.hook = hook_score(text)
        self.pronoun = _clean(text).startswith(PRONOUN_START)
        self.boundary = boundary; self.verified = False
        self.dup_group = -1; self.source_kind = source_kind; self.idx = -1
    @property
    def dur(self):
        return self.end - self.start
    def key(self):
        return (self.src, round(self.start, 3))
    def to_dict(self):
        return {"src": Path(self.src).name, "start": round(self.start, 2),
                "end": round(self.end, 2), "text": self.text, "slot": self.slot,
                "topics": sorted(self.topics), "kind": self.source_kind}

def _units_from_tokens(path, toks, tss, ivs, dur, opts):
    """token流切整句单元：句号/长停顿断句；长句在完整分句处再分；
    每单元文本须整句完整、内部不得价格后接卖点。"""
    dur_max = float(opts.get("dur_max") or 3.0)
    # 先按句末标点与停顿切原始句
    raw = []; cur = []; cur_ts = []
    for tok, ts in zip(toks, tss):
        if cur and cur_ts and ts - cur_ts[-1] >= 0.55 and len(_clean("".join(cur))) >= 6:
            raw.append((cur, cur_ts)); cur = []; cur_ts = []
        cur.append(tok); cur_ts.append(ts)
        if tok in "。！？!?；;":
            raw.append((cur, cur_ts)); cur = []; cur_ts = []
    if cur:
        raw.append((cur, cur_ts))
    # 条件句悬空的原始句与下一句合并成完整句，不许单独成段
    merged_raw = []
    for ctoks, ctss in raw:
        prev_text = "".join(merged_raw[-1][0]) if merged_raw else ""
        if merged_raw and (dangling_condition(prev_text) or fragment_sentence(prev_text)
                           or prev_text.rstrip().endswith(("，", "、", "：", ":", "时候"))):
            pt, ps = merged_raw[-1]
            merged_raw[-1] = (pt + ctoks, ps + ctss)
        else:
            merged_raw.append((ctoks, ctss))
    raw = [r for r in merged_raw if not dangling_condition("".join(r[0]))]
    units = []
    for ctoks, ctss in raw:
        text = "".join(ctoks)
        # 长句按分句拆：每片须完整且时长尽量贴近用户每段设置（2-3秒），
        # 但整句完整优先于时长——拆不出完整分句就整句保留。
        pieces = [(ctoks, ctss)]
        span = ctss[-1] - ctss[0] if len(ctss) > 1 else 0
        if span > dur_max * 1.4:
            clauses = []; c2 = []; t2 = []
            for tok, ts in zip(ctoks, ctss):
                c2.append(tok); t2.append(ts)
                if tok in "，、：:":
                    clauses.append((c2, t2)); c2 = []; t2 = []
            if c2:
                clauses.append((c2, t2))
            merged = []; buf = None
            for c2, t2 in clauses:
                cand = (buf[0] + c2, buf[1] + t2) if buf else (c2, t2)
                ctext = "".join(cand[0])
                cdur = cand[1][-1] - cand[1][0] if len(cand[1]) > 1 else 0
                nxt_ok = sentence_complete(ctext.rstrip("，、：:"))
                if nxt_ok and cdur >= dur_max * 0.55:
                    merged.append(cand); buf = None
                else:
                    buf = cand
            if buf:
                if merged and not sentence_complete("".join(buf[0]).rstrip("，、：:")):
                    merged[-1] = (merged[-1][0] + buf[0], merged[-1][1] + buf[1])
                else:
                    merged.append(buf)
            if len(merged) > 1 and all(
                    sentence_complete("".join(m[0]).rstrip("，、：:"))
                    and not "".join(m[0]).rstrip().endswith(("，", "、", "：", ":"))
                    for m in merged):
                pieces = merged
        for ptoks, ptss in pieces:
            ptext = "".join(ptoks).strip()
            if len(_clean(ptext)) < 4:
                continue
            units.append([ptss[0], ptss[-1], ptext])
    # 边界吸附到波形静音
    out = []
    for i, (a, b, t) in enumerate(units):
        nxt = units[i+1][0] if i + 1 < len(units) else None
        st, bq1 = _snap_start(a, ivs, dur)
        en, bq2 = _snap_end(b, ivs, dur, nxt)
        if en - st < 0.5:
            continue
        out.append(Unit(path, st, en, t, boundary=("silence" if bq1 == bq2 == "silence" else "token")))
    return out

def _verify_unit(unit, samples):
    """入池核对：单独转写该段音频，与预期文本比对。切坏/含邻句尾巴的挡在池外。"""
    sr = 16000
    a = max(0, int(unit.start * sr)); b = min(len(samples), int(unit.end * sr))
    if b - a < sr * 0.3:
        return False
    toks, _ = _transcribe_samples(samples[a:b])
    got = _norm("".join(toks))
    exp = _norm(unit.text)
    if not got:
        return False
    sim = text_sim(got, exp)
    gc, ec = _clean(got), _clean(exp)
    head_ok = gc[:3] == ec[:3] or text_sim(gc[:6], ec[:6]) >= 0.4
    tail_ok = gc[-3:] == ec[-3:] or text_sim(gc[-6:], ec[-6:]) >= 0.4
    len_ratio = len(gc) / max(1, len(ec))
    if not (sim >= 0.55 and head_ok and tail_ok and 0.70 <= len_ratio <= 1.40):
        return False
    # 邻句渗入检查：把窗口向两边各放0.3秒再转写，若预期句头前/句尾后
    # 多出>=2个字，说明切点伸进了邻句（残单字的来源），不入池。
    if unit.boundary == "silence":
        return True
    ea = max(0, int((unit.start - 0.3) * sr)); eb = min(len(samples), int((unit.end + 0.3) * sr))
    if eb - ea > b - a + sr * 0.2:
        etoks, _ = _transcribe_samples(samples[ea:eb])
        egc = _clean(_norm("".join(etoks)))
        head4 = ec[:4]; tail4 = ec[-4:]
        hi = egc.find(head4); ti = egc.rfind(tail4)
        if hi >= 2 or (ti >= 0 and len(egc) - (ti + len(tail4)) >= 2):
            return False
    return True

def _pool_cache_key(items, opts):
    parts = []
    for it in items:
        p = Path(it["path"])
        try: _st = p.stat(); parts.append(f"{p}|{_st.st_mtime}|{_st.st_size}")
        except OSError: parts.append(f"{p}|missing")
    parts.append(f"dur{opts.get('dur_min')}-{opts.get('dur_max')}|core{CORE_VERSION}")
    return hashlib.sha1("|".join(parts).encode()).hexdigest()

def build_pool(items, opts, progress=None):
    cache_file = CACHE / f"core2_pool_{_pool_cache_key(items, opts)}.json"
    if cache_file.exists():
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            units = []
            for d in data["units"]:
                u = Unit(d["src"], d["start"], d["end"], d["text"],
                         boundary=d["boundary"], source_kind=d["kind"])
                u.verified = bool(d.get("verified")); u.dup_group = d["dup_group"]; u.idx = d["idx"]
                units.append(u)
            main = [u for u in units if u.source_kind == "orig"]
            if progress:
                progress(f"入池体检：命中缓存，可用{len(main)}句")
            return units, main, data["report"]
        except Exception:
            pass
    units, main, report = _build_pool_uncached(items, opts, progress)
    try:
        _tmp_cache = CACHE / f"{cache_file.name}.{uuid.uuid4().hex[:8]}.tmp"
        _tmp_cache.write_text(json.dumps({
            "units": [{"src": u.src, "start": u.start, "end": u.end, "text": u.text,
                       "boundary": u.boundary, "kind": u.source_kind,
                       "dup_group": u.dup_group, "idx": u.idx,
                       "verified": u.verified} for u in units],
            "report": report}, ensure_ascii=False), encoding="utf-8")
        os.replace(_tmp_cache, cache_file)
    except Exception as e:
        print(f"[core2] 入池缓存写入失败：{e}", flush=True)
    return units, main, report

def _save_pool_cache(units, report, items, opts):
    try:
        cache_file = CACHE / f"core2_pool_{_pool_cache_key(items, opts)}.json"
        _tmp_cache = CACHE / f"{cache_file.name}.{uuid.uuid4().hex[:8]}.tmp"
        _tmp_cache.write_text(json.dumps({
            "units": [{"src": u.src, "start": u.start, "end": u.end, "text": u.text,
                       "boundary": u.boundary, "kind": u.source_kind,
                       "dup_group": u.dup_group, "idx": u.idx,
                       "verified": u.verified} for u in units
                      if u.source_kind in ("orig", "dup")],
            "report": report}, ensure_ascii=False), encoding="utf-8")
        os.replace(_tmp_cache, cache_file)
    except Exception as e:
        print(f"[core2] 入池缓存保存失败：{e}", flush=True)

def _build_pool_uncached(items, opts, progress=None):
    """入池体检：逐源转写->整句单元->波形边界->逐段核对->去重打标。
    返回 (units, report)。report明说池里有什么、缺什么。"""
    units = []; report = {"sources": [], "rejected": 0, "slots": {}, "missing": []}
    for it in items:
        path = it["path"]
        info = probe(path); dur = float(info.get("duration") or 0)
        if dur <= 0 or not info.get("has_audio"):
            report["sources"].append({"file": Path(path).name, "error": "无音频或时长为0"})
            continue
        samples = _decode_pcm(path)
        ivs, _rms, _thr = _silence_map(samples)
        toks, tss = _transcribe_long(samples)
        cands = _units_from_tokens(path, toks, tss, ivs, dur, opts)
        kept = 0
        for u in cands:
            # 内部价格后接卖点：整段弃（拆不开就不用，防价格跑中段）
            ss = split_sentences(u.text)
            seen_price = False; bad = False
            for s in ss:
                if contains_price_cta(s):
                    seen_price = True
                elif seen_price and is_selling_sentence(s):
                    bad = True
            # 子句级混杂：价格/促单子句后接卖点子句的长单元整段弃
            _seen_pc = False
            for _c in clauses_of(u.text):
                if contains_price_cta(_c):
                    _seen_pc = True
                elif _seen_pc and len(_c) >= 6 and is_selling_sentence(_c):
                    bad = True
            if fragment_sentence(u.text):
                bad = True
            if u.dur > 8.5:
                bad = True  # 超长合并单元（整段intro）不入池，防整组复读/结构失控
            _t = u.text.rstrip()
            if bad or not all(sentence_complete(s) for s in ss if _clean(s)) \
                    or _t.endswith(("，", "、", "：", ":", "时候", "的时候")):
                report["rejected"] += 1
                continue
            units.append(u); kept += 1
        report["sources"].append({"file": Path(path).name, "duration": round(dur, 1),
                                  "candidates": len(cands), "kept": kept})
        if progress:
            progress(f"入池体检：{Path(path).name} 保留{kept}/{len(cands)}句")
    # 跨源近重复分组：同组只留边界质量最好的一条进主池，其余记dup（补救复用时可用）
    units.sort(key=lambda u: (0 if u.boundary == "silence" else 1, -u.hook))
    main = []; dup_id = 0
    for u in units:
        hit = None
        for m in main:
            if text_sim(u.text, m.text) >= 0.70 or common_substr_len(u.text, m.text) >= 9:
                hit = m; break
        if hit is not None:
            if hit.dup_group < 0:
                hit.dup_group = dup_id; dup_id += 1
            u.dup_group = hit.dup_group
            u.source_kind = "dup"
        else:
            main.append(u)
    for i, u in enumerate(units):
        u.idx = i
    clean_main = []
    for u in main:
        if any(w in u.text for w in SENSITIVE_SCARCITY):
            u.source_kind = "sensitive"
            report["sensitive_excluded"] = report.get("sensitive_excluded", 0) + 1
        else:
            clean_main.append(u)
    main = clean_main
    for u in main:
        report["slots"][u.slot] = report["slots"].get(u.slot, 0) + 1
    report["pool_seconds"] = round(sum(u.dur for u in main), 1)
    report["pool_units"] = len(main)
    report["audience"] = audience_of([u.text for u in main])
    if not any(u.slot == "price" for u in main):
        report["missing"].append("price")
    if not any(u.slot in ("cta", "price") and has_action_cta(u.text) for u in main):
        report["missing"].append("cta")
    if not any(u.slot == "hook" or u.hook >= 30 for u in main):
        report["missing"].append("hook")
    return units, main, report

# ---------------- 补救链：TTS生成补句 / 画面补 ----------------
def _tts_wav(text, out_wav):
    """生成补句音频。Windows走系统SAPI（离线、自带中文语音）；
    环境变量CORE2_TTS_CMD可指定外部命令（{text} {out}占位），供测试注入。
    失败返回False，调用方走画面补+质检明说，不编造。"""
    cmd_tpl = os.environ.get("CORE2_TTS_CMD")
    try:
        if cmd_tpl:
            cmd = cmd_tpl.replace("{text}", text).replace("{out}", str(out_wav))
            subprocess.run(cmd, shell=True, timeout=120, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return Path(out_wav).exists() and Path(out_wav).stat().st_size > 2000
        if os.name == "nt":
            esc = text.replace("'", "''")
            out_esc = str(out_wav).replace("'", "''")
            ps = ("Add-Type -AssemblyName System.Speech;"
                  "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                  "$v=$s.GetInstalledVoices()|Where-Object{$_.VoiceInfo.Culture.Name -like 'zh*'}|Select-Object -First 1;"
                  "if($v){$s.SelectVoice($v.VoiceInfo.Name)};"
                  "$s.Rate=1;"
                  f"$s.SetOutputToWaveFile('{out_esc}');"
                  f"$s.Speak('{esc}');$s.Dispose()")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                           timeout=120, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=flags)
            return Path(out_wav).exists() and Path(out_wav).stat().st_size > 2000
    except Exception as e:
        print(f"[core2] TTS生成失败：{e}", flush=True)
        return False
    return False

def _broll_visual(pool_main, rng, avoid_src=None):
    """画面补/B-roll：优先证据类单元的画面（同产品真实画面），其次任意卖点画面。"""
    cands = [u for u in pool_main if u.slot == "evidence"] or \
            [u for u in pool_main if u.slot == "selling"] or list(pool_main)
    if not cands:
        return None
    return rng.choice(cands)

def make_tts_unit(text, pool_main, rng, opts, tag):
    """TTS补句单元：新口播（真增量）+ B-roll画面。返回Unit或None。"""
    stamp = hashlib.sha1(f"{text}|{tag}|{time.time_ns()}".encode()).hexdigest()[:12]
    wav = TMP / f"core2_tts_{stamp}.wav"
    if not _tts_wav(text, wav):
        return None
    broll = _broll_visual(pool_main, rng)
    out = TMP / f"core2_tts_{stamp}.mp4"
    w, h = _app.RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    if opts.get("out_w") and opts.get("out_h"):
        w, h = int(opts["out_w"]), int(opts["out_h"])
    if broll is not None:
        # 先截出B-roll片段再循环铺满TTS时长。旧版 -t 直接限成B-roll段长，
        # TTS比画面长时价格尾被 -shortest 整段截掉（实测6秒TTS被2秒画面截成2秒）。
        clip = TMP / f"core2_tts_{stamp}_clip.mp4"
        try:
            run(["ffmpeg", "-y", "-v", "error", "-ss", f"{broll.start:.3f}",
                 "-t", f"{max(broll.dur, 0.5):.3f}", "-i", broll.src, "-an",
                 "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,setsar=1,format=yuv420p",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(clip)])
            run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(clip),
                 "-i", str(wav), "-map", "0:v", "-map", "1:a",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                 "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
                 "-shortest", str(out)])
        finally:
            try: clip.unlink()
            except Exception: pass
    else:
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x222222:s={w}x{h}:r=30",
             "-i", str(wav), "-map", "0:v", "-map", "1:a",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
             "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
             "-shortest", str(out)])
    try: Path(wav).unlink()
    except Exception: pass
    dur = float(probe(out).get("duration") or 0)
    if dur < 0.5:
        return None
    u = Unit(str(out), 0.0, dur, text, boundary="silence", source_kind="tts")
    u.verified = True
    return u

def _price_from_pool(pool_main):
    for u in pool_main:
        m = PRICE_AMOUNT_RE.search(u.text)
        if m:
            return m.group(0)
    return ""

def gen_price_cta_texts(opts, pool_main, audience):
    """缺价格/促单时的生成文案。价格以用户填写为准；没填就从池里提取；
    都没有就不编数字，用活动引导/点名人群公式。身份承诺无依据不生成。"""
    price = str(opts.get("product_price") or "").strip() or _price_from_pool(pool_main)
    notes = []
    if price:
        ptxt = price.replace("¥", "").replace("￥", "").strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", ptxt):
            ptxt = ptxt + "元"
        def _num_cn_str(a, ten_prefix=False):
            _d = "零一二三四五六七八九"
            a = a.lstrip("0") or "0"
            if len(a) == 1: return _d[int(a)]
            if len(a) == 2:
                return (("一十" if ten_prefix else "十") if a[0] == "1" else _d[int(a[0])] + "十") + ("" if a[1] == "0" else _d[int(a[1])])
            if len(a) == 3:
                rest = a[1:]
                if rest == "00": return _d[int(a[0])] + "百"
                if rest[0] == "0": return _d[int(a[0])] + "百零" + _d[int(rest[1])]
                return _d[int(a[0])] + "百" + _num_cn_str(rest, True)
            if len(a) == 4:
                rest = a[1:]
                if rest == "000": return _d[int(a[0])] + "千"
                if rest[0] == "0":
                    tail = rest.lstrip("0")
                    return _d[int(a[0])] + "千零" + (_num_cn_str(tail, True) if tail else "")
                return _d[int(a[0])] + "千" + _num_cn_str(rest, True)
            if len(a) == 5:
                hi, lo = a[:1], a[1:]
                if not lo.strip("0"): return _num_cn_str(hi) + "万"
                if lo[0] == "0": return _num_cn_str(hi) + "万零" + _num_cn_str(lo.lstrip("0"))
                return _num_cn_str(hi) + "万" + _num_cn_str(lo)
            return "".join(_d[int(c)] for c in a)
        def _num_cn(m):
            x = m.group(0); _d = "零一二三四五六七八九"
            if "." in x:
                a, b = x.split(".", 1)
                return _num_cn_str(a) + "点" + "".join(_d[int(c)] for c in b)
            return _num_cn_str(x)
        ptxt = re.sub(r"\d+(?:\.\d+)?", _num_cn, ptxt)
        price_text = f"今天下单，到手价只要{ptxt}，点开链接就能拍。"
    else:
        price_text = "今天这个价格真的很划算，点开链接看看就知道了。"
        notes.append("未填写产品价格，补句未写具体数字（不编价格）；建议在界面填写价格")
    if audience:
        cta_text = f"{audience}别错过，点开链接带回家试试。"
    else:
        cta_text = "需要的朋友点开链接，带回家试试就知道了。"
    return price_text, cta_text, notes

def gen_hook_text(opts, audience, variant=0):
    a = audience or "朋友"
    vs = [f"{a}注意了，这个问题你是不是也遇到过？",
          f"先别划走，{a}是不是也为这个发愁？",
          f"{a}听好了，选之前先看这几点。",
          f"为什么{a}都在看这个？原因很简单。"]
    return vs[variant % len(vs)]

def gen_selling_texts(opts, pool_main):
    """时长补救的卖点复述句（换说法=文本增量）。优先用户填的卖点词。"""
    pts = [p.strip() for p in re.split(r"[，,、;；\s]+", str(opts.get("selling_points") or "")) if p.strip()]
    out = []
    for p in pts[:4]:
        out.append(f"再说一遍{p}这一点，用过的人都说好。")
    if not out:
        out = ["这几点都记住了，选的时候就不容易踩坑。",
               "细节都摆在这里了，好不好用你自己判断。",
               "该说的都说清楚了，剩下的就看你需不需要。"]
    return out

# ---------------- 定角度选段（三分区节奏） ----------------
ANGLES = {
    "痛点型": {"slots": ["hook", "pain", "selling", "evidence", "selling", "evidence"],
               "desc": "痛点钩子->痛点放大->卖点解决->证据"},
    "演示型": {"slots": ["hook", "evidence", "selling", "evidence", "selling", "evidence"],
               "desc": "效果前置->演示证据->卖点"},
    "对比型": {"slots": ["hook", "pain", "evidence", "selling", "pain", "selling"],
               "desc": "以前vs现在对比->卖点"},
    "三理由型": {"slots": ["hook", "selling", "selling", "selling", "evidence"],
                 "desc": "三个购买理由并列"},
    "打消顾虑型": {"slots": ["hook", "pain", "evidence", "selling", "evidence", "selling"],
                   "desc": "顾虑提出->证据打消->卖点"},
    "场景型": {"slots": ["hook", "selling", "evidence", "selling", "pain", "evidence"],
               "desc": "场景代入->卖点->证据"},
    "价格型": {"slots": ["price", "selling", "evidence", "selling", "evidence"],
               "desc": "价格利益开头（仅价格有绝对优势时可选，默认不用）"},
}

def _boundary_dup(prev_text, text):
    a = _clean(_norm(prev_text)).rstrip("，。、：:；;。！？!?")
    b = _clean(_norm(text)).lstrip("，。、：:；;。！？!?")
    for n in (3, 2):
        if len(a) >= n and len(b) >= n and a[-n:] == b[:n]:
            return True
    return False

_PCM_CACHE = {}
def ensure_verified(u):
    """选段命中时逐段转写核对（懒核对，池构建不预跑全部）。"""
    if u.verified or u.source_kind in ("tts",):
        return True
    if u.source_kind == "rejected":
        return False
    try:
        with _PCM_FILE_LOCK:
            if u.src not in _PCM_CACHE:
                if len(_PCM_CACHE) > 6:
                    _PCM_CACHE.clear()
                _PCM_CACHE[u.src] = _decode_pcm(u.src)
            _samples = _PCM_CACHE[u.src]
        ok = _verify_unit(u, _samples)
    except Exception:
        ok = False
    if ok:
        u.verified = True
    else:
        u.source_kind = "rejected"
    return ok

def assemble(pool_main, all_units, opts, rng, target, angle_name, batch_state,
             blacklist=frozenset(), allow_reuse_level=0):
    """按角度组装一条。返回 (seq_units, info)。seq不含片头片尾。
    allow_reuse_level: 0=条内不重复; 1=允许复用dup组同义句; 2=允许条内复用整句（最后手段，质检标注）"""
    lo = float(opts.get("total_min") or 0); hi = float(opts.get("total_max") or 0)
    notes = []
    used_keys = set()
    used_texts = []
    seq = []

    def fresh(u):
        if u.key() in blacklist:
            return False
        if u.key() in used_keys:
            return allow_reuse_level >= 2
        sim_thr, sub_thr = (0.60, 6) if allow_reuse_level == 0 else (0.72, 7)
        for t in used_texts:
            if text_sim(u.text, t) >= sim_thr or common_substr_len(u.text, t) >= sub_thr:
                return False
        # 子句级复用拦截：尾段整组复读正文卖点子句（v5.75五条全犯）
        used_clauses = [c for t in used_texts for c in clauses_of(t) if len(c) >= 5]
        for c in clauses_of(u.text):
            if len(c) < 5:
                continue
            for uc in used_clauses:
                if text_sim(c, uc) >= 0.62 or common_substr_len(c, uc) >= 5:
                    return False
        # 同义簇上限：外观颜值簇最多2次、其余簇最多3次
        for cl in clusters_of(u.text):
            cnt = sum(1 for t in used_texts if cl in clusters_of(t))
            if cnt >= (2 if cl == "外观颜值" else 3):
                return False
        return True

    def take(u):
        seq.append(u); used_keys.add(u.key()); used_texts.append(u.text)

    def score(u, want_slot, prev):
        s = rng.random() * 6
        if u.slot == want_slot:
            s += 30
        elif want_slot == "selling" and u.slot == "evidence":
            s += 14
        elif want_slot == "evidence" and u.slot == "selling":
            s += 10
        elif want_slot == "pain" and u.slot == "hook":
            s += 8
        s -= used_texts.count(u.text) * 40
        # 批内新鲜度：用得越少越优先（真差异）
        s -= batch_state["unit_use"].get(u.key(), 0) * 16
        s -= batch_state["text_use"].get(_clean(u.text)[:16], 0) * 20
        # 相邻反差：话题/槽位变化加分，同话题连排扣分
        if prev is not None:
            if u.topics and prev.topics and not (u.topics & prev.topics):
                s += 7
            if u.slot == prev.slot:
                s -= 6
            if u.src != prev.src:
                s += 3
            if _boundary_dup(prev.text, u.text):
                s -= 60
            if clusters_of(u.text) & clusters_of(prev.text):
                s -= 45  # 同义簇紧邻重复扣分
        if u.pronoun and prev is None:
            s -= 100
        if u.boundary == "silence":
            s += 4
        # 时长贴近用户每段设置
        dmax = float(opts.get("dur_max") or 3.0); dmin = float(opts.get("dur_min") or 2.0)
        if dmin * 0.8 <= u.dur <= dmax * 1.5:
            s += 5
        return s

    def pick(want_slot, prev, pool=None, exclude_price=True):
        def _cands(allow_hook):
            out = []
            for u in (pool if pool is not None else pool_main):
                if not fresh(u):
                    continue
                if exclude_price and (u.slot in ("price", "cta") or contains_price_cta(u.text)):
                    continue
                if prev is None and (u.pronoun or u.slot == "price"):
                    continue
                if prev is not None and not allow_hook and u.slot == "hook":
                    continue  # 钩子句不许放到中段当普通句
                out.append(u)
            return out
        cands = _cands(False) or _cands(True)
        if not cands:
            return None
        cands.sort(key=lambda u: score(u, want_slot, prev), reverse=True)
        # 前3名随机挑，保批内差异；命中后逐段核对，坏句跳过换下一个
        top = cands[:8]
        rng.shuffle(top)
        top.sort(key=lambda u: score(u, want_slot, prev), reverse=True)
        for u in top:
            if ensure_verified(u):
                return u
        for u in cands[8:48]:
            if ensure_verified(u):
                return u
        return None

    # ---- 尾区先定：价格+促单（回答为什么买/为什么今天买）----
    # 价格候选只认真金额句（has_strong_price=has_amount）；同等新鲜度下
    # 短的优先：长金额句已可入尾（<=8.5秒），但短的更不挤尾区总时长。
    price_cands = [u for u in pool_main if has_strong_price(u.text) and fresh(u) and pure_tail_unit(u)]
    def _price_rank(u):
        return (batch_state["unit_use"].get(u.key(), 0), u.dur)
    price_cands.sort(key=_price_rank)
    price_u = next((u for u in price_cands[:12] if ensure_verified(u)), None)
    cta_cands = [u for u in pool_main if has_action_cta(u.text) and fresh(u) and pure_tail_unit(u)
                 and (price_u is None or (u.key() != price_u.key()
                      and text_sim(u.text, price_u.text) < 0.60
                      and common_substr_len(u.text, price_u.text) < 7))]
    def _cta_rank(u):
        strong = 0 if any(w in u.text for w in
                          ("拍下", "下单", "带走", "带回家", "囤", "直接拍", "赶紧拍", "入手")) else 1
        return (strong, batch_state["unit_use"].get(u.key(), 0))
    cta_cands.sort(key=_cta_rank)
    cta_u = None
    if cta_cands:
        cta_u = next((u for u in cta_cands[:12] if ensure_verified(u)), None)
    # 尾区堆叠上限：价格+促单合计约<=8.5秒（v5.75尾区13-17秒太臃肿）
    _cta_dropped_for_tail = False
    if price_u is not None and cta_u is not None and price_u.dur + cta_u.dur > 8.5:
        if has_action_cta(price_u.text):
            cta_u = None; _cta_dropped_for_tail = True
        else:
            shorter = [u for u in cta_cands if u.dur <= 8.5 - price_u.dur and ensure_verified(u)]
            cta_u = shorter[0] if shorter else cta_u
    # 价格句兼促单也另加促单收尾：结尾必须是完整促单句，不能停在价格上。
    # 例外：长金额句兼促单时再叠促单句会冲破尾区上限（实测6.8+4.3=11秒
    # 被QC判价格跑中段+时长超限），此时价格句本身带动作词收尾，不再补。
    _cta_covered = price_u is not None and has_action_cta(price_u.text) and \
        (_cta_dropped_for_tail or price_u.dur >= 6.5)
    tail = [u for u in (price_u, cta_u) if u is not None]
    tail_dur = sum(u.dur for u in tail)
    for _tu in tail:  # 尾区句子也进已用账本，正文不许再重复尾区句
        used_keys.add(_tu.key()); used_texts.append(_tu.text)
    if price_u is None:
        if not any(has_amount(u.text) for u in pool_main) and \
                any(has_price(u.text) for u in pool_main):
            notes.append("池里价格句无具体金额，走TTS补句")
        elif any(has_amount(u.text) for u in pool_main):
            notes.append("金额价格句未入选（黑名单/核对未过），走TTS补句")
        notes.append("missing_price")
    if cta_u is None and not _cta_covered:
        notes.append("missing_cta")
    elif cta_u is None and _cta_covered:
        notes.append("长金额句兼促单收尾，尾区不叠加促单句")

    # ---- 钩子（1-3秒区：吸引力+定向力，完整句，批内不重样优先）----
    angle = ANGLES[angle_name]
    hook_u = None
    if angle_name == "价格型" and price_u is not None and price_u.dur <= 6.5:
        hook_u = price_u
        tail = [u for u in tail if u.key() != price_u.key()]
        tail_dur = sum(u.dur for u in tail)
        notes.append("price_hook_angle")
    else:
        def _hook_ok(u):
            return u.dur <= 6.5 and is_hook_sentence(u.text, u.hook)
        hook_cands = [u for u in pool_main if fresh(u) and _hook_ok(u)]
        hook_cands.sort(key=lambda u: (batch_state["hook_use"].get(_clean(u.text)[:14], 0),
                                       -u.hook + max(0, u.dur - 3.5) * 4))
        if hook_cands:
            fresh_hooks = [u for u in hook_cands
                           if batch_state["hook_use"].get(_clean(u.text)[:14], 0) == 0]
            if fresh_hooks:
                hook_u = next((u for u in fresh_hooks[:8] if ensure_verified(u)), None)
                if hook_u is None:
                    notes.append("missing_hook")
            elif batch_state["hook_use"]:
                notes.append("missing_hook")  # 钩子池用完走TTS，不批内复用
            else:
                hook_u = next((u for u in hook_cands[:8] if ensure_verified(u)), None)
    if hook_u is None:
        notes.append("missing_hook")
    else:
        take(hook_u)

    # ---- 主卖点区（3-10秒：最重要卖点往前提）+ 辅助区填满 ----
    body_target = max(0.0, target - tail_dur)
    slot_cycle = angle["slots"][1:] if angle_name != "价格型" else angle["slots"][1:]
    covered_topics = set()
    guard = 0
    while sum(u.dur for u in seq) < body_target and guard < 200:
        guard += 1
        pos = sum(u.dur for u in seq)
        want = slot_cycle[(len(seq) - 1) % len(slot_cycle)] if slot_cycle else "selling"
        if pos < 10 and want == "pain" and len(seq) >= 2:
            want = "selling"  # 3-10秒区主卖点优先，不再放大痛点
        prev = seq[-1] if seq else None
        u = pick(want, prev)
        if u is None:
            break
        # 话题覆盖奖励在score外补：新话题优先已由反差项体现
        if pos + u.dur > body_target + 2.0 and pos >= body_target - 4.0:
            # 找更短的收尾候选
            shorts = [c for c in pool_main if fresh(c) and not contains_price_cta(c.text)
                      and pos + c.dur <= body_target + 1.0]
            if shorts:
                shorts.sort(key=lambda c: score(c, want, prev), reverse=True)
                u = shorts[0]
            elif pos >= (lo - tail_dur if lo else body_target):
                break
        take(u)
        covered_topics |= u.topics
    # 时长微调：超hi从中间删最长辅助段；不足lo继续补
    def total():
        return sum(u.dur for u in seq) + tail_dur + 0.18 * (len(seq) + len(tail)) + 1.0
    while hi and total() > hi and len(seq) > 2:
        mid = seq[1:]
        victim = max(mid, key=lambda u: u.dur)
        seq.remove(victim); used_keys.discard(victim.key())
        used_texts.remove(victim.text)
    if lo and total() < lo:
        guard = 0
        while total() < lo and guard < 60:
            guard += 1
            u = pick("selling", seq[-1] if seq else None)
            if u is None:
                break
            if hi and total() + u.dur > hi:
                shorts = [c for c in pool_main if fresh(c) and not contains_price_cta(c.text)
                          and total() + c.dur <= hi]
                if not shorts:
                    break
                u = min(shorts, key=lambda c: c.dur)
            take(u)
    seq_full = seq + tail
    info = {"angle": angle_name, "notes": notes, "tail_count": len(tail),
            "topics": sorted(set().union(*[u.topics for u in seq_full]) if seq_full else set()),
            "planned_dur": round(sum(u.dur for u in seq_full) + 0.18 * max(0, len(seq_full) - 1), 2),
            "hook_text": seq_full[0].text if seq_full else ""}
    return seq_full, info

# ---------------- 二创处理（v5.75，用户2026-12-14定：软件也按二创来） ----------------
def _fx_font():
    """贴纸/字幕字体：Windows微软雅黑优先，本机测试用Noto CJK。找不到就不用，
    绝不让字体问题挡住出片。"""
    for cand in (r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"):
        if Path(cand).exists():
            return cand
    return None

def _ff_escape_path(path):
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")

_STICKER_TEXT = {"hook": "注意看", "evidence": "实测", "price": "划算", "cta": "别错过", "pain": "痛点"}

_FILLER_RE = re.compile(r"^(嗯+|啊+|呃+|哦+|那个|就是说|然后呢)[，。、 ]*")
def _subtitle_chunks(text, seg_dur):
    """字幕分块（video-use）：先按标点/子句切，不切断词组；字幕文本去句首填充词；
    时长按字数比例分配。"""
    t = _clean(_norm(text)).strip("，。、：:；;。！？!?")
    t = _FILLER_RE.sub("", t)
    if len(t) < 4:
        return []
    parts = [x.strip("，。、：:；;") for x in re.split(r"[，。、；;：:]", t) if x.strip()]
    merged = []
    for part in parts:
        if merged and len(merged[-1]) + len(part) <= 14:
            merged[-1] += part
        elif len(part) <= 16:
            merged.append(part)
        else:
            n = math.ceil(len(part) / 14); per = (len(part) + n - 1) // n
            merged += [part[i*per:(i+1)*per] for i in range(n)]
    total = sum(len(x) for x in merged) or 1
    chunks = []; acc = 0.0
    for part in merged:
        d = seg_dur * len(part) / total
        chunks.append((part, acc, acc + d)); acc += d
    return chunks

def _sfx_wav(kind="pop"):
    """特效声：本地合成短促提示音（不下载素材），低音量克制使用。"""
    out = TMP / f"core2_sfx_{kind}.wav"
    if out.exists() and out.stat().st_size > 1000:
        return out
    try:
        if kind == "whoosh":
            src = "anoisesrc=d=0.35:c=pink:a=0.5"
            af = "bandpass=f=900:w=1200,afade=t=in:d=0.08,afade=t=out:st=0.12:d=0.23,volume=0.5"
        else:
            src = "sine=frequency=880:duration=0.12"
            af = "afade=t=out:st=0.02:d=0.10,volume=0.6"
        run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", src,
             "-af", af, "-ar", "48000", "-ac", "2", str(out)])
        return out if out.exists() and out.stat().st_size > 1000 else None
    except Exception:
        return None

def render_seq(seq, opts, out, intro=None, outro=None, rng=None):
    """逐段渲染+concat拼接。v5.75关键修复：输入时长只读本段（dur），
    呼吸间隙靠apad/tpad补静音/定格——v5.74输入读dur+gap，把下一句
    头0.15秒读进成片，造成切点残单字+无呼吸间隙。
    二创处理（可开关、默认开）：变速/画面推近/画中画特写/贴纸/自己的字幕，
    均整段作用，不破坏整句完整与音画同步。返回 (out, 每段有效时长列表)。"""
    rng = rng or random.Random(7)
    if not seq and not intro and not outro:
        raise ValueError("没有可渲染的片段（素材池为空）")
    units = []
    if intro:
        units.append(("__intro__", intro[0], intro[1], intro[2], None))
    for u in seq:
        units.append(("unit", u.src, u.start, u.end, u))
    if outro:
        units.append(("__outro__", outro[0], outro[1], outro[2], None))
    w, h = _app.RATIOS.get(opts.get("ratio", "9:16"), (720, 1280))
    if opts.get("out_w") and opts.get("out_h"):
        w, h = max(2, int(opts["out_w"]) // 2 * 2), max(2, int(opts["out_h"]) // 2 * 2)
    fill = opts.get("fill") or "crop"
    erchuang = opts.get("erchuang", True)
    fx = {k: bool(erchuang and opts.get(k, True)) for k in
          ("fx_sticker", "fx_sfx", "fx_speed", "fx_zoom", "fx_pip", "fx_subtitle")}
    font = _fx_font() if (fx["fx_sticker"] or fx["fx_subtitle"]) else None
    if font is None:
        fx["fx_sticker"] = fx["fx_subtitle"] = False
    crf, preset = _app.QUALITY.get(opts.get("quality", "standard"), _app.QUALITY["standard"])
    preset = "veryfast"
    if opts.get("clarity_mode") == "dynamic" and str(opts.get("crf", "")).strip() != "":
        crf = str(max(0, min(51, int(float(opts["crf"])))))
    if opts.get("fast_mode"):
        preset = "ultrafast"
    segdir = TMP / f"core2_segs_{int(time.time()*1000)}_{uuid.uuid4().hex[:8]}"
    segdir.mkdir(parents=True, exist_ok=True)
    segfiles = []; seg_jobs = []; eff_durs = []; sfx_points = []
    GAP = 0.18
    try:
        for k, (_kind, p, st, en, unit) in enumerate(units):
            info = probe(p)
            pdur = float(info.get("duration") or 0)
            if pdur:
                en = min(en, max(st + 0.2, pdur - 0.03))
            dur = max(0.2, en - st)
            # 变速：正文段整段微变速（音画同倍率，同步不破），钩子/价格/促单不变速
            speed = 1.0
            if fx["fx_speed"] and unit is not None and unit.slot in ("selling", "evidence", "pain", "other"):
                speed = rng.choice([0.97, 1.0, 1.0, 1.03])
            eff = dur / speed
            gap = GAP if k < len(units) - 1 else 0.0
            seg_dur = eff + gap
            eff_durs.append(seg_dur)
            if fx["fx_sfx"] and unit is not None and (k == 0 or unit.slot in ("hook", "price", "cta")):
                sfx_points.append((sum(eff_durs[:-1]), "whoosh" if unit.slot == "hook" else "pop"))
            sw, sh = info.get("width") or 0, info.get("height") or 0
            same_aspect = sw and sh and abs(sw / sh - w / h) < 0.02
            if same_aspect:
                base_vf = f"scale={w}:{h}"
            elif fill == "blur":
                base_vf = (f"split[va][vb];[va]scale={w//4}:{h//4}:force_original_aspect_ratio=increase,"
                           f"crop={w//4}:{h//4},boxblur=8,scale={w}:{h}[bg];"
                           f"[vb]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
                           f"[bg][fg]overlay=(W-w)/2:(H-h)/2")
            elif fill in ("pad", "color"):
                base_vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                           f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black")
            else:
                base_vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
            vf = base_vf
            # 画面推近：正文段放大12%后缓慢横移（推近感），方向逐段交替
            if fx["fx_zoom"] and unit is not None and unit.slot in ("selling", "evidence", "pain", "other"):
                zw, zh = int(w * 1.18) // 2 * 2, int(h * 1.18) // 2 * 2
                direction = 1 if k % 2 == 0 else -1
                x0 = 0.5 - 0.22 * direction; x1 = 0.5 + 0.22 * direction
                vf += (f",scale={zw}:{zh},crop={w}:{h}:"
                       f"x='(in_w-out_w)*({x0:.2f}+({x1 - x0:.2f})*min(t/{max(eff,0.5):.2f}\\,1))':"
                       f"y='(in_h-out_h)/2'")
            # 画中画特写：证据段右上角叠同段中心特写（克制，不遮主体下半部）
            if fx["fx_pip"] and unit is not None and (unit.slot == "evidence"
                    or (unit.slot == "selling" and k % 5 == 3)):
                pw = int(w * 0.34) // 2 * 2; ph = int(pw * h / w) // 2 * 2
                vf += (f",split[main][pip];[pip]crop=iw*0.62:ih*0.62:(iw-iw*0.62)/2:(ih-ih*0.62)/2,"
                       f"scale={pw}:{ph},pad={pw+6}:{ph+6}:3:3:white[pipb];"
                       f"[main][pipb]overlay={w-pw-18}:18")
            # 贴纸：按位置触发（不只绑槽位，v5.75抽帧35帧未见贴纸）：
            # 开头/价格/促单必贴，正文每4段轮贴
            _stk = None
            if unit is not None:
                if k == 0:
                    _stk = "注意看"
                elif unit.slot in _STICKER_TEXT:
                    _stk = _STICKER_TEXT[unit.slot]
                elif k % 4 == 2:
                    _stk = ("实测", "划算", "注意看")[(k // 4) % 3]
            if fx["fx_sticker"] and _stk:
                tf = segdir / f"stk_{k}.txt"
                tf.write_text(_stk, encoding="utf-8")
                vf += (f",drawtext=fontfile='{_ff_escape_path(font)}':textfile='{_ff_escape_path(tf)}':"
                       f"fontsize={max(24, int(w*0.055))}:fontcolor=white:borderw=2:bordercolor=black@0.6:"
                       f"box=1:boxcolor=0xE63B2E@0.85:boxborderw=10:x=18:y=18")
            # 自己的字幕：整句文本分块轮显，底部居中，描边醒目
            if fx["fx_subtitle"] and unit is not None:
                for ci, (part, cs, ce) in enumerate(_subtitle_chunks(unit.text, eff)):
                    tf = segdir / f"sub_{k}_{ci}.txt"
                    tf.write_text(part, encoding="utf-8")
                    vf += (f",drawtext=fontfile='{_ff_escape_path(font)}':textfile='{_ff_escape_path(tf)}':"
                           f"fontsize={max(24, int(w*0.052))}:fontcolor=0xFFE45C:borderw=3:bordercolor=black@0.85:"
                           f"box=1:boxcolor=black@0.45:boxborderw=8:"
                           f"x=(w-text_w)/2:y={int(h*0.72)}:"
                           f"enable='between(t\\,{cs*speed:.2f}\\,{ce*speed:.2f})'")
            if speed != 1.0:
                vf += f",setpts=PTS/{speed}"
            vf += f",fps=30,setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration={gap + 0.3:.2f},trim=end={seg_dur:.3f},setpts=PTS-STARTPTS"
            ln = ",dynaudnorm=f=100:g=5:p=0.9:m=20" if opts.get("loudnorm", True) else ""
            af = f"aresample=48000{ln}"
            if speed != 1.0:
                af += f",atempo={speed}"
            af += (f",afade=t=in:d=0.03,afade=t=out:st={max(0.0, eff - 0.03):.3f}:d=0.03"
                   f",apad=whole_dur={seg_dur:.3f},atrim=end={seg_dur:.3f},asetpts=PTS-STARTPTS")
            seg = segdir / f"seg_{k:03d}.mkv"  # mkv+PCM段：AAC priming会让切点逐段漂移
            venc = ["-c:v", "libx264", "-profile:v", "high", "-preset", preset, "-crf", crf]
            if opts.get("clarity_mode") == "fixed":
                venc = ["-c:v", "libx264", "-profile:v", "high", "-preset", preset,
                        "-b:v", f"{int(float(opts.get('bitrate_kbps') or 4000))}k"]
            # 输入只读本段dur，间隙由apad/tpad补（v5.74残字bug修复点）
            # 无音频源（片头/片尾常见）：补静音轨，否则该段无音频、concat整批失败
            _silent = not info.get("has_audio")
            _in_args = ["-ss", f"{st:.3f}", "-i", str(p)]
            _map_args = []
            if _silent:
                _in_args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
                _map_args = ["-map", "0:v:0", "-map", "1:a:0"]
            cmd = ["ffmpeg", "-y", "-v", "error"] + _in_args + \
                  ["-t", f"{dur:.3f}"] + _map_args + ["-vf", vf, "-af", af] + venc + \
                  ["-pix_fmt", "yuv420p", "-r", "30", "-c:a", "pcm_s16le",
                   "-ar", "48000", "-ac", "2", "-t", f"{seg_dur:.3f}", str(seg)]
            nv_cmd = None
            if _app._use_nvenc(opts):
                nv_cmd = ["ffmpeg", "-y", "-v", "error"] + _in_args + \
                          ["-t", f"{dur:.3f}"] + _map_args + ["-vf", vf, "-af", af,
                          "-c:v", "h264_nvenc", "-profile:v", "high", "-preset", "p4", "-cq", crf,
                          "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "pcm_s16le",
                          "-ar", "48000", "-ac", "2", "-t", f"{seg_dur:.3f}", str(seg)]
            seg_jobs.append((nv_cmd, cmd))
            segfiles.append(seg)
        # 段渲染并行（ffmpeg子进程）：用户20核时大幅提速，顺序由segfiles保证
        def _run_job(job):
            nv_cmd, cmd = job
            if nv_cmd is not None:
                try:
                    run(nv_cmd); return
                except Exception:
                    pass
            run(cmd)
        _threads = int(opts.get("threads") or 0)
        _workers = _threads if _threads > 0 else min(8, os.cpu_count() or 2)
        if _workers > 1 and len(seg_jobs) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=_workers) as ex:
                list(ex.map(_run_job, seg_jobs))
        else:
            for job in seg_jobs:
                _run_job(job)
        lst = segdir / "list.txt"
        lst.write_text("".join("file '" + str(s).replace("'", "'\\''") + "'\n" for s in segfiles), encoding="utf-8")
        # 拼接重编码而非copy：copy时每段AAC priming/edit list被忽略，
        # 切点逐段漂移（实测第7段漂0.6秒），帧率也可能不归一。
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
             "-c:v", "libx264", "-profile:v", "high", "-preset", preset, "-crf", crf,
             "-pix_fmt", "yuv420p", "-r", "30", "-vsync", "cfr",
             "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
             "-movflags", "+faststart", str(out)])
        # 特效声叠加（钩子/价格段开头，低音量，不填呼吸间隙）
        if sfx_points:
            try:
                _overlay_sfx(out, sfx_points)
            except Exception as e:
                print(f"[core2] 特效声叠加失败，成片无特效声：{e}", flush=True)
    finally:
        for s in segfiles:
            try: s.unlink()
            except Exception: pass
        for f in segdir.glob("*.txt"):
            try: f.unlink()
            except Exception: pass
        try: segdir.rmdir()
        except Exception: pass
    return out, eff_durs

def _overlay_sfx(final, points):
    inputs = ["-i", str(final)]
    filters = ["[0:a]volume=1[main]"]
    labels = ["[main]"]
    for i, (at, kind) in enumerate(points):
        wav = _sfx_wav(kind)
        if wav is None:
            return
        inputs += ["-i", str(wav)]
        filters.append(f"[{i+1}:a]adelay={int(at*1000)}|{int(at*1000)},volume=0.35[s{i}]")
        labels.append(f"[s{i}]")
    filters.append("".join(labels) + f"amix=inputs={len(labels)}:duration=first:dropout_transition=0[a]")
    tmpf = TMP / f"core2_sfxmix_{int(time.time()*1000)}_{uuid.uuid4().hex[:8]}.mp4"
    run(["ffmpeg", "-y", "-v", "error"] + inputs +
        ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[a]",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", str(tmpf)])
    shutil.move(str(tmpf), str(final))  # TMP与保存目录可能不同盘，replace会跨盘失败

def _mix_music(final, music_pick, opts):
    tmpf = TMP / f"core2_mus_{int(time.time()*1000)}_{uuid.uuid4().hex[:8]}.mp4"
    vol = float(opts.get("bgvol") or 0.3); fgv = float(opts.get("fgvol") or 1)
    fd = float(probe(final).get("duration") or 0)
    fgf = f"[0:a]volume={fgv}" + (f",afade=t=in:st=0:d=1,afade=t=out:st={max(0,fd-1):.2f}:d=1" if opts.get("fg_fade") else "") + "[fg]"
    bgf = f"[1:a]volume={vol}" + (f",afade=t=in:st=0:d=1,afade=t=out:st={max(0,fd-1):.2f}:d=1" if opts.get("bg_fade") else "") + "[bg]"
    run(["ffmpeg", "-y", "-i", str(final), "-stream_loop", "-1", "-i", str(music_pick),
         "-filter_complex", f"{fgf};{bgf};[fg][bg]amix=inputs=2:duration=first[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-shortest", str(tmpf)])
    shutil.move(str(tmpf), str(final))  # TMP与保存目录可能不同盘，replace会跨盘失败

# ---------------- 成片自检（转写实际成片） ----------------
def qc_output(path, opts, core_range=None, seq=None, cut_times=None):
    """成片自检v5.75：转写实际成片逐项查——时长/整句完整（含段中间残字）/
    条内重复/钩子完整/价格尾区/结尾动作促单/切点静音/帧率/敏感词。
    v5.74自检与真实缺陷脱节（残字、重复、半截钩子、稀缺句冒充促单全放行），
    本版每项都对着审计缺陷设防；查不出的（毫秒吞字、听感）不报没有。"""
    info = probe(path)
    dur = float(info.get("duration") or 0)
    lo = float(opts.get("total_min") or 0); hi = float(opts.get("total_max") or 0)
    problems = []; warns = []
    if lo and dur < lo - 0.05:
        problems.append(f"时长不足：{dur:.1f}秒 < 下限{lo:.0f}秒")
    if hi and dur > hi + 0.05:
        problems.append(f"时长超限：{dur:.1f}秒 > 上限{hi:.0f}秒")
    fps = float(info.get("fps") or 0)
    if fps and abs(fps - 30.0) > 0.6:
        problems.append(f"帧率未归一：{fps}fps（应为30）")
    samples = _decode_pcm(path)
    toks, tss = _transcribe_long(samples)
    c0, c1 = core_range or (0.0, dur)
    # 区间放宽到全片（片尾除外由调用方给c1）：v5.74区间算窄把TTS价格句切在
    # 区间外，报"无价格句"导致补救链5/5没过自检。
    core_toks = [(t, ts) for t, ts in zip(toks, tss) if c0 - 0.3 <= ts <= c1 + 0.3]
    text = _norm("".join(t for t, _ in core_toks))
    if not _clean(text):
        problems.append("成片转写为空（无口播或转写失败）")
        return {"duration": round(dur, 2), "problems": problems, "warns": warns,
                "transcript": text, "sentences": [], "hook_text": ""}
    seq_texts = [u.text for u in seq] if seq else []
    if seq_texts:
        planned = _norm("".join(seq_texts))
        sim = text_sim(text, planned)
        if sim < 0.70:
            problems.append(f"成片口播与计划不一致（相似度{sim:.2f}），可能缺句或串入邻句")
        pos = 0; missing = []
        tclean = _clean(text)
        for st in seq_texts:
            core = _clean(st).rstrip("，。、：:；;。！？!?")
            found = -1
            # 3字片段全篇找：长转写同音字/分段漂移下位置窗太严会误报缺句
            # （实测多批因此空转重拼）；真缺句时整句3字片段全无命中。
            _n = 3
            for _off in range(0, max(1, len(core) - _n + 1), 1):
                _f = tclean.find(core[_off:_off+_n])
                if _f >= 0:
                    found = _f; break
            if found < 0:
                missing.append(st)
            else:
                pos = max(pos, found + 2)
        if missing:
            if len(missing) >= 2 or sim < 0.75:
                problems.append(f"成片缺句：{missing[0]}")
            else:
                warns.append(f"疑似缺句（可能转写听错）：{missing[0]}")
        # 整句完整（全篇，含条件句悬空）
        for st in seq_texts:
            for s in split_sentences(st):
                if _clean(s) and not sentence_complete(s):
                    problems.append(f"半截话：「{s.strip()}」")
        # 条内重复（句级+子句级，含尾区复用正文）
        for i in range(len(seq_texts)):
            for j in range(i + 1, len(seq_texts)):
                if text_sim(seq_texts[i], seq_texts[j]) >= 0.60 or \
                        common_substr_len(seq_texts[i], seq_texts[j]) >= 6:
                    problems.append(f"条内重复句：「{seq_texts[i]}」≈「{seq_texts[j]}」")
                for ci in clauses_of(seq_texts[i]):
                    if len(ci) < 5:
                        continue
                    for cj in clauses_of(seq_texts[j]):
                        if len(cj) >= 5 and (text_sim(ci, cj) >= 0.62
                                             or common_substr_len(ci, cj) >= 5):
                            problems.append(f"条内重复子句：「{ci}」≈「{cj}」")
        # 同义簇紧邻重复
        for i in range(len(seq_texts) - 1):
            inter = clusters_of(seq_texts[i]) & clusters_of(seq_texts[i+1])
            if "外观颜值" in inter:
                problems.append(f"颜值配色簇紧邻重复：「{seq_texts[i]}」/「{seq_texts[i+1]}」")
        # 碎片句
        for st in seq_texts:
            if fragment_sentence(st):
                problems.append(f"碎片句：「{st}」")
        # 价格/促单只许尾区（尾区=末尾累计<=10秒的价格促单单元）
        _tail_dur = 0.0; _tail_start = len(seq)
        for i in range(len(seq) - 1, -1, -1):
            if contains_price_cta(seq[i].text) and _tail_dur + seq[i].dur <= 10.0:
                _tail_dur += seq[i].dur; _tail_start = i
            else:
                break
        for i, u in enumerate(seq):
            if i < _tail_start and contains_price_cta(u.text):
                problems.append(f"价格/促单句跑中段：「{u.text}」")
                break
        if _tail_dur > 10.0:
            problems.append(f"尾区堆叠过长：{_tail_dur:.1f}秒")
        # 钩子完整：完整句、非价格、非代词开头、非条件悬空、非纯卖点罗列
        first_u = seq[0]; first = seq_texts[0]
        if has_price(first):
            problems.append(f"钩子是价格句：「{first}」")
        if _clean(first).startswith(PRONOUN_START):
            problems.append(f"钩子代词开头无指代：「{first}」")
        if dangling_condition(first) or not sentence_complete(first):
            problems.append(f"钩子不完整：「{first}」")
        if not is_hook_sentence(first, first_u.hook):
            problems.append(f"开头不是完整钩子：「{first}」")
        # 价格位置按计划位置判（TTS补句也在seq里，不靠转写token时间猜）
        # 强价格=真金额：只有价格词的弱句不算满足，尾区无金额必须查出来。
        # 界面填了价还无金额=硬伤（problems，触发重拼）；没填价且池里
        # 也没金额时补救链已明说，QC记warn不空转重拼。
        price_idx = [i for i, u in enumerate(seq) if has_strong_price(u.text)]
        if not price_idx:
            _weak = next((u.text for u in seq if has_price(u.text)), "")
            _msg = (f"价格句无具体金额：「{_weak}」" if _weak else "无价格句（尾区无真金额）")
            if str(opts.get("product_price") or "").strip():
                problems.append(_msg)
            else:
                warns.append(_msg + "（未填写产品价格，无法补真金额）")
        else:
            if not has_amount(text):
                warns.append("成片转写未识别到金额，疑似金额句被吞或转写听错，请人工听尾区")
            head_dur = sum(u.dur for u in seq[:price_idx[0]])
            total_dur = sum(u.dur for u in seq) or 1
            if head_dur / total_dur < 0.45:
                problems.append(f"价格出现过早：第{price_idx[0]+1}句/共{len(seq)}句")
            for u in seq[price_idx[0]+1:]:
                if is_selling_sentence(u.text):
                    problems.append(f"价格后还有卖点句：「{u.text}」")
                    break
        # 结尾动作促单：最后两句内须有动作词，稀缺话术不算
        tail_units = seq[-2:]
        if not any(has_action_cta(u.text) for u in tail_units):
            problems.append(f"结尾无动作促单：「{tail_units[-1].text}」")
    else:
        if not has_price(text):
            problems.append("无价格句")
        elif not has_amount(text):
            _msg = "价格句无具体金额（成片转写只有价格词）"
            if str(opts.get("product_price") or "").strip():
                problems.append(_msg)
            else:
                warns.append(_msg + "（未填写产品价格，无法补真金额）")
        if not has_action_cta(_clean(text)[-30:]):
            problems.append("结尾无动作促单")
    # 孤立残单字（切点残字的成片证据）：单字token前后停顿明显
    residual = []
    for i, (t, ts) in enumerate(core_toks):
        if len(_clean(t)) != 1 or _clean(t) in "，。、：:；;。！？!?":
            continue
        prev_gap = ts - core_toks[i-1][1] if i > 0 else 9
        next_gap = core_toks[i+1][1] - ts if i + 1 < len(core_toks) else 9
        if prev_gap >= 0.45 and next_gap >= 0.45:
            residual.append((round(ts, 1), _clean(t)))
    if len(residual) >= 2:
        problems.append(f"疑似切点残字{len(residual)}处：{residual[:4]}")
    elif residual:
        warns.append(f"疑似残字1处（可能转写误听）：{residual}")
    # 切点静音：每个计划切点附近须有真实呼吸间隙（加了背景音乐/替换音频时跳过）
    if cut_times and not opts.get("music_on") and not opts.get("audio_on"):
        bad = qc_cuts(path, cut_times, samples=samples)
        if bad:
            problems.append(f"切点无呼吸间隙{len(bad)}处：{bad[:4]}")
    for w in SENSITIVE_SCARCITY:
        if w in text:
            problems.append(f"无证据稀缺话术：「{w}」")
    for w in PROMISE_WORDS:
        if w in text:
            warns.append(f"身份承诺话术「{w}」：请确认真实依据")
    return {"duration": round(dur, 2), "problems": problems, "warns": warns,
            "transcript": text, "sentences": seq_texts,
            "hook_text": seq_texts[0] if seq_texts else _clean(text)[:20]}

def qc_cuts(path, cut_times, samples=None):
    """切点静音查：每个切点±0.3秒内须有>=0.10秒低电平段（呼吸间隙实测）。"""
    if samples is None:
        samples = _decode_pcm(path)
    sr = 16000; win = sr // 100
    rms = []
    for i in range(0, len(samples) - win, win):
        seg = samples[i:i+win]
        rms.append(math.sqrt(sum(v*v for v in seg) / win))
    bad = []
    for ct in cut_times:
        a = max(0, int((ct - 0.45) * 100)); b = min(len(rms), int((ct + 0.45) * 100))
        run_low = 0; ok = False
        for v in rms[a:b]:
            # 阈值0.02≈-34dB：AAC+dynaudnorm底噪下真间隙RMS约0.012-0.018，
            # 0.012阈值会把真间隙全判无（实测16/16误报，ffmpeg -35dB能测到）
            run_low = run_low + 1 if v < 0.02 else 0
            if run_low >= 8:
                ok = True; break
        if not ok:
            bad.append(round(ct, 2))
    return bad

# ---------------- 批量编排 ----------------
def batch_mix2(items, opts):
    _app._set_out(opts)
    rng = random.Random(int(opts.get("seed") or (time.time_ns() % 1000000007)) + 11)
    count = max(1, int(opts.get("output_count") or 1))
    lo = float(opts.get("total_min") or 0); hi = float(opts.get("total_max") or 0)
    if lo and hi and lo > hi: lo, hi = hi, lo
    if opts.get("total_mode") not in (None, "", "range"):
        lo = hi = 0.0
    progress = opts.get("progress")
    def say(msg):
        print(f"[core2] {msg}", flush=True)
        if callable(progress):
            try:
                progress(msg, 0)
            except Exception:
                pass
    all_units, pool_main, pool_report = build_pool(items, opts, progress=say)
    say(f"入池体检完成：可用{pool_report['pool_units']}句/{pool_report['pool_seconds']}秒，"
        f"槽位{pool_report['slots']}，缺失{pool_report['missing'] or '无'}，"
        f"人群「{pool_report['audience'] or '未识别'}」")
    if not pool_main:
        raise ValueError("素材里没有可用的完整口播句（无音频或转写失败），请换带口播的素材")
    _unverified = [u for u in pool_main if not u.verified]
    if _unverified:
        say(f"逐句核对：{len(_unverified)}句（并行，核对结果会缓存）")
        from concurrent.futures import ThreadPoolExecutor
        _w = int(opts.get("threads") or 0) or min(8, os.cpu_count() or 2)
        with ThreadPoolExecutor(max_workers=max(1, _w)) as ex:
            list(ex.map(ensure_verified, _unverified))
        pool_main = [u for u in pool_main if u.source_kind != "rejected"]
        say(f"逐句核对完成：可用{len(pool_main)}句")
        if not pool_main:
            raise ValueError("素材句子逐句核对后全部不合格（切点含邻句或转写对不上），请换更清晰的口播素材")
        _save_pool_cache(all_units, pool_report, items, opts)
    audience = str(opts.get("audience") or "") or pool_report["audience"]
    intro_files = _app._dir_videos(opts.get("intro_dir")) if opts.get("intro_on") else []
    outro_files = _app._dir_videos(opts.get("outro_dir")) if opts.get("outro_on") else []
    music_files = _app._dir_videos(opts.get("music_dir")) if opts.get("music_on") else []
    audio_files = _app._dir_videos(opts.get("audio_dir")) if opts.get("audio_on") else []
    if audio_files:
        say("已选择替换音频：逻辑混剪正片口播将被替换音频覆盖，质检按成片实际音频查")
    stamp = int(time.time_ns() % 100000000000)
    batch_state = {"unit_use": {}, "text_use": {}, "hook_use": {}}
    angle_names = [a for a in ANGLES if a != "价格型"]
    if opts.get("price_hook"):
        angle_names.append("价格型")
    rng.shuffle(angle_names)
    used_targets = []
    results = []; qc_reports = []
    prev_transcripts = []
    for n in range(count):
        _app.check_stop()
        # 目标时长：区间内随机且批内互不相同（差>=2.5秒，区间不够宽时放宽到1.0）
        if lo and hi and hi > lo:
            target = rng.uniform(lo, hi)
            for _try in range(40):
                if not any(abs(target - t) < 4.0 for t in used_targets):
                    break
                target = rng.uniform(lo, hi)
            used_targets.append(target)
        elif lo:
            target = lo
        else:
            target = float(opts.get("total_duration") or 60)
        intro = outro = None; intro_dur = outro_dur = 0.0
        if intro_files:
            ip = rng.choice(intro_files) if opts.get("intro_random") else intro_files[n % len(intro_files)]
            intro_dur = float(probe(ip).get("duration") or 0)
            intro = (ip, 0.0, intro_dur)
            if opts.get("intro_included", True):
                target = max(5.0, target - intro_dur)
        if outro_files:
            op_ = rng.choice(outro_files) if opts.get("outro_random") else outro_files[n % len(outro_files)]
            outro_dur = float(probe(op_).get("duration") or 0)
            outro = (op_, 0.0, outro_dur)
            target = max(5.0, target - outro_dur)
        angle_name = angle_names[n % len(angle_names)]
        best = None  # (problems数, seq, info, qc, final_path, notes)
        blacklist = set()
        attempt_files = []
        for attempt in range(4):
            reuse_level = 0 if attempt < 3 else 1
            seq, info = assemble(pool_main, all_units, opts, rng, target, angle_name,
                                 batch_state, blacklist=frozenset(blacklist),
                                 allow_reuse_level=reuse_level)
            notes = list(info["notes"])
            # ---- 补救链 ----
            if "missing_hook" in notes:
                hu = make_tts_unit(gen_hook_text(opts, audience, n), pool_main, rng, opts, f"hook{n}")
                if hu is not None:
                    seq = [hu] + seq; notes.append("补救：TTS生成钩子句")
                elif seq:
                    notes.append("补救：无钩子句，用最强卖点句顶钩子")
            if "missing_price" in notes or "missing_cta" in notes:
                ptxt, ctxt, pnotes = gen_price_cta_texts(opts, pool_main, audience)
                notes += pnotes
                if "missing_price" in notes:
                    pu = make_tts_unit(ptxt, pool_main, rng, opts, f"price{n}")
                    if pu is not None:
                        seq = seq + [pu]; info["tail_count"] = info.get("tail_count", 0) + 1
                        notes.append("补救：TTS生成价格+促单句")
                    else:
                        notes.append("补救失败：TTS不可用，价格句缺失（请填价格或补素材）")
                elif "missing_cta" in notes:
                    cu = make_tts_unit(ctxt, pool_main, rng, opts, f"cta{n}")
                    if cu is not None:
                        seq = seq + [cu]; info["tail_count"] = info.get("tail_count", 0) + 1
                        notes.append("补救：TTS生成促单句")
                    else:
                        notes.append("补救失败：TTS不可用，促单句缺失")
            planned = sum(u.dur for u in seq)
            if lo and planned + intro_dur + outro_dur < lo:
                def _repeat_of(u):
                    for s in seq:
                        if u.key() == s.key() or text_sim(u.text, s.text) >= 0.60:
                            return True
                        if common_substr_len(u.text, s.text) >= 6:
                            return True
                        for ci in clauses_of(u.text):
                            if len(ci) >= 5 and any(len(cj) >= 5 and
                                    (text_sim(ci, cj) >= 0.62 or common_substr_len(ci, cj) >= 5)
                                    for cj in clauses_of(s.text)):
                                return True
                    return False
                _extra_cands = [u for u in pool_main if u.slot in ("selling", "evidence", "other", "pain")
                                and not contains_price_cta(u.text) and not fragment_sentence(u.text)
                                and u.key() not in blacklist and not _repeat_of(u)]
                _extra_cands.sort(key=lambda u: batch_state["unit_use"].get(u.key(), 0))
                for u in _extra_cands:
                    if planned + intro_dur + outro_dur >= lo:
                        break
                    if ensure_verified(u):
                        seq.insert(max(1, len(seq) - info.get('tail_count', 2)), u); planned += u.dur
                        notes.append("补救：未用卖点句补时长")
                # 时长补救：卖点复述TTS -> dup同义句 -> 条内复用（标注）
                for txt in gen_selling_texts(opts, pool_main):
                    if planned + intro_dur + outro_dur >= lo:
                        break
                    tu = make_tts_unit(txt, pool_main, rng, opts, f"sell{n}")
                    if tu is not None:
                        seq.insert(max(1, len(seq) - info.get('tail_count', 2)), tu); planned += tu.dur
                        notes.append("补救：TTS卖点复述补时长")
                if planned + intro_dur + outro_dur < lo:
                    dups = [u for u in all_units if u.source_kind == "dup" and u.key() not in blacklist
                            and u.slot in ("selling", "evidence") and not contains_price_cta(u.text)
                            and not fragment_sentence(u.text)
                            and all(u.key() != s.key() and text_sim(u.text, s.text) < 0.60
                                    and common_substr_len(u.text, s.text) < 6 for s in seq)]
                    rng.shuffle(dups)
                    for u in dups:
                        if planned + intro_dur + outro_dur >= lo:
                            break
                        seq.insert(max(1, len(seq) - info.get('tail_count', 2)), u); planned += u.dur
                        notes.append("补救：同义句补时长")
                if planned + intro_dur + outro_dur < lo:
                    # 不再条内复用整句（v5.75尾段整组复读主因之一）：
                    # 多生成几句TTS复述补时长，实在不够宁可短、质检明说
                    for txt in ("细节都摆在这里了，好不好用你自己判断。",
                                "该说的都说清楚了，剩下的就看你需不需要。",
                                "这几点都记住了，选的时候就不容易踩坑。",
                                "用过的人都说好，你也可以试试看。"):
                        if planned + intro_dur + outro_dur >= lo:
                            break
                        if any(text_sim(txt, s.text) >= 0.6 for s in seq):
                            continue
                        tu = make_tts_unit(txt, pool_main, rng, opts, f"sellx{n}")
                        if tu is not None:
                            seq.insert(max(1, len(seq) - info.get('tail_count', 2)), tu)
                            planned += tu.dur
                            notes.append("补救：TTS复述补时长（不条内复用）")
            if not seq:
                if best is not None:
                    say(f"第{n+1}条重拼素材已耗尽，保留上一版成片")
                    break
                raise ValueError("素材池太小，组不出一条完整视频，请补充素材或降低目标时长")
            final = TMP / f"core2_try_{stamp}_{n+1:02d}_a{attempt}.mp4"
            attempt_files.append(final)
            _out, eff_durs = render_seq(seq, opts, final, intro=intro, outro=outro, rng=rng)
            if audio_files:
                ap = rng.choice(audio_files) if opts.get("audio_random") else audio_files[n % len(audio_files)]
                tmpf = TMP / f"core2_aud_{stamp}_{n}.mp4"
                try:
                    run(["ffmpeg", "-y", "-i", str(final), "-stream_loop", "-1", "-i", ap,
                         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-shortest", str(tmpf)])
                    shutil.move(str(tmpf), str(final))
                except Exception as e:
                    notes.append(f"替换音频失败，保留原口播：{e}")
                    say(f"警告：替换音频失败，保留原口播：{e}")
            elif music_files:
                mp = rng.choice(music_files) if opts.get("music_random") else music_files[n % len(music_files)]
                try:
                    _mix_music(final, mp, opts)
                except Exception as e:
                    notes.append(f"背景音乐混入失败，成片无背景音乐：{e}")
                    say(f"警告：背景音乐混入失败：{e}")
            core_dur = sum(eff_durs) - (intro_dur if intro else 0) - (outro_dur if outro else 0)
            core_range = (intro_dur if intro else 0.0,
                          (intro_dur if intro else 0.0) + core_dur)
            _acc = 0.0; cut_times = []
            for _d in eff_durs[:-1]:
                _acc += _d; cut_times.append(_acc - 0.09)
            qc = qc_output(final, opts, core_range=core_range, seq=seq, cut_times=cut_times)
            # 批内真差异（文本相似度阈值0.65：自定，靠发布数据校准）
            sims = [text_sim(qc["transcript"], t) for t in prev_transcripts]
            if sims and max(sims) > 0.65:
                qc["problems"].append(f"批内相似度过高：{max(sims):.2f} > 0.65")
            qc["batch_sim_max"] = round(max(sims), 3) if sims else 0.0
            _dur_pen = 0
            if lo and qc["duration"] < lo:
                _dur_pen = 10 + (lo - qc["duration"])
            if hi and qc["duration"] > hi:
                _dur_pen = 10 + (qc["duration"] - hi)
            cand = (len(qc["problems"]) + _dur_pen, seq, info, qc, final, notes)
            if best is None or cand[0] < best[0]:
                best = cand
            if not qc["problems"]:
                break
            if attempt >= 1 and all("批内相似度" in x for x in qc["problems"]):
                break  # 只剩批内相似度（小池必然）不再空转重拼，问题照样记录
            # 重拼：拉黑问题相关单元（半截/重复涉及的源句），换种子再组
            for p in qc["problems"]:
                m = re.search(r"「(.+?)」", p)
                if m:
                    for u in seq:
                        if u.source_kind == "orig" and (text_sim(u.text, m.group(1)) >= 0.6
                                                        or m.group(1) in u.text):
                            blacklist.add(u.key())
            say(f"第{n+1}条自检未过（{'; '.join(qc['problems'][:3])}），自动重拼第{attempt+2}次")
        _np, seq, info, qc, try_file, notes = best
        final = OUT / (f"{Path(items[0]['path']).stem}_{n+1:02d}.mp4"
                       if opts.get("name_mode") == "first" else f"{stamp}_mix_{n+1:02d}.mp4")
        OUT.mkdir(parents=True, exist_ok=True)
        if final.exists():
            final = OUT / f"{final.stem}_{stamp}.mp4"
            _dup = 2
            while final.exists():
                final = OUT / f"{final.stem}_{_dup}.mp4"; _dup += 1
        shutil.move(str(try_file), str(final))
        for _af in attempt_files:
            try:
                if Path(_af).exists():
                    Path(_af).unlink()
            except Exception:
                pass
        # 登记批内使用（真差异账本：角度/钩子/卖点组合/单元复用）
        for u in seq:
            batch_state["unit_use"][u.key()] = batch_state["unit_use"].get(u.key(), 0) + 1
            batch_state["text_use"][_clean(u.text)[:16]] = batch_state["text_use"].get(_clean(u.text)[:16], 0) + 1
        if seq:
            batch_state["hook_use"][_clean(seq[0].text)[:14]] = batch_state["hook_use"].get(_clean(seq[0].text)[:14], 0) + 1
        prev_transcripts.append(qc["transcript"])
        results.append(str(final))
        report = {
            "file": final.name, "angle": info["angle"], "topics": info["topics"],
            "duration": qc["duration"], "target": round(target + intro_dur + outro_dur, 1),
            "problems": qc["problems"], "warns": qc["warns"], "notes": notes,
            "batch_sim_max": qc.get("batch_sim_max", 0.0),
            "hook": qc.get("hook_text", ""),
            "units": [u.to_dict() for u in seq],
            "transcript": qc["transcript"],
        }
        qc_reports.append(report)
        _save_pool_cache(all_units, pool_report, items, opts)
        logdir = CACHE / "core2_logs"; logdir.mkdir(parents=True, exist_ok=True)
        rp = logdir / f"{final.stem}.质检报告.txt"
        lines = [f"成片：{final.name}  时长：{qc['duration']}秒  角度：{info['angle']}",
                 f"批内最大文本相似度：{report['batch_sim_max']}（阈值0.65，自定待发布数据校准）"]
        if qc["problems"]:
            lines.append("未达标项（已尽力补救，照样出片）：")
            lines += [f"  - {p}" for p in qc["problems"]]
        else:
            lines.append("质检通过：时长/整句/价格尾/结尾促单/重复句/钩子/敏感词/批内差异均过。")
        lines += [f"提醒：{w}" for w in qc["warns"]]
        lines += [f"补救记录：{x}" for x in notes if x.startswith("补救") or x.startswith("未填写")]
        lines.append("盲区：毫秒级切字、画面与口播语义对位、转写听错字，本报告查不出，需人工抽查。")
        rp.write_text("\n".join(lines), encoding="utf-8")
        if qc["problems"]:
            say(f"警告：第{n+1}条质检未全过（{'; '.join(qc['problems'][:3])}），已尽力补救出片，详情见内部日志")
        if callable(progress):
            try:
                progress(str(final))
            except Exception:
                pass
    summary = {"core_version": CORE_VERSION, "pool": pool_report, "outputs": qc_reports}
    logdir = CACHE / "core2_logs"; logdir.mkdir(parents=True, exist_ok=True)
    sp = logdir / f"{stamp}_质检汇总.json"
    sp.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return results

def single_mix2(path, opts):
    """替换插入混剪（单素材）：整句重组一条，按话术顺序/角度排，不再四等分倒序。"""
    items = [{"path": path}]
    dur = float(probe(path).get("duration") or 0)
    o2 = dict(opts)
    if not o2.get("total_min"):
        o2["total_min"] = max(10.0, dur * 0.7)
    if not o2.get("total_max"):
        o2["total_max"] = dur
    o2["output_count"] = 1
    return batch_mix2(items, o2)
