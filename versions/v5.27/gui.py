import os, sys, time, traceback
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app as core
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QPushButton, QLabel, QLineEdit, QListWidget, QTextEdit, QComboBox,
    QSpinBox, QDoubleSpinBox, QCheckBox, QFileDialog, QScrollArea, QGroupBox, QFormLayout,
    QMessageBox, QTabWidget)

CARDS = [
    ("视频多项处理", "针对单视频批量处理", "op", "multi_process", "mix"),
    ("快速合成", "视频多模式快速合成", "op", "quick_synth", "mix"),
    ("有序分镜组合", "按前后逻辑合成视频", "op", "storyboard", "mix"),
    ("简易混剪", "多视频抽取混剪合成", "mode", "batch_mix", "mix"),
    ("无序混剪与合成", "随机合成素材", "mode", "batch_mix", "mix"),
    ("独立剪辑", "子目录独立混剪合成", "op", "independent", "mix"),
    ("并列双屏", "视频左右拼接", "op", "split_screen", "grid"),
    ("口播素材剪辑", "口播与场景素材剪辑", "op", "spoken_insert", "sub"),
    ("字幕卡点混剪", "一句话一个镜头", "op", "subtitle_slice", "sub"),
    ("抠像叠加", "抠像叠加其他素材上", "op", "chroma_overlay", "pic"),
    ("叠化融合", "视频叠化背景之上", "op", "overlay_blend", "mix"),
    ("简易合成", "多视频合成一起", "mode", "concat", "mix"),
    ("替换插入混剪", "间隔插入其他视频", "op", "single_mix", "mix"),
    ("素材循环展示", "显示三个画面展示位置", "op", "cycle_display", "light"),
    ("上下分屏", "视频上下拼接", "op", "three_screen", "grid"),
    ("全自动盘点", "盘点视频批量制作", "op", "inventory", "light"),
    ("有序混剪与合成", "按顺序混剪或合成", "op", "same_order", "mix"),
    ("视频循环合成", "视频循环到指定时长", "op", "loop_synth", "mix"),
    ("音频混剪合成", "多个音频顺序随机组合", "op", "audio_mix", "sub"),
    ("批量分割", "按片段批量导出", "mode", "split", "split"),
    ("镜头拆分", "按镜头自动切分", "op", "scene_split", "split"),
    ("停顿分割", "按语气停顿切分", "op", "silence_split", "split"),
    ("视频裁剪", "多模式裁剪画面", "op", "video_crop_modes", "split"),
    ("字幕烧录", "SRT字幕烧进画面", "op", "subtitle_burn", "sub"),
    ("提取音频", "从视频提取声音", "op", "extract_audio", "sub"),
    ("图片转视频", "图片生成动态视频", "op", "image_to_video", "pic"),
    ("直播切片整理", "整理直播切片素材", "op", "live_slice", "pic"),
    ("多屏拼接", "多画面同屏展示", "mode", "grid", "grid"),
    ("草稿清单", "导出剪辑清单", "op", "draft_manifest", "light"),
    ("格式转换", "转换视频格式", "op", "convert", "light"),
    ("压缩视频", "减小文件体积", "op", "compress", "light"),
    ("提取帧", "抽取视频画面帧", "op", "extract_frames", "pic"),
    ("响度统一", "统一音频响度", "op", "audio_normalize", "sub"),
]
CATS = [("全部", "all"), ("合成与混剪", "mix"), ("分割与裁剪", "split"), ("配音与字幕", "sub"), ("图文与切片", "pic"), ("宫格与其他", "grid"), ("轻量辅助", "light")]

class Worker(QThread):
    log = Signal(str)
    done = Signal(list)
    failed = Signal(str)
    def __init__(self, kind, payload, opname):
        super().__init__()
        self.kind, self.payload, self.opname = kind, payload, opname
    def stamp(self):
        t = time.localtime()
        return f"{t.tm_hour}时{t.tm_min:02d}分{t.tm_sec:02d}秒"
    def run(self):
        try:
            if self.kind == "scan":
                items = core.scan(self.payload)
                self.done.emit(items)
                return
            opts = self.payload["options"]
            if self.kind == "export" and opts.get("mode") == "batch_mix":
                total = max(1, int(opts.get("output_count") or 1))
                allf = []
                for i in range(1, total + 1):
                    o = dict(opts); o["output_count"] = 1; o["seed"] = int(time.time() * 1000) + i * 7919
                    p = {"items": self.payload["items"], "options": o}
                    files = core.do_export(p)
                    allf += files
                    self.log.emit(f"{self.stamp()} [{self.opname}] 导出第：{i}个视频成功")
                self.done.emit(allf)
                return
            if self.kind == "op":
                files = core.do_op(self.payload)
            else:
                files = core.do_export(self.payload)
            for f in files:
                self.log.emit(f"{self.stamp()} [{self.opname}] 合成成功：{os.path.basename(str(f))}")
            self.done.emit(files)
        except Exception as e:
            self.failed.emit(str(e))

class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AI可视化批量剪辑 v5.27")
        self.resize(1400, 900)
        self.items = []
        self.kind, self.value, self.opname = "mode", "batch_mix", "简易混剪"
        self.worker = None
        self.build()
    def build(self):
        root = QWidget(); self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        top = QHBoxLayout()
        title = QLabel("AI可视化批量剪辑 v5.27　本地处理 · 素材不上传")
        title.setStyleSheet("font-size:20px;font-weight:bold;color:#0799ad")
        top.addWidget(title); top.addStretch()
        lay.addLayout(top)
        tabs = QHBoxLayout()
        self.cat_btns = []
        for name, cat in CATS:
            b = QPushButton(name); b.setCheckable(True)
            b.clicked.connect(lambda _, c=cat: self.set_cat(c))
            tabs.addWidget(b); self.cat_btns.append((cat, b))
        tabs.addStretch(); lay.addLayout(tabs)
        self.card_box = QWidget(); self.card_grid = QGridLayout(self.card_box)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setWidget(self.card_box); sc.setMaximumHeight(300)
        lay.addWidget(sc)
        self.set_cat("all")
        mid = QHBoxLayout()
        left = QVBoxLayout()
        row = QHBoxLayout()
        self.folder_edit = QLineEdit(); self.folder_edit.setPlaceholderText("选好的素材文件夹会显示在这里")
        pick = QPushButton("选择文件夹导入"); pick.clicked.connect(self.pick_folder)
        row.addWidget(self.folder_edit); row.addWidget(pick); left.addLayout(row)
        self.listw = QListWidget(); left.addWidget(self.listw)
        mid.addLayout(left, 2)
        right = QScrollArea(); right.setWidgetResizable(True)
        panel = QWidget(); form = QFormLayout(panel)
        self.mode_combo = QComboBox()
        for label, val in [("批量混剪", "batch_mix"), ("批量分割", "split"), ("片段拼接", "concat"), ("多屏拼接", "grid")]: self.mode_combo.addItem(label, val)
        form.addRow("剪辑模式", self.mode_combo)
        self.output_count = QSpinBox(); self.output_count.setRange(1, 500); self.output_count.setValue(5)
        form.addRow("生成数量", self.output_count)
        self.total_min = QSpinBox(); self.total_min.setRange(0, 3600); self.total_min.setValue(60)
        self.total_max = QSpinBox(); self.total_max.setRange(0, 3600); self.total_max.setValue(118)
        r = QHBoxLayout(); r.addWidget(self.total_min); r.addWidget(QLabel("到")); r.addWidget(self.total_max); r.addWidget(QLabel("秒随机"))
        form.addRow("成品时长", r)
        self.dur_min = QDoubleSpinBox(); self.dur_min.setRange(0.2, 60); self.dur_min.setValue(2)
        self.dur_max = QDoubleSpinBox(); self.dur_max.setRange(0.2, 60); self.dur_max.setValue(3)
        r = QHBoxLayout(); r.addWidget(self.dur_min); r.addWidget(QLabel("到")); r.addWidget(self.dur_max)
        form.addRow("每段时长", r)
        self.smart_dur = QCheckBox("智能选取片段（避黑屏/静止，按成品时长自动拼满）"); self.smart_dur.setChecked(True)
        form.addRow("片段选取", self.smart_dur)
        self.add_dirs = {}
        for key, label in [("intro", "加片头"), ("outro", "加片尾"), ("music", "加背景音乐"), ("audio", "替换音频")]:
            c = QCheckBox(label); e = QLineEdit(); e.setPlaceholderText("选择目录")
            b = QPushButton("选择目录"); b.clicked.connect(lambda _, ed=e: self.pick_dir(ed))
            r = QHBoxLayout(); r.addWidget(c); r.addWidget(e); r.addWidget(b)
            form.addRow("", r); self.add_dirs[key] = (c, e)
        self.bgvol = QDoubleSpinBox(); self.bgvol.setRange(0, 2); self.bgvol.setSingleStep(0.1); self.bgvol.setValue(0.3)
        form.addRow("背景音量", self.bgvol)
        self.ratio = QComboBox(); self.ratio.addItems(["9:16", "16:9", "1:1", "4:3", "3:4", "原比例"])
        form.addRow("画面比例", self.ratio)
        self.quality = QComboBox()
        for label, val in [("高清", "high"), ("标准", "medium"), ("小文件", "small")]: self.quality.addItem(label, val)
        form.addRow("清晰度", self.quality)
        self.duration_mode = QComboBox()
        for label, val in [("随机抽取", "random"), ("百分比抽取", "percent"), ("智能选段", "smart")]: self.duration_mode.addItem(label, val)
        form.addRow("时长抽取", self.duration_mode)
        self.transition = QComboBox()
        for label, val in [("无转场", "none"), ("淡入淡出", "fade"), ("叠化", "dissolve"), ("左滑", "slideleft"), ("擦除", "wipeleft")]: self.transition.addItem(label, val)
        form.addRow("转场", self.transition)
        self.flip = QComboBox()
        for label, val in [("不翻转", "none"), ("左右翻转", "flip"), ("随机翻转", "random"), ("间隔翻转", "interval")]: self.flip.addItem(label, val)
        form.addRow("左右翻转", self.flip)
        self.color = QComboBox()
        for label, val in [("原色", "none"), ("鲜艳", "vivid"), ("暖色", "warm"), ("冷色", "cool"), ("柔和", "soft"), ("黑白", "bw")]: self.color.addItem(label, val)
        form.addRow("调色", self.color)
        self.checks = {}
        for key, label, default in [("unordered", "无序混剪", False), ("smart_dedupe", "智能去重", True),
            ("hook_first", "钩子优先", True), ("quality_gate", "质量门槛", True), ("vary_outputs", "每条差异化", True),
            ("skip_silence", "跳过静音段", False), ("scene_snap", "镜头切点对齐", False),
            ("beat_sync", "节拍卡点", False), ("loudnorm", "响度统一", False), ("no_repeat", "素材不重复", False)]:
            c = QCheckBox(label); c.setChecked(default); self.checks[key] = c; form.addRow("", c)
        self.outdir = QLineEdit(); ob = QPushButton("选择"); ob.clicked.connect(self.pick_outdir)
        r = QHBoxLayout(); r.addWidget(self.outdir); r.addWidget(ob); form.addRow("保存目录", r)
        self.image_path = QLineEdit(); ib = QPushButton("选择"); ib.clicked.connect(lambda: self.pick_file(self.image_path))
        r = QHBoxLayout(); r.addWidget(self.image_path); r.addWidget(ib); form.addRow("图片/音频文件", r)
        self.srt_path = QLineEdit(); sb = QPushButton("选择"); sb.clicked.connect(lambda: self.pick_file(self.srt_path))
        r = QHBoxLayout(); r.addWidget(self.srt_path); r.addWidget(sb); form.addRow("字幕文件", r)
        self.subtitle = QLineEdit(); form.addRow("字幕文字", self.subtitle)
        right.setWidget(panel); mid.addWidget(right, 1)
        lay.addLayout(mid)
        bottom = QHBoxLayout()
        self.logw = QTextEdit(); self.logw.setReadOnly(True); bottom.addWidget(self.logw, 2)
        go = QPushButton("开始导出"); go.setStyleSheet("font-size:26px;padding:18px;background:#00b7c8;color:white")
        go.clicked.connect(self.start_export); self.go_btn = go
        vb = QVBoxLayout(); vb.addWidget(go)
        ob2 = QPushButton("打开输出文件夹"); ob2.clicked.connect(self.open_out); vb.addWidget(ob2)
        bottom.addLayout(vb)
        lay.addLayout(bottom)
    def set_cat(self, cat):
        for c, b in self.cat_btns: b.setChecked(c == cat)
        while self.card_grid.count():
            w = self.card_grid.takeAt(0).widget()
            if w: w.deleteLater()
        cards = [x for x in CARDS if cat == "all" or x[4] == cat]
        for i, (name, desc, kind, value, _c) in enumerate(cards):
            b = QPushButton(f"{name}\n{desc}")
            b.setMinimumHeight(64)
            b.clicked.connect(lambda _, k=kind, v=value, n=name: self.set_func(k, v, n))
            self.card_grid.addWidget(b, i // 4, i % 4)
    def set_func(self, kind, value, name):
        self.kind, self.value, self.opname = kind, value, name
        if kind == "mode": self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(value)))
        self.log(f"已选择功能：{name}")
    def log(self, t):
        self.logw.append(str(t))
    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "选择素材文件夹")
        if not d: return
        self.folder_edit.setText(d)
        self.log("正在导入素材…")
        self.worker = Worker("scan", d, "导入")
        self.worker.done.connect(self.scan_done); self.worker.failed.connect(self.failed)
        self.worker.start()
    def scan_done(self, items):
        self.items = items
        self.listw.clear()
        for it in items:
            dur = it.get("duration") or 0
            self.listw.addItem(f"{it.get('name') or os.path.basename(it.get('path',''))}　{dur:.1f}秒")
        self.log(f"导入完成：{len(items)} 条素材")
    def pick_dir(self, edit):
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if d: edit.setText(d)
    def pick_outdir(self):
        d = QFileDialog.getExistingDirectory(self, "选择保存目录")
        if d: self.outdir.setText(d)
    def pick_file(self, edit):
        f, _ = QFileDialog.getOpenFileName(self, "选择文件")
        if f: edit.setText(f)
    def open_out(self):
        d = self.outdir.text().strip() or str(core.OUT)
        os.makedirs(d, exist_ok=True)
        if sys.platform.startswith("win"): os.startfile(d)
        else: os.system(f'xdg-open "{d}" >/dev/null 2>&1 &')
    def options(self):
        o = {"mode": self.mode_combo.currentData(), "ratio": self.ratio.currentText(),
             "quality": self.quality.currentData(), "duration_mode": ("smart" if self.smart_dur.isChecked() else self.duration_mode.currentData()),
             "dur_min": self.dur_min.value(), "dur_max": self.dur_max.value(), "percent": 20,
             "start_strategy": "random", "output_count": self.output_count.value(),
             "segments_per_output": 3, "total_min": self.total_min.value(),
             "total_max": self.total_max.value(), "total_duration": 0, "output_dir": self.outdir.text().strip(),
             "transition": self.transition.currentData(), "flip": self.flip.currentData(),
             "color_preset": self.color.currentData(), "subtitle": self.subtitle.text(),
             "image_path": self.image_path.text().strip(), "srt_path": self.srt_path.text().strip(),
             "fill": "blur", "clarity_mode": "dynamic", "crf": 23, "bitrate_kbps": 5000, "grid_cols": 2,
             "freeze": 0, "fade": 0, "loop": 1}
        for k, c in self.checks.items(): o[k] = c.isChecked()
        for k, (c, e) in self.add_dirs.items(): o[k + "_on"] = c.isChecked(); o[k + "_dir"] = e.text().strip()
        o["bgvol"] = self.bgvol.value()
        if self.kind == "op": o["op"] = self.value
        return o
    def start_export(self):
        if not self.items and self.value not in ("image_to_video", "text_video"):
            QMessageBox.warning(self, "提示", "先选择文件夹导入素材"); return
        payload = {"items": [{"path": x["path"], "segments": x.get("segments")} for x in self.items], "options": self.options()}
        self.go_btn.setEnabled(False)
        self.log(f"开始导出：{self.opname}")
        self.worker = Worker("op" if self.kind == "op" else "export", payload, self.opname)
        self.worker.log.connect(self.log); self.worker.done.connect(self.export_done); self.worker.failed.connect(self.failed)
        self.worker.start()
    def export_done(self, files):
        self.go_btn.setEnabled(True)
        self.log(f"导出完成，共 {len(files)} 个文件")
    def failed(self, e):
        self.go_btn.setEnabled(True)
        self.log(f"失败：{e}")

def main():
    app = QApplication(sys.argv)
    w = Main(); w.show()
    if "--selftest" in sys.argv:
        items = core.scan(sys.argv[sys.argv.index("--selftest") + 1])
        w.scan_done(items)
        w.total_min.setValue(5); w.total_max.setValue(8); w.output_count.setValue(2)
        payload = {"items": [{"path": x["path"], "segments": x.get("segments")} for x in items], "options": w.options()}
        files = core.do_export(payload)
        print("SELFTEST", [round(core.probe(f)["duration"], 2) for f in files])
        return
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
