import os, sys, traceback
_tb = traceback
# 崩溃日志：pythonw 无控制台，启动/导入期异常默认静默闪退。
# 必须在其他 import 之前装好钩子，导入错误也能写 crash.log 并弹窗。
def _crash_log(exc_type, exc, tb):
    try:
        _dir = os.path.dirname(os.path.abspath(__file__))
        _text = "".join(_tb.format_exception(exc_type, exc, tb))
        with open(os.path.join(_dir, "crash.log"), "a", encoding="utf-8") as _f:
            _f.write("\n==== " + __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " ====\n" + _text)
        if sys.platform.startswith("win"):
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, "软件启动出错，错误已写入程序目录 crash.log。\n\n" + _text[-800:], "AI批量混剪 出错", 0x10)
    except Exception:
        pass
sys.excepthook = _crash_log
import time, threading, zipfile, subprocess, shutil, hashlib, math, random, tempfile
import urllib.request, urllib.error
from pathlib import Path
import json
# 程序目录：打包成 exe 时取 exe 所在目录，源码运行取 gui.py 所在目录。
BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
ICON_PATH = BASE_DIR / "assets" / "app_icon.png"
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app as core
import license_core
import update_check
from version import APP_VERSION

def _log_swallowed(where, exc):
    """有意兜底但不能无声吞掉的异常：写 crash.log 留痕，界面照常走兜底分支。"""
    try:
        with open(BASE_DIR / "crash.log", "a", encoding="utf-8") as _f:
            _f.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} [{where}] ====\n"
                     f"{type(exc).__name__}: {exc}\n")
    except Exception:
        pass  # 日志本身写不了（目录只读等）不能反过来把软件带崩
from PySide6.QtCore import Qt, QThread, Signal, QUrl, QEvent, QTimer, QPropertyAnimation, QVariantAnimation, QEasingCurve, QPoint, QRect, QPointF, QRectF, QObject
from PySide6.QtGui import (QDesktopServices, QIcon, QPixmap, QImage, QPainter, QPainterPath, QColor, QPen,
    QShortcut, QKeySequence, QPalette, QLinearGradient, QRadialGradient, QFont, QBrush)
from PySide6.QtWidgets import QGraphicsOpacityEffect
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QPushButton, QLabel, QLineEdit, QListWidget, QTextEdit, QPlainTextEdit, QComboBox,
    QSpinBox, QDoubleSpinBox, QCheckBox, QFileDialog, QScrollArea, QGroupBox, QFormLayout,
    QMessageBox, QTabWidget, QDialog, QRadioButton, QButtonGroup, QProgressBar, QFrame,
    QTableWidget, QTableWidgetItem, QListWidgetItem, QStackedWidget, QSizePolicy, QMenu)

# ---- 下拉菜单 Menu 动效（liquidglass /docs/menu，quick tempo：开250ms/关200ms）----
# 按钮玻璃长成菜单：弹出层从触发器高度/位置胀开到菜单尺寸并淡入，条目随之落位；
# Qt 无真折射形变，用几何+透明度弹簧近似（OutBack 过冲约 1/7 再回落）。
MENU_OPEN_MS = 250
MENU_CLOSE_MS = 200
MENU_SIDE_OFFSET = 8

def _glass_grow(widget, anchor_rect=None):
    """弹出层生长动画：从锚点（触发器）高度胀到自身尺寸，250ms OutBack。"""
    try:
        end = widget.geometry()
        start_h = anchor_rect.height() if anchor_rect else 48
        start = QRect(end.x(), end.y(), end.width(), max(24, min(start_h, end.height())))
        widget.setWindowOpacity(0.0)
        for prop, s, e in (("geometry", start, end), ("windowOpacity", 0.0, 1.0)):
            anim = QPropertyAnimation(widget, prop.encode(), widget)
            anim.setDuration(MENU_OPEN_MS); anim.setStartValue(s); anim.setEndValue(e)
            anim.setEasingCurve(QEasingCurve.OutBack if prop == "geometry" else QEasingCurve.OutCubic)
            anim.start(QPropertyAnimation.DeleteWhenStopped)
    except Exception:
        try: widget.setWindowOpacity(1.0)
        except Exception: pass

class GlassComboBox(QComboBox):
    """下拉选择：胶囊触发器 + 圆角24玻璃菜单卡，弹出时玻璃长成菜单。宽封顶320不拉整行。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMaximumWidth(320)
    def showPopup(self):
        super().showPopup()
        view = self.view()
        popup = view.window() if view else None
        if popup is not None:
            # sideOffset 8：菜单与触发器留 8px 间隙（下方放得下时）
            try:
                geo = popup.geometry()
                anchor = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
                if geo.y() >= anchor.bottom() - 2:
                    popup.move(geo.x(), anchor.bottom() + MENU_SIDE_OFFSET)
                _glass_grow(popup, anchor)
            except Exception:
                pass


class GlassMenu(QMenu):
    """右键/结构菜单：同款玻璃卡，弹出生长、子菜单同规格（QSS 统一）。"""
    def showEvent(self, event):
        super().showEvent(event)
        _glass_grow(self)

CARDS = [
    ("视频多项处理", "针对单视频批量处理", "op", "multi_process", "mix"),
    ("快速合成", "视频多模式快速合成", "op", "quick_synth2", "mix"),
    ("有序分镜组合", "按前后逻辑合成视频", "op", "storyboard_folders", "mix"),
    ("简易混剪", "多视频抽取混剪合成", "mode", "batch_mix", "mix"),
    ("无序混剪与合成", "随机合成素材", "mode", "batch_mix", "mix"),
    ("独立剪辑", "子目录独立混剪合成", "op", "independent", "mix"),
    ("并列双屏", "视频左右拼接", "op", "leftright_screen", "grid"),
    ("口播素材剪辑", "口播与场景素材剪辑", "op", "spoken_edit", "sub"),
    ("字幕卡点混剪", "一句话一个镜头", "op", "subtitle_mix", "sub"),
    ("抠像叠加", "抠像叠加其他素材上", "op", "chroma_overlay", "pic"),
    ("叠化融合", "视频叠化背景之上", "op", "overlay_blend", "mix"),
    ("简易合成", "多视频合成一起", "op", "simple_synth", "mix"),
    ("替换插入混剪", "间隔插入其他视频", "op", "single_mix", "mix"),
    ("素材循环展示", "显示三个画面展示位置", "op", "cycle_display2", "light"),
    ("上下分屏", "视频上下拼接", "op", "updown_screen", "grid"),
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
    ("静音剪除", "自动剪掉没说话的片段", "op", "silence_cut", "split"),
    ("字幕选段", "选一段字幕剪出对应视频", "op", "subtitle_clip", "sub"),
    ("长视频切片", "长视频自动剪出高光短片", "op", "auto_highlight", "pic"),
    ("无损快剪", "不重编码快速裁剪片段", "op", "lossless_trim", "split"),
    ("字幕生成校正", "自动生成字幕并修错字", "op", "caption_fix", "sub"),
    ("配置合成", "写一份配置自动合成视频", "op", "config_render", "mix"),
    ("主题成片", "输入主题自动生成短视频", "op", "topic_video", "light"),
    ("时间轴编辑", "片段排序删段改起止导出", "dialog", "timeline", "pro"),
    ("字幕编辑", "逐句改字改时间导出烧录", "dialog", "caption_editor", "pro"),
    ("逐字稿剪辑", "勾选文字稿句子剪视频", "dialog", "transcript", "pro"),
    ("浮空影片框", "羽化边缘画中画浮空框", "op", "motion_floating", "pro"),
    ("透视环绕", "直式透视环绕运镜", "op", "motion_perspective", "pro"),
    ("双面板背景", "主片加双直式面板背景", "op", "motion_dual_panel", "pro"),
    ("人名条", "底部名字加副标题条", "op", "lower_third", "pro"),
    ("关键帧运镜", "推近拉远左右移动", "op", "keyframe_motion", "pro"),
    ("调色预设", "电影感日系港风等一键调色", "op", "color_preset", "pro"),
    ("字幕样式", "大字描边逐字高亮等样式", "op", "subtitle_style", "pro"),
    ("预设包套用", "调色字幕转场一键组合", "op", "preset_apply", "pro"),
    ("AI指令合成", "JSON命令清单批量剪辑", "op", "ai_commands", "pro"),
    ("剪口头禅", "自动剪嗯啊那个等填充词", "op", "filler_cut", "pro"),
    ("自动配乐", "音乐混入人声自动闪避", "op", "auto_music", "pro"),
    ("变速", "慢动作或快进音画同步", "op", "speed", "pro"),
    ("画面防抖", "稳定手持晃动画面", "op", "stabilize", "pro"),
    ("人声降噪", "去底噪人声更干净", "op", "audio_denoise", "pro"),
    ("LUT调色", "套用.cube调色文件", "op", "lut_apply", "pro"),
    ("转场大全", "38种转场拼接素材", "op", "transition_pack", "pro"),
    ("文字动画", "标题文字动画入场", "op", "text_animation", "pro"),
    ("贴纸水印", "图片贴纸贴到画面", "op", "sticker_overlay", "pro"),
    ("画中画", "第二条素材小窗叠加", "op", "pip_overlay", "pro"),
    ("画布填充", "横竖转换背景填充", "op", "canvas_fill", "pro"),
    ("音频波形图", "声音画成波形视频", "op", "audio_waveform", "pro"),
    ("音量包络", "音量随时间变化", "op", "volume_envelope", "pro"),
    ("变速曲线", "分段变速慢动作", "op", "speed_curve", "pro"),
    ("滤镜大全", "20种一键滤镜", "op", "filter_pack", "pro"),
    ("字幕动画", "字幕动画入场烧录", "op", "subtitle_animation", "pro"),
    ("导出规格", "抖音B站小红书规格", "op", "export_preset", "pro"),
    ("批量导出", "一次导出多比例", "op", "batch_export", "pro"),
    ("卡点混剪", "按BPM节拍切镜头", "op", "beat_montage", "pro"),
    ("音效添加", "叮咚扫过鼓点音效", "op", "sfx_pack", "pro"),
    ("音乐循环", "背景音乐循环铺满", "op", "loop_music", "pro"),
    ("播客剪辑", "剪静音口头禅统一响度", "op", "podcast_cut", "pro"),
    ("模板套用", "带货探店旅行模板", "op", "template_apply", "pro"),
    ("素材体检", "批量检测素材信息", "op", "media_info", "pro"),
    ("自动调色", "自动校正曝光色彩", "op", "auto_color", "pro"),
    ("白平衡", "校正画面偏色", "op", "white_balance", "pro"),
    ("封面制作", "抽帧加大标题封面", "op", "cover_make", "pro"),
    ("形状蒙版", "圆形圆角电影黑边", "op", "mask_shape", "pro"),
    ("画面降噪", "去除噪点雪花", "op", "video_denoise", "pro"),
    ("清晰放大", "放大分辨率加锐化", "op", "upscale", "pro"),
    ("补帧流畅", "插帧到60帧", "op", "frame_interpolate", "pro"),
    ("变声", "萝莉大叔机器人音", "op", "voice_change", "pro"),
    ("音频特效", "混响空旷收音机", "op", "audio_effect", "pro"),
    ("素材拼图", "多素材抽帧拼预览", "op", "contact_sheet", "pro"),
    ("区域马赛克", "遮挡画面某区域", "op", "region_mosaic", "pro"),
    ("进度条", "底部播放进度条", "op", "progress_bar", "pro"),
    ("前后对比", "两条素材左右对比", "op", "compare_split", "pro"),
    ("倒放", "画面声音一起倒放", "op", "reverse_video", "pro"),
    ("旋转翻转", "旋转90镜像翻转", "op", "rotate_flip", "pro"),
    ("爆款切片包", "长视频打分切短片配封面文案", "op", "viral_clips", "pro"),
    ("静止画面剪除", "自动剪掉画面不动的片段", "op", "motion_cut", "pro"),
    ("章节标记", "按镜头生成章节嵌入视频", "op", "chapters", "pro"),
    ("导出工程清单", "EDL/FCPXML导入剪辑软件", "op", "timeline_export", "pro"),
    ("画面示波器", "直方图矢量图波形监看", "op", "scopes", "pro"),
    ("数据批量模板", "CSV/JSON每行生成一条视频", "op", "data_template", "pro"),
    ("成片质检", "黑场静音响度一键检测", "op", "qc_report", "pro"),
    ("预设预览图", "全部调色一图对比", "op", "preset_preview", "pro"),
    ("表达式动画", "呼吸摇摆弹跳漂移运镜", "op", "expression_motion", "pro"),
    ("羽化蒙版", "圆形圆角羽化边缘", "op", "mask_feather", "pro"),
    ("跟踪马赛克", "马赛克跟随移动遮挡", "op", "track_mosaic", "pro"),
    ("景深虚化", "中心清晰四周虚化", "op", "dof_blur", "pro"),
    ("HDR转SDR", "HDR视频转普通色彩", "op", "hdr_sdr", "pro"),
    ("音乐母带", "响度标准化防爆音", "op", "music_master", "pro"),
    ("AI助手配置包", "导出指令给AI批量剪", "op", "agent_config", "pro"),
    ("星光粒子", "画面叠加飘落星光", "op", "particles", "pro"),
    ("素材库", "查看已导入素材信息", "dialog", "mediabin", "pro"),
    ("快捷键", "查看全部快捷键", "dialog", "shortcuts", "pro"),
]
CATS = [("全部", "all"), ("合成与混剪", "mix"), ("分割与裁剪", "split"), ("配音与字幕", "sub"), ("图文与切片", "pic"), ("宫格与其他", "grid"), ("轻量辅助", "light"), ("专业剪辑", "pro")]

# ---------------- 统一主题（与卡密桌面/手机同一套）+ liquidglass 组件规格 ----------------
# 依据 liquidglass.onemorethink.dev/docs/button、/layout、/action-button：
# material=clear（近透明、弯折背景，须彩色背景才看得出）/ tinted（底色玻璃，
# 主按钮蓝底白字）；tint 默认 0.6（tinted 填充 alpha=0.6*255=153，clear 近透明）；
# 按钮高度 sm32/md40/lg48/xl64，一行统一高度，玻璃按钮间距 8px，胶囊形
# （圆角=高/2，rounded 可替换）；玻璃只在控件上、面板素面；GlassCard 是小卡
# 不是布局盒；ActionButton 每屏一个。背景渐变浅蓝 #EFF8FF→#D3EBFF→#AEDBF8
# 正交网格+青紫光晕+粒子点（无斜纹菱格，paint_glass_bg_rect 自绘，QSS 渐变
# 只是非自绘窗口兜底）；深蓝字 #12314E、次字 #3E6588、主色蓝 #2563EB、
# 青 #0284C7；字体 Microsoft YaHei UI；卡片圆角24、输入框圆角20高48。
THEME = {
    "bg": ("#EFF8FF", "#D3EBFF", "#AEDBF8"),
    "text": "#12314E", "sub": "#3E6588",
    "primary": "#2563EB", "cyan": "#0284C7",
    "input_w": {"combo": 320, "line": 360, "spin": 180},
    "font": "Microsoft YaHei UI",
    "tint": 0.6, "gap": 8,
    "btn_h": {"sm": 32, "md": 40, "lg": 48, "xl": 64},
    "card_radius": 24, "input_radius": 20, "input_h": 48,
    "tempo": {"quick": 250, "default": 400},
}
GLASS_TINT = THEME["tint"]
GLASS_GAP = THEME["gap"]
BTN_H = THEME["btn_h"]
SKIN_QSS = """
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif; color: #12314E; }
QMainWindow, QDialog { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 #EFF8FF, stop:0.52 #D3EBFF, stop:1 #AEDBF8); }
QWidget { background: transparent; }
QLabel { background: transparent; color: #12314E; }
QLabel#titleLabel { font-size: 22px; font-weight: bold; color: #12314E;
    background: rgba(255,255,255,112); border: 1px solid rgba(2,132,199,110);
    border-radius: 20px; padding: 8px 16px; }
QLabel#statusLabel { font-size: 15px; font-weight: bold; color: #0284C7; }
QLabel#statusDot { font-size: 16px; color: #0284C7; }
QLabel#licLabel { color: #12314E; font-weight: bold; background: rgba(255,255,255,112);
    border: 1px solid rgba(2,132,199,110); border-radius: 16px; padding: 6px 12px; }
QLabel#banner { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 rgba(37,99,235,215), stop:0.55 rgba(14,58,110,225), stop:1 rgba(76,52,180,215));
    color: #ffffff; font-size: 30px; font-weight: bold; padding: 26px; border-radius: 24px;
    border: 1px solid rgba(2,132,199,140); }
/* GlassCard：小卡（clear 玻璃，圆角24），不是布局盒；布局面板用 plainPanel 素面 */
QFrame#glassCard { background: rgba(255,255,255,112); border: 1px solid rgba(2,132,199,110);
    border-radius: 24px; }
QFrame#plainPanel { background: rgba(255,255,255,195); border: 1px solid rgba(2,132,199,70);
    border-radius: 24px; }
/* 按钮默认 md40 胶囊（圆角=高/2=20），material=clear 近透明弯折背景 */
QPushButton { background: rgba(255,255,255,126);
    border: 1px solid rgba(2,132,199,110);
    border-radius: 20px; padding: 0 18px; min-height: 38px;
    font-weight: bold; color: #12314E; }
QPushButton:hover { background: rgba(186,230,253,170); border-color: rgba(2,132,199,200); color: #0B3B66; }
QPushButton:pressed { background: rgba(37,99,235,110); color: #ffffff; }
QPushButton:disabled { background: rgba(255,255,255,70); border-color: rgba(2,132,199,55);
    color: rgba(62,101,136,140); }
QPushButton:flat { background: transparent; border: none; }
QPushButton:flat:hover { background: rgba(186,230,253,150); color: #0B3B66; }
/* 尺寸档：sm32/md40/lg48/xl64，圆角恒=高/2 */
QPushButton[glassSize="sm"] { min-height: 30px; border-radius: 16px; padding: 0 14px; }
QPushButton[glassSize="md"] { min-height: 38px; border-radius: 20px; padding: 0 18px; }
QPushButton[glassSize="lg"] { min-height: 46px; border-radius: 24px; padding: 0 22px; }
QPushButton[glassSize="xl"] { min-height: 62px; border-radius: 32px; padding: 0 28px; }
/* material=tinted：底色玻璃，主色蓝 tint0.6（alpha153）白字 */
QPushButton[material="tinted"], QPushButton:checked {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
    stop:0 rgba(37,99,235,175), stop:1 rgba(37,99,235,153));
    color: #ffffff; border-color: rgba(2,132,199,170); }
QPushButton[material="tinted"]:hover, QPushButton:checked:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
    stop:0 rgba(37,99,235,205), stop:1 rgba(2,132,199,165)); color: #ffffff; }
QPushButton[material="tinted"]:pressed { background: rgba(37,99,235,225); color: #ffffff; }
QPushButton[material="tinted"]:disabled, QPushButton:checked:disabled {
    background: rgba(37,99,235,70); color: rgba(255,255,255,200); }
QPushButton#catBtn { min-height: 30px; border-radius: 16px; padding: 0 16px; }
QPushButton#catBtn[glassSize="md"] { min-height: 38px; border-radius: 20px; }
/* 功能卡=GlassCard 小卡：圆角24（非胶囊），clear 近透明 */
QPushButton#cardBtn { background: rgba(255,255,255,112);
    border: 1px solid rgba(2,132,199,110);
    border-radius: 24px; padding: 10px; font-size: 15px; font-weight: bold; color: #12314E; }
QPushButton#cardBtn:hover { background: rgba(2,132,199,44);
    border: 1px solid rgba(2,132,199,210); color: #0B3B66; }
QPushButton#cardBtn:pressed { background: rgba(37,99,235,120); color: #ffffff; }
QPushButton#cardBtn:disabled, QPushButton#catBtn:disabled {
    background: rgba(255,255,255,70); border-color: rgba(2,132,199,55);
    color: rgba(62,101,136,140); }
/* 主操作 ActionButton 自绘（见 ActionButton 类），QSS 只做兜底不画边 */
QPushButton#actionBtn { background: transparent; border: none; padding: 0; }
QPushButton#goBtn { font-size: 22px; min-height: 62px; padding: 0 28px; color: #ffffff;
    border-radius: 32px; border: 1px solid rgba(2,132,199,180);
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
    stop:0 rgba(37,99,235,190), stop:1 rgba(37,99,235,153)); }
QPushButton#stopBtn { font-size: 18px; min-height: 46px; padding: 0 22px; color: #12314E;
    border-radius: 24px; }
QPushButton#loginBtn { color: #ffffff; min-height: 46px; padding: 0 22px; border-radius: 24px;
    border: 1px solid rgba(2,132,199,170);
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
    stop:0 rgba(37,99,235,175), stop:1 rgba(37,99,235,153)); }
QPushButton#loginBtn:hover { background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
    stop:0 rgba(37,99,235,205), stop:1 rgba(2,132,199,165)); }
QPushButton#loginBtn:disabled { background: rgba(37,99,235,70); color: rgba(255,255,255,200); }
QPushButton#loginBtn[glassSize="xl"] { min-height: 62px; border-radius: 32px; }
QPushButton#eyeBtn { min-height: 46px; border-radius: 24px; padding: 0 14px; font-size: 15px; }
/* 输入框：圆角20、高48（min-height46+边框），素面深蓝保证可读 */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background: rgba(255,255,255,185);
    border: 1px solid rgba(2,132,199,100); border-radius: 20px; padding: 0 16px;
    min-height: 46px; color: #12314E;
    selection-background-color: #2563EB; selection-color: #ffffff; }
QLineEdit { placeholder-text-color: #5B7E9E; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    background: rgba(255,255,255,245); border-color: #0284C7; color: #12314E; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {
    background: rgba(255,255,255,110); color: rgba(62,101,136,150);
    border-color: rgba(2,132,199,55); }
/* 下拉菜单 Menu（liquidglass /docs/menu）：触发器胶囊48，菜单是按钮玻璃长成的
   圆角24玻璃卡，sideOffset 8，内边距8；条目高44圆角14，hover clear玻璃，
   选中 tinted 蓝渐变白字，分割线 hairline，勾选/子菜单箭头，destructive 红字 */
QComboBox:on { background: rgba(186,230,253,240); border: 1px solid #0284C7; color: #12314E; }
QComboBox::drop-down { border: none; width: 40px; }
QComboBox::down-arrow { width: 0; height: 0; border-left: 6px solid transparent;
    border-right: 6px solid transparent; border-top: 8px solid #0284C7; }
QComboBox::down-arrow:on { border-top: none; border-bottom: 8px solid #0284C7; }
QComboBox QAbstractItemView { background: rgba(255,255,255,248);
    border: 1px solid rgba(2,132,199,170); border-radius: 24px; color: #12314E;
    outline: none; padding: 8px; }
QComboBox QAbstractItemView::item { min-height: 44px; padding: 4px 16px;
    margin: 2px 0; border-radius: 14px; color: #12314E; }
QComboBox QAbstractItemView::item:hover { background: rgba(186,230,253,190); color: #0B3B66; }
QComboBox QAbstractItemView::item:selected { background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 #2563EB, stop:1 #0EA5E9); color: #ffffff; font-weight: bold; }
QComboBox QAbstractItemView::item:disabled { color: rgba(62,101,136,130); }
/* 面板素面：列表/文本/表格/分组/页签面不做玻璃，只有控件是玻璃 */
QListWidget, QTextEdit, QPlainTextEdit, QTextBrowser, QTableWidget, QListView, QTreeView, QTableView {
    background: rgba(255,255,255,195);
    border: 1px solid rgba(2,132,199,70); border-radius: 24px; padding: 6px; color: #12314E;
    selection-background-color: #2563EB; selection-color: #ffffff;
    alternate-background-color: rgba(37,99,235,36); gridline-color: rgba(2,132,199,45); }
QListWidget::item, QListView::item, QTreeView::item { border-radius: 12px; padding: 4px 8px; color: #12314E; }
QListWidget::item:hover, QListView::item:hover, QTreeView::item:hover, QTableWidget::item:hover {
    background: rgba(186,230,253,180); color: #0B3B66; }
QListWidget::item:selected, QListView::item:selected, QTreeView::item:selected, QTableWidget::item:selected {
    background: rgba(37,99,235,190); color: #ffffff; }
QListWidget:disabled, QTextEdit:disabled, QPlainTextEdit:disabled, QTableWidget:disabled,
QListView:disabled, QTreeView:disabled { background: rgba(255,255,255,145); color: rgba(62,101,136,145); }
QHeaderView::section { background: rgba(255,255,255,235); border: none;
    border-bottom: 1px solid rgba(2,132,199,110); padding: 6px; font-weight: bold; color: #12314E; }
QTabWidget::pane { background: rgba(255,255,255,175); border: 1px solid rgba(2,132,199,70);
    border-radius: 24px; }
QTabBar::tab { background: rgba(255,255,255,112); border: 1px solid rgba(2,132,199,100);
    border-radius: 16px; padding: 0 16px; min-height: 30px; margin-right: 8px;
    font-weight: bold; color: #3E6588; }
QTabBar::tab:hover { background: rgba(186,230,253,170); color: #0B3B66; }
QTabBar::tab:selected { background: rgba(37,99,235,175); color: #ffffff;
    border-color: rgba(2,132,199,180); }
QCheckBox, QRadioButton { background: transparent; spacing: 8px; color: #12314E; }
QLabel:disabled, QCheckBox:disabled, QRadioButton:disabled { color: rgba(62,101,136,150); }
QCheckBox::indicator, QRadioButton::indicator { width: 18px; height: 18px; }
QCheckBox::indicator { border: 1px solid rgba(2,132,199,170); border-radius: 6px;
    background: rgba(255,255,255,200); }
QCheckBox::indicator:checked { background: #2563EB; border-color: #0284C7; }
QRadioButton::indicator { border: 1px solid rgba(2,132,199,170); border-radius: 10px;
    background: rgba(255,255,255,200); }
QRadioButton::indicator:checked { background: #2563EB; border-color: #0284C7; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { width: 12px; background: rgba(2,132,199,26); border-radius: 6px; }
QScrollBar::handle:vertical { background: rgba(2,132,199,150); border-radius: 6px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: rgba(2,132,199,210); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { height: 12px; background: rgba(2,132,199,26); border-radius: 6px; }
QScrollBar::handle:horizontal { background: rgba(2,132,199,150); border-radius: 6px; min-width: 36px; }
QScrollBar::handle:horizontal:hover { background: rgba(2,132,199,210); }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QProgressBar { border: 1px solid rgba(2,132,199,110); border-radius: 8px;
    background: rgba(255,255,255,195); height: 16px; text-align: center;
    color: #12314E; font-weight: bold; }
QProgressBar::chunk { border-radius: 8px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 #0284C7, stop:1 #2563EB); }
QGroupBox { border: 1px solid rgba(2,132,199,70); border-radius: 24px; margin-top: 10px;
    background: rgba(255,255,255,165); font-weight: bold; color: #12314E; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; color: #0284C7; }
QMessageBox, QFileDialog { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 #EFF8FF, stop:0.52 #D3EBFF, stop:1 #AEDBF8); }
QMessageBox QLabel, QFileDialog QLabel, QFileDialog QCheckBox { color: #12314E; }
QFileDialog QListView, QFileDialog QTreeView { background: rgba(240,249,255,235); color: #12314E;
    border: 1px solid rgba(2,132,199,120); border-radius: 16px;
    selection-background-color: #2563EB; selection-color: #ffffff;
    alternate-background-color: rgba(37,99,235,36); }
QToolTip { background: rgba(240,249,255,252); color: #12314E;
    border: 1px solid rgba(2,132,199,140); border-radius: 12px; padding: 4px 8px; }
QMenu { background: rgba(255,255,255,248); color: #12314E;
    border: 1px solid rgba(2,132,199,170); border-radius: 24px; padding: 8px; }
QMenu::item { min-height: 36px; padding: 6px 36px 6px 16px; margin: 2px 0;
    border-radius: 14px; color: #12314E; }
QMenu::item:selected { background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 #2563EB, stop:1 #0EA5E9); color: #ffffff; }
QMenu::item:disabled { color: rgba(62,101,136,130); }
QMenu::item[destructive="true"] { color: #DC2626; }
QMenu::separator { height: 1px; background: rgba(2,132,199,70); margin: 6px 12px; }
QMenu::indicator { width: 18px; height: 18px; left: 10px; }
QMenu::indicator:checked { background: #2563EB; border: 1px solid #0284C7; border-radius: 6px; }
QMenu::right-arrow { width: 0; height: 0; border-top: 6px solid transparent;
    border-bottom: 6px solid transparent; border-left: 8px solid #0284C7; right: 14px; }
"""


def paint_glass_bg(widget, painter, t=0.0):
    paint_glass_bg_rect(painter, widget.rect())

_GLASS_BG_CACHE = {}

def _render_glass_bg(w, h):
    """浅蓝渐变背景：深蓝渐变（#EFF8FF→#D3EBFF→#AEDBF8）+正交网格线
    +粒子点+青/紫光晕，无斜线/菱格纹。纹样 alpha 克制，冰白/浅青字压在上面可读；
    网格/节点也给液态折射边缘提供可折射的内容。按尺寸缓存，resize 时只重渲染一次。
    粒子用固定种子生成，同一尺寸每次渲染一致，折射采样与背景严丝合缝。"""
    pm = QPixmap(w, h)
    pa = QPainter(pm)
    pa.setRenderHint(QPainter.Antialiasing)
    grad = QLinearGradient(0, 0, w, h)
    grad.setColorAt(0, QColor(239, 248, 255))       # #EFF8FF
    grad.setColorAt(0.52, QColor(211, 235, 255))   # #D3EBFF
    grad.setColorAt(1, QColor(174, 219, 248))     # #AEDBF8
    pa.fillRect(0, 0, w, h, QBrush(grad))
    # 青/紫光晕：青（左上）/紫（右上）/蓝青（右下）/紫（左下）
    for cx, cy, r, color in [(0.10, 0.06, 0.58, QColor(125, 211, 252, 70)),
                             (0.90, 0.14, 0.52, QColor(167, 139, 250, 46)),
                             (0.96, 0.98, 0.64, QColor(56, 189, 248, 60)),
                             (0.04, 0.96, 0.46, QColor(147, 197, 253, 70))]:
        glow = QRadialGradient(w * cx, h * cy, max(w, h) * r)
        glow.setColorAt(0, color)
        c0 = QColor(color); c0.setAlpha(0)
        glow.setColorAt(1, c0)
        pa.fillRect(0, 0, w, h, QBrush(glow))
    # 网格线：细格 34px + 主格 170px（科技蓝图感，折射时在控件边缘被弯折）
    pa.setPen(QPen(QColor(37, 99, 235, 20), 1))
    x = 34
    while x < w:
        pa.drawLine(x, 0, x, h)
        x += 34
    y = 34
    while y < h:
        pa.drawLine(0, y, w, y)
        y += 34
    pa.setPen(QPen(QColor(37, 99, 235, 36), 1))
    x = 170
    while x < w:
        pa.drawLine(x, 0, x, h)
        x += 170
    y = 170
    while y < h:
        pa.drawLine(0, y, w, y)
        y += 170
    # 无斜线纹样（用户不要斜杠/菱格）：只留渐变+正交网格+光晕+粒子点
    # 右上同心科技环（淡）
    pa.setBrush(Qt.NoBrush)
    for r_frac, alpha in [(0.16, 44), (0.24, 30), (0.33, 20)]:
        pa.setPen(QPen(QColor(37, 99, 235, alpha), 1.2))
        r = max(w, h) * r_frac
        pa.drawEllipse(QPointF(w * 0.94, h * 0.02), r, r)
    # 粒子点：固定种子撒点（不连线，无斜线），节点青/白/紫交替，少数带光晕
    rng = random.Random(61215)
    nodes = [(rng.random(), rng.random(), rng.random()) for _ in range(64)]
    pts = [(nx * w, ny * h, kind) for nx, ny, kind in nodes]
    pa.setPen(Qt.NoPen)
    for idx, (px, py, kind) in enumerate(pts):
        if kind < 0.55:
            color = QColor(2, 132, 199, 150)
        elif kind < 0.82:
            color = QColor(37, 99, 235, 140)
        else:
            color = QColor(124, 58, 237, 120)
        radius = 1.5 + kind * 1.8
        if idx % 9 == 0:  # 少数大节点带柔光晕
            halo = QRadialGradient(px, py, radius * 5)
            hc = QColor(color); hc.setAlpha(70)
            halo.setColorAt(0, hc)
            hc0 = QColor(color); hc0.setAlpha(0)
            halo.setColorAt(1, hc0)
            pa.setBrush(QBrush(halo))
            pa.drawEllipse(QPointF(px, py), radius * 5, radius * 5)
        pa.setBrush(color)
        pa.drawEllipse(QPointF(px, py), radius, radius)
    # 四角轻压暗，衬托玻璃锐边与文字
    vig = QRadialGradient(w / 2, h / 2, max(w, h) * 0.80)
    vig.setColorAt(0, QColor(125, 180, 230, 0))
    vig.setColorAt(1, QColor(125, 180, 230, 46))
    pa.fillRect(0, 0, w, h, QBrush(vig))
    pa.end()
    return pm

def paint_glass_bg_rect(painter, rect):
    """浅蓝渐变背景自绘。QSS 背景在 Windows 上会被 central widget 盖住
    （旧版黑底根因），故背景必须由控件自己 paintEvent 画；折射层采样同一张图。"""
    w, h = int(rect.width()), int(rect.height())
    if w <= 0 or h <= 0:
        return
    pm = _GLASS_BG_CACHE.get((w, h))
    if pm is None:
        if len(_GLASS_BG_CACHE) >= 6:
            _GLASS_BG_CACHE.clear()
        pm = _render_glass_bg(w, h)
        _GLASS_BG_CACHE[(w, h)] = pm
    painter.drawPixmap(QRectF(rect), pm, QRectF(pm.rect()))


# ---------------- 液态折射玻璃 v2（SDF + circleMap 法线位移 + 7 波段色散） ----------------
# boli 参数：圆角24、折射高33.6、折射强67.2、色散开、45°高光 alpha0.8、模糊0、
# vibrancy 饱和1.5、零/极低底色（控件填充见 SKIN_QSS，alpha 10~26）。
# Qt/QSS 没有真折射：把本窗口背景渲染成图，对每个控件按圆角矩形 SDF 求深度与
# 外法线，边缘 33.6px 带内用 circleMap 剖面做向内位移采样（凸透镜边缘把背景
# 压缩进边缘带），中心深度>=折射高处位移为 0、完全清透，不盖文字。
# 折射强 67.2 是 boli 着色器单位，Qt 像素位移按 0.34 映射（最大约 22.8px）；
# 字面 67px 位移会把边缘纹样与邻近文字一起抹开。模糊 0：采样不做模糊。
LIQUID_RADIUS = 24.0
LIQUID_REFRACTION_H = 33.6
LIQUID_STRENGTH = 67.2
LIQUID_HIGHLIGHT = 0.80
LIQUID_BLUR = 0
LIQUID_VIBRANCY = 1.5
LIQUID_DISPERSION_BANDS = 7
LIQUID_DISP_SCALE = 0.34

def _circle_map(x):
    """boli/Backdrop 剖面：x∈[0,1]，边缘 x=1 时为 1、带内侧 x=0 时为 0，近边缘陡。"""
    x = max(0.0, min(1.0, x))
    return 1.0 - math.sqrt(1.0 - x * x)

def _liquid_profile(depth, height):
    """深度 depth（距边缘向内 px）处的折射强度 0~1；中心区（depth>=height）为 0。"""
    if depth < 0 or depth >= height or height <= 0:
        return 0.0
    return _circle_map(1.0 - depth / height)

def _liquid_disp_max(height):
    """该折射高下的最大位移 px（小控件折射高被压低时位移同比缩小）。"""
    return LIQUID_STRENGTH * LIQUID_DISP_SCALE * height / LIQUID_REFRACTION_H

def _dispersion_scales():
    """7 波段位移倍率：红端采样更深、蓝端更浅，边缘出现彩色错位。"""
    return tuple(1.0 + (i - 3) * 0.055 for i in range(LIQUID_DISPERSION_BANDS))

def _dispersion_weights():
    """7 波段光谱权重（每波段 B,G,R 三通道，列归一化）：红峰在波段0、绿在3、蓝在6。"""
    rows = []
    for i in range(LIQUID_DISPERSION_BANDS):
        pos = i / (LIQUID_DISPERSION_BANDS - 1)
        rows.append([math.exp(-((pos - 1.0) ** 2) / 0.08),
                     math.exp(-((pos - 0.5) ** 2) / 0.08),
                     math.exp(-(pos ** 2) / 0.08)])
    for c in range(3):
        total = sum(r[c] for r in rows)
        for r in rows:
            r[c] /= total
    return rows

class LiquidRefractionOverlay(QWidget):
    """透明叠层：不挡鼠标、不改布局功能，只给现有控件加折射/色散/锐边高光。
    折射层整图缓存：控件位置/尺寸变化（滚动/resize）后防抖 240ms 再重渲染，
    期间只画锐边高光，避免滚动时逐帧逐像素采样卡顿。numpy 可用时走向量化
    SDF+7 波段采样（打包环境带 faster-whisper，含 numpy）；缺失时回退 Qt
    同心环带扇区采样（同一 SDF/circleMap 剖面量化，色散只剩边缘彩 fringe）。"""
    _TYPES = ()
    _geo_cache = {}
    _np = None
    _np_tried = False
    def __init__(self, parent, bg_painter):
        super().__init__(parent)
        self._bg_painter = bg_painter
        self._bg_cache = None
        self._bg_size = None
        self._rects = []
        self._key = None
        self._layer = None
        self._layer_key = None
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setStyleSheet("background: transparent; border: none;")
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.show(); self.raise_()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._sync)
        self._timer.start(200)
        self._hooked_bars = set()
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(self._render_layer)
    def eventFilter(self, obj, event):
        if obj is self.parent() and event.type() in (QEvent.Resize, QEvent.Show, QEvent.ChildAdded, QEvent.LayoutRequest):
            QTimer.singleShot(0, self._sync)
        return False
    def _targets(self):
        """返回 [(控件矩形, 可见裁剪矩形)]，坐标均为 root 坐标。
        关键修复：滚动区里被裁掉的卡片/参数控件，描边只能画在滚动视口内，
        否则折射描边会溢出到下方区域与别的控件重叠（截图重叠根源）。
        同时跳过 SpinBox/ComboBox/List 等内部子控件，避免双重描边错位。"""
        root = self.parent()
        out = []
        types = LiquidRefractionOverlay._TYPES
        root_rect = QRectF(root.rect())
        for w in root.findChildren(QWidget):
            if w is self or not isinstance(w, types):
                continue
            if w.objectName() in ("closeBtn", "minBtn", "maxBtn", "actionBtn"):
                continue  # ActionButton 自绘 tinted，不叠折射防双描边
            if isinstance(w, QFrame) and w.objectName() != "glassCard":
                continue
            if not w.isVisibleTo(root) or w.width() < 44 or w.height() < 24:
                continue
            if w.window() is not root.window():
                continue
            # 内部子控件（QSpinBox 里的 QLineEdit 等）不单独描边
            anc = w.parentWidget(); internal = False
            while anc is not None and anc is not root:
                if isinstance(anc, types) and not isinstance(anc, (QFrame, QGroupBox)):
                    internal = True; break
                anc = anc.parentWidget()
            if internal:
                continue
            pos = w.mapTo(root, QPoint(0, 0))
            rect = QRectF(pos.x(), pos.y(), w.width(), w.height())
            # 与每一层祖先（滚动视口/堆叠页/面板）求交，得到真正可见区域
            clip = rect.intersected(root_rect)
            anc = w.parentWidget()
            while anc is not None and anc is not root and not clip.isEmpty():
                apos = anc.mapTo(root, QPoint(0, 0))
                clip = clip.intersected(QRectF(apos.x(), apos.y(), anc.width(), anc.height()))
                anc = anc.parentWidget()
            if clip.isEmpty() or clip.width() < 20 or clip.height() < 12:
                continue
            # 折射圆角随控件形：胶囊按钮=高/2、输入框20、卡片/大控件=LIQUID_RADIUS(24)
            if w.objectName() == "cardBtn" or w.height() > BTN_H["xl"]:
                radius = LIQUID_RADIUS
            elif isinstance(w, (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox)):
                radius = float(THEME["input_radius"])
            elif isinstance(w, QPushButton):
                radius = w.height() / 2.0
            else:
                radius = LIQUID_RADIUS
            out.append((rect, clip, radius))
        return out
    def _sync(self):
        try:
            root = self.parent()
            if root is None:
                return
            if self.geometry() != root.rect():
                self.setGeometry(root.rect())
                self._bg_cache = None
            for area in root.findChildren(QScrollArea):
                for bar in (area.verticalScrollBar(), area.horizontalScrollBar()):
                    if id(bar) not in self._hooked_bars:
                        self._hooked_bars.add(id(bar))
                        bar.valueChanged.connect(lambda _v: QTimer.singleShot(0, self._sync))
            rects = self._targets()
            key = (self.width(), self.height(),
                   tuple((r.x(), r.y(), r.width(), r.height(),
                          c.x(), c.y(), c.width(), c.height(), rad) for r, c, rad in rects))
            if key != self._key:
                self._key, self._rects = key, rects
                self.raise_(); self.update()
                if self._layer is None:
                    self._render_layer()
                else:
                    self._debounce.start(240)
        except Exception:
            pass
    def _bg(self):
        if self._bg_cache is None or self._bg_size != self.size():
            pm = QPixmap(self.size())
            pm.fill(Qt.transparent)
            pa = QPainter(pm)
            pa.setRenderHint(QPainter.Antialiasing)
            self._bg_painter(pa, self.rect())
            pa.end()
            self._bg_cache, self._bg_size = pm, self.size()
        return self._bg_cache
    @classmethod
    def _numpy(cls):
        if not cls._np_tried:
            cls._np_tried = True
            try:
                import numpy
                cls._np = numpy
            except Exception:
                cls._np = None
        return cls._np
    @classmethod
    def _geometry(cls, np, w, h, stride, radius=LIQUID_RADIUS):
        """控件尺寸 -> 边缘带像素的 SDF 深度/法线位移/alpha/7 波段采样偏移（缓存）。"""
        key = (w, h, stride, radius)
        geo = cls._geo_cache.get(key)
        if geo is not None:
            return geo
        if len(cls._geo_cache) >= 64:
            cls._geo_cache.clear()
        radius = min(radius, w / 2, h / 2)
        height = min(LIQUID_REFRACTION_H, min(w, h) / 2)
        disp_max = _liquid_disp_max(height)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx, cy = (w - 1) / 2, (h - 1) / 2
        qx = np.abs(xx - cx) - (w / 2 - radius)
        qy = np.abs(yy - cy) - (h / 2 - radius)
        sdf = (np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
               + np.minimum(np.maximum(qx, qy), 0) - radius)
        depth = -sdf
        mask = (depth >= 0) & (depth < height)
        ys, xs = np.nonzero(mask)
        qxm, qym = qx[mask], qy[mask]
        sx = np.sign(xs - cx); sy = np.sign(ys - cy)
        sx[sx == 0] = 1; sy[sy == 0] = 1
        # 外法线：直边取轴向，圆角区取径向（SDF 梯度）
        nx = np.where(qxm > qym, sx, 0).astype(np.float32)
        ny = np.where(qxm > qym, 0, sy).astype(np.float32)
        corner = (qxm > 0) & (qym > 0)
        ln = np.hypot(np.maximum(qxm, 0), np.maximum(qym, 0))
        ln[ln == 0] = 1
        nx = np.where(corner, sx * np.maximum(qxm, 0) / ln, nx)
        ny = np.where(corner, sy * np.maximum(qym, 0) / ln, ny)
        t = np.clip(1 - depth[mask] / height, 0, 1)
        cm = 1 - np.sqrt(1 - t * t)          # circleMap 剖面
        disp = disp_max * cm
        alpha = (255 * 0.82 * np.power(cm, 0.7)).astype(np.uint8)
        keep = alpha >= 6
        ys, xs, nx, ny, disp, alpha = ys[keep], xs[keep], nx[keep], ny[keep], disp[keep], alpha[keep]
        offs = []
        for scale in _dispersion_scales():
            # 向内采样：sample = p - normal * disp * scale（凸透镜边缘压缩背景）
            offs.append((np.rint(-ny * disp * scale).astype(np.int32) * stride
                         + np.rint(-nx * disp * scale).astype(np.int32)))
        geo = (ys.astype(np.int32), xs.astype(np.int32), alpha, offs, disp > 2.5)
        cls._geo_cache[key] = geo
        return geo
    def _render_layer(self):
        try:
            if self._key is None or self._layer_key == self._key:
                return
            if self.width() <= 0 or self.height() <= 0:
                return
            np = self._numpy()
            layer = None
            if np is not None:
                try:
                    layer = self._render_layer_numpy(np)
                except Exception:
                    layer = None
            if layer is None:
                layer = self._render_layer_qt()
            self._layer, self._layer_key = layer, self._key
            self.raise_(); self.update()
        except Exception:
            pass
    def _render_layer_numpy(self, np):
        W, H = self.width(), self.height()
        bg_img = self._bg().toImage().convertToFormat(QImage.Format_ARGB32)
        raw = np.frombuffer(bg_img.bits(), dtype=np.uint8)
        bg = np.array(raw.reshape(H, bg_img.bytesPerLine())[:, :W * 4].reshape(H * W, 4),
                      copy=True)
        out = np.zeros((H * W, 4), dtype=np.uint8)
        weights = [np.array(row, dtype=np.float32) for row in _dispersion_weights()]
        for rect, clip, radius in self._rects:
            x0, y0 = int(round(rect.x())), int(round(rect.y()))
            w, h = int(round(rect.width())), int(round(rect.height()))
            if w < 8 or h < 8:
                continue
            ys, xs, alpha, offs, strong = self._geometry(np, w, h, W, radius)
            dx, dy = x0 + xs, y0 + ys
            valid = ((dx >= 0) & (dx < W) & (dy >= 0) & (dy < H)
                     & (dx >= clip.x()) & (dx < clip.x() + clip.width())
                     & (dy >= clip.y()) & (dy < clip.y() + clip.height()))
            if not valid.all():
                ys, xs, alpha, strong = ys[valid], xs[valid], alpha[valid], strong[valid]
                offs = [o[valid] for o in offs]
                dx, dy = dx[valid], dy[valid]
            if len(dx) == 0:
                continue
            base = dy * W + dx
            # 中心波段为默认采样；位移足够大处才做 7 波段色散错位合成
            acc = bg[np.clip(base + offs[3], 0, H * W - 1), :3].astype(np.float32)
            if strong.any():
                b = base[strong]
                mixed = np.zeros((int(strong.sum()), 3), dtype=np.float32)
                for i in range(LIQUID_DISPERSION_BANDS):
                    mixed += bg[np.clip(b + offs[i][strong], 0, H * W - 1), :3].astype(np.float32) * weights[i]
                acc[strong] = mixed
            # vibrancy 饱和 1.5（BGRA 通道序，灰度权重按 B/G/R 对应）
            gray = (acc[:, 0] * 0.114 + acc[:, 1] * 0.587 + acc[:, 2] * 0.299)[:, None]
            acc = np.clip(gray + (acc - gray) * LIQUID_VIBRANCY, 0, 255)
            out[base, :3] = acc.astype(np.uint8)
            out[base, 3] = alpha
        img = QImage(out.tobytes(), W, H, W * 4, QImage.Format_ARGB32)
        return QPixmap.fromImage(img.copy())
    def _render_layer_qt(self):
        """无 numpy 回退：同一 SDF/circleMap 剖面量化成 14 个同心环带，
        每环按上/下/左/右扇区法线方向平移采样背景图。"""
        pm = QPixmap(self.size())
        pm.fill(Qt.transparent)
        pa = QPainter(pm)
        pa.setRenderHint(QPainter.Antialiasing)
        bg = self._bg()
        rings = 14
        for rect, clip, radius in self._rects:
            radius = min(radius, rect.height() / 2, rect.width() / 2)
            height = min(LIQUID_REFRACTION_H, min(rect.width(), rect.height()) / 2)
            disp_max = _liquid_disp_max(height)
            center = rect.center()
            sectors = []
            for n, p1, p2 in [((0, -1), rect.topLeft(), rect.topRight()),
                              ((1, 0), rect.topRight(), rect.bottomRight()),
                              ((0, 1), rect.bottomRight(), rect.bottomLeft()),
                              ((-1, 0), rect.bottomLeft(), rect.topLeft())]:
                path = QPainterPath()
                path.moveTo(center); path.lineTo(p1); path.lineTo(p2); path.closeSubpath()
                sectors.append((n, path))
            for k in range(rings):
                d0 = height * k / rings
                d1 = height * (k + 1) / rings
                cm = _liquid_profile((d0 + d1) / 2, height)
                if cm <= 0:
                    continue
                outer = QPainterPath()
                outer.addRoundedRect(rect.adjusted(d0, d0, -d0, -d0),
                                     max(radius - d0, 0), max(radius - d0, 0))
                inner_rect = rect.adjusted(d1, d1, -d1, -d1)
                if inner_rect.width() > 0 and inner_rect.height() > 0:
                    inner = QPainterPath()
                    inner.addRoundedRect(inner_rect, max(radius - d1, 0), max(radius - d1, 0))
                    ring = outer.subtracted(inner)
                else:
                    ring = outer
                disp = disp_max * cm
                for (nx, ny), sector in sectors:
                    pa.save()
                    pa.setClipRect(clip)
                    pa.setClipPath(ring, Qt.IntersectClip)
                    pa.setClipPath(sector, Qt.IntersectClip)
                    pa.setOpacity(0.82 * cm ** 0.7)
                    pa.drawPixmap(QPointF(nx * disp, ny * disp), bg)
                    pa.restore()
        pa.end()
        return pm
    def paintEvent(self, _event):
        try:
            if self._key is None:
                self._sync()
            pa = QPainter(self)
            pa.setRenderHint(QPainter.Antialiasing)
            if self._layer is not None and self._layer_key == self._key:
                pa.drawPixmap(0, 0, self._layer)
            self._paint_highlights(pa)
            pa.end()
        except Exception:
            pass
    def _paint_highlights(self, pa):
        """锐边高光：45° 渐变描边（左上 alpha0.8 起）+ 红/蓝错位 fringe + 底边内阴影。
        只描边不罩面，中心与文字保持清透。"""
        for rect, clip, radius in self._rects:
            radius = min(radius, rect.height() / 2, rect.width() / 2)
            pa.save(); pa.setClipRect(clip)
            # 色散 fringe：左上红边 / 右下蓝边，各错位 0.8px
            for color, off, tri in [
                    (QColor(255, 60, 70, 100), -0.8,
                     [QPointF(rect.x() - 2, rect.y() - 2), QPointF(rect.right() + 2, rect.y() - 2),
                      QPointF(rect.x() - 2, rect.bottom() + 2)]),
                    (QColor(50, 130, 255, 100), 0.8,
                     [QPointF(rect.right() + 2, rect.bottom() + 2), QPointF(rect.x() - 2, rect.bottom() + 2),
                      QPointF(rect.right() + 2, rect.y() - 2)])]:
                clip = QPainterPath()
                clip.moveTo(tri[0]); clip.lineTo(tri[1]); clip.lineTo(tri[2]); clip.closeSubpath()
                pa.save()
                pa.setClipPath(clip)
                pa.setPen(QPen(color, 1.1)); pa.setBrush(Qt.NoBrush)
                pa.drawRoundedRect(rect.translated(off, off), radius, radius)
                pa.restore()
            # 45° 锐边高光描边
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0, QColor(255, 255, 255, int(255 * LIQUID_HIGHLIGHT)))
            grad.setColorAt(0.28, QColor(255, 255, 255, 92))
            grad.setColorAt(0.55, QColor(255, 255, 255, 30))
            grad.setColorAt(1, QColor(255, 255, 255, 118))
            pa.setPen(QPen(QBrush(grad), 1.5)); pa.setBrush(Qt.NoBrush)
            pa.drawRoundedRect(rect.adjusted(0.75, 0.75, -0.75, -0.75),
                               max(radius - 0.75, 0), max(radius - 0.75, 0))
            # 底边内阴影，给玻璃厚度
            pa.save()
            pa.setClipRect(QRectF(rect.x(), rect.center().y(), rect.width(), rect.height() / 2))
            pa.setPen(QPen(QColor(25, 60, 110, 46), 1.0)); pa.setBrush(Qt.NoBrush)
            pa.drawRoundedRect(rect.adjusted(2.2, 2.2, -2.2, -2.2),
                               max(radius - 2.2, 0), max(radius - 2.2, 0))
            pa.restore()
            pa.restore()

def install_liquid_refraction(root, bg_painter):
    if getattr(root, "_liquid_overlay", None) is None:
        root._liquid_overlay = LiquidRefractionOverlay(root, bg_painter)
    return root._liquid_overlay

LiquidRefractionOverlay._TYPES = (QPushButton, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QFrame)  # 面板素面不折射；QFrame 只认 glassCard 小卡

class GlassWidget(QWidget):
    """主窗口 central widget：自绘浅蓝渐变背景（渐变+网格+粒子点，无斜线）+液态折射玻璃。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        install_liquid_refraction(self, paint_glass_bg_rect)
    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass_bg(self, painter)
        super().paintEvent(event)

class GlassDialog(QDialog):
    """所有弹窗基类：自绘浅蓝渐变背景+液态折射玻璃，与主窗口一致。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        install_liquid_refraction(self, paint_glass_bg_rect)
    def showEvent(self, event):
        cap_input_widths(self)  # 弹窗内下拉/输入封顶320/360，不拉整行
        super().showEvent(event)
    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass_bg(self, painter)
        super().paintEvent(event)

# ---------------- liquidglass 组件：GlassButton / GlassCard / ActionButton ----------------
# material=clear（近透明弯折背景）/ tinted（底色玻璃蓝底白字），tint 默认 0.6；
# 尺寸 sm32/md40/lg48/xl64 胶囊（圆角=高/2）；一行统一高度、间距 GLASS_GAP=8。
def style_glass_button(btn, material="clear", size="md"):
    # 给现有 QPushButton 套规格：material/size 走 QSS 属性选择器，高度定死保证一行齐平
    btn.setProperty("material", material)
    btn.setProperty("glassSize", size)
    btn.setFixedHeight(BTN_H[size])
    btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)  # 胶囊自适应宽度，不整行拉长
    btn.style().unpolish(btn); btn.style().polish(btn)
    return btn

def style_glass_input(widget):
    # 输入框圆角20（QSS）高48 定死，与同行 lg 按钮齐平；宽度封顶不拉整行
    widget.setFixedHeight(THEME["input_h"])
    cap_input_width(widget)
    return widget

def cap_input_width(widget):
    """单个输入/下拉宽度封顶：下拉320、输入360、数字180（已有更小上限不放大）。"""
    if isinstance(widget, QComboBox):
        cap = THEME["input_w"]["combo"]
    elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
        cap = THEME["input_w"]["spin"]
    elif isinstance(widget, QLineEdit):
        cap = THEME["input_w"]["line"]
    else:
        return widget
    if widget.maximumWidth() > cap:
        widget.setMaximumWidth(cap)
    return widget

def cap_input_widths(root):
    """整棵控件树输入/下拉限宽：框不再拉整行长，左对齐留白。逐个类型查（tuple 会崩）。"""
    for _t in (QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox):
        for _w in root.findChildren(_t):
            cap_input_width(_w)
    return root

class GlassButton(QPushButton):
    # 玻璃按钮：clear 近透明 / tinted 蓝底白字，胶囊形
    def __init__(self, text="", parent=None, material="clear", size="md"):
        super().__init__(text, parent)
        style_glass_button(self, material, size)

class GlassCard(QFrame):
    # 小卡（clear 玻璃圆角24），只装一小块内容；大布局面板用 plainPanel 素面，不用它
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("glassCard")

class ActionButton(QPushButton):
    # 每屏一个主操作（liquidglass action-button）：tinted 蓝胶囊 xl64，
    # 右侧箭头水滴与主体分离，悬停微融合、按下融合（tempo quick 250ms），
    # pending 水滴变 spinner、success 对勾+高光膨胀（tempo default 400ms）。
    # 状态文案：idle「开始工作」/ pending「工作中…」/ success「完成」/ error「没剪成」，
    # success/error 停留 1.6s 自动回 idle。setText 兼容旧调用（工作中…→pending）。
    def __init__(self, text="开始工作", parent=None):
        super().__init__(text, parent)
        self.setObjectName("actionBtn")
        self.setProperty("material", "tinted"); self.setProperty("glassSize", "xl")
        self.setFixedHeight(BTN_H["xl"]); self.setFixedWidth(216)  # 主按钮缩短：文案+水滴胶囊
        self.setCursor(Qt.PointingHandCursor)
        f = QFont(THEME["font"], 20); f.setBold(True); self.setFont(f)
        self._state = "idle"; self._label = text
        self._merge = 0.0; self._swell = 0.0; self._spin = 0.0
        self._anims = []
        self._spin_timer = QTimer(self); self._spin_timer.setInterval(16)
        self._spin_timer.timeout.connect(self._tick_spin)
        self._back_timer = QTimer(self); self._back_timer.setSingleShot(True)
        self._back_timer.timeout.connect(lambda: self.set_state("idle"))
    # -- 状态 --
    def set_state(self, state, label=None):
        self._state = state
        self._label = label or {"idle": "开始工作", "pending": "工作中…",
                                "success": "完成", "error": "没剪成"}[state]
        QPushButton.setText(self, self._label)
        if state == "pending":
            self._spin_timer.start(); self._animate_merge(1.0, THEME["tempo"]["quick"])
        else:
            self._spin_timer.stop()
            self._animate_merge(0.0, THEME["tempo"]["default"])
        if state == "success":
            self._animate_swell()
        if state in ("success", "error"):
            self._back_timer.start(1600)
        self.update()
    def set_success(self, label="完成"):
        self.set_state("success", label)
    def set_error(self, label="没剪成"):
        self.set_state("error", label)
    def setText(self, text):
        # 旧代码 setText("工作中…"/"开始工作") 直接映射状态；success/error 展示期不被覆盖
        if "工作中" in str(text):
            self.set_state("pending", str(text))
        elif str(text) == "开始工作" and self._state not in ("success", "error"):
            self.set_state("idle", str(text))
        else:
            self._label = str(text); QPushButton.setText(self, self._label); self.update()
    def setEnabled(self, enabled):
        super().setEnabled(enabled); self.update()
    # -- 动画 --
    def _tick_spin(self):
        self._spin = (self._spin + 9.0) % 360.0; self.update()
    def _animate_merge(self, target, ms):
        anim = QVariantAnimation(self)
        anim.setStartValue(float(self._merge)); anim.setEndValue(float(target))
        anim.setDuration(ms); anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.valueChanged.connect(lambda v: (setattr(self, "_merge", float(v)), self.update()))
        self._anims = [a for a in self._anims if a.state() == QVariantAnimation.Running]
        self._anims.append(anim); anim.start()
    def _animate_swell(self):
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0); anim.setEndValue(1.0)
        anim.setDuration(THEME["tempo"]["default"]); anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.valueChanged.connect(lambda v: (setattr(self, "_swell", float(v)), self.update()))
        self._anims.append(anim); anim.start()
    def enterEvent(self, event):
        if self.isEnabled() and self._state == "idle":
            self._animate_merge(0.35, THEME["tempo"]["quick"])
        super().enterEvent(event)
    def leaveEvent(self, event):
        if self._state == "idle":
            self._animate_merge(0.0, THEME["tempo"]["quick"])
        super().leaveEvent(event)
    def mousePressEvent(self, event):
        if self.isEnabled():
            self._animate_merge(1.0, THEME["tempo"]["quick"])  # 按下水滴融合
        super().mousePressEvent(event)
    def mouseReleaseEvent(self, event):
        if self._state == "idle":
            self._animate_merge(0.35 if self.underMouse() else 0.0, THEME["tempo"]["quick"])
        super().mouseReleaseEvent(event)
    # -- 自绘 tinted 胶囊 + 水滴 --
    def paintEvent(self, _event):
        pa = QPainter(self); pa.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height(); r = h / 2.0
        rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
        enabled = self.isEnabled() or self._state == "pending"
        base_alpha = 153 if enabled else 80          # tint 0.6
        if self._state == "error":
            top, bot = QColor(190, 60, 70, base_alpha + 30), QColor(140, 40, 55, base_alpha)
        else:
            top, bot = QColor(37, 99, 235, base_alpha + 37), QColor(37, 99, 235, base_alpha)
        grad = QLinearGradient(0, 0, 0, h); grad.setColorAt(0, top); grad.setColorAt(1, bot)
        pa.setBrush(QBrush(grad))
        pa.setPen(QPen(QColor(34, 211, 238, 180 if enabled else 80), 1.2))
        pa.drawRoundedRect(rect, r, r)
        # success 高光膨胀：自水滴向外扩散的青色光晕，400ms 衰减
        if self._state == "success" and self._swell < 1.0:
            cx, cy = w - r, h / 2.0
            glow_r = r + (w - r) * self._swell
            glow = QRadialGradient(cx, cy, glow_r)
            glow.setColorAt(0, QColor(34, 211, 238, int(150 * (1 - self._swell))))
            glow.setColorAt(1, QColor(34, 211, 238, 0))
            pa.save()
            clip = QPainterPath(); clip.addRoundedRect(rect, r, r); pa.setClipPath(clip)
            pa.setPen(Qt.NoPen); pa.setBrush(QBrush(glow))
            pa.drawEllipse(QPointF(cx, cy), glow_r, glow_r); pa.restore()
        # 顶部锐边高光（与 overlay 45° 高光同味，ActionButton 不叠 overlay 防双描边）
        pa.setPen(QPen(QColor(255, 255, 255, 140 if enabled else 60), 1.2)); pa.setBrush(Qt.NoBrush)
        pa.drawArc(QRectF(2, 2, w - 4, h - 4), 25 * 16, 130 * 16)
        # 水滴：与主体分离 gap，按下/pending 融合（gap→0、半径膨胀）
        drop_r = (h - 16) / 2.0 + 5.0 * self._merge
        gap = 10.0 * (1.0 - self._merge)
        cx = w - 8 - drop_r - gap; cy = h / 2.0
        drop = QColor(34, 211, 238, 95 + int(70 * self._merge)) if self._state != "error" \
            else QColor(255, 140, 140, 120)
        pa.setBrush(drop); pa.setPen(QPen(QColor(255, 255, 255, 190 if enabled else 90), 1.2))
        pa.drawEllipse(QPointF(cx, cy), drop_r, drop_r)
        # 水滴内符号：箭头 / spinner / 对勾 / 感叹号
        pen = QPen(QColor(255, 255, 255, 255 if enabled else 160), 3.0)
        pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin); pa.setPen(pen)
        s = drop_r * 0.42
        if self._state == "pending":
            pa.drawArc(QRectF(cx - s, cy - s, 2 * s, 2 * s),
                       int(-self._spin * 16), 270 * 16)
        elif self._state == "success":
            path = QPainterPath()
            path.moveTo(cx - s, cy + s * 0.1); path.lineTo(cx - s * 0.25, cy + s * 0.75)
            path.lineTo(cx + s, cy - s * 0.7); pa.drawPath(path)
        elif self._state == "error":
            pa.drawLine(QPointF(cx, cy - s), QPointF(cx, cy + s * 0.35))
            pa.setBrush(QColor(255, 255, 255, 255)); pa.setPen(Qt.NoPen)
            pa.drawEllipse(QPointF(cx, cy + s * 0.8), 2.2, 2.2)
        else:
            path = QPainterPath()
            path.moveTo(cx - s, cy); path.lineTo(cx + s, cy)
            path.moveTo(cx + s * 0.25, cy - s * 0.7); path.lineTo(cx + s, cy)
            path.lineTo(cx + s * 0.25, cy + s * 0.7); pa.drawPath(path)
        # 文案居中于水滴左侧区域
        pa.setPen(QColor(255, 255, 255, 255 if enabled else 170))
        pa.setFont(self.font())
        pa.drawText(QRectF(12, 0, max(cx - drop_r - 20, 40), h),
                    Qt.AlignCenter, self._label)
        pa.end()

def apply_dark_titlebar(widget):
    """Windows 标题栏改浅蓝底+深蓝字（DWM，跟浅蓝皮肤）；非 Windows/旧系统静默降级。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        def set_attr(attr, value):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        set_attr(20, 0)          # 浅色标题栏（跟渐变浅蓝背景）
        set_attr(19, 0)          # 旧版 Win10 同一属性编号
        # COLORREF 是 0x00BBGGRR：浅蓝 RGB(211,235,255)=#D3EBFF，深字 RGB(18,49,78)=#12314E，边框 RGB(174,219,248)=#AEDBF8
        set_attr(35, 0x00FFEBD3)  # DWMWA_CAPTION_COLOR（Win11）
        set_attr(36, 0x004E3112)  # DWMWA_TEXT_COLOR（Win11）
        set_attr(34, 0x00F8DBAE)  # DWMWA_BORDER_COLOR（Win11）
    except Exception:
        pass  # 纯装饰：老系统不支持就用默认标题栏，不影响功能

class _TitleBarFilter(QObject):
    """主窗口/弹窗/消息框/文件框一显示就套深蓝科技标题栏，全软件一致。"""
    def eventFilter(self, obj, event):
        try:
            if event.type() == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow():
                apply_dark_titlebar(obj)
        except Exception:
            pass  # 纯装饰，绝不能拦事件分发
        return False

def mask_key(key):
    """卡密打码：只露头尾各4位，中间 ***；短卡全打码。"""
    key = str(key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}***{key[-4:]}"

def masked_saved_key():
    """本机已保存卡密的打码形式；没保存返回空。"""
    try:
        f = lic_file()
        return mask_key(f.read_text(encoding="utf-8")) if f.exists() else ""
    except (OSError, UnicodeDecodeError):
        return ""  # 卡密文件读不了按未保存显示，登录流程会再明确报错

def license_error_advice(err):
    """卡密错误分类 -> (弹窗标题, 正文)：写清原因+怎么办。"""
    e = str(err or "").strip()
    if not e or "请输入" in e or "先输入" in e:
        return "卡密错误", "还没有输入卡密。\n\n请把买到的卡密完整粘贴进来再点登录，注意不要带空格。"
    if any(k in e for k in ("连接不上", "网络", "超时", "服务器", "未配置云验证")):
        return "连接失败", f"{e}\n\n这是网络问题，不是卡密的问题。请检查电脑网络（能正常打开网页吗），然后点登录重试；一直连不上请联系卖家。"
    if "禁用" in e or "停用" in e or "封" in e:
        return "卡密错误", f"{e}\n\n这张卡密已被禁用，不能登录。请联系卖家确认，或换一张新卡密。"
    if "过期" in e or "到期" in e:
        return "卡密错误", f"{e}\n\n这张卡密已经到期。请联系卖家购买续费卡密，输入新卡密即可继续使用。"
    if any(k in e for k in ("其他设备", "别的电脑", "已绑定", "绑定了", "换机", "解绑")):
        return "卡密错误", f"{e}\n\n这张卡密可能已绑定在另一台电脑上。请先在原电脑点「解绑」，再在这台电脑登录；原电脑不在身边请联系卖家处理。"
    if "无效" in e or "不存在" in e or "错误" in e:
        return "卡密错误", f"{e}\n\n请检查卡密是否输错：建议直接复制粘贴，不要手打，注意不要多空格、不要漏字符。确认无误还不行，请联系卖家核对这张卡。"
    return "卡密错误", f"{e}\n\n请检查卡密是否输错（建议复制粘贴），确认无误还不行请联系卖家。"

def app_icon():
    """软件图标（assets/app_icon.png）；文件缺失时返回空图标不崩。"""
    try:
        if ICON_PATH.exists():
            return QIcon(str(ICON_PATH))
    except Exception:
        pass  # 图标坏了用空图标，不挡启动
    return QIcon()

def round_pixmap(size=56):
    """吉祥物头像：图标图圆形裁切；无图返回空 QPixmap。"""
    try:
        src = QPixmap(str(ICON_PATH))
        if src.isNull():
            return QPixmap()
        src = src.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        out = QPixmap(size, size); out.fill(Qt.transparent)
        painter = QPainter(out); painter.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath(); path.addEllipse(0, 0, size, size)
        painter.setClipPath(path)
        painter.drawPixmap((size - src.width()) // 2, (size - src.height()) // 2, src)
        painter.end()
        return out
    except Exception:
        return QPixmap()  # 头像画不出来就空着，调用方已判 isNull



class Worker(QThread):
    log = Signal(str)
    done = Signal(list)
    failed = Signal(str)
    stopped = Signal()
    def request_stop(self): core.request_stop()
    def __init__(self, kind, payload, opname):
        super().__init__()
        self.kind, self.payload, self.opname = kind, payload, opname
    def stamp(self):
        t = time.localtime()
        return f"{t.tm_hour}时{t.tm_min:02d}分{t.tm_sec:02d}秒"
    def run(self):
        core.clear_stop()
        self.log.emit(f"{self.stamp()} [{self.opname}] 正在准备素材和片段…")
        try:
            if self.kind == "scan":
                items = core.scan(self.payload)
                self.done.emit(items)
                return
            opts = self.payload["options"]
            if self.kind == "export" and opts.get("mode") == "batch_mix":
                done_n = [0]
                def _prog(_p):
                    done_n[0] += 1
                    self.log.emit(f"{self.stamp()} [{self.opname}] 导出第：{done_n[0]}个视频成功")
                _th = core._adaptive_threads() if int(opts.get("threads") or 0) <= 0 else max(1, min(int(opts.get("threads") or 0), core._adaptive_threads()))
                self.log.emit(f"线程数：{_th}（{'自动，按 CPU' if int(opts.get('threads') or 0) <= 0 else '手动'}，本机 {core._cpu_count()} 核）；显卡硬编：{'NVENC 已启用' if core._nvenc_ok() else '未启用，走 CPU 编码'}")
                o = dict(opts); o["seed"] = int(time.time() * 1000); o["threads"] = int(opts.get("threads") or 0); o["progress"] = _prog
                allf = core.do_export({"items": self.payload["items"], "options": o})
                self.done.emit(allf)
                return
            if self.kind == "op":
                files = core.do_op(self.payload)
            else:
                files = core.do_export(self.payload)
            for f in files:
                self.log.emit(f"{self.stamp()} [{self.opname}] 合成成功：{os.path.basename(str(f))}")
            self.done.emit(files)
        except core.StoppedError:
            self.stopped.emit()
        except Exception as e:
            self.failed.emit(str(e))


class MixWorker(QThread):
    line = Signal(str); done = Signal(int); failed = Signal(str)
    def __init__(self, folder, opts, count, threads, title="简易混剪"):
        super().__init__(); self.folder, self.opts, self.count, self.threads, self.title = folder, opts, count, threads, title; self.stop_flag = False
    def run(self):
        core.clear_stop(); done_n = [0]
        try:
            items = core.scan(self.folder, recursive=self.opts.get("recursive", True))
            def _prog(_p):
                done_n[0] += 1
                self.line.emit(f"{time.strftime('%H时%M分%S秒')} [{self.title}] 导出第：{done_n[0]}个视频成功")
            _th = core._adaptive_threads() if int(self.threads) <= 0 else max(1, min(int(self.threads), core._adaptive_threads()))
            self.line.emit(f"{time.strftime('%H时%M分%S秒')} 线程数：{_th}（{'自动，按 CPU' if int(self.threads) <= 0 else '手动'}，本机 {core._cpu_count()} 核）；显卡硬编：{'NVENC 已启用' if core._nvenc_ok() else '未启用，走 CPU 编码'}")
            o = dict(self.opts); o["output_count"] = self.count; o["seed"] = int(time.time() * 1000); o["threads"] = max(0, int(self.threads)); o["progress"] = _prog
            core.batch_mix(items, o)
            self.done.emit(done_n[0])
        except core.StoppedError: self.done.emit(done_n[0])
        except Exception: self.failed.emit(traceback.format_exc())

class SimpleMixDialog(GlassDialog):
    def __init__(self, parent=None, title="简易混剪", preset=None):
        super().__init__(parent); self.title = title; self.setWindowTitle(title); self.resize(1080, 760)
        lay = QVBoxLayout(self); grid = QGridLayout(); lay.addLayout(grid)
        def dirrow(r, label, chk_text=None):
            chk = None
            if chk_text: chk = QCheckBox(chk_text); grid.addWidget(chk, r, 0)
            grid.addWidget(QLabel(label), r, 1)
            ed = QLineEdit(); grid.addWidget(ed, r, 2)
            b1 = QPushButton("选择目录"); b2 = QPushButton("打开目录")
            grid.addWidget(b1, r, 3); grid.addWidget(b2, r, 4)
            combo = GlassComboBox(); combo.addItems(["随机不重复", "顺序使用"]); grid.addWidget(combo, r, 5)
            tot = QLabel("总数："); grid.addWidget(tot, r, 6)
            b1.clicked.connect(lambda: self._pick(ed, tot)); b2.clicked.connect(lambda: self._open(ed.text()))
            return chk, ed, combo, tot
        self.mat_chk, self.mat_dir, self.mat_combo, self.mat_tot = dirrow(0, "素材目录：")
        self.mat_tot.setText("素材总数：")
        self.subfolder = QCheckBox("加载下一级文件夹"); self.subfolder.setChecked(True); grid.addWidget(self.subfolder, 0, 7)
        self.audio_chk, self.audio_dir, self.audio_combo, self.audio_tot = dirrow(1, "音频目录：", "替换音频")
        self.intro_chk, self.intro_dir, self.intro_combo, self.intro_tot = dirrow(2, "片头目录：", "加片头")
        self.outro_chk, self.outro_dir, self.outro_combo, self.outro_tot = dirrow(3, "片尾目录：", "加片尾")
        self.music_chk, self.music_dir, self.music_combo, self.music_tot = dirrow(4, "音乐目录：", "加背景音乐")
        r5 = QHBoxLayout()
        self.bgvol = QDoubleSpinBox(); self.bgvol.setRange(0, 5); self.bgvol.setValue(0.3); self.bgvol.setSingleStep(0.1)
        self.bg_fade = QCheckBox("背景音淡入淡出")
        self.fgvol = QDoubleSpinBox(); self.fgvol.setRange(0, 5); self.fgvol.setValue(1); self.fgvol.setSingleStep(0.1)
        self.fg_fade = QCheckBox("前景音淡入淡出")
        for w in [QLabel("背景音量："), self.bgvol, QLabel("倍"), self.bg_fade, QLabel("前景音量："), self.fgvol, QLabel("倍"), self.fg_fade]: r5.addWidget(w)
        lay.addLayout(r5)
        self.mix_on = QCheckBox("是否混剪 混剪设置，对主素材生效"); self.mix_on.setChecked(True); lay.addWidget(self.mix_on)
        r6 = QHBoxLayout()
        self.dur_custom = QRadioButton("自定义时长 随机"); self.dur_custom.setChecked(True)
        self.dur_min = QDoubleSpinBox(); self.dur_min.setRange(0.5, 60); self.dur_min.setValue(2)
        self.dur_max = QDoubleSpinBox(); self.dur_max.setRange(0.5, 120); self.dur_max.setValue(3)
        self.dur_pct = QRadioButton("抽取单个片段的")
        self.percent = QSpinBox(); self.percent.setRange(1, 100); self.percent.setValue(20)
        self.from_zero = QCheckBox("从头0秒随机抽取"); self.from_front = QCheckBox("从中前部随机抽取")
        for w in [self.dur_custom, self.dur_min, QLabel("秒 到"), self.dur_max, QLabel("秒之间"), self.dur_pct, self.percent, QLabel("%时长"), self.from_zero, self.from_front]: r6.addWidget(w)
        lay.addLayout(r6)
        lay.addWidget(QLabel("四种时长模式："))
        r7 = QHBoxLayout()
        self.tm_range = QRadioButton("生成单个视频时长：随机"); self.tm_range.setChecked(True)
        self.total_min = QSpinBox(); self.total_min.setRange(1, 3600); self.total_min.setValue(88)
        self.total_max = QSpinBox(); self.total_max.setRange(1, 7200); self.total_max.setValue(206)
        self.trim_excess = QCheckBox("裁剪超出时长部分"); self.trim_excess.setChecked(True)
        self.tm_audio = QRadioButton("生成单个视频时长以选择的替换的音频的时长为准")
        for w in [self.tm_range, self.total_min, QLabel("秒 到"), self.total_max, QLabel("秒之间"), self.trim_excess, self.tm_audio]: r7.addWidget(w)
        lay.addLayout(r7)
        r8 = QHBoxLayout()
        self.tm_count = QRadioButton("每次使用"); self.count_mat = QSpinBox(); self.count_mat.setRange(1, 500); self.count_mat.setValue(10)
        self.tm_all = QRadioButton("每次所有素材合成"); self.front_n = QSpinBox(); self.front_n.setRange(0, 100); self.front_n.setValue(3)
        for w in [self.tm_count, self.count_mat, QLabel("个素材合成"), self.tm_all, QLabel("前几个素材顺序"), self.front_n, QLabel("后面素材全部乱序")]: r8.addWidget(w)
        lay.addLayout(r8)
        r9 = QHBoxLayout()
        self.intro_included = QCheckBox("片头内置【计入生成视频的时长】"); self.intro_included.setChecked(True)
        self.intro_mix = QCheckBox("片头视频也应用混剪抽取")
        self.no_repeat = QCheckBox("素材不重复使用"); self.stop_once = QCheckBox("素材使用1次后就停止")
        self.smart = QCheckBox("逻辑混剪（整句选取，按话术顺序）"); self.smart.setChecked(True)
        for w in [self.intro_included, self.intro_mix, self.no_repeat, self.stop_once, self.smart]: r9.addWidget(w)
        lay.addLayout(r9)
        r10 = QHBoxLayout()
        self.cl_fixed = QRadioButton("固定码率："); self.cl_fixed.setChecked(True)
        self.bitrate = QSpinBox(); self.bitrate.setRange(200, 50000); self.bitrate.setValue(5000)
        self.cl_dyn = QRadioButton("动态码率："); self.crf = QSpinBox(); self.crf.setRange(0, 51); self.crf.setValue(23)
        self.trans_on = QCheckBox("加转场")
        self.transition = GlassComboBox()
        for lab, val in [("淡入淡出", "fade"), ("叠化", "dissolve"), ("左滑", "slideleft"), ("擦除", "wipeleft")]: self.transition.addItem(lab, val)
        self.fast = QCheckBox("极速模式[速度更快]")
        for w in [QLabel("清晰度"), self.cl_fixed, self.bitrate, QLabel("kb/s"), self.cl_dyn, self.crf, QLabel("(0~51) 推荐23"), self.trans_on, QLabel("转场效果："), self.transition, self.fast]: r10.addWidget(w)
        lay.addLayout(r10)
        r11 = QHBoxLayout()
        self.mat_res = QLabel("素材分辨率  竖屏：1080*1920")
        self.same_res = QPushButton("设置一样的分辨率"); self.same_res.clicked.connect(self._same_res)
        self.out_res = GlassComboBox()
        for lab, val in [("高清 1080*1920 竖版", (1080, 1920)), ("高清 1920*1080 横版", (1920, 1080)), ("1080*1080 方版", (1080, 1080)), ("720*1280 竖版", (720, 1280))]: self.out_res.addItem(lab, val)
        self.name_mode = GlassComboBox()
        for lab, val in [("按第一个素材文件名", "first"), ("默认文件名", "default")]: self.name_mode.addItem(lab, val)
        for w in [self.mat_res, self.same_res, QLabel("导出分辨率："), self.out_res, QLabel("导出文件名："), self.name_mode]: r11.addWidget(w)
        lay.addLayout(r11)
        r12 = QHBoxLayout()
        self.gpu = GlassComboBox()
        for lab, val in [("Nvidia显卡", "nvidia"), ("不使用显卡加速", "none")]: self.gpu.addItem(lab, val)
        self.gpu_btn = QPushButton("检测本机显卡"); self.gpu_btn.clicked.connect(self._gpu_check)
        self.flip_on = QCheckBox("左右翻转")
        self.flip_mode = GlassComboBox()
        for lab, val in [("全部左右翻转", "flip"), ("随机左右翻转", "random"), ("间隔左右翻转", "interval")]: self.flip_mode.addItem(lab, val)
        self.flip_mode.setCurrentIndex(1)
        for w in [QLabel("显卡加速："), self.gpu, self.gpu_btn, self.flip_on, self.flip_mode]: r12.addWidget(w)
        lay.addLayout(r12)
        r125 = QHBoxLayout()
        self.prod_price = QLineEdit(); self.prod_price.setPlaceholderText("如 29.9元（缺价格句时生成补句用，不填不编数字）")
        self.prod_points = QLineEdit(); self.prod_points.setPlaceholderText("如 防漏,保温12小时,316不锈钢（逗号分隔）")
        self.prod_audience = QLineEdit(); self.prod_audience.setPlaceholderText("如 宝妈（可空，自动识别）")
        for w in [QLabel("产品价格："), self.prod_price, QLabel("核心卖点："), self.prod_points, QLabel("目标人群："), self.prod_audience]: r125.addWidget(w)
        lay.addLayout(r125)
        r126 = QHBoxLayout()
        self.erchuang = QCheckBox("二创处理（多素材打碎重组，提高过原创几率）"); self.erchuang.setChecked(True)
        self.fx_sticker = QCheckBox("贴纸"); self.fx_sticker.setChecked(True)
        self.fx_sfx = QCheckBox("特效声"); self.fx_sfx.setChecked(True)
        self.fx_speed = QCheckBox("变速"); self.fx_speed.setChecked(True)
        self.fx_zoom = QCheckBox("画面推近"); self.fx_zoom.setChecked(True)
        self.fx_pip = QCheckBox("画中画特写"); self.fx_pip.setChecked(True)
        self.fx_subtitle = QCheckBox("自己的字幕"); self.fx_subtitle.setChecked(True)
        for w in [self.erchuang, self.fx_sticker, self.fx_sfx, self.fx_speed,
                  self.fx_zoom, self.fx_pip, self.fx_subtitle]: r126.addWidget(w)
        lay.addLayout(r126)
        r13 = QHBoxLayout()
        self.save_dir = QLineEdit(); self.save_btn = QPushButton("选择目录")
        self.save_btn.clicked.connect(lambda: self._pick(self.save_dir, None))
        self.threads = QSpinBox(); self.threads.setRange(0, 16); self.threads.setValue(0)
        for w in [QLabel("保存目录"), self.save_dir, self.save_btn, QLabel("线程数（0=自动）"), self.threads]: r13.addWidget(w)
        lay.addLayout(r13)
        r14 = QHBoxLayout()
        self.start_btn = QPushButton("开始"); self.stop_btn = QPushButton("停止"); self.open_out = QPushButton("打开目录")
        self.gen_count = QSpinBox(); self.gen_count.setRange(1, 1000); self.gen_count.setValue(3)
        self.start_btn.clicked.connect(self._start); self.stop_btn.clicked.connect(self._stop)
        self.open_out.clicked.connect(lambda: self._open(self.save_dir.text() or str(core.OUT)))
        for w in [self.start_btn, self.stop_btn, self.open_out, QLabel("生成数量"), self.gen_count, QLabel("个")]: r14.addWidget(w)
        lay.addLayout(r14)
        self.logw = QTextEdit(); self.logw.setReadOnly(True); lay.addWidget(self.logw)
        self.worker = None
        if preset:
            if preset.get("front_n") is not None: self.front_n.setValue(preset["front_n"])
            if preset.get("tm_all"): self.tm_all.setChecked(True)
            if preset.get("tm_count"): self.tm_count.setChecked(True)
    def _pick(self, ed, tot):
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if not d: return
        ed.setText(d)
        if tot is not None:
            try: tot.setText(f"总数：{len(core._dir_videos(d))}")
            except Exception as e: tot.setText(f"总数：读取失败（{e}）")
    def _open(self, path):
        if path: QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    def _same_res(self):
        try:
            items = core.scan(self.mat_dir.text(), recursive=self.subfolder.isChecked())
            info = core.probe(items[0]["path"]); w, h = int(info.get("width") or 1080), int(info.get("height") or 1920)
            self.mat_res.setText(f"素材分辨率  {w}*{h}"); self._same = (w, h); self.logw.append(f"已按素材分辨率设置：{w}*{h}")
        except Exception as e: self.logw.append(f"读取素材分辨率失败：{e}")
    def _gpu_check(self):
        try:
            ok = core._nvenc_ok()
            self.logw.append("本机显卡加速可用（h264_nvenc，真机编码测试通过）" if ok else "本机未检测到 Nvidia 显卡加速，将自动用普通编码")
        except Exception as e: self.logw.append(f"检测失败：{e}")
    def opts(self):
        w, h = getattr(self, "_same", None) or self.out_res.currentData()
        tm = "range" if self.tm_range.isChecked() else ("audio" if self.tm_audio.isChecked() else ("count" if self.tm_count.isChecked() else "all"))
        return {"mode": "batch_mix", "recursive": self.subfolder.isChecked(),
            "duration_mode": "smart" if self.smart.isChecked() else ("percent" if self.dur_pct.isChecked() else "random"),
            "dur_min": self.dur_min.value(), "dur_max": self.dur_max.value(), "percent": self.percent.value(),
            "start_strategy": "zero" if self.from_zero.isChecked() else ("front" if self.from_front.isChecked() else "random"),
            "total_mode": tm, "total_min": self.total_min.value(), "total_max": self.total_max.value(),
            "count_materials": self.count_mat.value(), "front_order": self.front_n.value(),
            "segments_per_output": 3, "no_repeat": self.no_repeat.isChecked(), "stop_once": self.stop_once.isChecked(),
            "intro_on": self.intro_chk.isChecked(), "intro_dir": self.intro_dir.text(), "intro_random": self.intro_combo.currentIndex() == 0,
            "intro_included": self.intro_included.isChecked(), "intro_mix": self.intro_mix.isChecked(),
            "outro_on": self.outro_chk.isChecked(), "outro_dir": self.outro_dir.text(), "outro_random": self.outro_combo.currentIndex() == 0,
            "music_on": self.music_chk.isChecked(), "music_dir": self.music_dir.text(), "music_random": self.music_combo.currentIndex() == 0,
            "audio_on": self.audio_chk.isChecked(), "audio_dir": self.audio_dir.text(), "audio_random": self.audio_combo.currentIndex() == 0,
            "bgvol": self.bgvol.value(), "fgvol": self.fgvol.value(), "bg_fade": self.bg_fade.isChecked(), "fg_fade": self.fg_fade.isChecked(),
            "clarity_mode": "fixed" if self.cl_fixed.isChecked() else "dynamic", "bitrate_kbps": self.bitrate.value(), "crf": self.crf.value(),
            "transition": self.transition.currentData() if self.trans_on.isChecked() else "none", "fast_mode": self.fast.isChecked(),
            "out_w": w, "out_h": h, "ratio": "9:16", "name_mode": self.name_mode.currentData(), "gpu": self.gpu.currentData(),
            "flip": self.flip_mode.currentData() if self.flip_on.isChecked() else "none",
            "smart_dedupe": True, "hook_first": True, "output_dir": self.save_dir.text() or None,
            "product_price": self.prod_price.text().strip(), "selling_points": self.prod_points.text().strip(),
            "audience": self.prod_audience.text().strip(),
            "erchuang": self.erchuang.isChecked(), "fx_sticker": self.fx_sticker.isChecked(),
            "fx_sfx": self.fx_sfx.isChecked(), "fx_speed": self.fx_speed.isChecked(),
            "fx_zoom": self.fx_zoom.isChecked(), "fx_pip": self.fx_pip.isChecked(),
            "fx_subtitle": self.fx_subtitle.isChecked()}
    def _start(self):
        if not self.mat_dir.text().strip(): self.logw.append("先选素材目录"); return
        o = self.opts()
        if o.get("output_dir"): core.OUT.mkdir(parents=True, exist_ok=True)
        self.start_btn.setEnabled(False)
        self.worker = MixWorker(self.mat_dir.text().strip(), o, self.gen_count.value(), self.threads.value(), self.title)
        self.worker.line.connect(self.logw.append)
        self.worker.done.connect(lambda n: (self.logw.append(f"导出完成，共{n}条"), self.start_btn.setEnabled(True)))
        self.worker.failed.connect(lambda e: (self.logw.append(e[-800:]), self.start_btn.setEnabled(True)))
        self.worker.start()
    def _stop(self):
        if self.worker: self.worker.stop_flag = True; core.request_stop(); self.logw.append("已停止工作")



class ReplaceInsertDialog(GlassDialog):
    def __init__(self, parent):
        super().__init__(parent); self.win = parent; self.setWindowTitle("替换插入混剪"); self.resize(760, 640)
        lay = QVBoxLayout(self); form = QFormLayout()
        def drow(label):
            w = QWidget(); h = QHBoxLayout(w); e = QLineEdit(); b1 = QPushButton("选择目录"); b2 = QPushButton("打开目录")
            b1.clicked.connect(lambda: self._pick(e)); b2.clicked.connect(lambda: self._open(e.text()))
            h.addWidget(e); h.addWidget(b1); h.addWidget(b2); form.addRow(label, w); return e
        self.main_dir = drow("主视频目录"); self.sub_dir = drow("副视频目录（可放图片）")
        self.mode = GlassComboBox(); self.mode.addItems(["主副混剪（副叠加到主上）", "主副插入（主播到点插入副）", "主副混剪+插入"]); form.addRow("模式", self.mode)
        def num(label, val, mx=600):
            sp = QDoubleSpinBox(); sp.setRange(0, mx); sp.setValue(val); form.addRow(label, sp); return sp
        self.sub_start = num("副视频从第几秒抽取", 0); self.sub_len = num("副视频每次抽取秒数", 2)
        self.sub_gap = num("副视频间隔几秒抽取一次", 0); self.main_start = num("主视频从第几秒开始插入", 3)
        self.main_len = num("主视频每次播放几秒后再次插入", 5); self.opacity = num("副视频透明度", 1.0, 1.0)
        self.sub_effect = GlassComboBox(); self.sub_effect.addItems(["图片变大（缩放）", "图片左右移动"]); form.addRow("副图片效果", self.sub_effect)
        self.out_dir = drow("保存目录"); self.count = QSpinBox(); self.count.setRange(1, 999); self.count.setValue(1); form.addRow("生成数量", self.count)
        lay.addLayout(form)
        btns = QHBoxLayout(); self.start_btn = QPushButton("开始"); self.start_btn.clicked.connect(self._start)
        stop_btn = QPushButton("停止"); stop_btn.clicked.connect(lambda: (core.request_stop(), self._log("正在停止…")))
        btns.addWidget(self.start_btn); btns.addWidget(stop_btn); lay.addLayout(btns)
        self.log = QTextEdit(); self.log.setReadOnly(True); lay.addWidget(self.log)
        self.worker = None
    def _pick(self, e):
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if d: e.setText(d)
    def _open(self, d):
        if d and Path(d).exists(): os.startfile(d) if hasattr(os, "startfile") else None
    def _log(self, t):
        self.log.append(f"{time.strftime('%H时%M分%S秒')} [替换插入混剪] {t}")
    def _start(self):
        mains = core.scan(self.main_dir.text(), True) if self.main_dir.text() else []
        subs = []
        if self.sub_dir.text() and Path(self.sub_dir.text()).exists():
            subs = [str(x) for x in sorted(Path(self.sub_dir.text()).iterdir()) if x.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".jpg", ".jpeg", ".png", ".webp")]
        if not mains: self._log("主视频目录没有视频"); return
        if not subs: self._log("副视频目录没有视频/图片"); return
        self.start_btn.setEnabled(False); core.clear_stop()
        o = self.win.options(); o.update({"op": "replace_insert", "ri_mode": ["overlay", "insert", "both"][self.mode.currentIndex()], "sub_start": self.sub_start.value(), "sub_len": self.sub_len.value(), "sub_gap": self.sub_gap.value(), "main_start": self.main_start.value(), "main_len": self.main_len.value(), "opacity": self.opacity.value(), "sub_effect": ["zoom", "move"][self.sub_effect.currentIndex()], "image_path": subs[0], "sub_paths": subs, "output_count": self.count.value()})
        if self.out_dir.text(): o["output_dir"] = self.out_dir.text()
        items = [{"path": m["path"]} for m in mains]
        self.worker = Worker("op", {"items": items, "options": o}, "替换插入混剪"); self.worker.done.connect(self._done); self.worker.failed.connect(lambda e: (self._log(f"失败：{e}"), self.start_btn.setEnabled(True))); self.worker.start()
    def _done(self, files):
        self._log(f"导出成功，共 {len(files)} 个文件"); self.start_btn.setEnabled(True)

class ModuleDialog(GlassDialog):
    def __init__(self, parent, name, kind, value):
        super().__init__(parent); self.setWindowTitle(name); self.resize(860, 620)
        self.parent_main, self.name, self.kind, self.value = parent, name, kind, value
        lay = QVBoxLayout(self); form = QFormLayout(); lay.addLayout(form)
        self.mat_dir = QLineEdit(); b1 = QPushButton("选择目录"); b2 = QPushButton("打开目录"); self.mat_tot = QLabel("素材总数：")
        b1.clicked.connect(self._pick_mat); b2.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.mat_dir.text())))
        r = QHBoxLayout()
        for w in [self.mat_dir, b1, b2, self.mat_tot]: r.addWidget(w)
        form.addRow("素材目录：", r)
        self.dur_min = QDoubleSpinBox(); self.dur_min.setRange(0.5, 600); self.dur_min.setValue(2)
        self.dur_max = QDoubleSpinBox(); self.dur_max.setRange(0.5, 600); self.dur_max.setValue(3)
        r = QHBoxLayout()
        for w in [self.dur_min, QLabel("秒 到"), self.dur_max, QLabel("秒")]: r.addWidget(w)
        form.addRow("每段时长：", r)
        self.total_min = QSpinBox(); self.total_min.setRange(1, 3600); self.total_min.setValue(60)
        self.total_max = QSpinBox(); self.total_max.setRange(1, 7200); self.total_max.setValue(118)
        r = QHBoxLayout()
        for w in [self.total_min, QLabel("秒 到"), self.total_max, QLabel("秒随机")]: r.addWidget(w)
        form.addRow("成品时长：", r)
        self.ratio = GlassComboBox(); self.ratio.addItems(["9:16", "16:9", "1:1", "4:5"]); form.addRow("画面比例：", self.ratio)
        self.quality = GlassComboBox()
        for lab, val in [("高清", "high"), ("标准", "standard"), ("快速", "fast"), ("小文件", "small")]: self.quality.addItem(lab, val)
        self.quality.setCurrentIndex(1); form.addRow("清晰度：", self.quality)
        self.srt_path = QLineEdit(); sb = QPushButton("选择"); sb.clicked.connect(lambda: self._pick_file(self.srt_path))
        r = QHBoxLayout(); r.addWidget(self.srt_path); r.addWidget(sb); form.addRow("字幕文件：", r)
        self.image_path = QLineEdit(); ib = QPushButton("选择"); ib.clicked.connect(lambda: self._pick_file(self.image_path))
        r = QHBoxLayout(); r.addWidget(self.image_path); r.addWidget(ib); form.addRow("图片/音频文件：", r)
        self.preset = GlassComboBox(); self.preset.setEditable(True)
        _preset_opts = {"color_preset": [k for k in core.COLOR_PRESETS if not k.isascii()],
                        "subtitle_style": list(core.SUBTITLE_STYLES),
                        "preset_apply": [p["name"] for p in core.list_presets()],
                        "keyframe_motion": ["推近", "拉远", "左移", "右移"],
                        "speed": ["0.5", "0.75", "1.25", "1.5", "2"],
                        "transition_pack": list(core.TRANSITIONS),
                        "text_animation": core.TEXT_ANIMS,
                        "sticker_overlay": ["右下", "左上", "右上", "左下", "居中", "顶部居中", "底部居中"],
                        "pip_overlay": ["右下", "左上", "右上", "左下", "居中"],
                        "canvas_fill": ["模糊背景", "镜像填充", "纯色填充", "白边填充", "黑边填充", "放大裁切"],
                        "audio_waveform": ["线条波形", "柱状波形", "频谱柱状"],
                        "volume_envelope": ["淡入淡出", "开头渐强", "结尾渐弱", "中间压低", "呼吸起伏", "整体放大", "整体减小"],
                        "speed_curve": ["中间慢动作", "先慢后快", "先快后慢", "中间快进", "顿挫卡点", "全程慢动作", "全程快进"],
                        "filter_pack": list(core.FILTER_PACK),
                        "subtitle_animation": core.TEXT_ANIMS,
                        "export_preset": list(core.EXPORT_PRESETS) + ["GIF动图", "仅音频MP3", "封面图"],
                        "batch_export": ["竖屏+横屏+方形", "只竖屏", "竖屏+小红书", "全比例"],
                        "beat_montage": ["90BPM", "100BPM", "120BPM", "140BPM", "160BPM"],
                        "sfx_pack": ["叮咚提示", "扫过音效", "鼓点", "点击音", "弹出音", "成功音"],
                        "template_apply": list(core.TEMPLATES),
                        "white_balance": ["自动校正", "偏冷修正", "偏暖修正"],
                        "cover_make": ["大字标题", "底部标题", "居中标题"],
                        "mask_shape": ["圆形蒙版", "圆角矩形", "电影黑边", "左右竖条"],
                        "video_denoise": ["轻度降噪", "中等降噪", "强力降噪"],
                        "upscale": ["放大到1080", "放大到720", "放大到1440"],
                        "frame_interpolate": ["补到60帧", "补到48帧"],
                        "voice_change": ["萝莉音", "大叔音", "机器人", "电话音", "回声"],
                        "audio_effect": ["混响", "空旷大厅", "浴室", "收音机", "低音增强", "高音明亮"],
                        "region_mosaic": ["底部区域", "顶部区域", "中间区域", "全屏模糊"],
                        "progress_bar": ["粉色进度条", "蓝色进度条", "白色进度条"],
                        "rotate_flip": ["旋转90度", "旋转180度", "旋转270度", "水平镜像", "垂直翻转"],
                        "scopes": ["直方图", "矢量图", "波形监看"],
                        "motion_cut": ["2", "1", "3", "5"],
                        "expression_motion": ["呼吸缩放", "左右摇摆", "弹跳入场", "缓慢漂移"],
                        "mask_feather": ["圆形羽化", "圆角羽化"],
                        "particles": ["星光飘落"]}
        self.preset.addItems(_preset_opts.get(value, []))
        self.param = QLineEdit(); self.param.setPlaceholderText("参数（如倍速/运镜方式，可空）")
        r = QHBoxLayout(); r.addWidget(self.preset); r.addWidget(self.param)
        form.addRow("预设/样式：", r)
        self.save_dir = QLineEdit(); svb = QPushButton("选择目录"); svb.clicked.connect(lambda: self._pick_dir(self.save_dir))
        r = QHBoxLayout(); r.addWidget(self.save_dir); r.addWidget(svb); form.addRow("保存目录：", r)
        r = QHBoxLayout()
        self.start_btn = QPushButton("开始"); self.stop_btn = QPushButton("停止"); self.stop_btn.setEnabled(False)
        self.open_btn = QPushButton("打开目录"); self.gen_count = QSpinBox(); self.gen_count.setRange(1, 1000); self.gen_count.setValue(1)
        self.start_btn.clicked.connect(self._start); self.stop_btn.clicked.connect(self._stop)
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.save_dir.text() or str(core.OUT))))
        for w in [self.start_btn, self.stop_btn, self.open_btn, QLabel("生成数量"), self.gen_count, QLabel("个")]: r.addWidget(w)
        lay.addLayout(r)
        self.logw = QTextEdit(); self.logw.setReadOnly(True); lay.addWidget(self.logw)
        self.worker = None
    def _pick_mat(self):
        d = QFileDialog.getExistingDirectory(self, "选择素材目录")
        if d: self.mat_dir.setText(d); self.mat_tot.setText(f"素材总数：{len(core._dir_videos(d))}")
    def _pick_dir(self, ed):
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if d: ed.setText(d)
    def _pick_file(self, ed):
        f, _ = QFileDialog.getOpenFileName(self, "选择文件")
        if f: ed.setText(f)
    def _start(self):
        if not self.mat_dir.text().strip(): self.logw.append("先选素材目录"); return
        core.clear_stop(); self.start_btn.setEnabled(False); self.stop_btn.setEnabled(True)
        self.worker = Worker("scan", self.mat_dir.text().strip(), "导入")
        self.worker.done.connect(self._scanned); self.worker.failed.connect(self._failed); self.worker.stopped.connect(self._stopped)
        self.worker.start()
    def _scanned(self, items):
        o = self.parent_main.options()
        o.update({"dur_min": self.dur_min.value(), "dur_max": self.dur_max.value(), "total_min": self.total_min.value(),
                  "total_max": self.total_max.value(), "ratio": self.ratio.currentText(), "quality": self.quality.currentData(),
                  "srt_path": self.srt_path.text().strip(), "image_path": self.image_path.text().strip(),
                  "output_dir": self.save_dir.text().strip(), "output_count": self.gen_count.value(),
                  "preset": self.preset.currentText().strip(), "param": self.param.text().strip()})
        if self.kind == "op": o["op"] = self.value
        if o.get("op") in ("storyboard_folders", "simple_synth", "quick_synth2"): o["image_path"] = self.mat_dir.text().strip()
        else: o["mode"] = self.value
        payload = {"items": [{"path": x["path"], "segments": x.get("segments")} for x in items], "options": o}
        self.worker = Worker("op" if self.kind == "op" else "export", payload, self.name)
        self.worker.log.connect(self.logw.append)
        self.worker.done.connect(lambda files: (self.logw.append(f"导出完成，共 {len(files)} 个文件"), self._reset()))
        self.worker.failed.connect(self._failed); self.worker.stopped.connect(self._stopped)
        self.worker.start()
    def _stop(self):
        core.request_stop(); self.logw.append("正在停止…")
    def _reset(self): self.start_btn.setEnabled(True); self.stop_btn.setEnabled(False)
    def _failed(self, e): self.logw.append(f"失败：{e}"); self._reset()
    def _stopped(self): self.logw.append("已停止工作"); self._reset()

class UpdateWorker(QThread):
    result = Signal(object)  # evaluate 结果 dict，或 None（网络失败/清单坏）
    def __init__(self):
        super().__init__()
        self.error = ""  # 失败原因（逐源），手动检查时明确提示，不只说「失败」
    def run(self):
        errors = []
        try:
            result = update_check.check(errors=errors)
        except Exception as e:
            _log_swallowed("check_update", e)
            self.error = f"{type(e).__name__}: {e}"
            self.result.emit(None)
            return
        if result is None:
            self.error = "；".join(errors) or "更新清单拉取失败（原因未知）"
        self.result.emit(result)


# ---------------- 软件内更新下载（不跳网页） ----------------
# 多源加速：镜像1 ghfast / 镜像2 gh-proxy / GitHub 直连，测速选最快，慢了自动切源续传
_MIRROR_PREFIXES = ["https://ghfast.top/", "https://gh-proxy.com/"]

def source_label(url):
    u = str(url)
    if "gitee.com" in u: return "国内源"
    if "ghfast.top" in u: return "镜像1"
    if "gh-proxy.com" in u: return "镜像2"
    if "github.com" in u or "githubusercontent.com" in u: return "直连"
    return "加速源"

def expand_download_urls(urls):
    """把单个/多个下载地址展开成多源列表：识别出 GitHub 原始地址后补齐镜像+直连。
    已给的顺序优先，去重；非 GitHub 地址原样返回。"""
    if isinstance(urls, str):
        urls = [urls]
    urls = [str(u).strip() for u in (urls or []) if str(u).strip()]
    canonical = ""
    for u in urls:
        i = u.find("https://github.com/")
        if i >= 0:
            canonical = u[i:]; break
    out = list(urls)
    if canonical:
        for cand in [p + canonical for p in _MIRROR_PREFIXES] + [canonical]:
            if cand not in out:
                out.append(cand)
    seen = set(); dedup = []
    for u in out:
        if u not in seen:
            seen.add(u); dedup.append(u)
    return dedup

def _probe_source(url, timeout=5, probe_bytes=65536):
    """Range 请求前 64KB 计时，返回速度 B/s；失败返回 None。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": f"hunjian/{APP_VERSION} updater",
        "Range": f"bytes=0-{probe_bytes - 1}"})
    t0 = time.time(); got = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            while got < probe_bytes:
                buf = resp.read(min(16384, probe_bytes - got))
                if not buf:
                    break
                got += len(buf)
    except Exception:
        return None  # 测速失败只影响排序，该源仍排最后兜底尝试
    dt = max(time.time() - t0, 0.001)
    return got / dt if got else None

def rank_sources(urls, probe_timeout=5):
    """并行测速后按速度降序排源；测速失败的排最后（保持原顺序兜底）。"""
    if len(urls) <= 1:
        return list(urls)
    speeds = {}
    def _run(u):
        speeds[u] = _probe_source(u, timeout=probe_timeout)
    threads = [threading.Thread(target=_run, args=(u,), daemon=True) for u in urls]
    for th in threads: th.start()
    for th in threads: th.join(probe_timeout + 2)
    return sorted(urls, key=lambda u: (speeds.get(u) is None, -(speeds.get(u) or 0)))

class _SlowSource(Exception):
    pass

class _BadSource(Exception):
    """该源文件与清单对不上（大小不一致）：重试同一源没用，立刻切下一个源。"""
    pass

def stream_download(url, dest, progress_cb=None, cancel_event=None, chunk=65536,
                    max_retries=12, source_cb=None, slow_bps=0.3 * 1024 * 1024,
                    slow_seconds=20, probe=True, expected_size=0):
    """多源流式下载到 dest：测速选最快源，断点续传，慢/断自动切源。
    url 可为单个地址或地址列表（update.json 的 download_urls）。
    progress_cb(done, total, speed)；source_cb(label, switched) 报当前源/切换。
    expected_size>0 时以清单大小为准校验各源，进度条从一开始就有总数。
    取消/失败抛异常且保留 .part 供续传；全部源耗尽抛 IOError（带各源原因）。"""
    urls = expand_download_urls(url)
    if not urls:
        raise IOError("没有可用的下载地址")
    dest = Path(dest); dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    done = tmp.stat().st_size if tmp.exists() else 0
    total = int(expected_size or 0); last_err = None
    if total and done > total:
        # .part 比完整包还大必是坏数据（串包/旧版本残留），留着续传永远对不上
        tmp.unlink(missing_ok=True); done = 0
    if total and done == total:
        # 上次下满但没落盘成 dest（或校验失败保留的完整 .part）：先落盘，
        # 好坏由调用方的大小/MZ/sha256 校验判定，坏了会清掉重下，不在这里猜。
        tmp.replace(dest)
        if progress_cb:
            progress_cb(done, total, 0)
        return dest
    ordered = rank_sources(urls) if probe else list(urls)
    per_source_retries = max(1, max_retries // max(len(ordered), 1)) if len(ordered) > 1 else max_retries
    for si, src in enumerate(ordered):
        if source_cb:
            source_cb(source_label(src), si > 0)
        attempt = 0
        while attempt <= per_source_retries:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("已取消下载（已下部分保留，下次自动续传）")
            headers = {"User-Agent": f"hunjian/{APP_VERSION} updater"}
            if done > 0:
                headers["Range"] = f"bytes={done}-"
            req = urllib.request.Request(src, headers=headers)
            samples = []  # (time, done) 滚动测速
            slow_since = None; last_emit = 0.0
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    status = getattr(resp, "status", 200)
                    if done > 0 and status == 200:
                        done = 0  # 服务器不支持续传，从头来
                    cr = resp.headers.get("Content-Range") or ""
                    src_total = 0
                    if "/" in cr:
                        try: src_total = int(cr.rsplit("/", 1)[1])
                        except ValueError: src_total = 0  # 头坏了就靠 Content-Length
                    if not src_total:
                        try: cl = int(resp.headers.get("Content-Length") or 0)
                        except ValueError: cl = 0
                        src_total = done + cl if status == 206 else cl
                    if total and src_total and src_total != total:
                        raise _BadSource(
                            f"{source_label(src)}文件大小不一致（源 {src_total} 字节，清单 {total} 字节），已跳过该源")
                    total = src_total or total
                    mode = "ab" if done > 0 and status == 206 else "wb"
                    if mode == "wb":
                        done = 0
                    with open(tmp, mode) as f:
                        while True:
                            if cancel_event is not None and cancel_event.is_set():
                                raise InterruptedError("已取消下载（已下部分保留，下次自动续传）")
                            buf = resp.read(chunk)
                            if not buf:
                                break
                            f.write(buf); done += len(buf)
                            now = time.time()
                            samples.append((now, done))
                            while samples and now - samples[0][0] > 5:
                                samples.pop(0)
                            span = now - samples[0][0] if samples else 0
                            speed = (done - samples[0][1]) / span if span > 0.5 else 0
                            if progress_cb and (now - last_emit >= 0.2 or (total and done >= total)):
                                last_emit = now
                                progress_cb(done, total, speed)
                            # 慢速切源：滚动速度持续低于阈值 slow_seconds，且还有别的源
                            if si < len(ordered) - 1 and span > 2:
                                if speed < slow_bps:
                                    if slow_since is None:
                                        slow_since = now
                                    elif now - slow_since >= slow_seconds:
                                        raise _SlowSource(
                                            f"{source_label(src)}速度过慢（{speed/1048576:.2f} MB/s），切换加速源")
                                else:
                                    slow_since = None
                if total and done < total:
                    raise IOError(f"连接中断，已下 {done}/{total} 字节，正在续传…")
                if total and done != total:
                    raise IOError(f"下载大小不一致：{done}/{total} 字节")
                if progress_cb:
                    progress_cb(done, total or done, 0)  # 进度条明确走满
                tmp.replace(dest)
                return dest
            except InterruptedError:
                raise
            except urllib.error.HTTPError as e:
                last_err = e; attempt += 1
                done = tmp.stat().st_size if tmp.exists() else 0
                if e.code == 416 and done > 0:
                    # Range 起点越界：.part 已下满或与源文件对不上。
                    # 已知总数且正好下满就落盘交校验；否则清掉坏 .part 从头来。
                    if total and done == total:
                        tmp.replace(dest)
                        if progress_cb:
                            progress_cb(done, total, 0)
                        return dest
                    tmp.unlink(missing_ok=True); done = 0
                if attempt > per_source_retries:
                    break
                time.sleep(min(2 * attempt, 5))
            except (_SlowSource, _BadSource) as e:
                last_err = e
                done = tmp.stat().st_size if tmp.exists() else 0
                break  # 直接切下一个源续传，不在坏源上重试耗时间
            except Exception as e:
                last_err = e; attempt += 1
                done = tmp.stat().st_size if tmp.exists() else 0
                if attempt > per_source_retries:
                    break
                if progress_cb:
                    progress_cb(done, total, 0)
                time.sleep(min(2 * attempt, 5))
    raise IOError(f"下载失败（已试{len(ordered)}个源，已下 {done} 字节保留，下次点重试可续传）：{last_err}")

def normalize_parts(parts):
    """校验清单分片字段，返回 [{'url','size'}]；不合法的片丢弃。"""
    out = []
    for p in parts or []:
        if not isinstance(p, dict):
            continue
        url = str(p.get("url", "")).strip()
        try:
            size = int(p.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if url and size > 0:
            out.append({"url": url, "size": size})
    return out

def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for buf in iter(lambda: f.read(1024 * 1024), b""):
            h.update(buf)
    return h.hexdigest()

def download_parts(parts, dest, progress_cb=None, cancel_event=None,
                   source_cb=None, sha256="", total_size=0, max_retries=6):
    """Gitee 分片下载：逐片断点续传（dest.part1/.part2…），拼成完整包并校验。
    进度按总大小报；source_cb 报「国内源 第N/M片」。
    取消抛 InterruptedError（保留分片）；失败/校验不对抛 IOError（不产出 dest）。"""
    parts = normalize_parts(parts)
    if not parts:
        raise IOError("清单没有可用的分片")
    dest = Path(dest); dest.parent.mkdir(parents=True, exist_ok=True)
    total = int(total_size or 0) or sum(p["size"] for p in parts)
    if sum(p["size"] for p in parts) != total:
        raise IOError("分片大小之和与清单总大小不一致")
    done_before = 0
    for i, part in enumerate(parts, 1):
        if source_cb:
            source_cb(f"国内源 第{i}/{len(parts)}片", i > 1)
        part_path = dest.with_suffix(dest.suffix + f".part{i}")
        expected = part["size"]
        if part_path.exists() and part_path.stat().st_size > expected:
            part_path.unlink()  # 超长必是坏片，重下
        attempt = 0; last_err = None
        while not (part_path.exists() and part_path.stat().st_size == expected):
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("已取消下载（已下分片保留，下次自动续传）")
            done = part_path.stat().st_size if part_path.exists() else 0
            headers = {"User-Agent": f"hunjian/{APP_VERSION} updater"}
            if done > 0:
                headers["Range"] = f"bytes={done}-"
            req = urllib.request.Request(part["url"], headers=headers)
            samples = []; last_emit = 0.0
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    status = getattr(resp, "status", 200)
                    mode = "ab" if done > 0 and status == 206 else "wb"
                    if mode == "wb":
                        done = 0
                    with open(part_path, mode) as f:
                        while done < expected:
                            if cancel_event is not None and cancel_event.is_set():
                                raise InterruptedError("已取消下载（已下分片保留，下次自动续传）")
                            buf = resp.read(min(65536, expected - done))
                            if not buf:
                                break
                            f.write(buf); done += len(buf)
                            now = time.time()
                            samples.append((now, done))
                            while samples and now - samples[0][0] > 5:
                                samples.pop(0)
                            span = now - samples[0][0] if samples else 0
                            speed = (done - samples[0][1]) / span if span > 0.5 else 0
                            if progress_cb and (now - last_emit >= 0.2 or done >= expected):
                                last_emit = now
                                progress_cb(done_before + done, total, speed)
                if done != expected:
                    raise IOError(f"第{i}片连接中断，已下 {done}/{expected} 字节，正在续传…")
            except InterruptedError:
                raise
            except Exception as e:
                last_err = e; attempt += 1
                if getattr(e, "code", None) in (403, 404):
                    raise IOError(f"国内源第{i}/{len(parts)}片下载失败：{last_err}")
                if attempt > max_retries:
                    raise IOError(f"国内源第{i}/{len(parts)}片下载失败：{last_err}")
                time.sleep(min(2 * attempt, 5))
        if progress_cb:
            progress_cb(done_before + expected, total, 0)
        done_before += expected
    # 拼接 + sha256 校验：先拼到临时文件，校验通过才落到 dest
    assembling = dest.with_suffix(dest.suffix + ".assembling")
    h = hashlib.sha256(); written = 0
    try:
        with open(assembling, "wb") as out:
            for i in range(1, len(parts) + 1):
                part_path = dest.with_suffix(dest.suffix + f".part{i}")
                with open(part_path, "rb") as f:
                    for buf in iter(lambda: f.read(1024 * 1024), b""):
                        out.write(buf); h.update(buf); written += len(buf)
    except OSError as e:
        assembling.unlink(missing_ok=True)  # 分片保留，修好磁盘问题可直接重试拼接
        raise IOError(f"拼接安装包失败（分片已保留，可重试）：{e}")
    if written != total:
        assembling.unlink(missing_ok=True)
        raise IOError(f"拼接大小不一致：{written}/{total} 字节，不安装（分片已保留）")
    if sha256 and h.hexdigest().lower() != str(sha256).strip().lower():
        assembling.unlink(missing_ok=True)
        # 分片大小都对但内容坏了：原样保留 .partN 只会每次拼出同一个坏包死循环。
        # 改名 .bad 留档排查，点重试会重新下载分片。
        for i in range(1, len(parts) + 1):
            bad = dest.with_suffix(dest.suffix + f".part{i}.bad")
            dest.with_suffix(dest.suffix + f".part{i}").replace(bad)
        raise IOError("安装包 sha256 校验不对，不安装；损坏分片已改名 .bad 留档，点重试重新下载")
    assembling.replace(dest)
    for i in range(1, len(parts) + 1):
        dest.with_suffix(dest.suffix + f".part{i}").unlink(missing_ok=True)
    if progress_cb:
        progress_cb(total, total, 0)  # 进度条明确走满
    return dest

def _verify_downloaded(dest, sha256="", total_size=0):
    """下载后总校验：大小（清单给了就必须对上）+ MZ/zip 结构 + sha256。
    失败抛 IOError 并写明原因；不删文件，保留策略由调用方决定。"""
    verify_package(dest, expected_size=int(total_size or 0))
    if sha256 and _sha256_file(dest).lower() != str(sha256).strip().lower():
        raise IOError("安装包 sha256 校验不对，不安装")

def _retain_failed_package(dest, total_size=0):
    """校验失败的包怎么留：没下满的改回 .part 下次续传；已下满却坏的改名
    .bad 留档（原样留 .part 会被当成下满的包反复校验、永远装不上）。返回说明。"""
    dest = Path(dest)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        size = dest.stat().st_size if dest.exists() else 0
        if size and int(total_size or 0) and size < int(total_size):
            dest.replace(part)
            return f"已下 {size}/{int(total_size)} 字节保留为 .part，点重试自动续传"
        if size:
            bad = dest.with_suffix(dest.suffix + ".bad")
            dest.replace(bad)
            return f"坏包已保留为 {bad.name}，点重试重新下载"
    except OSError as e:
        return f"坏包保留失败（{e}），点重试重新下载"
    return "点重试重新下载"

def download_update(url, dest, progress_cb=None, cancel_event=None, source_cb=None,
                    parts=None, sha256="", total_size=0):
    """更新包下载入口：有分片先走国内源分片，失败自动回退整包多源。
    下满后统一校验大小/MZ（或 zip）/sha256，全过才返回 dest。
    取消/下载失败保留 .part 续传；校验失败按 _retain_failed_package 留档。"""
    parts = normalize_parts(parts)
    urls = expand_download_urls(url) if url else []
    dest = Path(dest); dest.parent.mkdir(parents=True, exist_ok=True)
    total_size = int(total_size or 0)
    # 上次已下好且校验过的完整包（比如装的时候失败了）：直接用，不重下。
    # 只在清单给了 sha256 或总大小、能确证是这一版时才免下载。
    if dest.exists() and (sha256 or total_size):
        try:
            _verify_downloaded(dest, sha256=sha256, total_size=total_size)
            if progress_cb:
                size = dest.stat().st_size
                progress_cb(size, total_size or size, 0)
            return dest
        except Exception:
            pass  # 旧包对不上就正常走下载，落盘时覆盖
    if parts:
        try:
            result = download_parts(parts, dest, progress_cb=progress_cb,
                                    cancel_event=cancel_event, source_cb=source_cb,
                                    sha256=sha256, total_size=total_size)
        except InterruptedError:
            raise
        except Exception as e:
            if not urls:
                raise
            if source_cb:
                source_cb("整包源", True)
            try:
                result = stream_download(urls, dest, progress_cb=progress_cb,
                                         cancel_event=cancel_event, source_cb=source_cb,
                                         expected_size=total_size)
            except InterruptedError:
                raise
            except Exception as e2:
                raise IOError(f"国内源分片失败（{e}）；整包下载也失败：{e2}")
    elif urls:
        # 完整 .part 残留先验：对得上直接落盘，坏了清掉重下，避免死循环
        part = dest.with_suffix(dest.suffix + ".part")
        if total_size and part.exists() and part.stat().st_size == total_size:
            try:
                _verify_downloaded(part, sha256=sha256, total_size=total_size)
                part.replace(dest)
                if progress_cb:
                    progress_cb(total_size, total_size, 0)
                return dest
            except Exception:
                part.replace(dest.with_suffix(dest.suffix + ".bad"))
        result = stream_download(urls, dest, progress_cb=progress_cb,
                                 cancel_event=cancel_event, source_cb=source_cb,
                                 expected_size=total_size)
    else:
        raise IOError("更新清单没有可用的下载地址（整包和分片都没有）")
    try:
        _verify_downloaded(dest, sha256=sha256, total_size=total_size)
    except Exception as e:
        raise IOError(f"{e}；{_retain_failed_package(dest, total_size)}")
    if progress_cb:
        size = dest.stat().st_size
        progress_cb(size, total_size or size, 0)  # 校验通过，进度条走满
    return result

def verify_exe(path, expected_size=0):
    """校验 exe 安装包：大小（清单给了必须对上）+ PE 头 MZ，返回字节数；坏包抛异常。"""
    path = Path(path)
    size = path.stat().st_size
    if size <= 0:
        raise IOError("安装包为空（0 字节），请重新下载")
    if int(expected_size or 0) and size != int(expected_size):
        raise IOError(f"安装包大小不对：已下 {size} 字节，清单应为 {int(expected_size)} 字节，不安装")
    with open(path, "rb") as f:
        if f.read(2) != b"MZ":
            raise IOError("安装包损坏（文件头不是 MZ，不是有效的 exe），不安装，请重新下载")
    return size

def verify_package(path, expected_size=0):
    """按扩展名校验更新包：.exe 走大小+MZ 校验，其余走大小+zip 校验。
    .exe.part / .exe.bad 这类保留文件按去掉尾缀后的真扩展名判定。"""
    name = str(path).lower()
    for tail in (".part", ".bad", ".assembling"):
        if name.endswith(tail):
            name = name[: -len(tail)]
            break
    if name.endswith(".exe"):
        return verify_exe(path, expected_size=expected_size)
    size = Path(path).stat().st_size
    if int(expected_size or 0) and size != int(expected_size):
        raise IOError(f"更新包大小不对：已下 {size} 字节，清单应为 {int(expected_size)} 字节，不安装")
    return verify_zip(path)

def verify_zip(path):
    """校验 zip 可打开且无损坏条目，返回条目数；坏包抛异常。"""
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad:
            raise IOError(f"安装包损坏（{bad}），请重新下载")
        return len(z.namelist())

def extract_update(zip_path, out_dir):
    """安全解压（防路径穿越），返回含 gui.py 的新版根目录。"""
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            target = (out_dir / name).resolve()
            if not str(target).startswith(str(out_dir.resolve())):
                raise IOError(f"安装包含非法路径：{name}")
        z.extractall(out_dir)
    for cand in [out_dir] + [d for d in out_dir.iterdir() if d.is_dir()]:
        if (cand / "gui.py").exists():
            return cand
    return out_dir

def write_update_script(new_dir, app_dir):
    """生成 Windows 更新脚本：等旧进程退出后覆盖程序文件（不动用户数据目录）并重启。"""
    script = Path(app_dir) / "updates" / "apply_update.bat"
    script.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "echo 正在更新，请勿关闭此窗口...",
        ":wait",
        f'tasklist /FI "PID eq {os.getpid()}" 2>nul | find "{os.getpid()}" >nul && (timeout /t 1 /nobreak >nul & goto wait)',
        f'robocopy "{new_dir}" "{app_dir}" /E /XD outputs cache imports tmp core2_logs /XF license.txt license_state.json timeline_autosave.json ui_state.json tutorial_done.json /R:3 /W:1',
        "if errorlevel 8 (",
        "  echo 更新失败：文件覆盖没成功，旧版文件可能被占用。",
        f'  echo 新版已解压在：{new_dir}',
        "  echo 请关闭软件后双击桌面图标重试，或手动把新版文件覆盖到程序目录。",
        "  pause",
        "  exit /b 1",
        ")",
        "echo 更新完成，正在重启...",
        f'start "" /D "{app_dir}" "{Path(app_dir) / "run.bat"}"',
        'del "%~f0"',
    ]
    script.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return script

def silent_install_command(installer, install_dir):
    """NSIS 静默安装命令：/S 全静默（无向导），/D= 指定目录且必须放最后、不加引号。"""
    return [str(installer), "/S", "/NOLAUNCH", f"/D={install_dir}"]

def write_silent_install_script(installer, install_dir, version, pid=None, temp_dir=None):
    """（已停用）全自动静默安装辅助脚本：更新流程已改弹向导手动装，不再调用本函数。
    保留代码备查。生成 PowerShell 脚本，返回 (脚本, 日志, 就绪标记)。

    旧逻辑的“装完没后续”主要出在这里：
    1. 辅助脚本隐藏启动且没有握手，PowerShell 一旦被拦/解析失败，旧版已退出，
       用户什么都看不到；
    2. 只 Start-Process run.bat 就当成功，不检查新版窗口是否真的出现，
       隐藏窗口、run.bat 路径带空格、pythonw 秒退都会无声消失；
    3. 失败 MessageBox 从隐藏进程里弹，可能不在前台；
    4. 安装包放在程序 updates/ 里，安装器清理残留时可能把它删掉，
       失败后连手动安装的包都找不到。
    新逻辑：脚本先写就绪标记，旧版确认辅助进程活着才退出；安装包先复制到
    TEMP；装完按 version.py 精确核对真实目录；直接拉起 pythonw 并验窗口，
    不行再走桌面快捷方式/cmd/run.bat；全部失败才置顶弹窗、打开目录并重开旧版。
    """
    installer = Path(installer); install_dir = Path(install_dir)
    pid = int(pid or os.getpid())
    tmp = Path(temp_dir or tempfile.gettempdir())
    tmp.mkdir(parents=True, exist_ok=True)
    stamp = f"{pid}_{time.time_ns()}"
    script = tmp / f"hunjian_silent_update_{stamp}.ps1"
    log = tmp / f"hunjian_silent_update_{stamp}.log"
    ready = tmp / f"hunjian_silent_update_{stamp}.ready"
    ver = str(version).strip().lstrip("vV")

    def q(v):  # PowerShell 单引号字符串转义
        return "'" + str(v).replace("'", "''") + "'"

    template = r'''
$ErrorActionPreference = 'Continue'
$InstallerOriginal = __INSTALLER__
$InstallDir = __INSTALL_DIR__
$Log = __LOG__
$Ready = __READY__
$NewVer = __VERSION__
$OldPid = __PID__
$TempDir = Split-Path -Parent $PSCommandPath
$Installer = Join-Path $TempDir ('hunjian_update_installer_' + $OldPid + '_' + [Guid]::NewGuid().ToString('N') + '.exe')
$LaunchError = ''

function Write-Log($m) {
  try {
    Add-Content -LiteralPath $Log -Encoding UTF8 -Value ('[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m)
  } catch {}
}

function Show-TopMessage($Title, $Message) {
  Write-Log ("show message: " + $Title)
  try {
    Add-Type -AssemblyName System.Windows.Forms
    $owner = New-Object System.Windows.Forms.Form
    $owner.TopMost = $true
    $owner.ShowInTaskbar = $false
    $owner.Width = 1
    $owner.Height = 1
    $owner.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
    $owner.Show()
    $owner.Activate()
    [System.Windows.Forms.MessageBox]::Show($owner, $Message, $Title,
      [System.Windows.Forms.MessageBoxButtons]::OK,
      [System.Windows.Forms.MessageBoxIcon]::Error) | Out-Null
    $owner.Close()
    $owner.Dispose()
  } catch {
    Write-Log "top message failed: $_"
    try { & msg.exe $env:USERNAME $Message } catch { Write-Log "msg.exe failed: $_" }
  }
}

function Bring-ToFront($Handle) {
  try {
    if (-not ('HunjianWin32' -as [type])) {
      Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class HunjianWin32 {
  [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
}
'@
    }
    [HunjianWin32]::ShowWindowAsync($Handle, 9) | Out-Null
    [HunjianWin32]::SetForegroundWindow($Handle) | Out-Null
  } catch {
    Write-Log "bring to front failed: $_"
  }
}

function Get-AppProcesses($Dir) {
  $root = ([string]$Dir).TrimEnd('\')
  $guiPath = $root + '\gui.py'
  try {
    return @(Get-CimInstance Win32_Process | Where-Object {
      ($_.Name -eq 'pythonw.exe' -or $_.Name -eq 'python.exe') -and (
        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($root + '\', [System.StringComparison]::OrdinalIgnoreCase)) -or
        ($_.CommandLine -and $_.CommandLine.IndexOf($guiPath, [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
      )
    })
  } catch {
    Write-Log "get app processes failed: $_"
    return @()
  }
}

function Wait-AppWindow($Dir, $Seconds) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  $seenProcess = $false
  $started = Get-Date
  $noProcessLimit = [Math]::Min(6, [Math]::Max(1, $Seconds - 1))
  while ((Get-Date) -lt $deadline) {
    $procs = @(Get-AppProcesses $Dir)
    if ($procs.Count -gt 0) {
      $seenProcess = $true
      foreach ($info in $procs) {
        try {
          $p = Get-Process -Id $info.ProcessId -ErrorAction SilentlyContinue
          if ($p -and $p.MainWindowHandle -ne 0) {
            Write-Log ("app window verified pid={0} handle={1} dir={2}" -f $p.Id, $p.MainWindowHandle, $Dir)
            Bring-ToFront $p.MainWindowHandle
            return 'window'
          }
        } catch {}
      }
    } elseif ($seenProcess -and ((Get-Date) - $started).TotalSeconds -gt 3) {
      Write-Log "app process exited before window appeared dir=$Dir"
      return 'none'
    } elseif (-not $seenProcess -and ((Get-Date) - $started).TotalSeconds -gt $noProcessLimit) {
      Write-Log "no app process appeared dir=$Dir"
      return 'none'
    }
    Start-Sleep -Milliseconds 700
  }
  if ($seenProcess) { return 'running' }
  return 'none'
}

function Start-App($Dir, $Label) {
  $Dir = ([string]$Dir).TrimEnd('\')
  $pythonw = Join-Path $Dir 'python\pythonw.exe'
  $gui = Join-Path $Dir 'gui.py'
  $runBat = Join-Path $Dir 'run.bat'
  if (-not (Test-Path -LiteralPath $gui)) {
    Write-Log "cannot launch $Label, gui.py missing: $gui"
    return $false
  }
  $status = Wait-AppWindow $Dir 3
  if ($status -eq 'window') { return $true }
  if ($status -eq 'running') {
    $status = Wait-AppWindow $Dir 25
    return ($status -eq 'window')
  }

  $env:PYTHONUTF8 = '1'
  $env:PYTHONIOENCODING = 'utf-8'
  $ffmpegBin = Join-Path $Dir 'ffmpeg\bin'
  if (Test-Path -LiteralPath $ffmpegBin) { $env:PATH = $ffmpegBin + ';' + $env:PATH }

  if (Test-Path -LiteralPath $pythonw) {
    try {
      Write-Log "launch $Label direct pythonw dir=$Dir"
      $p = Start-Process -FilePath $pythonw -ArgumentList ('"' + $gui + '"') `
        -WorkingDirectory $Dir -WindowStyle Normal -PassThru
      Write-Log "direct pythonw pid=$($p.Id)"
      $status = Wait-AppWindow $Dir 30
      if ($status -eq 'window') { return $true }
      if ($status -eq 'running') {
        Write-Log "$Label process running but no window after wait; not spawning duplicate"
        return $false
      }
    } catch {
      Write-Log "direct pythonw launch failed: $_"
    }
  }

  $shortcutDirs = @()
  try { $shortcutDirs += [Environment]::GetFolderPath('Desktop') } catch {}
  if ($env:USERPROFILE) { $shortcutDirs += (Join-Path $env:USERPROFILE 'Desktop') }
  if ($env:OneDrive) { $shortcutDirs += (Join-Path $env:OneDrive 'Desktop') }
  foreach ($desktop in ($shortcutDirs | Select-Object -Unique)) {
    if (-not $desktop) { continue }
    $lnk = Join-Path $desktop 'AI批量混剪.lnk'
    if (Test-Path -LiteralPath $lnk) {
      try {
        Write-Log "launch $Label desktop shortcut $lnk"
        Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + $lnk + '"') -WindowStyle Normal
        $status = Wait-AppWindow $Dir 25
        if ($status -eq 'window') { return $true }
        if ($status -eq 'running') { return $false }
      } catch {
        Write-Log "desktop shortcut launch failed: $_"
      }
      break
    }
  }

  if (Test-Path -LiteralPath $runBat) {
    try {
      Write-Log "launch $Label via cmd start run.bat dir=$Dir"
      $args = '/c start "" /D "' + $Dir + '" "' + $runBat + '"'
      Start-Process -FilePath 'cmd.exe' -ArgumentList $args -WorkingDirectory $Dir -WindowStyle Normal
      $status = Wait-AppWindow $Dir 25
      if ($status -eq 'window') { return $true }
      if ($status -eq 'running') { return $false }
    } catch {
      Write-Log "cmd start run.bat failed: $_"
    }
    try {
      Write-Log "launch $Label direct run.bat dir=$Dir"
      Start-Process -FilePath $runBat -WorkingDirectory $Dir -WindowStyle Normal
      $status = Wait-AppWindow $Dir 25
      if ($status -eq 'window') { return $true }
      if ($status -eq 'running') { return $false }
    } catch {
      Write-Log "direct run.bat failed: $_"
    }
  }
  Write-Log "all launch attempts failed label=$Label dir=$Dir"
  return $false
}

$script:InTrap = $false
trap {
  if ($script:InTrap) { exit 9 }
  $script:InTrap = $true
  Write-Log "unhandled helper error: $_"
  Show-TopMessage 'AI批量混剪 自动安装出错' ("自动安装辅助进程出错，已尝试重新打开当前版本。`n`n日志：$Log`n安装目录：$InstallDir")
  try { Start-App $InstallDir 'old version' | Out-Null } catch {}
  exit 9
}

Write-Log "silent update to v$NewVer start"
Write-Log "installer_original=$InstallerOriginal"
Write-Log "install_dir=$InstallDir"
try {
  Set-Content -LiteralPath $Ready -Encoding UTF8 -Value $PID
  Write-Log "ready marker written pid=$PID"
} catch {
  Write-Log "ready marker failed: $_"
}

try {
  Copy-Item -LiteralPath $InstallerOriginal -Destination $Installer -Force
  Write-Log "installer copied to temp: $Installer"
} catch {
  $Installer = $InstallerOriginal
  Write-Log "copy installer to temp failed, use original: $_"
}

$waited = 0
while ((Get-Process -Id $OldPid -ErrorAction SilentlyContinue) -and $waited -lt 90) {
  Start-Sleep -Seconds 1
  $waited++
}
if (Get-Process -Id $OldPid -ErrorAction SilentlyContinue) {
  Write-Log "old process still running after ${waited}s; installer will close app processes in install dir"
} else {
  Write-Log "old process exited after ${waited}s, running installer /S"
}
Start-Sleep -Milliseconds 800

$rc = -1
try {
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $Installer
  # NSIS: /S 静默；/D= 必须最后且不加引号（目录含空格也一样），故手工拼参数串
  $psi.Arguments = "/S /NOLAUNCH /D=$InstallDir"
  $psi.UseShellExecute = $false
  $psi.CreateNoWindow = $true
  $psi.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Hidden
  $proc = [System.Diagnostics.Process]::Start($psi)
  if (-not $proc.WaitForExit(900000)) {
    Write-Log 'installer timeout after 900s, killing installer'
    try { $proc.Kill() } catch {}
    $rc = 'timeout'
  } else {
    $rc = $proc.ExitCode
  }
} catch {
  $LaunchError = $_.Exception.Message
  $rc = 'launch_failed'
  Write-Log "installer launch failed: $_"
}
Write-Log "installer exit code=$rc"

$found = $null
$candidateList = @($InstallDir)
try {
  $regDir = (Get-ItemProperty -Path 'HKCU:\Software\AI批量混剪' -Name 'InstallDir' -ErrorAction SilentlyContinue).InstallDir
  if ($regDir) { $candidateList += $regDir }
} catch {}
$candidateList += @('D:\AI批量混剪', 'E:\AI批量混剪', 'F:\AI批量混剪',
  (Join-Path $env:LOCALAPPDATA 'AI批量混剪'))
$seen = @{}
foreach ($d in $candidateList) {
  if (-not $d) { continue }
  $key = ([string]$d).TrimEnd('\').ToLowerInvariant()
  if ($seen.ContainsKey($key)) { continue }
  $seen[$key] = $true
  $vf = Join-Path $d 'version.py'
  $pattern = 'APP_VERSION\s*=\s*["'']' + [regex]::Escape($NewVer) + '["'']'
  $okVersion = (Test-Path -LiteralPath $vf) -and
    (Select-String -LiteralPath $vf -Pattern $pattern -Quiet)
  $okFiles = (Test-Path -LiteralPath (Join-Path $d 'gui.py')) -and
    (Test-Path -LiteralPath (Join-Path $d 'run.bat')) -and
    (Test-Path -LiteralPath (Join-Path $d 'python\pythonw.exe'))
  Write-Log "candidate dir=$d version_ok=$okVersion files_ok=$okFiles"
  if ($rc -eq 0 -and $okVersion -and $okFiles -and -not $found) { $found = $d }
}

if ($found) {
  Write-Log "installed new version verified at $found"
  if (Start-App $found 'new version') {
    Write-Log 'update success and new version window opened'
    Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
    exit 0
  }
  $msg = "新版本 v$NewVer 已安装到：`n$found`n`n" +
    "但自动打开失败。请双击桌面「AI批量混剪」图标打开；" +
    "已为你打开安装文件夹，也可以双击里面的 run.bat。`n`n" +
    "安装包保留：$Installer`n日志：$Log"
  Show-TopMessage 'AI批量混剪 已安装但没自动打开' $msg
  try { Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + $found + '"') } catch {}
  Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
  exit 3
}

if ($rc -eq 0) { $rc = 'notfound' }
Write-Log "update failed rc=$rc launch_error=$LaunchError"
$detail = ''
if ($LaunchError) { $detail = "`n启动安装程序错误：$LaunchError" }
$msg = "新版本 v$NewVer 自动安装失败（安装程序退出码 $rc）。$detail`n`n" +
  "安装包已保留：$Installer`n日志：$Log`n安装目录：$InstallDir`n`n" +
  '已尝试重新打开当前版本。可在软件里点「检查更新」重试，或双击上面保留的安装包手动安装。'
Show-TopMessage 'AI批量混剪 更新失败' $msg
if (-not (Start-App $InstallDir 'old version')) {
  $msg2 = "当前版本也没能自动重新打开。`n`n请双击桌面「AI批量混剪」图标，" +
    "或打开安装文件夹双击 run.bat：`n$InstallDir`n`n日志：$Log"
  Show-TopMessage 'AI批量混剪 没能自动打开' $msg2
  try { Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + $InstallDir + '"') } catch {}
}
Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
exit 2
'''
    script_text = (template
                   .replace("__INSTALLER__", q(installer))
                   .replace("__INSTALL_DIR__", q(install_dir))
                   .replace("__LOG__", q(log))
                   .replace("__READY__", q(ready))
                   .replace("__VERSION__", q(ver))
                   .replace("__PID__", str(pid)))
    # utf-8-sig: Windows PowerShell 5.1 靠 BOM 识别 UTF-8，否则中文路径乱码
    script.write_text(script_text.strip() + "\r\n", encoding="utf-8-sig")
    return script, log, ready

class _DownloadWorker(QThread):
    progress = Signal(int, int, float)
    source = Signal(str, bool)
    done = Signal(str)
    failed = Signal(str)
    cancelled = Signal()
    def __init__(self, url, dest, parts=None, sha256="", total_size=0):
        super().__init__(); self.url, self.dest = url, dest
        self.parts, self.sha256, self.total_size = parts, sha256, total_size
        self.cancel_event = threading.Event()
    def run(self):
        try:
            download_update(self.url, self.dest,
                            progress_cb=lambda d, tot, sp: self.progress.emit(d, tot, sp),
                            cancel_event=self.cancel_event,
                            source_cb=lambda label, switched: self.source.emit(label, switched),
                            parts=self.parts, sha256=self.sha256, total_size=self.total_size)
            # download_update 内已校验大小/MZ/sha256，这里再验一次大小+MZ 兜底
            verify_package(self.dest, expected_size=int(self.total_size or 0))
            self.done.emit(str(self.dest))
        except InterruptedError:
            self.cancelled.emit()
        except Exception as e:
            self.failed.emit(str(e))

class UpdateDownloadDialog(GlassDialog):
    """更新下载：进度条走满→校验大小/MZ/sha256→弹出安装向导手动安装
    （不再静默自动安装）。失败明确提示原因，.part 保留点重试续传。"""
    def __init__(self, parent, url, version, parts=None, sha256="", total_size=0):
        super().__init__(parent)
        self.urls = expand_download_urls(url) if url else []
        self.url = self.urls[0] if self.urls else ""
        self.parts = normalize_parts(parts)
        self.sha256, self.total_size = sha256, total_size
        self.version = version
        self.source_label_now = ""
        self.setWindowTitle(f"下载新版本 v{version}"); self.resize(560, 300)
        self.setWindowIcon(app_icon())
        lay = QVBoxLayout(self)
        self.info = QLabel(f"正在下载 v{version} 安装包，下完弹出安装向导手动安装…"); lay.addWidget(self.info)
        self.bar = QProgressBar(); self.bar.setRange(0, 100); self.bar.setValue(0); lay.addWidget(self.bar)
        self.detail = QLabel("准备中…"); self.detail.setWordWrap(True); lay.addWidget(self.detail)
        row = QHBoxLayout()
        self.cancel_btn = QPushButton("取消下载"); self.cancel_btn.clicked.connect(self._cancel)
        self.retry_btn = QPushButton("重试"); self.retry_btn.setVisible(False); self.retry_btn.clicked.connect(self._start)
        self.web_btn = QPushButton("打开网页下载"); self.web_btn.setVisible(False)
        self.web_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.url)))
        self.is_exe = (self.url.split("?")[0].split("#")[0].rstrip("/").lower().endswith(".exe")
                       or bool(self.parts))
        self.apply_btn = QPushButton("立即安装" if self.is_exe else "解压并更新"); self.apply_btn.setObjectName("loginBtn")
        self.apply_btn.setVisible(False); self.apply_btn.clicked.connect(self._apply)
        for b in [self.cancel_btn, self.retry_btn, self.web_btn, self.apply_btn]: row.addWidget(b)
        lay.addLayout(row)
        self.worker = None; self.zip_path = None
        QTimer.singleShot(100, self._start)
    def _dest(self):
        clean = self.url.split("?")[0].split("#")[0].rstrip("/")
        name = clean.rsplit("/", 1)[-1] if clean else ""
        if not name.lower().endswith((".zip", ".exe")):
            name = f"ai-batch-editor-v{self.version}-setup.exe" if self.is_exe else f"ai-batch-editor-v{self.version}.zip"
        return BASE_DIR / "updates" / name
    def _part_note(self):
        """失败/取消时说明已下部分保留在哪、重试怎么续。"""
        dest = self._dest(); mb = 1024 * 1024
        kept = []
        part = dest.with_suffix(dest.suffix + ".part")
        if part.exists() and part.stat().st_size:
            kept.append(f"{part.name}（{part.stat().st_size/mb:.1f} MB）")
        for i in range(1, len(self.parts) + 1):
            p = dest.with_suffix(dest.suffix + f".part{i}")
            if p.exists() and p.stat().st_size:
                kept.append(f"{p.name}（{p.stat().st_size/mb:.1f} MB）")
        if kept:
            return "已下部分已保留：" + "、".join(kept) + "，点「重试」自动续传，不用从头下。"
        return "点「重试」重新下载。"
    def _start(self):
        if self.worker is not None and self.worker.isRunning():
            return  # 防连点重试开两个下载线程抢同一个 .part
        self.retry_btn.setVisible(False); self.web_btn.setVisible(False); self.apply_btn.setVisible(False)
        self.cancel_btn.setVisible(True); self.cancel_btn.setEnabled(True)
        self.bar.setRange(0, 100); self.bar.setValue(0)
        self.info.setText(f"正在下载 v{self.version} 安装包，下完弹出安装向导手动安装…"); self.detail.setText("连接中…")
        self.worker = _DownloadWorker(self.urls, self._dest(), parts=self.parts,
                                      sha256=self.sha256, total_size=self.total_size)
        self.worker.progress.connect(self._on_progress)
        self.worker.source.connect(self._on_source)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.cancelled.connect(self._on_cancelled)
        self.worker.start()
    def _on_source(self, label, switched):
        self.source_label_now = label
        if label.startswith("国内源"):
            self.info.setText(f"正在下载 v{self.version} 安装包（{label}）…")
        elif switched:
            self.info.setText(f"已切换加速源（{label}），继续下载 v{self.version}…")
        else:
            self.info.setText(f"正在下载 v{self.version} 安装包（{label}）…")
    def _on_progress(self, done, total, speed):
        mb = 1024 * 1024
        src = f"　源：{self.source_label_now}" if self.source_label_now else ""
        total = int(total or 0) or int(self.total_size or 0)
        if total:
            done = min(int(done), total)
            self.bar.setRange(0, 100); self.bar.setValue(int(done * 100 / total))
            self.detail.setText(f"{done/mb:.1f} MB / {total/mb:.1f} MB　速度 {speed/mb:.1f} MB/s{src}")
        else:
            self.bar.setRange(0, 0)
            self.detail.setText(f"已下载 {done/mb:.1f} MB　速度 {speed/mb:.1f} MB/s{src}")
    def _on_done(self, path):
        self.zip_path = Path(path)
        self.bar.setRange(0, 100); self.bar.setValue(100)
        self.info.setText("下载完成，大小/MZ 校验通过，正在打开安装向导…")
        self.detail.setText(f"安装包：{path}\n安装向导会弹出来，你手动点下一步安装；"
                            "安装前自动清理旧版程序文件，卡密、素材、成片保留。本软件会先退出。")
        self.cancel_btn.setVisible(False); self.apply_btn.setVisible(False)
        QTimer.singleShot(600, self._apply)  # 下完弹安装向导手动装，不静默自动安装
    def _on_failed(self, err):
        self.info.setText("更新失败")
        self.detail.setText(f"原因：{err}\n{self._part_note()}")
        self.cancel_btn.setVisible(False); self.retry_btn.setVisible(True)
        self.web_btn.setVisible(bool(self.url))
    def _on_cancelled(self):
        self.info.setText("已取消下载")
        self.detail.setText(self._part_note())
        self.cancel_btn.setVisible(False); self.retry_btn.setVisible(True)
        self.web_btn.setVisible(bool(self.url))
    def _cancel(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel_event.set(); self.cancel_btn.setEnabled(False); self.info.setText("正在取消…")
        else:
            self.reject()
    def _apply(self):
        """下完自动调用：exe 复制到 TEMP 后弹出安装向导手动安装（无 /S 静默参数），
        本软件随即退出让向导装前清理旧版文件；zip 走覆盖+重启脚本。
        启动向导失败不退出软件，明确报原因并给出重试按钮。"""
        if not self.zip_path or not Path(self.zip_path).exists():
            self._on_failed(f"安装包不见了：{self.zip_path}，请重试下载")
            return
        if self.is_exe:
            if not sys.platform.startswith("win"):
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.zip_path).parent)))
                QMessageBox.information(self, "已下载", f"安装包已下载到 {self.zip_path}，请在 Windows 上运行安装。")
                self.accept(); return
            try:
                verify_package(self.zip_path, expected_size=int(self.total_size or 0))
                # 安装包先复制到 TEMP 再启动向导：向导装前会清理旧版 updates/，
                # 从 updates/ 里直接启动会被自己清掉；TEMP 副本不受影响。
                tmp_installer = Path(tempfile.gettempdir()) / f"ai-batch-editor-v{self.version}-setup.exe"
                shutil.copy2(self.zip_path, tmp_installer)
                verify_package(tmp_installer, expected_size=int(self.total_size or 0))
                # 手动安装向导：不带 /S、不带 /NOLAUNCH，向导页（欢迎→协议→位置→进度→完成）全由用户点
                subprocess.Popen([str(tmp_installer)], close_fds=True)
            except Exception as e:
                _log_swallowed("installer_wizard_launch", e)
                self.info.setText("安装向导没打开")
                self.detail.setText(f"原因：{type(e).__name__}: {e}\n"
                                    f"安装包已保留：{self.zip_path}\n"
                                    "点「立即安装」重试，或双击安装包手动安装。")
                self.apply_btn.setVisible(True); self.web_btn.setVisible(bool(self.url))
                return
            self.info.setText("安装向导已打开，请按向导手动安装；本软件现在退出…")
            self.accept(); QApplication.quit(); return
        try:
            out_dir = BASE_DIR / "updates" / f"v{self.version}"
            if out_dir.exists(): shutil.rmtree(out_dir)
            new_dir = extract_update(self.zip_path, out_dir)
        except Exception as e:
            self.info.setText("解压失败")
            self.detail.setText(f"原因：{e}\n更新包已保留：{self.zip_path}，点「重试」重新下载。")
            self.retry_btn.setVisible(True); self.web_btn.setVisible(bool(self.url))
            return
        if not sys.platform.startswith("win"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(new_dir)))
            QMessageBox.information(self, "已解压", f"新版已解压到 {new_dir}，请手动覆盖旧版目录。")
            self.accept(); return
        try:
            script = write_update_script(new_dir, BASE_DIR)
            subprocess.Popen(["cmd", "/c", str(script)],
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except Exception as e:
            _log_swallowed("zip_update_launch", e)
            self.info.setText("自动更新没启动起来")
            self.detail.setText(f"原因：{type(e).__name__}: {e}\n新版已解压到 {new_dir}，可手动覆盖旧版目录。")
            self.apply_btn.setVisible(True)
            return
        self.accept(); QApplication.quit()
    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.cancel_event.set()
            if not self.worker.wait(3000):
                # 线程还没停就关窗会让 QThread 被销毁而崩；先拦住，等取消生效
                self.info.setText("正在取消下载，稍等一下…")
                event.ignore(); return
        super().closeEvent(event)

# ---------------- 新手教学引导 ----------------
def tutorial_done():
    try:
        return bool(json.loads((BASE_DIR / "tutorial_done.json").read_text(encoding="utf-8")).get("done"))
    except (OSError, ValueError, AttributeError):
        return False  # 没记录/记录坏了就当没做过教学

def mark_tutorial_done():
    try:
        (BASE_DIR / "tutorial_done.json").write_text(json.dumps({"done": True}), encoding="utf-8")
    except OSError as e:
        _log_swallowed("mark_tutorial_done", e)

class TutorialOverlay(QWidget):
    """新手村教学：深蓝半透明遮罩+黄色高亮描边+深蓝气泡卡，分关卡引导。"""
    finished = Signal()
    STEPS = [
        ("自动剪辑", "按亮起来的「简易混剪」，选你自己的影片，就会自己剪好。\n卡住了吗？看亮起来的地方，或按「我来示范」。"),
        ("选素材", "按亮起来的「选择文件夹导入」，把装着影片的文件夹选进来，素材会自动列好。"),
        ("开始工作", "素材和设置都好了，就按亮起来的「开始工作」，等它剪完，成片在输出文件夹里。"),
        ("更新与卡密", "「检查更新」在右上角，有新版会在软件里下载安装；窗口标题栏能看到卡密到期时间和剩余天数。"),
    ]
    def __init__(self, win):
        super().__init__(win)
        self.win = win; self.step = 0; self._flash = 0
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setGeometry(win.rect())
        self.bubble = QFrame(self)
        self.bubble.setStyleSheet(
            "QFrame{background:rgba(255,255,255,245);border-radius:20px;border:1px solid rgba(2,132,199,140);}"
            "QLabel{color:#12314E;background:transparent;border:none;}"
            "QPushButton#demoBtn{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(37,99,235,190),stop:1 rgba(37,99,235,153));border:1px solid rgba(255,255,255,245);"
            "color:#ffffff;font-size:17px;font-weight:bold;border-radius:20px;padding:0 26px;min-height:38px;border:none;}"
            "QPushButton#skipBtn{background:transparent;color:#0284C7;border:none;font-size:14px;}"
            "QPushButton#nextBtn{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(37,99,235,190),stop:1 rgba(37,99,235,153));color:#ffffff;font-size:15px;font-weight:bold;"
            "border-radius:20px;padding:0 20px;min-height:38px;border:1px solid rgba(255,255,255,240);}")
        lay = QVBoxLayout(self.bubble); lay.setContentsMargins(22, 18, 22, 18); lay.setSpacing(8)
        head = QHBoxLayout()
        self.level_circle = QLabel("1"); self.level_circle.setFixedSize(40, 40); self.level_circle.setAlignment(Qt.AlignCenter)
        self.level_circle.setStyleSheet("background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(37,99,235,190),stop:1 rgba(37,99,235,153));color:#ffffff;font-size:20px;font-weight:bold;border-radius:20px;border:1px solid rgba(255,255,255,245);")
        head.addWidget(self.level_circle)
        self.title = QLabel("新手村 第1关：自动剪辑")
        self.title.setStyleSheet("font-size:21px;font-weight:bold;color:#0284C7;")
        head.addWidget(self.title); head.addStretch()
        lay.addLayout(head)
        self.stars = QLabel("☆ ☆ ☆ ☆ ☆"); self.stars.setStyleSheet("font-size:17px;color:#0284C7;")
        lay.addWidget(self.stars)
        self.desc = QLabel(""); self.desc.setWordWrap(True); self.desc.setStyleSheet("font-size:16px;")
        lay.addWidget(self.desc)
        row = QHBoxLayout()
        self.demo_btn = QPushButton("我来示范"); self.demo_btn.setObjectName("demoBtn")
        self.demo_btn.clicked.connect(self._demo)
        self.skip_btn = QPushButton("跳过教学"); self.skip_btn.setObjectName("skipBtn")
        self.skip_btn.clicked.connect(self._finish)
        self.next_btn = QPushButton("下一步"); self.next_btn.setObjectName("nextBtn")
        self.next_btn.clicked.connect(self._next)
        row.addWidget(self.demo_btn); row.addWidget(self.skip_btn); row.addStretch(); row.addWidget(self.next_btn)
        lay.addLayout(row)
        self.bubble.setFixedWidth(480)
        self._flash_timer = QTimer(self); self._flash_timer.timeout.connect(self._flash_tick)
        win.installEventFilter(self)
    def eventFilter(self, obj, event):
        if obj is self.win and event.type() == QEvent.Resize:
            self.setGeometry(self.win.rect()); self._place_bubble()
        return super().eventFilter(obj, event)
    def _target(self):
        w = self.win
        if self.step == 0:
            return getattr(w, "card_btns", {}).get("简易混剪")
        if self.step == 1:
            return getattr(w, "pick_btn", None)
        if self.step == 2:
            return getattr(w, "go_btn", None)
        return getattr(w, "update_btn", None)
    def _target_rect(self):
        t = self._target()
        if t is None or not t.isVisible():
            return None
        return QRect(t.mapTo(self.win, QPoint(0, 0)), t.size())
    def show_step(self, i):
        self.step = i
        if i == 0:
            self.win.set_cat("mix")  # 简易混剪在合成与混剪分类里，先切过去让它亮出来
        name, desc = self.STEPS[i]
        self.level_circle.setText(str(i + 1))
        self.title.setText(f"新手村 第{i + 1}关：{name}")
        self.stars.setText(" ".join("★" if k < i else "☆" for k in range(5)))
        self.desc.setText(desc)
        self.next_btn.setText("完成" if i == len(self.STEPS) - 1 else "下一步")
        self.setGeometry(self.win.rect())
        self.show(); self.raise_()
        QTimer.singleShot(50, self._place_bubble)
        self.update()
    def _place_bubble(self):
        self.bubble.adjustSize()
        bw, bh = self.bubble.width(), self.bubble.height()
        rect = self._target_rect()
        if rect is None:
            x, y = (self.width() - bw) // 2, (self.height() - bh) // 2
        else:
            x = min(max(rect.x(), 16), max(self.width() - bw - 16, 16))
            y = rect.bottom() + 18
            if y + bh > self.height() - 16:
                y = rect.top() - bh - 18
            y = min(max(y, 16), max(self.height() - bh - 16, 16))
        self.bubble.move(x, y)
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(3, 8, 24, 152))
        rect = self._target_rect()
        if rect is not None:
            hl = rect.adjusted(-6, -6, 6, 6)
            # 高亮处挖亮：先清遮罩再描黄边+小箭头
            painter.setCompositionMode(QPainter.CompositionMode_Clear)
            painter.fillRect(hl, Qt.transparent)
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            pen = QPen(QColor("#ffd400"), 4 if self._flash % 2 == 0 else 7)
            painter.setPen(pen); painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(hl, 14, 14)
            cx = hl.center().x()
            painter.setBrush(QColor("#ffd400")); painter.setPen(Qt.NoPen)
            painter.drawPolygon([QPoint(cx - 12, hl.bottom() + 16), QPoint(cx + 12, hl.bottom() + 16), QPoint(cx, hl.bottom() + 4)])
        painter.end()
    def _demo(self):
        if self.step == 1:
            # 打开文件夹选择框演示，取消即回（选了也不真导入）
            QFileDialog.getExistingDirectory(self.win, "选择素材文件夹（教学示范，取消即可）")
            self.desc.setText("就是这样选文件夹。选好后素材会自动导入，点「下一步」继续。")
            self.raise_(); self._place_bubble(); self.update()
            return
        self.desc.setText("看亮起来的地方，就是这一步要按的按钮。点「下一步」继续。")
        self._flash = 0
        self._flash_timer.start(220)
    def _flash_tick(self):
        self._flash += 1
        self.update()
        if self._flash >= 6:  # 闪烁3次
            self._flash_timer.stop(); self._flash = 0; self.update()
    def _next(self):
        if self.step >= len(self.STEPS) - 1:
            self._finish(); return
        self.show_step(self.step + 1)
    def _finish(self):
        mark_tutorial_done()
        self._flash_timer.stop()
        self.win.removeEventFilter(self)
        self.hide(); self.deleteLater()
        self.finished.emit()


# ---------------- 剪辑进度面板（阶段清单式） ----------------
# 日志关键词 → 阶段映射（只前进不后退）：
#   0 听素材在说什么：准备素材/转写/识别/ASR
#   1 挑句子组装：入池/选段/组装/句子
#   2 剪辑合成：合成/导出第/渲染/编码
#   3 检查成片：质检/自检/QC
#   4 整理好给你看：导出完成（done 时置满）
_STAGE_KEYWORDS = [
    (0, ("准备素材", "转写", "识别", "ASR", "听素材")),
    (1, ("入池", "选段", "组装", "句子", "挑句")),
    (2, ("合成", "导出第", "渲染", "编码", "剪辑中")),
    (3, ("质检", "自检", "QC", "检查成片")),
    (4, ("导出完成",)),
]
def stage_for_log(text):
    hit = None
    for idx, words in _STAGE_KEYWORDS:
        if any(w in text for w in words):
            hit = idx
    return hit

class ProgressPanel(GlassDialog):
    """阶段清单进度：当前转圈高亮、完成打勾、未到置灰；计时+停下来。"""
    STAGES = ["听素材在说什么", "挑句子组装", "剪辑合成", "检查成片（质检）", "整理好给你看"]
    SPIN = "◐◓◑◒"
    def __init__(self, win):
        super().__init__(win)
        self.win = win; self.stage = 0; self.done_all = False
        self.start_ts = time.time(); self.last_log_ts = time.time(); self._spin_i = 0
        self.setWindowTitle("正在帮你剪…"); self.resize(520, 460)
        self.setWindowIcon(app_icon())
        lay = QVBoxLayout(self); lay.setContentsMargins(28, 24, 28, 24); lay.setSpacing(10)
        title = QLabel("正在帮你剪…"); title.setStyleSheet("font-size:26px;font-weight:bold;color:#0284C7;")
        lay.addWidget(title)
        sub = QLabel("剪好之后，这个画面会自己换，不用一直看着")
        sub.setStyleSheet("font-size:15px;color:#3E6588;"); lay.addWidget(sub)
        self.rows = []
        for name in self.STAGES:
            lab = QLabel(name); lab.setStyleSheet("font-size:19px;color:rgba(62,101,136,170);padding:6px 0;")
            lay.addWidget(lab); self.rows.append(lab)
        seg = QHBoxLayout(); seg.setSpacing(GLASS_GAP)
        self.segs = []
        for _ in self.STAGES:
            f = QFrame(); f.setFixedHeight(10)
            f.setStyleSheet("background:rgba(120,200,255,64);border:1px solid rgba(127,220,255,170);border-radius:5px;")
            seg.addWidget(f); self.segs.append(f)
        lay.addLayout(seg)
        self.stall = QLabel("已经1分钟没有新进度，不一定是卡住。这一步要处理的东西比较多，电脑要算比较久。")
        self.stall.setWordWrap(True); self.stall.setStyleSheet("font-size:14px;color:#0284C7;")
        self.stall.setVisible(False); lay.addWidget(self.stall)
        self.elapsed = QLabel("已经过了 0:00"); self.elapsed.setStyleSheet("font-size:16px;color:#12314E;")
        lay.addWidget(self.elapsed)
        hint = QLabel("影片越长，要等越久"); hint.setStyleSheet("font-size:14px;color:rgba(62,101,136,200);")
        lay.addWidget(hint)
        row = QHBoxLayout(); row.setSpacing(GLASS_GAP)
        self.stop_btn = QPushButton("停下来"); self.stop_btn.clicked.connect(self._stop)
        self.stop_btn.setObjectName("loginBtn"); style_glass_button(self.stop_btn, "tinted", "lg")
        self.open_btn = QPushButton("打开输出文件夹"); style_glass_button(self.open_btn, "clear", "lg"); self.open_btn.setVisible(False)
        self.open_btn.clicked.connect(lambda: self.win.open_out())
        self.close_btn = QPushButton("关掉"); style_glass_button(self.close_btn, "clear", "lg"); self.close_btn.setVisible(False)
        self.close_btn.clicked.connect(self.accept)
        row.addWidget(self.stop_btn); row.addWidget(self.open_btn); row.addWidget(self.close_btn); row.addStretch()
        lay.addLayout(row)
        self._timer = QTimer(self); self._timer.timeout.connect(self._tick); self._timer.start(250)
        self._render()
    def _render(self):
        for i, lab in enumerate(self.rows):
            if self.done_all or i < self.stage:
                lab.setText(f"✓　{self.STAGES[i]}")
                lab.setStyleSheet("font-size:19px;color:#0284C7;font-weight:bold;padding:6px 0;")
            elif i == self.stage:
                lab.setText(f"{self.SPIN[self._spin_i % len(self.SPIN)]}　{self.STAGES[i]}")
                lab.setStyleSheet("font-size:19px;color:#0284C7;font-weight:bold;padding:6px 0;")
            else:
                lab.setText(f"○　{self.STAGES[i]}")
                lab.setStyleSheet("font-size:19px;color:rgba(62,101,136,170);padding:6px 0;")
        for i, f in enumerate(self.segs):
            filled = self.done_all or i < self.stage
            current = (not self.done_all) and i == self.stage
            color = "rgba(46,168,232,240)" if filled else ("rgba(56,225,255,240)" if current else "rgba(120,200,255,64)")
            f.setStyleSheet(f"background:{color};border-radius:5px;")
    def _tick(self):
        self._spin_i += 1
        sec = int(time.time() - self.start_ts)
        self.elapsed.setText(f"已经过了 {sec // 60}:{sec % 60:02d}")
        if not self.done_all and time.time() - self.last_log_ts > 60:
            self.stall.setVisible(True)
        self._render()
    def on_log(self, text):
        self.last_log_ts = time.time(); self.stall.setVisible(False)
        hit = stage_for_log(str(text))
        if hit is not None and hit > self.stage and hit < len(self.STAGES) - 1:
            self.stage = hit; self._render()
    def finish_ok(self, files):
        self.done_all = True; self.stage = len(self.STAGES) - 1
        self._timer.stop(); self._render()
        sec = int(time.time() - self.start_ts)
        self.elapsed.setText(f"剪好了，共 {len(files)} 个文件，用了 {sec // 60}:{sec % 60:02d}")
        self.stop_btn.setVisible(False); self.open_btn.setVisible(True); self.close_btn.setVisible(True)
    def finish_msg(self, msg):
        self._timer.stop()
        self.elapsed.setText(msg)
        self.stop_btn.setVisible(False); self.close_btn.setVisible(True)
    def _stop(self):
        self.stop_btn.setEnabled(False); self.stop_btn.setText("正在停…")
        self.win.stop_work()

# ---------------- 语音识别模型缺失提示 ----------------
def asr_model_missing():
    asr = BASE_DIR / "asr"
    return not ((asr / "model.int8.onnx").exists() and (asr / "tokens.txt").exists())

def _cloud_cfg():
    try:
        cfg = json.loads((BASE_DIR / "cloud_config.json").read_text(encoding="utf-8"))
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}

class _ModelDownloadWorker(QThread):
    progress = Signal(int, int, float)
    done = Signal(str)
    failed = Signal(str)
    def __init__(self, url, dest):
        super().__init__(); self.url, self.dest = url, dest
        self.cancel_event = threading.Event()
    def run(self):
        try:
            stream_download(self.url, self.dest,
                            progress_cb=lambda d, tot, sp: self.progress.emit(d, tot, sp),
                            cancel_event=self.cancel_event)
            if str(self.dest).lower().endswith(".zip"):
                extract_update(self.dest, BASE_DIR / "asr_tmp")
                # 把解出的 model/tokens 归位到 asr/
                asr = BASE_DIR / "asr"; asr.mkdir(exist_ok=True)
                for src in (BASE_DIR / "asr_tmp").rglob("*"):
                    if src.name in ("model.int8.onnx", "tokens.txt"):
                        shutil.copyfile(src, asr / src.name)
                shutil.rmtree(BASE_DIR / "asr_tmp", ignore_errors=True)
            if asr_model_missing():
                raise IOError("下载完了但模型文件不完整，请联系作者")
            self.done.emit(str(self.dest))
        except Exception as e:
            self.failed.emit(str(e))

def check_model_on_start(win):
    """模型随包带，正常不弹；缺失才弹友好提示。"""
    if not asr_model_missing():
        return
    cfg = _cloud_cfg()
    url = str(cfg.get("model_url") or "").strip()
    size_mb = cfg.get("model_size_mb") or 0
    dlg = GlassDialog(win); dlg.setWindowTitle("下载语音识别模型"); dlg.resize(520, 320)
    lay = QVBoxLayout(dlg); lay.setContentsMargins(28, 24, 28, 24)
    title = QLabel("先下载语音识别模型"); title.setStyleSheet("font-size:24px;font-weight:bold;color:#0284C7;")
    lay.addWidget(title)
    size_text = f"约 {size_mb} MB，" if size_mb else ""
    body = QLabel(f"软件要先听懂影片在说什么，才能自动剪。模型{size_text}只下载一次，"
                  "之后识别都在这台电脑上完成，影片不会上传。")
    body.setWordWrap(True); body.setStyleSheet("font-size:16px;color:#12314E;")
    lay.addWidget(body)
    bar = QProgressBar(); bar.setRange(0, 100); bar.setVisible(False); lay.addWidget(bar)
    detail = QLabel(""); lay.addWidget(detail)
    row = QHBoxLayout()
    later = QPushButton("先不要"); later.clicked.connect(dlg.reject)
    dl = QPushButton("下载"); dl.setObjectName("loginBtn")
    row.addWidget(later); row.addStretch(); row.addWidget(dl); lay.addLayout(row)
    if not url:
        detail.setText("模型下载地址还没配置。请联系作者拿模型包，解压后把 model.int8.onnx 和 tokens.txt 放进软件目录的 asr 文件夹，再重新打开软件。")
        detail.setWordWrap(True); dl.setEnabled(False)
    def _start():
        dl.setEnabled(False); later.setEnabled(False); bar.setVisible(True)
        name = url.rstrip("/").rsplit("/", 1)[-1] or "asr-model.zip"
        worker = _ModelDownloadWorker(url, BASE_DIR / "updates" / name)
        dlg._worker = worker
        def _prog(done, total, speed):
            mb = 1024 * 1024
            if total:
                bar.setValue(int(done * 100 / total))
                detail.setText(f"{done/mb:.1f} MB / {total/mb:.1f} MB")
        worker.progress.connect(_prog)
        worker.done.connect(lambda _p: (detail.setText("模型下载完成，可以开始剪了"), dlg.accept()))
        worker.failed.connect(lambda e: (detail.setText(f"下载失败：{e}"), dl.setEnabled(True), later.setEnabled(True)))
        worker.start()
    dl.clicked.connect(_start)
    dlg.exec()

# ---------------- 简单/完整模式状态 ----------------
SIMPLE_CARDS = ["简易混剪", "替换插入混剪", "时间轴编辑", "字幕编辑",
                "逐字稿剪辑", "剪口头禅", "自动配乐", "字幕选段",
                "静音剪除", "长视频切片", "字幕生成校正", "主题成片", "无损快剪",
                "转场大全", "文字动画", "滤镜大全", "模板套用", "卡点混剪",
                "封面制作", "导出规格", "画布填充", "贴纸水印", "爆款切片包", "静止画面剪除", "数据批量模板", "成片质检", "星光粒子"]
def load_ui_mode():
    try:
        mode = json.loads((BASE_DIR / "ui_state.json").read_text(encoding="utf-8")).get("mode")
        if mode in ("simple", "full"):
            return mode
    except (OSError, ValueError, AttributeError):
        pass  # 没记录/记录坏了走默认
    return "simple"  # 新手默认简单模式开局

def save_ui_mode(mode):
    try:
        (BASE_DIR / "ui_state.json").write_text(json.dumps({"mode": mode}), encoding="utf-8")
    except OSError as e:
        _log_swallowed("save_ui_mode", e)

# ---------------- 完整模式工具：偏好/知识包/扩充/硬件/快捷键 ----------------
PREFS_FILE = BASE_DIR / "editor_prefs.json"
PREF_DEFAULTS = {"transition_seconds": 0.5, "photo_seconds": 3, "delete_fill_gap": True,
                 "wheel_action": "scroll_time", "play_scroll": "page", "shortcut_preset": "editkin"}
SHORTCUT_PRESETS = {
    "editkin": ("本软件预设", {"import": "Ctrl+O", "timeline": "Ctrl+T", "export": "Ctrl+E", "stop": "Escape",
                              "cat1": "Ctrl+1", "cat2": "Ctrl+2", "cat3": "Ctrl+3", "cat4": "Ctrl+4",
                              "cat5": "Ctrl+5", "cat6": "Ctrl+6", "cat7": "Ctrl+7"}),
    "premiere": ("Premiere 习惯", {"import": "Ctrl+I", "timeline": "Ctrl+T", "export": "Ctrl+M", "stop": "Escape",
                                   "cat1": "Ctrl+1", "cat2": "Ctrl+2", "cat3": "Ctrl+3", "cat4": "Ctrl+4",
                                   "cat5": "Ctrl+5", "cat6": "Ctrl+6", "cat7": "Ctrl+7"}),
    "resolve": ("Resolve 习惯", {"import": "Ctrl+I", "timeline": "Ctrl+E", "export": "Ctrl+Shift+E", "stop": "Escape",
                                 "cat1": "Ctrl+1", "cat2": "Ctrl+2", "cat3": "Ctrl+3", "cat4": "Ctrl+4",
                                 "cat5": "Ctrl+5", "cat6": "Ctrl+6", "cat7": "Ctrl+7"}),
    "finalcut": ("Final Cut 习惯", {"import": "Cmd+I", "timeline": "Cmd+T", "export": "Cmd+E", "stop": "Escape",
                                    "cat1": "Ctrl+1", "cat2": "Ctrl+2", "cat3": "Ctrl+3", "cat4": "Ctrl+4",
                                    "cat5": "Ctrl+5", "cat6": "Ctrl+6", "cat7": "Ctrl+7"}),
}
SHORTCUT_LABELS = {"import": "选择文件夹导入素材", "timeline": "打开时间轴编辑", "export": "开始工作（导出）",
                   "stop": "停止工作", "cat1": "切换分类1", "cat2": "切换分类2", "cat3": "切换分类3",
                   "cat4": "切换分类4", "cat5": "切换分类5", "cat6": "切换分类6", "cat7": "切换分类7"}

def load_prefs():
    prefs = dict(PREF_DEFAULTS)
    try:
        data = json.loads(PREFS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            prefs.update({k: v for k, v in data.items() if k in PREF_DEFAULTS})
    except (OSError, ValueError):
        pass
    return prefs

def save_prefs(prefs):
    try:
        PREFS_FILE.write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except OSError as e:
        _log_swallowed("save_prefs", e); return False

def _pack_dir(name):
    d = BASE_DIR / name
    try: d.mkdir(parents=True, exist_ok=True)
    except OSError: pass
    return d

def _list_packs(name):
    d = _pack_dir(name)
    try:
        return sorted([f for f in d.iterdir() if f.is_file()], key=lambda f: f.name.lower())
    except OSError:
        return []

def _install_pack(src, dest_dir_name):
    """安装知识包/扩充包：校验后缀（json/md/txt/zip），json 验格式，复制进目录。返回文件名。"""
    src = Path(src)
    if src.suffix.lower() not in (".json", ".md", ".txt", ".zip"):
        raise ValueError("只支持 .json / .md / .txt / .zip 文件")
    if src.suffix.lower() == ".json":
        json.loads(src.read_text(encoding="utf-8"))  # 坏 JSON 直接报错，不装
    if src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src) as z:
            bad = z.testzip()
            if bad: raise ValueError(f"压缩包损坏：{bad}")
    dest = _pack_dir(dest_dir_name) / src.name
    if dest.resolve() != src.resolve():
        shutil.copy2(src, dest)
    return dest

def detect_hardware():
    """真实检测：CPU 核数 + ffmpeg 可用硬件编码器（nvenc/qsv/amf）。"""
    info = {"cpu": os.cpu_count() or 0, "encoders": [], "ffmpeg": ""}
    try:
        exe = core._ffmpeg_bin()
        info["ffmpeg"] = exe
        r = subprocess.run([exe, "-nostdin", "-hide_banner", "-encoders"],
                           capture_output=True, text=True, timeout=20)
        out = (r.stdout or "") + (r.stderr or "")
        for name, label in [("h264_nvenc", "NVIDIA NVENC"), ("h264_qsv", "Intel QSV"),
                            ("h264_amf", "AMD AMF"), ("libx264", "CPU x264")]:
            if name in out:
                info["encoders"].append(label)
    except Exception as e:
        info["error"] = str(e)
    return info

class SettingsDialog(GlassDialog):
    """设定：五页签独立界面（基础/剪辑偏好/知识包/扩充功能/硬件与快捷键），
    后加功能不再一长条堆在同一页；下拉/输入封顶320/360，列表限宽。"""
    def __init__(self, win):
        super().__init__(win); self.win = win
        self.setWindowTitle("设定"); self.resize(840, 680)
        outer = QVBoxLayout(self); outer.setContentsMargins(22, 18, 22, 18); outer.setSpacing(10)
        title = QLabel("设定"); title.setStyleSheet("font-size:24px;font-weight:bold;color:#0284C7;")
        outer.addWidget(title)
        self.prefs = load_prefs()
        tabs = QTabWidget(); outer.addWidget(tabs, 1)
        def make_tab(name):
            page = QWidget(); play = QVBoxLayout(page); play.setSpacing(12)
            play.setContentsMargins(18, 16, 18, 16)
            scroll = QScrollArea(); scroll.setWidgetResizable(True)
            scroll.viewport().setAutoFillBackground(False)
            scroll.viewport().setStyleSheet("background: transparent;")
            scroll.setWidget(page); tabs.addTab(scroll, name)
            return play
        def add_btn(text, fn, parent_lay):
            b = QPushButton(text); style_glass_button(b, "clear", "md"); b.clicked.connect(fn)
            row = QHBoxLayout(); row.addStretch(); row.addWidget(b); row.addStretch()
            parent_lay.addLayout(row); return b
        def desc(text, parent_lay):
            lb = QLabel(text); lb.setWordWrap(True); lb.setMaximumWidth(680)
            parent_lay.addWidget(lb); return lb

        # ---- 页签1：基础 ----
        lay = make_tab("基础")
        lay.addWidget(QLabel(win._lic_text()))
        _mk = masked_saved_key()
        if _mk:
            lay.addWidget(QLabel(f"当前卡密：{_mk}"))
        add_btn("检查更新", lambda: (self.accept(), win.check_update(manual=True)), lay)
        add_btn("设备解绑", lambda: (self.accept(), win.device_unbind()), lay)
        add_btn("重看新手教学", lambda: (self.accept(), win.start_tutorial(force=True)), lay)
        mode_row = QHBoxLayout(); mode_row.addWidget(QLabel("界面模式："))
        self.simple_btn = QPushButton("简单"); self.simple_btn.setCheckable(True)
        self.simple_btn.setToolTip("简单模式：只显示常用功能，上手快、处理快，适合日常批量混剪")
        self.full_btn = QPushButton("完整"); self.full_btn.setCheckable(True)
        self.full_btn.setToolTip("完整模式：全部专业剪辑工具都打开，功能多、参数多，处理耗时比较长，适合精细剪辑")
        self.simple_btn.clicked.connect(lambda: self._set_mode("simple"))
        self.full_btn.clicked.connect(lambda: self._set_mode("full"))
        mode_row.addWidget(self.simple_btn); mode_row.addWidget(self.full_btn); mode_row.addStretch()
        lay.addLayout(mode_row)
        self.mode_note = QLabel()
        self.mode_note.setWordWrap(True); self.mode_note.setMaximumWidth(680); lay.addWidget(self.mode_note)
        self._sync_mode()
        add_btn("打开输出文件夹", lambda: win.open_out(), lay)
        lay.addStretch()

        # ---- 页签2：剪辑偏好 ----
        lay = make_tab("剪辑偏好")
        desc("剪辑偏好：保存后立刻生效，混剪/时间轴会按这里的数值走。", lay)
        form = QFormLayout(); form.setSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldsStayAtSizeHint)
        self.pref_transition = GlassComboBox()
        for v in (0.3, 0.5, 0.8, 1.0, 1.5):
            self.pref_transition.addItem(f"{v} 秒" + ("（预设）" if v == 0.5 else ""), v)
        self.pref_transition.setCurrentIndex(max(0, self.pref_transition.findData(self.prefs["transition_seconds"])))
        form.addRow("转场长度", self.pref_transition)
        self.pref_photo = GlassComboBox()
        for v in (2, 3, 4, 5):
            self.pref_photo.addItem(f"{v} 秒" + ("（预设）" if v == 3 else ""), v)
        self.pref_photo.setCurrentIndex(max(0, self.pref_photo.findData(self.prefs["photo_seconds"])))
        form.addRow("照片放进时间轴的长度", self.pref_photo)
        self.pref_fill = GlassComboBox(); self.pref_fill.addItem("补上空隙（预设）", True); self.pref_fill.addItem("保留空隙", False)
        self.pref_fill.setCurrentIndex(0 if self.prefs["delete_fill_gap"] else 1)
        form.addRow("删除片段时", self.pref_fill)
        self.pref_wheel = GlassComboBox()
        self.pref_wheel.addItem("左右滚动时间（预设）", "scroll_time"); self.pref_wheel.addItem("缩放时间轴", "zoom")
        self.pref_wheel.setCurrentIndex(max(0, self.pref_wheel.findData(self.prefs["wheel_action"])))
        form.addRow("时间轴上的滚轮", self.pref_wheel)
        self.pref_play = GlassComboBox()
        self.pref_play.addItem("整页翻过去（预设）", "page"); self.pref_play.addItem("跟随播放头", "follow")
        self.pref_play.setCurrentIndex(max(0, self.pref_play.findData(self.prefs["play_scroll"])))
        form.addRow("播放时，时间轴", self.pref_play)
        lay.addLayout(form)
        desc("滚轮说明：Alt+滚轮缩放，Shift+滚轮上下滚动轨道，Ctrl+滚轮缩放时间轴。", lay)
        add_btn("保存剪辑偏好", self._save_edit_prefs, lay)
        add_btn("全部恢复预设", self._reset_edit_prefs, lay)
        lay.addStretch()

        # ---- 页签3：知识包（独立界面）----
        lay = make_tab("知识包")
        desc("知识包：把一位剪辑师的做法装进来（规则、每种片怎么剪），"
             "装上之后自动混剪会照它的方式选段。支持 .json/.md/.txt/.zip，一个项目最多用一个。", lay)
        self.knowledge_list = QListWidget()
        self.knowledge_list.setMaximumWidth(560); self.knowledge_list.setMaximumHeight(180)
        lay.addWidget(self.knowledge_list)
        add_btn("导入知识包…", lambda: self._import_pack("knowledge_packs", self.knowledge_list, "知识包"), lay)
        self._refresh_packs("knowledge_packs", self.knowledge_list)
        lay.addStretch()

        # ---- 页签4：扩充功能（独立界面）----
        lay = make_tab("扩充功能")
        desc("扩充功能：安装别人做的模板、动效、调色、字型、音效、配色、插件包"
             "（.json 预设 / .zip 包）。装在软件目录 extensions 文件夹，更新软件不影响它们；"
             ".json 预设会同时放进 presets，可在「预设包套用」里使用。", lay)
        self.ext_list = QListWidget()
        self.ext_list.setMaximumWidth(560); self.ext_list.setMaximumHeight(180)
        lay.addWidget(self.ext_list)
        add_btn("从档案安装扩充功能…", self._install_extension, lay)
        self._refresh_packs("extensions", self.ext_list)
        lay.addStretch()

        # ---- 页签5：硬件与快捷键 ----
        lay = make_tab("硬件与快捷键")
        desc("硬件加速：下面是这台电脑的真实检测结果。预览、特效与调色预览、3D 由 CPU 处理；"
             "导出编码如有 NVIDIA/Intel/AMD 硬件编码器会优先用它，没有就用 CPU x264。", lay)
        self.hw_label = QLabel("正在检测…"); self.hw_label.setWordWrap(True)
        self.hw_label.setMaximumWidth(680); lay.addWidget(self.hw_label)
        add_btn("再检测一次", self._detect_hw, lay)
        QTimer.singleShot(50, self._detect_hw)
        desc("快捷键：切换预设会立刻生效（主窗口导入/时间轴/导出/停止/分类）；"
             "时间轴内 Ctrl+Z 撤销、Ctrl+S 保存、Ctrl+Enter 导出、Delete 删除。", lay)
        preset_row = QHBoxLayout(); self.preset_btns = {}
        for key, (label, _m) in SHORTCUT_PRESETS.items():
            b = QPushButton(label); b.setCheckable(True)
            b.clicked.connect(lambda _, k=key: self._set_shortcut_preset(k))
            preset_row.addWidget(b); self.preset_btns[key] = b
        preset_row.addStretch()
        lay.addLayout(preset_row)
        self.sc_search = QLineEdit(); self.sc_search.setPlaceholderText("搜寻功能或按键")
        self.sc_search.setMaximumWidth(360)
        self.sc_search.textChanged.connect(self._fill_shortcuts); lay.addWidget(self.sc_search)
        self.sc_table = QTableWidget(0, 2); self.sc_table.setHorizontalHeaderLabels(["功能", "按键"])
        self.sc_table.setColumnWidth(0, 320); self.sc_table.setColumnWidth(1, 160)
        self.sc_table.setMaximumWidth(560); self.sc_table.setMaximumHeight(230); lay.addWidget(self.sc_table)
        add_btn("全部恢复预设", lambda: self._set_shortcut_preset("editkin"), lay)
        self._sync_preset_btns(); self._fill_shortcuts()
        lay.addStretch()

        close = QPushButton("关闭"); style_glass_button(close, "clear", "md"); close.clicked.connect(self.accept)
        _crow = QHBoxLayout(); _crow.addStretch(); _crow.addWidget(close); _crow.addStretch()
        outer.addLayout(_crow)
        cap_input_widths(self)

    def _sync_mode(self):
        self.simple_btn.setChecked(self.win.ui_mode == "simple")
        self.full_btn.setChecked(self.win.ui_mode == "full")
        if hasattr(self, "mode_note"):
            cur = "简单模式（上手快、处理快）" if self.win.ui_mode == "simple" else "完整模式（专业剪辑，处理耗时比较长）"
            self.mode_note.setText(
                f"当前：{cur}。\n"
                "简单模式：只显示常用功能，上手快、处理快，适合日常批量混剪。\n"
                "完整模式：全部专业剪辑工具（时间轴、字幕、调色、转场、特效等）和参数面板都打开，"
                "功能多、参数多，处理耗时比较长，适合精细剪辑；电脑配置一般时建议先用简单模式。")
    def _set_mode(self, mode):
        self.win.apply_ui_mode(mode); self._sync_mode()
    def _refresh_packs(self, dirname, listw):
        listw.clear()
        packs = _list_packs(dirname)
        if not packs:
            listw.addItem("（还没有安装）")
        for f in packs:
            listw.addItem(f"{f.name}　{f.stat().st_size // 1024} KB")
    def _import_pack(self, dirname, listw, label):
        f, _ = QFileDialog.getOpenFileName(self, f"选择{label}文件", "", "包文件 (*.json *.md *.txt *.zip)")
        if not f: return
        try:
            dest = _install_pack(f, dirname)
            self._refresh_packs(dirname, listw)
            QMessageBox.information(self, label, f"已安装：{dest.name}")
        except Exception as e:
            QMessageBox.warning(self, label, f"安装失败：{e}")
    def _install_extension(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择扩充功能档案", "", "扩充包 (*.json *.zip *.md *.txt)")
        if not f: return
        try:
            dest = _install_pack(f, "extensions")
            extra = ""
            if dest.suffix.lower() == ".json":
                _install_pack(str(dest), "presets")
                extra = "\n已同时放进 presets，可在「预设包套用」里使用。"
            self._refresh_packs("extensions", self.ext_list)
            QMessageBox.information(self, "扩充功能", f"已安装：{dest.name}{extra}")
        except Exception as e:
            QMessageBox.warning(self, "扩充功能", f"安装失败：{e}")
    def _detect_hw(self):
        self.hw_label.setText("正在检测…")
        worker = _FnWorker(detect_hardware); self._hw_worker = worker
        worker.done.connect(self._hw_done)
        worker.failed.connect(lambda e: self.hw_label.setText(f"检测失败：{e}"))
        worker.start()
    def _hw_done(self, info):
        enc = "、".join(info.get("encoders") or []) or "未检测到（导出将用 CPU）"
        gpu = [x for x in info.get("encoders") or [] if "CPU" not in x]
        self.hw_label.setText(
            f"预览：CPU\n特效与调色预览：CPU\n3D：CPU\n"
            f"导出编码：{enc}" + (f"（可用硬件加速：{'、'.join(gpu)}）" if gpu else "（无硬件编码器，导出用 CPU，速度较慢）") +
            f"\nCPU 核心：{info.get('cpu') or '未知'}　ffmpeg：{info.get('ffmpeg') or '未找到'}")
    def _sync_preset_btns(self):
        cur = self.prefs.get("shortcut_preset", "editkin")
        for k, b in self.preset_btns.items():
            b.setChecked(k == cur)
    def _set_shortcut_preset(self, key):
        self.prefs["shortcut_preset"] = key; save_prefs(self.prefs)
        self._sync_preset_btns(); self._fill_shortcuts()
        if hasattr(self.win, "apply_shortcut_preset"):
            self.win.apply_shortcut_preset(key)
    def _fill_shortcuts(self, *_a):
        key = self.prefs.get("shortcut_preset", "editkin")
        mapping = SHORTCUT_PRESETS.get(key, SHORTCUT_PRESETS["editkin"])[1]
        q = self.sc_search.text().strip().lower() if hasattr(self, "sc_search") else ""
        self.sc_table.setRowCount(0)
        for action, label in SHORTCUT_LABELS.items():
            seq = mapping.get(action, "").replace("Cmd+", "Ctrl+")  # Windows 上 Cmd 实际绑定为 Ctrl，显示一致
            if q and q not in label.lower() and q not in seq.lower():
                continue
            row = self.sc_table.rowCount(); self.sc_table.insertRow(row)
            self.sc_table.setItem(row, 0, QTableWidgetItem(label))
            self.sc_table.setItem(row, 1, QTableWidgetItem(seq))
    def _save_edit_prefs(self):
        self.prefs.update({
            "transition_seconds": self.pref_transition.currentData(),
            "photo_seconds": self.pref_photo.currentData(),
            "delete_fill_gap": bool(self.pref_fill.currentData()),
            "wheel_action": self.pref_wheel.currentData(),
            "play_scroll": self.pref_play.currentData()})
        if save_prefs(self.prefs):
            QMessageBox.information(self, "剪辑偏好", "已保存，立刻生效。")
        else:
            QMessageBox.warning(self, "剪辑偏好", "保存失败：软件目录不可写。")
    def _reset_edit_prefs(self):
        keep = self.prefs.get("shortcut_preset", "editkin")
        self.prefs = dict(PREF_DEFAULTS); self.prefs["shortcut_preset"] = keep
        save_prefs(self.prefs)
        self.pref_transition.setCurrentIndex(max(0, self.pref_transition.findData(0.5)))
        self.pref_photo.setCurrentIndex(max(0, self.pref_photo.findData(3)))
        self.pref_fill.setCurrentIndex(0); self.pref_wheel.setCurrentIndex(0); self.pref_play.setCurrentIndex(0)
        QMessageBox.information(self, "剪辑偏好", "已全部恢复预设。")


# ---------------- 专业剪辑窗口（Editkin 同类功能，简体中文） ----------------
class _FnWorker(QThread):
    done = Signal(object); failed = Signal(str)
    def __init__(self, fn):
        super().__init__(); self.fn = fn
    def run(self):
        try: self.done.emit(self.fn())
        except Exception as e: self.failed.emit(str(e))

class MediaBinDialog(GlassDialog):
    """素材库：已导入素材一览（时长/分辨率/帧率），双击用系统播放器打开。"""
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("素材库"); self.resize(900, 560)
        lay = QVBoxLayout(self)
        items = getattr(parent, "items", []) or []
        lay.addWidget(QLabel(f"已导入 {len(items)} 条素材（双击打开预览）"))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["文件名", "时长(秒)", "分辨率", "帧率", "路径"])
        self.table.setColumnWidth(0, 260); self.table.setColumnWidth(4, 340)
        for it in items:
            row = self.table.rowCount(); self.table.insertRow(row)
            vals = [it.get("name") or Path(it["path"]).name, f"{float(it.get('duration') or 0):.1f}",
                    f"{it.get('width', 0)}x{it.get('height', 0)}", str(it.get("fps", "")), it["path"]]
            for c, v in enumerate(vals): self.table.setItem(row, c, QTableWidgetItem(str(v)))
        self.table.doubleClicked.connect(self._open)
        lay.addWidget(self.table)
        b = QPushButton("关闭"); b.clicked.connect(self.accept); lay.addWidget(b)
    def _open(self, idx):
        item = self.table.item(idx.row(), 4)
        if item: QDesktopServices.openUrl(QUrl.fromLocalFile(item.text()))

class ShortcutsDialog(GlassDialog):
    """快捷键说明。"""
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("快捷键"); self.resize(520, 480)
        lay = QVBoxLayout(self)
        text = QTextEdit(); text.setReadOnly(True)
        _prefs = load_prefs()
        _map = {k: v.replace("Cmd+", "Ctrl+") for k, v in
                SHORTCUT_PRESETS.get(_prefs.get("shortcut_preset", "editkin"), SHORTCUT_PRESETS["editkin"])[1].items()}
        text.setPlainText(
            f"主窗口（当前预设：{SHORTCUT_PRESETS.get(_prefs.get('shortcut_preset','editkin'), SHORTCUT_PRESETS['editkin'])[0]}，在「设定」里可切换）\n"
            f"{_map['import']}  选择文件夹导入素材\n"
            f"{_map['timeline']}  打开时间轴编辑\n"
            f"{_map['export']}  开始工作（导出）\n"
            f"{_map['stop']}     停止工作\n"
            f"{_map['cat1']}~7 切换功能分类\n\n"
            "时间轴编辑\n"
            "Ctrl+Z  撤销一步\n"
            "Ctrl+S  保存工程\n"
            "Ctrl+Enter 导出成片\n"
            "Delete  删除选中片段\n\n"
            "说明：时间轴每 15 秒自动保存恢复文件，"
            "下次打开时间轴会自动恢复上次内容。")
        lay.addWidget(text)
        b = QPushButton("关闭"); b.clicked.connect(self.accept); lay.addWidget(b)

class TimelineDialog(GlassDialog):
    """可编辑时间轴：片段排序/删段/改起止/文字/调色/变速，文字轨，工程保存/打开，导出成片。"""
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("时间轴编辑"); self.resize(980, 680)
        self.parent_main = parent; self.history = []
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("时间轴片段（双击单元格改数值；上移/下移排序；撤销可回退一步）"))
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["素材文件", "开始(秒)", "结束(秒)", "片段文字", "调色预设", "倍速", "音量"])
        self.table.setColumnWidth(0, 340); self.table.setColumnWidth(3, 200)
        lay.addWidget(self.table)
        r = QHBoxLayout()
        for label, fn in [("添加素材", self._add), ("删除选中", self._del), ("复制片段", self._dup),
                          ("上移", lambda: self._move(-1)), ("下移", lambda: self._move(1)), ("撤销", self._undo)]:
            b = QPushButton(label); b.clicked.connect(fn); r.addWidget(b)
        r.addStretch(); lay.addLayout(r)
        lay.addWidget(QLabel("文字轨（整条成片时间轴上的字幕条）"))
        self.texts = QTableWidget(0, 4)
        self.texts.setHorizontalHeaderLabels(["文字", "开始(秒)", "结束(秒)", "位置(top/center/bottom)"])
        self.texts.setColumnWidth(0, 420); self.texts.setMaximumHeight(130)
        lay.addWidget(self.texts)
        r = QHBoxLayout()
        b = QPushButton("加文字"); b.clicked.connect(lambda: self._add_text()); r.addWidget(b)
        b = QPushButton("删文字"); b.clicked.connect(lambda: self.texts.removeRow(self.texts.currentRow())); r.addWidget(b)
        lay.addWidget(QLabel("音频轨（配乐/音效：文件、开始秒、音量）与贴纸轨（图片、开始、结束、位置）"))
        self.audios = QTableWidget(0, 3); self.audios.setHorizontalHeaderLabels(["音频文件", "开始(秒)", "音量"])
        self.audios.setColumnWidth(0, 420); self.audios.setMaximumHeight(80); lay.addWidget(self.audios)
        self.stickers = QTableWidget(0, 4); self.stickers.setHorizontalHeaderLabels(["贴纸图片", "开始(秒)", "结束(秒)", "位置"])
        self.stickers.setColumnWidth(0, 420); self.stickers.setMaximumHeight(80); lay.addWidget(self.stickers)
        r2 = QHBoxLayout()
        for label, fn in [("加音频轨", self._add_audio), ("删音频轨", lambda: self.audios.removeRow(self.audios.currentRow())),
                          ("加贴纸轨", self._add_sticker), ("删贴纸轨", lambda: self.stickers.removeRow(self.stickers.currentRow()))]:
            b = QPushButton(label); b.clicked.connect(fn); r2.addWidget(b)
        r2.addStretch(); lay.addLayout(r2)
        r.addWidget(QLabel("画面比例")); self.ratio = GlassComboBox(); self.ratio.addItems(["9:16", "16:9", "1:1", "4:5"]); r.addWidget(self.ratio)
        r.addWidget(QLabel("转场")); self.trans = GlassComboBox()
        self.trans.addItem("无", "none")
        for lab, val in core.TRANSITIONS.items():
            self.trans.addItem(lab, val)
        r.addWidget(self.trans); r.addStretch(); lay.addLayout(r)
        r = QHBoxLayout()
        for label, fn in [("保存工程", self._save_project), ("打开工程", self._open_project),
                          ("导出EditGraph", self._export_graph)]:
            b = QPushButton(label); b.clicked.connect(fn); r.addWidget(b)
        self.export_btn = QPushButton("导出成片"); self.export_btn.setObjectName("goBtn")
        self.export_btn.clicked.connect(self._export); r.addWidget(self.export_btn)
        b = QPushButton("打开输出文件夹"); b.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(core.OUT)))); r.addWidget(b)
        lay.addLayout(r)
        self.logw = QTextEdit(); self.logw.setReadOnly(True); self.logw.setMaximumHeight(120); lay.addWidget(self.logw)
        for it in getattr(parent, "items", []) or []:
            self._add_clip(it["path"])
        # 自动保存/恢复（Editkin 工程恢复同类）
        self._autosave_file = BASE_DIR / "timeline_autosave.json"
        if self.table.rowCount() == 0 and self._autosave_file.exists():
            try:
                saved = json.loads(self._autosave_file.read_text(encoding="utf-8"))
                if saved.get("clips"):
                    self._load(saved); self.logw.append("已恢复上次自动保存的时间轴")
            except Exception as e:
                self.logw.append(f"自动保存的时间轴恢复失败（{e}），从空白开始")
        self._autosave_timer = QTimer(self); self._autosave_timer.setInterval(15000)
        self._autosave_timer.timeout.connect(self._autosave); self._autosave_timer.start()
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self._undo)
        QShortcut(QKeySequence("Ctrl+S"), self).activated.connect(self._save_project)
        QShortcut(QKeySequence("Ctrl+Return"), self).activated.connect(self._export)
        QShortcut(QKeySequence("Delete"), self).activated.connect(self._del)
    def _autosave(self):
        try:
            tl = self._timeline()
            if tl["clips"]:
                self._autosave_file.write_text(json.dumps(tl, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            _log_swallowed("timeline_autosave", e)  # 每15秒一次，只留痕不刷屏弹窗
    def _add_audio(self, path=None, start=0.0, volume=0.4):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "选择音频", "", "音频 (*.mp3 *.wav *.m4a *.aac *.flac)")
            if not path: return
        row = self.audios.rowCount(); self.audios.insertRow(row)
        for c, v in enumerate([path, f"{start:.2f}", str(volume)]):
            self.audios.setItem(row, c, QTableWidgetItem(str(v)))
    def _add_sticker(self, path=None, start=0.0, end=5.0, pos="右下"):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "选择贴纸图片", "", "图片 (*.png *.jpg *.jpeg *.webp)")
            if not path: return
        row = self.stickers.rowCount(); self.stickers.insertRow(row)
        for c, v in enumerate([path, f"{start:.2f}", f"{end:.2f}", pos]):
            self.stickers.setItem(row, c, QTableWidgetItem(str(v)))
    def _snapshot(self):
        self.history.append(json.dumps(self._timeline(), ensure_ascii=False))
        if len(self.history) > 30: self.history.pop(0)
    def _undo(self):
        if not self.history: self.logw.append("没有可撤销的步骤"); return
        self._load(json.loads(self.history.pop()))
    def _add_clip(self, path, start=0.0, end=None, text="", color="", speed=1.0, volume=1.0):
        if end is None:
            try: end = core.probe(path)["duration"]
            except Exception: end = 5.0
        row = self.table.rowCount(); self.table.insertRow(row)
        for col, val in enumerate([path, f"{start:.2f}", f"{end:.2f}", text, color, str(speed), str(volume)]):
            self.table.setItem(row, col, QTableWidgetItem(str(val)))
    def _add(self):
        files, _ = QFileDialog.getOpenFileNames(self, "添加素材", "", "视频 (*.mp4 *.mov *.mkv *.webm *.avi *.m4v)")
        if files:
            self._snapshot()
            for f in files: self._add_clip(f)
    def _del(self):
        row = self.table.currentRow()
        if row >= 0: self._snapshot(); self.table.removeRow(row)
    def _dup(self):
        row = self.table.currentRow()
        if row < 0: return
        self._snapshot()
        vals = [self.table.item(row, c).text() if self.table.item(row, c) else "" for c in range(7)]
        self._add_clip(vals[0], float(vals[1] or 0), float(vals[2] or 5), vals[3], vals[4],
                       float(vals[5] or 1), float(vals[6] or 1))
    def _move(self, delta):
        row = self.table.currentRow(); target = row + delta
        if row < 0 or not (0 <= target < self.table.rowCount()): return
        self._snapshot()
        vals = [[self.table.item(r, c).text() if self.table.item(r, c) else "" for c in range(7)]
                for r in (row, target)]
        for r, vs in zip((target, row), vals):
            for c, v in enumerate(vs): self.table.setItem(r, c, QTableWidgetItem(v))
        self.table.setCurrentCell(target, 0)
    def _add_text(self, text="新文字", start=0.0, end=3.0, pos="bottom"):
        row = self.texts.rowCount(); self.texts.insertRow(row)
        for col, val in enumerate([text, f"{start:.2f}", f"{end:.2f}", pos]):
            self.texts.setItem(row, col, QTableWidgetItem(str(val)))
    def _timeline(self):
        clips = []
        for r in range(self.table.rowCount()):
            g = lambda c: self.table.item(r, c).text().strip() if self.table.item(r, c) else ""
            if not g(0): continue
            clips.append({"file": g(0), "start": float(g(1) or 0), "end": float(g(2) or 0),
                          "text": g(3), "color": g(4), "speed": float(g(5) or 1), "volume": float(g(6) or 1)})
        texts = []
        for r in range(self.texts.rowCount()):
            g = lambda c: self.texts.item(r, c).text().strip() if self.texts.item(r, c) else ""
            if g(0):
                texts.append({"text": g(0), "start": float(g(1) or 0), "end": float(g(2) or 3), "pos": g(3) or "bottom"})
        audios = []
        for r in range(self.audios.rowCount()):
            g = lambda c: self.audios.item(r, c).text().strip() if self.audios.item(r, c) else ""
            if g(0): audios.append({"file": g(0), "start": float(g(1) or 0), "volume": float(g(2) or 0.4)})
        stickers = []
        for r in range(self.stickers.rowCount()):
            g = lambda c: self.stickers.item(r, c).text().strip() if self.stickers.item(r, c) else ""
            if g(0): stickers.append({"file": g(0), "start": float(g(1) or 0),
                                      "end": float(g(2) or 5), "pos": g(3) or "右下", "scale": 0.25})
        return {"clips": clips, "texts": texts, "audios": audios, "stickers": stickers,
                "opts": {"ratio": self.ratio.currentText(), "transition": self.trans.currentData()}}
    def _load(self, tl):
        self.table.setRowCount(0); self.texts.setRowCount(0)
        if hasattr(self, "audios"): self.audios.setRowCount(0)
        if hasattr(self, "stickers"): self.stickers.setRowCount(0)
        for c in tl.get("clips") or []:
            self._add_clip(c.get("file", ""), float(c.get("start") or 0), float(c.get("end") or 5),
                           c.get("text", ""), c.get("color", ""), float(c.get("speed") or 1), float(c.get("volume", 1)))
        for t in tl.get("texts") or []:
            self._add_text(t.get("text", ""), float(t.get("start") or 0), float(t.get("end") or 3), t.get("pos", "bottom"))
        for a in tl.get("audios") or []:
            self._add_audio(a.get("file", ""), float(a.get("start") or 0), float(a.get("volume") or 0.4))
        for s in tl.get("stickers") or []:
            self._add_sticker(s.get("file", ""), float(s.get("start") or 0),
                              float(s.get("end") or 5), s.get("pos", "右下"))
        o = tl.get("opts") or {}
        if o.get("ratio"): self.ratio.setCurrentText(o["ratio"])
    def _run_op(self, op, extra=None):
        try: tl = self._timeline()
        except Exception as e: self.logw.append(f"时间轴有误：{e}"); return
        if not tl["clips"]: self.logw.append("先添加素材片段"); return
        o = self.parent_main.options(); o.update({"op": op, "timeline": tl, "ratio": self.ratio.currentText(),
                                                  "transition": self.trans.currentData()})
        o.update(extra or {})
        self.export_btn.setEnabled(False)
        self.worker = Worker("op", {"items": [], "options": o}, self.windowTitle())
        self.worker.log.connect(self.logw.append)
        self.worker.done.connect(lambda files: (self.logw.append(f"完成：{files}"), self.export_btn.setEnabled(True)))
        self.worker.failed.connect(lambda e: (self.logw.append(f"失败：{e}"), self.export_btn.setEnabled(True)))
        self.worker.start()
    def _export(self): self._run_op("timeline_render")
    def _export_graph(self): self._run_op("project_export")
    def _save_project(self):
        f, _ = QFileDialog.getSaveFileName(self, "保存工程", "", "混剪工程 (*.hunjian.json *.json)")
        if f: self._run_op("project_save", {"project_path": f, "project_name": Path(f).stem})
    def _open_project(self):
        f, _ = QFileDialog.getOpenFileName(self, "打开工程", "", "混剪工程 (*.hunjian.json *.json)")
        if not f: return
        try:
            data = json.loads(Path(f).read_text(encoding="utf-8-sig"))
            self._snapshot(); self._load(data); self.logw.append(f"工程已打开：{Path(f).name}")
        except Exception as e:
            self.logw.append(f"打开工程失败：{e}")

class CaptionEditorDialog(GlassDialog):
    """字幕编辑：转写后逐句改字/改时间，导出 SRT 或按样式烧录。"""
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("字幕编辑"); self.resize(900, 640)
        self.parent_main = parent
        lay = QVBoxLayout(self)
        r = QHBoxLayout(); self.video = QLineEdit(); self.video.setPlaceholderText("选择要加字幕的视频")
        b = QPushButton("选择视频"); b.clicked.connect(self._pick); r.addWidget(self.video); r.addWidget(b)
        self.asr_btn = QPushButton("语音转写"); self.asr_btn.clicked.connect(self._transcribe); r.addWidget(self.asr_btn)
        b = QPushButton("导入SRT"); b.clicked.connect(self._import_srt); r.addWidget(b)
        lay.addLayout(r)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["开始(秒)", "结束(秒)", "字幕文字（双击修改）"])
        self.table.setColumnWidth(2, 560); lay.addWidget(self.table)
        r = QHBoxLayout()
        b = QPushButton("加一条"); b.clicked.connect(lambda: self._add_row(0, 2, "新字幕")); r.addWidget(b)
        b = QPushButton("删选中"); b.clicked.connect(lambda: self.table.removeRow(self.table.currentRow())); r.addWidget(b)
        r.addWidget(QLabel("字幕样式")); self.style = GlassComboBox(); self.style.addItems(list(core.SUBTITLE_STYLES)); r.addWidget(self.style)
        self.burn = QCheckBox("同时烧录成片"); self.burn.setChecked(True); r.addWidget(self.burn)
        self.export_btn = QPushButton("导出字幕"); self.export_btn.setObjectName("goBtn")
        self.export_btn.clicked.connect(self._export); r.addWidget(self.export_btn); r.addStretch(); lay.addLayout(r)
        self.logw = QTextEdit(); self.logw.setReadOnly(True); self.logw.setMaximumHeight(100); lay.addWidget(self.logw)
    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择视频", "", "视频 (*.mp4 *.mov *.mkv *.webm *.avi *.m4v)")
        if f: self.video.setText(f)
    def _add_row(self, s, e, t):
        row = self.table.rowCount(); self.table.insertRow(row)
        for col, val in enumerate([f"{s:.2f}", f"{e:.2f}", t]):
            self.table.setItem(row, col, QTableWidgetItem(str(val)))
    def _fill(self, cues):
        self.table.setRowCount(0)
        for s, e, t in cues: self._add_row(s, e, t)
        self.logw.append(f"共 {len(cues)} 条字幕，可逐句修改")
    def _transcribe(self):
        if not self.video.text().strip(): self.logw.append("先选择视频"); return
        self.asr_btn.setEnabled(False); self.logw.append("正在语音转写…")
        self._w = _FnWorker(lambda: core.get_transcript(self.video.text().strip(), {}))
        self._w.done.connect(lambda cues: (self._fill(cues), self.asr_btn.setEnabled(True)))
        self._w.failed.connect(lambda e: (self.logw.append(f"转写失败：{e}"), self.asr_btn.setEnabled(True)))
        self._w.start()
    def _import_srt(self):
        f, _ = QFileDialog.getOpenFileName(self, "导入字幕", "", "字幕 (*.srt *.vtt)")
        if f:
            try: self._fill(core.parse_subtitles(f))
            except Exception as e: self.logw.append(f"导入失败：{e}")
    def _cues(self):
        cues = []
        for r in range(self.table.rowCount()):
            g = lambda c: self.table.item(r, c).text().strip() if self.table.item(r, c) else ""
            if g(2): cues.append([float(g(0) or 0), float(g(1) or 0), g(2)])
        return cues
    def _export(self):
        if not self.video.text().strip(): self.logw.append("先选择视频"); return
        o = self.parent_main.options()
        o.update({"op": "caption_edit", "cues": self._cues(), "preset": self.style.currentText(),
                  "burn": self.burn.isChecked()})
        self.export_btn.setEnabled(False)
        self.worker = Worker("op", {"items": [{"path": self.video.text().strip()}], "options": o}, "字幕编辑")
        self.worker.log.connect(self.logw.append)
        self.worker.done.connect(lambda files: (self.logw.append(f"导出完成：{files}"), self.export_btn.setEnabled(True)))
        self.worker.failed.connect(lambda e: (self.logw.append(f"失败：{e}"), self.export_btn.setEnabled(True)))
        self.worker.start()

class TranscriptDialog(GlassDialog):
    """逐字稿剪辑：转写成文字稿，勾选要保留的句子剪成一条。"""
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("逐字稿剪辑"); self.resize(860, 640)
        self.parent_main = parent; self.cues = []
        lay = QVBoxLayout(self)
        r = QHBoxLayout(); self.video = QLineEdit(); self.video.setPlaceholderText("选择口播视频")
        b = QPushButton("选择视频"); b.clicked.connect(self._pick); r.addWidget(self.video); r.addWidget(b)
        self.asr_btn = QPushButton("生成逐字稿"); self.asr_btn.clicked.connect(self._transcribe); r.addWidget(self.asr_btn)
        lay.addLayout(r)
        r = QHBoxLayout(); self.kw = QLineEdit(); self.kw.setPlaceholderText("关键词筛选（只勾选含关键词的句子）")
        r.addWidget(self.kw)
        b = QPushButton("按关键词勾选"); b.clicked.connect(self._kw_check); r.addWidget(b)
        b = QPushButton("全选"); b.clicked.connect(lambda: self._check_all(True)); r.addWidget(b)
        b = QPushButton("全不选"); b.clicked.connect(lambda: self._check_all(False)); r.addWidget(b)
        lay.addLayout(r)
        self.listw = QListWidget(); lay.addWidget(self.listw)
        r = QHBoxLayout(); self.burn = QCheckBox("烧录字幕"); self.burn.setChecked(True); r.addWidget(self.burn)
        self.export_btn = QPushButton("剪出选中句子"); self.export_btn.setObjectName("goBtn")
        self.export_btn.clicked.connect(self._export); r.addWidget(self.export_btn); r.addStretch(); lay.addLayout(r)
        self.logw = QTextEdit(); self.logw.setReadOnly(True); self.logw.setMaximumHeight(90); lay.addWidget(self.logw)
    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择视频", "", "视频 (*.mp4 *.mov *.mkv *.webm *.avi *.m4v)")
        if f: self.video.setText(f)
    def _transcribe(self):
        if not self.video.text().strip(): self.logw.append("先选择视频"); return
        self.asr_btn.setEnabled(False); self.logw.append("正在生成逐字稿…")
        self._w = _FnWorker(lambda: core.get_transcript(self.video.text().strip(), {}))
        self._w.done.connect(self._fill)
        self._w.failed.connect(lambda e: (self.logw.append(f"失败：{e}"), self.asr_btn.setEnabled(True)))
        self._w.start()
    def _fill(self, cues):
        self.asr_btn.setEnabled(True); self.cues = cues; self.listw.clear()
        for s, e, t in cues:
            item = QListWidgetItem(f"[{s:.1f}-{e:.1f}秒] {t}")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable); item.setCheckState(Qt.Checked)
            self.listw.addItem(item)
        self.logw.append(f"逐字稿共 {len(cues)} 句，取消勾选不要的句子")
    def _check_all(self, on):
        for i in range(self.listw.count()):
            self.listw.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)
    def _kw_check(self):
        kw = self.kw.text().strip()
        for i, (s, e, t) in enumerate(self.cues):
            self.listw.item(i).setCheckState(Qt.Checked if kw and kw in t else Qt.Unchecked)
    def _export(self):
        chosen = [list(self.cues[i]) for i in range(self.listw.count())
                  if self.listw.item(i).checkState() == Qt.Checked]
        if not chosen: self.logw.append("先勾选要保留的句子"); return
        o = self.parent_main.options()
        o.update({"op": "transcript_clip", "cues": chosen, "auto_subtitle": self.burn.isChecked()})
        self.export_btn.setEnabled(False)
        self.worker = Worker("op", {"items": [{"path": self.video.text().strip()}], "options": o}, "逐字稿剪辑")
        self.worker.log.connect(self.logw.append)
        self.worker.done.connect(lambda files: (self.logw.append(f"导出完成：{files}"), self.export_btn.setEnabled(True)))
        self.worker.failed.connect(lambda e: (self.logw.append(f"失败：{e}"), self.export_btn.setEnabled(True)))
        self.worker.start()


class LoginPage(QWidget):
    """卡密登录页（主窗口内嵌，不再弹独立登录窗）：banner/卡密输入/协议/解绑/检查更新/登录/档位说明/消息区。"""
    def __init__(self, win):
        super().__init__(win); self.win = win
        self._worker = None; self._busy = False; self._key_cleared = False
        outer = QVBoxLayout(self); outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch()
        center = QHBoxLayout(); center.addStretch()
        card = QFrame(); card.setObjectName("plainPanel")  # 登录大面板素面，玻璃只在控件上
        card.setMinimumWidth(500); card.setMaximumWidth(620)
        lay = QVBoxLayout(card); lay.setContentsMargins(30, 26, 30, 26); lay.setSpacing(GLASS_GAP)
        banner = QLabel("批量自动剪辑\n高效视频剪辑"); banner.setAlignment(Qt.AlignCenter)
        banner.setObjectName("banner")
        lay.addWidget(banner)
        lay.addWidget(QLabel("输入卡密登录后即可使用；输入卡密后自动绑定本机，换电脑需先在原电脑解绑。"))
        row = QHBoxLayout(); row.setSpacing(GLASS_GAP); row.addWidget(QLabel("卡密："))
        self.key_edit = QLineEdit(); self.key_edit.setPlaceholderText("请输入卡密（显示为 ***）")
        self.key_edit.setEchoMode(QLineEdit.Password)  # 保密显示，粘贴照常
        style_glass_input(self.key_edit)
        self.key_edit.textEdited.connect(self._on_key_edited)
        self.key_edit.returnPressed.connect(self._activate)
        row.addWidget(self.key_edit, 1)
        self.eye_btn = QPushButton("👁"); self.eye_btn.setObjectName("eyeBtn"); style_glass_button(self.eye_btn, "clear", "lg")
        self.eye_btn.setCheckable(True); self.eye_btn.setToolTip("显示/隐藏卡密")
        self.eye_btn.toggled.connect(self._toggle_eye)
        row.addWidget(self.eye_btn)
        lay.addLayout(row)
        self.saved_label = QLabel(); lay.addWidget(self.saved_label)
        self.agree = QCheckBox("已阅读并同意"); self.agree.toggled.connect(lambda _on: self._sync_login_btn())
        link = QPushButton("【用户协议】"); link.setFlat(True); link.clicked.connect(self._agreement)
        r2 = QHBoxLayout(); r2.addWidget(self.agree); r2.addWidget(link); r2.addStretch(); lay.addLayout(r2)
        self.msg = QLabel(); self.msg.setWordWrap(True); self.msg.setMinimumHeight(22)
        lay.addWidget(self.msg)
        r3 = QHBoxLayout(); r3.setSpacing(GLASS_GAP)
        self.unbind_btn = QPushButton("解绑"); style_glass_button(self.unbind_btn, "clear", "lg")
        self.unbind_btn.clicked.connect(self._unbind)
        self.update_btn = QPushButton("检查更新"); style_glass_button(self.update_btn, "clear", "lg")
        self.update_btn.clicked.connect(lambda: self.win.check_update(manual=True))
        self.login_btn = QPushButton("登录"); self.login_btn.setObjectName("loginBtn")
        style_glass_button(self.login_btn, "tinted", "lg"); self.login_btn.clicked.connect(self._activate)
        r3.addStretch(1); r3.addWidget(self.unbind_btn); r3.addWidget(self.update_btn); r3.addWidget(self.login_btn); r3.addStretch(1)
        lay.addLayout(r3)
        tier = QLabel("段位档位：青铜·15分钟试用 / 白银·1小时体验 / 黄金·1天 / 铂金·1个月 / "
                      "钻石·1季度 / 星耀·1年 / 王者·永久，按需购买；到期后输入续费的新卡密即可继续使用。")
        tier.setWordWrap(True); lay.addWidget(tier)
        contact = _buy_contact()
        lay.addWidget(QLabel(f"购买卡密请联系：{contact}" if contact else "没有卡密？请联系卖家购买。"))
        center.addWidget(card); center.addStretch()
        outer.addLayout(center); outer.addStretch()
        self.refresh_saved(); self._sync_login_btn()
    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass_bg(self, painter)
        super().paintEvent(event)
    def set_message(self, msg):
        self.msg.setText(str(msg or ""))
    def set_busy(self, busy, msg=""):
        self._busy = busy
        for w in (self.key_edit, self.eye_btn, self.agree, self.unbind_btn, self.update_btn):
            w.setEnabled(not busy)
        self.login_btn.setText("验证中…" if busy else "登录")
        self._sync_login_btn()
        if msg:
            self.set_message(msg)
    def _sync_login_btn(self):
        self.login_btn.setEnabled(self.agree.isChecked() and not self._busy)
    def _on_key_edited(self, text):
        self._key_cleared = not text.strip()
    def refresh_saved(self):
        """本机已保存卡密时预填（*** 显示）并打码提示；用户手动清空后不再自动填回。"""
        mk = masked_saved_key()
        self.saved_label.setText(f"本机已保存卡密：{mk}" if mk else "")
        self.saved_label.setVisible(bool(mk))
        if mk and not self.key_edit.text().strip() and not self._key_cleared:
            try:
                self.key_edit.setText(lic_file().read_text(encoding="utf-8").strip())
            except OSError:
                pass  # 读不了就留空，用户重新粘贴；登录时会有明确报错
    def _toggle_eye(self, show):
        self.key_edit.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)
        self.eye_btn.setText("🙈" if show else "👁")
    def _warn(self, err):
        title, body = license_error_advice(err)
        self.set_message(str(err))
        QMessageBox.warning(self, title, body)
    def _agreement(self):
        d = GlassDialog(self); d.setWindowTitle("用户协议"); d.resize(560, 420)
        v = QVBoxLayout(d); t = QTextEdit(); t.setReadOnly(True)
        t.setPlainText("用户协议（批量剪辑软件许可协议）\n\n一、许可授予\n每张卡密原则上对应一台指定计算机使用，超出授权范围使用需另行购买相应授权。分发本软件时应保持软件完整真实，并附带相关文档与本协议。\n\n二、著作权归属\n本软件的知识产权归版权人所有；软件可接入内容的相关权利归各自权利人所有。\n\n三、保证\n本软件按现状提供，版权人不对准确性、适用性等作全面保证，使用风险由用户自行承担。\n\n四、账户管理与限制\n注册信息应真实、准确、完整；账户安全由用户负责，第三方登录服务的使用风险亦由用户承担。\n\n五、用户信息规范\n用户不得发布违法、侵权或不良信息，不得发布他人隐私信息；对第三方信息应自行甄别并承担责任。用户应使用自有或已获授权的素材进行剪辑。\n\n六、违约处理\n违反法规、本协议或相关规则时，版权人可采取删除信息、限制功能、暂停或终止服务等措施，并可追究法律责任。\n\n七、知识产权\n用户不得侵害他人知识产权；上传信息即视为授权版权人使用，侵权内容经投诉核实后可被处理，多次侵权可能导致账户受限。\n\n八、免责声明\n不可抗力、第三方链接与内容、使用软件产生的风险等主要由用户自行承担；本协议条款可修订，继续使用视为接受修订。\n\n九、其他权利和限制\n禁止反向工程、反向编译和反向汇编；软件组件不可分割使用；违反协议可被终止许可；版权人可进行替换、修改和升级；争议协商不成时，由版权人所在地仲裁机构或法院解决，版权人保留最终解释权。\n\n十、卡密与解绑\n卡密有效期内可正常使用，到期需续费或重新购买。设备解绑每次扣除3600秒，每月最多解绑10次。")
        v.addWidget(t); b = QPushButton("同意并关闭"); b.clicked.connect(d.accept); v.addWidget(b); d.exec()
    def _unbind(self):
        if self._busy:
            return
        f = lic_file()
        saved = f.read_text(encoding="utf-8").strip() if f.exists() else ""
        key = self.key_edit.text().strip() or saved
        if not key:
            self._warn("先输入要解绑的卡密"); return
        if QMessageBox.question(self, "设备解绑",
                "解绑将扣除3600秒，解绑后可在新电脑重新输入同一卡密登录。确定解绑吗？") != QMessageBox.Yes:
            return
        self.set_busy(True, "正在解绑…")
        worker = _FnWorker(lambda: license_core.unbind_key(key)); self._worker = worker
        worker.done.connect(lambda r: self._unbind_done(key, saved, r))
        worker.failed.connect(self._worker_failed)
        worker.start()
    def _unbind_done(self, key, saved, result):
        self.set_busy(False)
        ok, info = result if isinstance(result, tuple) and len(result) == 2 else (False, result)
        if not ok:
            self._warn(info.get("error") or info if isinstance(info, dict) else info); return
        if key == saved:  # 只清本机保存的登录记录，解绑别人输入的卡不误删本机登录
            for p in (lic_file(), state_file()):
                if p.exists(): p.unlink()
        if self.key_edit.text().strip() == key:
            self.key_edit.clear(); self._key_cleared = True
        self.refresh_saved()
        self.set_message(f"已解绑（扣除3600秒，本月已解绑{info.get('unbind_count', 0) if isinstance(info, dict) else 0}次），可在新电脑重新输入同一卡密登录")
    def _activate(self):
        if self._busy:
            return
        if not self.agree.isChecked():
            self.set_message("请先勾选「已阅读并同意」用户协议再登录。"); return
        key = self.key_edit.text().strip()
        if not key:
            self._warn("请输入卡密"); return
        self.set_busy(True, "正在验证卡密…")
        worker = _FnWorker(lambda: license_core.activate_key(key)); self._worker = worker
        worker.done.connect(lambda r: self._login_done(key, r))
        worker.failed.connect(self._worker_failed)
        worker.start()
    def _worker_failed(self, err):
        self.set_busy(False); self._warn(err)
    def _login_done(self, key, result):
        self.set_busy(False)
        ok, info = result if isinstance(result, tuple) and len(result) == 2 else (False, result)
        if not ok:
            self._warn(info.get("error") or info if isinstance(info, dict) else info); return
        info = info if isinstance(info, dict) else {}
        try:
            lic_file().write_text(key, encoding="utf-8")
            _save_license_state(info)
        except OSError as e:
            self._warn(f"卡密验证通过，但保存登录记录失败：{e}。请确认软件目录可写后重试。"); return
        li = license_info_from_state(load_state())
        if expiry_level(li["remaining_seconds"], li["permanent"]) == "expired":
            self._warn("卡密已到期，请输入续费的新卡密激活。"); return
        self._key_cleared = False; self.refresh_saved()
        self.set_message("登录成功！")
        QMessageBox.information(self, "信息", license_success_text(info))
        self.win.on_login_success(info)


# ---------------- 首页选择页 / 主题页 / AI助手（图三第一呈现 + 图一挑样子） ----------------
THEMES = [
    ("自动判断类型", "不知道选哪个就按这个", "照影片决定", "none", "none"),
    ("旅游 Vlog", "旅行剪贴 · 节奏照素材", "明亮轻快，节奏照素材走", "vivid", "fade"),
    ("美食", "自动配风格 · 节奏照素材", "暖色近景，突出食物质感", "warm", "fade"),
    ("日常 Vlog", "自动配风格 · 节奏照素材", "自然清新，像随手记录", "soft", "fade"),
    ("AI / 软件教学", "瑞士编辑 · 节奏照素材", "干净利落，步骤清楚", "none", "none"),
    ("开箱 · 3C", "科技规格 · 节奏照素材", "冷色锐利，突出产品细节", "cool", "fade"),
    ("宠物 · 生态", "自动配风格 · 节奏照素材", "柔和温暖，留住可爱瞬间", "soft", "fade"),
    ("Podcast · 访谈", "访谈金句 · 节奏照素材", "突出人声，金句优先", "none", "none"),
    ("游戏", "竞技场 · 节奏照素材", "快节奏卡点，高光优先", "vivid", "fade"),
    ("知识 · 说书", "干货条理 · 节奏照素材", "条理清楚，重点字幕", "none", "none"),
    ("品牌 · 宣传", "高级感 · 节奏照素材", "克制高级，卖点优先", "soft", "fade"),
    ("音乐 MV", "卡点律动 · 节奏照素材", "按节拍切镜头", "vivid", "fade"),
    ("DIY · 手作", "过程治愈 · 节奏照素材", "过程完整，节奏舒缓", "warm", "fade"),
    ("综艺", "笑点密集 · 节奏照素材", "笑点和反应优先", "vivid", "fade"),
]

class AiAssistantDialog(GlassDialog):
    """连接 AI 助手：选主题→复制给 AI 的第一句话→一键准备好连接文件。"""
    def __init__(self, win):
        super().__init__(win); self.win = win; self.theme = "还没想好"
        self.setWindowTitle("连接 AI 助手"); self.resize(680, 620)
        lay = QVBoxLayout(self); lay.setContentsMargins(28, 22, 28, 22); lay.setSpacing(12)
        t = QLabel("连接 AI 助手"); t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet("font-size:26px;font-weight:bold;color:#12314E;"); lay.addWidget(t)
        lay.addWidget(QLabel("1. 这次的主题（选了，AI 就不用再问）"))
        grid = QGridLayout(); self._theme_btns = {}
        names = ["还没想好"] + [x[0] for x in THEMES]
        for i, name in enumerate(names):
            b = QPushButton(name); b.setCheckable(True); b.setObjectName("catBtn"); style_glass_button(b, "clear", "sm")
            b.clicked.connect(lambda _, n=name: self._pick(n))
            grid.addWidget(b, i // 4, i % 4); self._theme_btns[name] = b
        lay.addLayout(grid); self._pick("还没想好")
        lay.addWidget(QLabel("2. 长度、配乐和更多在主题页和工作台里调，AI 会照你选的样子剪。"))
        copy_btn = QPushButton("复制给 AI 的第一句话"); copy_btn.setObjectName("loginBtn")
        style_glass_button(copy_btn, "tinted", "lg"); copy_btn.clicked.connect(self._copy_first)
        lay.addWidget(copy_btn)
        lay.addWidget(QLabel("打开刚连好的 AI 对话，把刚复制的指令粘贴到消息输入框。"))
        connect_btn = QPushButton("一键连好全部"); connect_btn.setObjectName("loginBtn")
        style_glass_button(connect_btn, "tinted", "lg"); connect_btn.clicked.connect(self._connect_all)
        lay.addWidget(connect_btn)
        self.status = QLabel("Claude Desktop / Codex 等 AI 助手：点上面一键准备好，"
                             "把复制的话粘过去就能开始。")
        self.status.setWordWrap(True); lay.addWidget(self.status)
        done = QPushButton("完成"); done.clicked.connect(self.accept); lay.addWidget(done)
    def _pick(self, name):
        self.theme = name
        for n, b in self._theme_btns.items(): b.setChecked(n == name)
    def _first_sentence(self):
        items = getattr(self.win, "items", []) or []
        names = "、".join(os.path.basename(x.get("path", "")) for x in items[:8]) or "我接下来给你的影片"
        ratio = getattr(self.win, "home_ratio", "9:16")
        return (f"请帮我剪一条{ratio}的影片，主题是「{self.theme}」。素材：{names}。"
                "请先看素材内容，挑高光片段，按主题风格排顺序、配字幕和音乐，"
                "成品时长适中，导出后告诉我文件位置。")
    def _copy_first(self):
        QApplication.clipboard().setText(self._first_sentence())
        self.status.setText("已复制。打开 AI 对话粘贴发送即可。")
    def _connect_all(self):
        try:
            folder = BASE_DIR / "AI作品"; folder.mkdir(parents=True, exist_ok=True)
            (folder / "给AI的指令.txt").write_text(self._first_sentence(), encoding="utf-8")
            QApplication.clipboard().setText(self._first_sentence())
            self.status.setText(f"已连好准备：指令已复制，连接文件在 {folder}。"
                                "打开 Claude Desktop / Codex，把话粘过去，完全关掉再打开它就会看到。")
        except OSError as e:
            self.status.setText(f"准备失败：{e}")

class HomePage(QWidget):
    """登录后第一呈现（图三）：选竖/横、长片切短片、自动剪辑、拖拽、自己剪/作品/封面/AI。"""
    def __init__(self, win):
        super().__init__(win); self.win = win; self.setAcceptDrops(True)
        lay = QVBoxLayout(self); lay.setContentsMargins(36, 20, 36, 24); lay.setSpacing(14)
        top = QHBoxLayout(); top.setSpacing(GLASS_GAP)
        top.addWidget(QLabel("AI批量混剪"))
        top.addStretch()
        self.simple_btn = QPushButton("简单"); self.simple_btn.setCheckable(True); self.simple_btn.setObjectName("catBtn"); style_glass_button(self.simple_btn, "clear", "md")
        self.full_btn = QPushButton("完整"); self.full_btn.setCheckable(True); self.full_btn.setObjectName("catBtn"); style_glass_button(self.full_btn, "clear", "md")
        self.simple_btn.setToolTip("简单模式：上手快、处理快")
        self.full_btn.setToolTip("完整模式：专业剪辑全开，处理耗时比较长")
        self.simple_btn.clicked.connect(lambda: win.apply_ui_mode("simple"))
        self.full_btn.clicked.connect(lambda: win.apply_ui_mode("full"))
        top.addWidget(self.simple_btn); top.addWidget(self.full_btn)
        settings = QPushButton("设定"); style_glass_button(settings, "clear", "md"); settings.clicked.connect(lambda: SettingsDialog(win).exec())
        top.addWidget(settings); lay.addLayout(top)
        title = QLabel("把影片进来，我帮你剪好"); title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:34px;font-weight:bold;color:#12314E;"); lay.addWidget(title)
        sub = QLabel("要做哪一种影片？（可以不选，会照影片的方向）"); sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet("font-size:18px;color:#12314E;"); lay.addWidget(sub)
        cards = QHBoxLayout(); cards.setSpacing(GLASS_GAP)
        self.ratio_btns = {}
        for ratio, name, desc, icon in [("9:16", "竖的短视频", "拿手机直着看", "▯ ▶"),
                                        ("16:9", "横的影片", "在电脑、电视上看", "▭ ▶")]:
            b = QPushButton(f"{icon}\n{name}\n{desc}"); b.setCheckable(True)
            b.setObjectName("cardBtn"); b.setMinimumHeight(180); b.setMaximumWidth(420)
            b.setStyleSheet("font-size:22px;font-weight:bold;")
            b.clicked.connect(lambda _, r=ratio: win.set_home_ratio(r))
            cards.addWidget(b); self.ratio_btns[ratio] = b
        cards.setAlignment(Qt.AlignHCenter)
        lay.addLayout(cards)
        self.summary = QLabel("还没有影片：把影片或文件夹拖进来，或点「自动剪辑」选择素材。")
        self.summary.setWordWrap(True); self.summary.setAlignment(Qt.AlignCenter); lay.addWidget(self.summary)
        long_btn = QPushButton("长片切短片\n把一支横的长片，挑出精彩段落做成几支竖的短视频")
        long_btn.setObjectName("cardBtn"); long_btn.setMinimumHeight(72)
        long_btn.setMaximumWidth(760)
        long_btn.clicked.connect(win.home_long_to_short); lay.addWidget(long_btn, 0, Qt.AlignHCenter)
        auto = QPushButton("✦ 自动剪辑"); auto.setObjectName("loginBtn"); style_glass_button(auto, "tinted", "xl")
        auto.setStyleSheet("font-size:24px;font-weight:bold;")
        auto.setMaximumWidth(420)
        auto.clicked.connect(win.home_auto_edit); lay.addWidget(auto, 0, Qt.AlignHCenter)
        tip = QLabel("选好影片就自动剪好，不用 AI，也不用另外装东西。\n"
                     "也可以把影片或整个文件夹拖进这个窗口。好几支影片会照拍摄时间排好。")
        tip.setAlignment(Qt.AlignCenter); tip.setWordWrap(True); lay.addWidget(tip)
        row = QHBoxLayout(); row.addStretch()
        for text, fn in [("✂ 我想自己剪", win.show_workbench),
                         ("打开之前的作品", win.open_out),
                         ("做封面", win.home_cover)]:
            b = QPushButton(text); b.setFlat(True); b.clicked.connect(fn); row.addWidget(b)
        row.addStretch(); lay.addLayout(row)
        ai = QPushButton("让 AI 帮我剪片\n用 Claude Code 或 Codex，说一句话就帮你剪。  →")
        ai.setObjectName("cardBtn"); ai.setMinimumHeight(76)
        ai.setMaximumWidth(760)
        ai.clicked.connect(lambda: AiAssistantDialog(win).exec()); lay.addWidget(ai, 0, Qt.AlignHCenter)
    def paintEvent(self, event):
        painter = QPainter(self); paint_glass_bg(self, painter); super().paintEvent(event)
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls(): event.acceptProposedAction()
    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.toLocalFile()]
        if paths: self.win.import_paths(paths)
    def refresh(self):
        mode = getattr(self.win, "ui_mode", "simple")
        self.simple_btn.setChecked(mode == "simple"); self.full_btn.setChecked(mode == "full")
        for r, b in self.ratio_btns.items(): b.setChecked(r == getattr(self.win, "home_ratio", "9:16"))
        items = getattr(self.win, "items", []) or []
        if items:
            total = sum(float(x.get("duration") or 0) for x in items)
            names = "\n".join(f"{i+1}. {os.path.basename(x.get('path',''))}  {float(x.get('duration') or 0):.0f}秒"
                              for i, x in enumerate(items[:6]))
            self.summary.setText(f"你的影片：{len(items)} 支，会照这个顺序剪成一支（共 {total:.0f} 秒）\n{names}")
        else:
            self.summary.setText("还没有影片：把影片或文件夹拖进来，或点「自动剪辑」选择素材。")

class ThemePage(QWidget):
    """挑样子主题页（图一）：左侧主题卡，右侧风格预览与开剪。"""
    def __init__(self, win):
        super().__init__(win); self.win = win; self.setAcceptDrops(True)
        lay = QVBoxLayout(self); lay.setContentsMargins(30, 18, 30, 22); lay.setSpacing(12)
        top = QHBoxLayout(); top.setSpacing(GLASS_GAP)
        back = QPushButton("← 上一步"); style_glass_button(back, "clear", "md"); back.clicked.connect(win.show_home); top.addWidget(back)
        top.addStretch()
        self.simple_btn = QPushButton("简单"); self.simple_btn.setCheckable(True); self.simple_btn.setObjectName("catBtn"); style_glass_button(self.simple_btn, "clear", "md")
        self.full_btn = QPushButton("完整"); self.full_btn.setCheckable(True); self.full_btn.setObjectName("catBtn"); style_glass_button(self.full_btn, "clear", "md")
        self.simple_btn.clicked.connect(lambda: win.apply_ui_mode("simple"))
        self.full_btn.clicked.connect(lambda: win.apply_ui_mode("full"))
        top.addWidget(self.simple_btn); top.addWidget(self.full_btn)
        settings = QPushButton("设定"); style_glass_button(settings, "clear", "md"); settings.clicked.connect(lambda: SettingsDialog(win).exec())
        top.addWidget(settings); lay.addLayout(top)
        self.summary = QLabel(); self.summary.setWordWrap(True); lay.addWidget(self.summary)
        title = QLabel("挑一个样子，按开剪"); title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:32px;font-weight:bold;color:#12314E;"); lay.addWidget(title)
        sub = QLabel("点一下卡片选主题，再按「用这个样子开剪」。"); sub.setAlignment(Qt.AlignCenter); lay.addWidget(sub)
        body = QHBoxLayout(); body.setSpacing(GLASS_GAP)
        grid_box = QWidget(); grid = QGridLayout(grid_box); grid.setSpacing(GLASS_GAP)
        self.theme_btns = {}
        for i, (name, desc, _style, _c, _t) in enumerate(THEMES):
            b = QPushButton(f"{name}\n{desc}"); b.setCheckable(True); b.setObjectName("cardBtn")
            b.setMinimumHeight(76)
            b.clicked.connect(lambda _, n=name: win.set_home_theme(n))
            grid.addWidget(b, i // 3, i % 3); self.theme_btns[name] = b
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(grid_box)
        scroll.viewport().setAutoFillBackground(False)
        scroll.viewport().setStyleSheet("background: transparent;")
        body.addWidget(scroll, 3)
        side = QFrame(); side.setObjectName("plainPanel"); side.setMinimumWidth(340)  # 侧面板素面
        sl = QVBoxLayout(side); sl.setContentsMargins(22, 18, 22, 18); sl.setSpacing(10)
        self.preview = QLabel("还没有样片\n看你的影片，自动判断怎么剪")
        self.preview.setAlignment(Qt.AlignCenter); self.preview.setMinimumHeight(150)
        self.preview.setStyleSheet("border:2px dashed #0284C7;border-radius:16px;font-size:18px;")
        sl.addWidget(self.preview)
        self.theme_name = QLabel(); self.theme_name.setStyleSheet("font-size:24px;font-weight:bold;color:#12314E;")
        sl.addWidget(self.theme_name)
        self.theme_style = QLabel(); self.theme_style.setWordWrap(True); sl.addWidget(self.theme_style)
        sl.addWidget(QLabel("换个风格"))
        self.tpl_btn = QPushButton("照影片决定（预设）"); self.tpl_btn.setCheckable(True); self.tpl_btn.setObjectName("catBtn")
        self.notpl_btn = QPushButton("不要模板（干净）"); self.notpl_btn.setCheckable(True); self.notpl_btn.setObjectName("catBtn")
        self.tpl_btn.clicked.connect(lambda: win.set_home_template(True))
        self.notpl_btn.clicked.connect(lambda: win.set_home_template(False))
        sl.addWidget(self.tpl_btn); sl.addWidget(self.notpl_btn)
        sl.addWidget(QLabel("开头一句话（可不写）："))
        self.opening = QLineEdit(); style_glass_input(self.opening); self.opening.setPlaceholderText("不写就照影片内容自动开头")
        sl.addWidget(self.opening)
        sl.addWidget(QLabel("影片长度："))
        self.length = GlassComboBox()
        for label, lo, hi in [("短一点（约30秒）", 25, 40), ("适中（约1分钟）", 50, 75),
                              ("长一点（约2分钟）", 100, 140)]:
            self.length.addItem(label, (lo, hi))
        self.length.setCurrentIndex(1); style_glass_input(self.length); sl.addWidget(self.length)
        go = QPushButton("▶ 用这个样子开剪"); go.setObjectName("loginBtn"); style_glass_button(go, "tinted", "lg")
        go.setStyleSheet("font-size:22px;font-weight:bold;")
        go.clicked.connect(win.home_start_theme_edit); sl.addWidget(go)
        body.addWidget(side, 2); lay.addLayout(body, 1)
    def paintEvent(self, event):
        painter = QPainter(self); paint_glass_bg(self, painter); super().paintEvent(event)
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls(): event.acceptProposedAction()
    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.toLocalFile()]
        if paths: self.win.import_paths(paths)
    def refresh(self):
        mode = getattr(self.win, "ui_mode", "simple")
        self.simple_btn.setChecked(mode == "simple"); self.full_btn.setChecked(mode == "full")
        theme = getattr(self.win, "home_theme", THEMES[0][0])
        for n, b in self.theme_btns.items(): b.setChecked(n == theme)
        row = next((x for x in THEMES if x[0] == theme), THEMES[0])
        self.theme_name.setText(row[0]); self.theme_style.setText(f"风格：{row[2]}")
        use_tpl = getattr(self.win, "home_template", True)
        self.tpl_btn.setChecked(use_tpl); self.notpl_btn.setChecked(not use_tpl)
        items = getattr(self.win, "items", []) or []
        if items:
            total = sum(float(x.get("duration") or 0) for x in items)
            names = "；".join(f"{i+1}. {os.path.basename(x.get('path',''))}" for i, x in enumerate(items[:4]))
            self.summary.setText(f"你的影片：{len(items)} 支，会照这个顺序剪成一支（共 {total:.0f} 秒）　{names}")
            self.preview.setText(f"已选 {len(items)} 支影片\n{os.path.basename(items[0].get('path',''))}\n按「{row[0]}」样子剪")
        else:
            self.summary.setText("还没有影片：把影片拖进来，或回上一步点自动剪辑选择素材。")
            self.preview.setText("还没有样片\n看你的影片，自动判断怎么剪")

class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"AI可视化批量剪辑 v{APP_VERSION}")
        self.setWindowIcon(app_icon())
        self.resize(1400, 900); self.setMinimumSize(1020, 700)  # 窄窗不再挤压重叠
        self.items = []
        self.kind, self.value, self.opname = "mode", "batch_mix", "简易混剪"
        self.worker = None
        self._update_worker = None
        self._lic_locked = False
        self._lic_lock_reason = ""
        self._lic_prompting = False
        self._lic_verified = False  # 本机卡密验证通过（或手动登录成功）后才进主界面
        self._enter_callback = None  # 首次进主界面回调：模型/教学/更新检查
        self._entered_main = False
        self._login_check_worker = None
        self.home_ratio = "9:16"; self.home_theme = THEMES[0][0]; self.home_template = True
        self._shortcuts = {}; self._shortcut_actions = {}
        self.build()  # 先停在登录页（stack 0 页），验证通过再切主界面
        # 更新检查/模型/教学等登录成功进主界面后由回调触发，登录页不打扰
        # 卡密到期监控：每分钟刷新剩余显示，每30分钟后台校验一次
        self._lic_warned = set()
        self._lic_worker = None
        self._lic_tick_timer = QTimer(self); self._lic_tick_timer.timeout.connect(self._refresh_lic_label); self._lic_tick_timer.start(60000)
        self._lic_check_timer = QTimer(self); self._lic_check_timer.timeout.connect(self._lic_periodic_check); self._lic_check_timer.start(30 * 60 * 1000)
        self._set_lic_locked(True, "", prompt=False)  # 验证前主界面功能先锁住，停在登录页
        self._refresh_lic_label()  # 标题栏立刻带上卡密到期提醒，不等第一分钟
    def check_update(self, manual=False):
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        if manual:
            self.update_btn.setEnabled(False); self.update_btn.setText("检查中…")
        self._update_worker = UpdateWorker()
        self._update_worker.result.connect(lambda r: self._on_update_result(r, manual))
        self._update_worker.start()
    def _on_update_result(self, r, manual):
        if manual:
            self.update_btn.setEnabled(True); self.update_btn.setText("检查更新")
        if r is None:
            if manual:
                reason = getattr(self._update_worker, "error", "") or "原因未知"
                QMessageBox.warning(self, "检查更新",
                                    f"检查失败，更新清单没拉下来。\n\n原因：{reason}\n\n"
                                    "请确认网络能打开网页，稍后再点「检查更新」重试。")
            return
        if not r.get("has_update"):
            if manual:
                QMessageBox.information(self, "检查更新", f"已是最新版（v{APP_VERSION}）")
            return
        if not manual and not r.get("force") and update_check.prompted_today(r["latest_version"]):
            return  # 同一版本今天提示过，不重复弹（强制更新除外）
        update_check.mark_prompted(r["latest_version"])
        lines = "\n".join(f"· {x}" for x in r.get("changelog") or []) or "· 修复问题，提升稳定性"
        box = QMessageBox(self)
        box.setWindowTitle("有新版本")
        box.setText(f"发现新版本 v{r['latest_version']}（当前 v{APP_VERSION}）\n\n更新说明：\n{lines}\n\n"
                    "点「立即更新」在软件内下载安装包，下完会弹出安装向导，"
                    "你手动点下一步安装；安装前会自动清理旧版程序文件，卡密和素材保留。")
        btn_now = box.addButton("立即更新", QMessageBox.AcceptRole)
        btn_later = None if r.get("force") else box.addButton("稍后再说", QMessageBox.RejectRole)
        box.setDefaultButton(btn_now)
        box.exec()
        if box.clickedButton() is btn_now:
            if r.get("download_urls") or r.get("download_url") or r.get("parts"):
                UpdateDownloadDialog(self, r.get("download_urls") or r.get("download_url"),
                                     r["latest_version"], parts=r.get("parts"),
                                     sha256=r.get("sha256", ""),
                                     total_size=r.get("total_size", 0)).exec()
            else:
                QMessageBox.warning(self, "更新失败",
                                    f"发现新版本 v{r['latest_version']}，但更新清单里没有下载地址，"
                                    "没法自动更新。请联系作者，或等清单修复后再检查。")
            if r.get("force"):
                QApplication.quit()  # 强制更新：更新流程结束（含取消）后本版退出
        elif r.get("force"):
            QApplication.quit()  # 强制更新关弹窗等于退出
    def build(self):
        root = GlassWidget(); self.setCentralWidget(root)
        root_lay = QVBoxLayout(root); root_lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget(); root_lay.addWidget(self.stack)
        self.login_page = LoginPage(self); self.stack.addWidget(self.login_page)  # 0 页：卡密登录
        self.home_page = HomePage(self); self.stack.addWidget(self.home_page)  # 1 页：图三选择页（登录后第一呈现）
        self.theme_page = ThemePage(self); self.stack.addWidget(self.theme_page)  # 2 页：图一挑样子
        self.main_page = QWidget(); self.stack.addWidget(self.main_page)  # 3 页：原工作台
        lay = QVBoxLayout(self.main_page); lay.setContentsMargins(18, 12, 18, 14); lay.setSpacing(10)
        self.stack.setCurrentIndex(0)
        top = QHBoxLayout(); top.setSpacing(GLASS_GAP)
        # 吉祥物头像：圆形裁切 + 呼吸浮动动画（只动位置，不卡界面）
        mascot_box = QWidget(); mascot_box.setFixedSize(64, 64)
        self.mascot = QLabel(mascot_box); self.mascot.setFixedSize(56, 56)
        _pm = round_pixmap(56)
        if not _pm.isNull(): self.mascot.setPixmap(_pm)
        self.mascot.move(4, 2)
        self._mascot_anim = QPropertyAnimation(self.mascot, b"pos", self)
        self._mascot_anim.setDuration(1600)
        self._mascot_anim.setStartValue(QPoint(4, 1)); self._mascot_anim.setEndValue(QPoint(4, 7))
        self._mascot_anim.setEasingCurve(QEasingCurve.InOutSine)
        self._mascot_anim.setLoopCount(-1)
        self._mascot_anim.setDirection(QPropertyAnimation.Forward)
        # 往返浮动：到顶后反向
        self._mascot_anim.finished.connect(lambda: None)
        def _flip():
            d = self._mascot_anim.direction()
            self._mascot_anim.setDirection(QPropertyAnimation.Backward if d == QPropertyAnimation.Forward else QPropertyAnimation.Forward)
            self._mascot_anim.start()
        # 用状态变化实现 ping-pong（LoopCount=-1 时 finished 不触发，改用定时翻转）
        self._mascot_anim.setLoopCount(1)
        self._mascot_anim.finished.connect(_flip)
        self._mascot_anim.start()
        top.addWidget(mascot_box)
        home_btn = QPushButton("← 首页"); style_glass_button(home_btn, "clear", "md"); home_btn.clicked.connect(self.show_home); top.addWidget(home_btn)
        # 顶部标题文字已删（标题栏已有软件名+卡密到期），只留头像
        top.addStretch()
        self.update_btn = QPushButton("检查更新"); style_glass_button(self.update_btn, "clear", "md")
        self.update_btn.clicked.connect(lambda: self.check_update(manual=True))
        top.addWidget(self.update_btn)
        self.tutorial_btn = QPushButton("新手教学"); style_glass_button(self.tutorial_btn, "clear", "md")
        self.tutorial_btn.clicked.connect(lambda: self.start_tutorial(force=True))
        top.addWidget(self.tutorial_btn)
        self.simple_btn = QPushButton("简单"); self.simple_btn.setCheckable(True)
        self.simple_btn.setToolTip("简单模式：只显示常用功能，上手快、处理快，适合日常批量混剪")
        self.full_btn = QPushButton("完整"); self.full_btn.setCheckable(True)
        self.full_btn.setToolTip("完整模式：全部专业剪辑工具都打开，功能多、参数多，处理耗时比较长，适合精细剪辑")
        for b, m in [(self.simple_btn, "simple"), (self.full_btn, "full")]:
            b.setObjectName("catBtn"); style_glass_button(b, "clear", "md")
            b.clicked.connect(lambda _, mode=m: self.apply_ui_mode(mode))
            top.addWidget(b)
        self.mode_note = QLabel(); self.mode_note.setWordWrap(True)
        self.mode_note.setMaximumWidth(380)
        top.addWidget(self.mode_note)
        self.settings_btn = QPushButton("设定"); style_glass_button(self.settings_btn, "clear", "md")
        self.settings_btn.clicked.connect(lambda: SettingsDialog(self).exec())
        top.addWidget(self.settings_btn)
        lay.addLayout(top)
        tabs = QHBoxLayout(); tabs.setSpacing(GLASS_GAP)
        self.cat_btns = []
        for name, cat in CATS:
            b = QPushButton(name); b.setCheckable(True); b.setObjectName("catBtn")
            b.clicked.connect(lambda _, c=cat: self.set_cat(c))
            tabs.addWidget(b); self.cat_btns.append((cat, b))
        tabs.addStretch(); lay.addLayout(tabs)
        self.card_box = QWidget(); self.card_grid = QGridLayout(self.card_box)
        self.card_grid.setSpacing(GLASS_GAP); self.card_grid.setContentsMargins(4, 4, 4, 4)
        for _col in range(4): self.card_grid.setColumnStretch(_col, 1)
        self.card_box.setMinimumWidth(4 * 176 + 3 * GLASS_GAP + 8)  # 窄窗横向滚动，卡片不被压扁重叠
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setWidget(self.card_box); sc.setMaximumHeight(264)
        sc.setAlignment(Qt.AlignHCenter); self.card_box.setMaximumWidth(1180)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.card_scroll = sc
        sc.viewport().setAutoFillBackground(False); sc.viewport().setStyleSheet("background: transparent;")
        lay.addWidget(sc)
        self.set_cat("all")
        mid = QHBoxLayout(); mid.setSpacing(GLASS_GAP)
        left = QVBoxLayout()
        row = QHBoxLayout(); row.setSpacing(GLASS_GAP)
        self.folder_edit = QLineEdit(); style_glass_input(self.folder_edit); self.folder_edit.setPlaceholderText("选好的素材文件夹会显示在这里")
        pick = QPushButton("选择文件夹导入"); style_glass_button(pick, "clear", "lg"); pick.clicked.connect(self.pick_folder); self.pick_btn = pick
        row.addWidget(self.folder_edit); row.addWidget(pick); row.addStretch(); left.addLayout(row)
        self.listw = QListWidget(); self.listw.setSelectionMode(QListWidget.ExtendedSelection)
        self.listw.setMaximumWidth(760); left.addWidget(self.listw)
        brow = QHBoxLayout(); brow.setSpacing(GLASS_GAP)
        delb = QPushButton("删除选中"); style_glass_button(delb, "clear", "md"); delb.clicked.connect(self.delete_selected); self.del_btn = delb
        clearb = QPushButton("清空列表"); style_glass_button(clearb, "clear", "md"); clearb.clicked.connect(self.clear_items); self.clear_btn = clearb
        brow.addWidget(delb); brow.addWidget(clearb); brow.addStretch(); left.addLayout(brow)
        mid.addLayout(left, 1); mid.addStretch()
        right = QScrollArea(); right.setWidgetResizable(True); right.setFixedWidth(404)
        right.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        right.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        right.viewport().setAutoFillBackground(False); right.viewport().setStyleSheet("background: transparent;")
        self.right_panel = right
        panel = QWidget(); panel.setFixedWidth(392)
        form = QFormLayout(panel); form.setSpacing(GLASS_GAP)
        form.setContentsMargins(6, 6, 6, 6)
        form.setFieldGrowthPolicy(QFormLayout.FieldsStayAtSizeHint)  # 字段按内容宽，不拉整行
        self.mode_combo = GlassComboBox()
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
        self.smart_dur = QCheckBox("逻辑混剪（整句选取，按话术顺序拼满）"); self.smart_dur.setChecked(True)
        form.addRow("片段选取", self.smart_dur)
        self.add_dirs = {}
        for key, label in [("intro", "加片头"), ("outro", "加片尾"), ("music", "加背景音乐"), ("audio", "替换音频")]:
            c = QCheckBox(label); c.setMinimumWidth(104)
            e = QLineEdit(); e.setPlaceholderText("选择目录"); e.setFixedWidth(150); style_glass_input(e)
            b = QPushButton("选择目录"); b.setMinimumWidth(84); style_glass_button(b, "clear", "lg")
            b.clicked.connect(lambda _, ed=e: self.pick_dir(ed))
            r = QHBoxLayout(); r.setSpacing(GLASS_GAP); r.addWidget(c); r.addWidget(e); r.addWidget(b); r.addStretch()
            form.addRow("", r); self.add_dirs[key] = (c, e)
        self.bgvol = QDoubleSpinBox(); self.bgvol.setRange(0, 2); self.bgvol.setSingleStep(0.1); self.bgvol.setValue(0.3)
        form.addRow("背景音量", self.bgvol)
        self.ratio = GlassComboBox(); self.ratio.addItems(["9:16", "16:9", "1:1", "4:3", "3:4", "原比例"])
        form.addRow("画面比例", self.ratio)
        self.quality = GlassComboBox()
        for label, val in [("高清", "high"), ("标准", "medium"), ("小文件", "small")]: self.quality.addItem(label, val)
        form.addRow("清晰度", self.quality)
        self.duration_mode = GlassComboBox()
        for label, val in [("随机抽取", "random"), ("百分比抽取", "percent"), ("智能选段", "smart")]: self.duration_mode.addItem(label, val)
        form.addRow("时长抽取", self.duration_mode)
        self.transition = GlassComboBox()
        self.transition.addItem("无转场", "none")
        for label, val in core.TRANSITIONS.items(): self.transition.addItem(label, val)
        form.addRow("转场", self.transition)
        self.flip = GlassComboBox()
        for label, val in [("不翻转", "none"), ("左右翻转", "flip"), ("随机翻转", "random"), ("间隔翻转", "interval")]: self.flip.addItem(label, val)
        form.addRow("左右翻转", self.flip)
        self.color = GlassComboBox()
        for label, val in [("原色", "none"), ("鲜艳", "vivid"), ("暖色", "warm"), ("冷色", "cool"), ("柔和", "soft"), ("黑白", "bw")]: self.color.addItem(label, val)
        form.addRow("调色", self.color)
        self.checks = {}
        for key, label, default in [("unordered", "无序混剪", False), ("smart_dedupe", "智能去重", True),
            ("hook_first", "钩子优先", True), ("quality_gate", "质量门槛", True), ("vary_outputs", "每条差异化", False),
            ("skip_silence", "跳过静音段", True), ("scene_snap", "镜头切点对齐", True),
            ("beat_sync", "节拍卡点", False), ("loudnorm", "响度统一", True), ("no_repeat", "素材不重复", True),
            ("auto_subtitle", "自动字幕（识别后烧录）", False)]:
            c = QCheckBox(label); c.setChecked(default); self.checks[key] = c; form.addRow("", c)
        self.outdir = QLineEdit(); ob = QPushButton("选择"); ob.clicked.connect(self.pick_outdir)
        r = QHBoxLayout(); r.addWidget(self.outdir); r.addWidget(ob); form.addRow("保存目录", r)
        self.image_path = QLineEdit(); ib = QPushButton("选择"); ib.clicked.connect(lambda: self.pick_file(self.image_path))
        r = QHBoxLayout(); r.addWidget(self.image_path); r.addWidget(ib); form.addRow("图片/音频文件", r)
        self.srt_path = QLineEdit(); sb = QPushButton("选择"); sb.clicked.connect(lambda: self.pick_file(self.srt_path))
        r = QHBoxLayout(); r.addWidget(self.srt_path); r.addWidget(sb); form.addRow("字幕文件", r)
        self.subtitle = QLineEdit(); form.addRow("字幕文字", self.subtitle)
        # PySide6 findChildren 只接受单个类型，传 tuple 会直接崩；逐个类型查并去重
        _input_widgets = {}
        for _t in (QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox):
            for _w in panel.findChildren(_t):
                _input_widgets[id(_w)] = _w
        for _w in _input_widgets.values():
            style_glass_input(_w)
        for _w in panel.findChildren(QPushButton):
            style_glass_button(_w, "clear", "lg")
        for _w in (self.total_min, self.total_max, self.dur_min, self.dur_max):
            _w.setMaximumWidth(118)
        for _w in (self.output_count, self.bgvol):
            _w.setMaximumWidth(160)
        for _w in (self.outdir, self.image_path, self.srt_path):
            _w.setMaximumWidth(228)  # 路径框+选择按钮一行放得下，不横滚
        cap_input_widths(panel)
        right.setWidget(panel); mid.addWidget(right)
        for _t in (QSpinBox, QDoubleSpinBox, QComboBox):
            for _w in panel.findChildren(_t):
                _w.setFocusPolicy(Qt.StrongFocus); _w.installEventFilter(self)
        lay.addLayout(mid)
        status_row = QHBoxLayout(); status_row.setSpacing(GLASS_GAP)
        self.status_dot = QLabel("●"); self.status_dot.setObjectName("statusDot")
        _fx = QGraphicsOpacityEffect(self.status_dot); self.status_dot.setGraphicsEffect(_fx)
        self._dot_anim = QPropertyAnimation(_fx, b"opacity", self)
        self._dot_anim.setDuration(900); self._dot_anim.setStartValue(1.0); self._dot_anim.setEndValue(0.25)
        self._dot_anim.setEasingCurve(QEasingCurve.InOutSine)
        def _dot_flip():
            d = self._dot_anim.direction()
            self._dot_anim.setDirection(QPropertyAnimation.Backward if d == QPropertyAnimation.Forward else QPropertyAnimation.Forward)
            self._dot_anim.start()
        self._dot_anim.finished.connect(_dot_flip); self._dot_anim.start()
        status_row.addWidget(self.status_dot)
        self.status_label = QLabel("就绪"); self.status_label.setObjectName("statusLabel")
        status_row.addWidget(self.status_label); status_row.addStretch()
        lay.addLayout(status_row)
        self.progress = QProgressBar(); self.progress.setRange(0, 0); self.progress.setVisible(False); lay.addWidget(self.progress)
        bottom = QHBoxLayout(); bottom.setSpacing(GLASS_GAP)
        self.logw = QTextEdit(); self.logw.setReadOnly(True); self.logw.setMinimumHeight(84); self.logw.setMaximumHeight(120); self.logw.setMaximumWidth(760)
        bottom.addWidget(self.logw, 2)
        go = ActionButton("开始工作")  # 每屏一个主操作：tinted 蓝胶囊 xl64 + 水滴箭头
        go.clicked.connect(self.start_export); self.go_btn = go
        stopb = QPushButton("停止工作"); stopb.setObjectName("stopBtn"); style_glass_button(stopb, "clear", "lg")
        unbindb = QPushButton("设备解绑"); style_glass_button(unbindb, "clear", "md"); unbindb.clicked.connect(self.device_unbind); self.unbind_btn = unbindb
        # 卡密到期只在标题栏显示，主界面右下不再重复放到期标签
        stopb.setEnabled(False); stopb.clicked.connect(self.stop_work); self.stop_btn = stopb
        self.renew_btn = QPushButton("立即续费 / 输入新卡密"); self.renew_btn.setObjectName("loginBtn"); style_glass_button(self.renew_btn, "tinted", "lg")
        self.renew_btn.clicked.connect(self._renew_from_main); self.renew_btn.setVisible(False)
        vb = QVBoxLayout(); vb.setSpacing(10); vb.addWidget(go, 0, Qt.AlignHCenter); vb.addWidget(stopb, 0, Qt.AlignHCenter); vb.addWidget(unbindb, 0, Qt.AlignHCenter); vb.addWidget(self.renew_btn, 0, Qt.AlignHCenter)
        ob2 = QPushButton("打开输出文件夹"); style_glass_button(ob2, "clear", "md")
        ob2.clicked.connect(self.open_out); self.open_out_btn = ob2; vb.addWidget(ob2, 0, Qt.AlignHCenter)
        bottom.addLayout(vb)
        lay.addLayout(bottom)
        self.ui_mode = load_ui_mode()
        self.apply_ui_mode(self.ui_mode)
        # 主窗口快捷键注册表：动作固定，按 SHORTCUT_PRESETS 绑定按键，设定页切换立刻生效
        self._shortcuts = {}
        self._shortcut_actions = {
            "import": self.pick_folder,
            "timeline": lambda: None if self._lic_guard() else TimelineDialog(self).exec(),
            "export": self.start_export,
            "stop": self.stop_work,
        }
        for _i, (_n, _c) in enumerate(CATS[:7]):
            self._shortcut_actions[f"cat{_i+1}"] = (lambda c=_c: self.set_cat(c))
        self.apply_shortcut_preset(load_prefs().get("shortcut_preset", "editkin"))
        cap_input_widths(root)  # 全窗下拉/输入封顶，不拉整行
    def apply_shortcut_preset(self, key):
        """按预设重绑主窗口快捷键（Cmd 在 Windows 上绑 Ctrl）；已注册的只换按键不重复连接。"""
        if key not in SHORTCUT_PRESETS:
            key = "editkin"
        mapping = SHORTCUT_PRESETS[key][1]
        if not hasattr(self, "_shortcuts"):
            self._shortcuts = {}
        for action, seq in mapping.items():
            fn = getattr(self, "_shortcut_actions", {}).get(action)
            if fn is None:
                continue
            seq = str(seq).replace("Cmd+", "Ctrl+").replace("Meta+", "Ctrl+")
            sc = self._shortcuts.get(action)
            if sc is None:
                sc = QShortcut(QKeySequence(seq), self); self._shortcuts[action] = sc
                sc.activated.connect(fn)
            else:
                sc.setKey(QKeySequence(seq))
            sc.setEnabled(True)
        for action, sc in self._shortcuts.items():
            if action not in mapping:
                sc.setEnabled(False)  # 预设里没有的旧动作禁用，不留残留绑定
        self._shortcut_preset = key
    # ---------------- 登录页 / 主界面切换 ----------------
    def show_login(self, msg=""):
        self._lic_verified = False
        if msg:
            self._lic_lock_reason = msg
        if hasattr(self, "stack"):
            self.stack.setCurrentIndex(0)
        if hasattr(self, "login_page"):
            self.login_page.refresh_saved()
            if msg:
                self.login_page.set_message(msg)
    def show_main(self):
        self._lic_verified = True
        if hasattr(self, "stack"):
            self.stack.setCurrentIndex(1)  # 登录后第一呈现是图三选择页，不是旧工作台
        self._set_lic_locked(False)
        self._refresh_lic_label()  # 若刚好到期会立刻锁回登录页，下面回调就不再触发
        if hasattr(self, "home_page"):
            self.home_page.refresh()
        if (self._lic_verified and self.stack.currentIndex() == 1
                and not self._entered_main and self._enter_callback is not None):
            self._entered_main = True
            self._enter_callback()
    def show_home(self):
        if self._lic_guard(): return
        self.stack.setCurrentIndex(1); self.home_page.refresh()
    def show_theme(self):
        if self._lic_guard(): return
        self.stack.setCurrentIndex(2); self.theme_page.refresh()
    def show_workbench(self):
        if self._lic_guard(): return
        self.stack.setCurrentIndex(3)
    def set_home_ratio(self, ratio):
        self.home_ratio = ratio
        idx = self.ratio.findText(ratio)
        if idx >= 0: self.ratio.setCurrentIndex(idx)
        self.home_page.refresh()
    def set_home_theme(self, name):
        self.home_theme = name; self.theme_page.refresh()
    def set_home_template(self, use_template):
        self.home_template = bool(use_template); self.theme_page.refresh()
    def import_paths(self, paths):
        """拖拽/选择导入：文件夹走原扫描，文件逐个探测时长后加入素材列表。"""
        if self._lic_guard(): return
        folders = [p for p in paths if os.path.isdir(p)]
        files = [p for p in paths if os.path.isfile(p)]
        if folders and not files:
            self.folder_edit.setText(folders[0]); self.log("正在导入素材…")
            self.worker = Worker("scan", folders[0], "导入")
            self.worker.done.connect(self.scan_done); self.worker.failed.connect(self.failed)
            self.worker.start(); return
        exts = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".jpg", ".jpeg", ".png", ".webp"}
        files = [p for p in files if Path(p).suffix.lower() in exts]
        if not files:
            QMessageBox.warning(self, "提示", "拖进来的不是影片或图片文件"); return
        files.sort(key=lambda p: os.path.getmtime(p))  # 照拍摄/修改时间排好
        def _probe_all():
            out = []
            for p in files:
                try: out.append(core.probe(p))
                except Exception: out.append({"path": p, "name": os.path.basename(p), "duration": 5.0})
            return out
        worker = _FnWorker(_probe_all); self._import_worker = worker
        worker.done.connect(self.scan_done)
        worker.failed.connect(lambda e: QMessageBox.warning(self, "导入失败", str(e)))
        worker.start()
    def _ensure_items_then(self, fn):
        if self.items:
            fn(); return
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择影片（可多选）", "",
            "影片和图片 (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.jpg *.jpeg *.png *.webp);;所有文件 (*)")
        if not files:
            folder = QFileDialog.getExistingDirectory(self, "或选择素材文件夹")
            if folder: files = [folder]
        if files:
            self._after_import = fn; self.import_paths(files)
    def home_auto_edit(self):
        if self._lic_guard(): return
        self._ensure_items_then(self.show_theme)
    def home_long_to_short(self):
        if self._lic_guard(): return
        self.set_home_ratio("9:16")
        def _go():
            self.show_workbench(); self.set_func("op", "auto_highlight", "长视频切片")
        self._ensure_items_then(_go)
    def home_cover(self):
        if self._lic_guard(): return
        def _go():
            self.show_workbench(); self.set_func("op", "cover_make", "封面制作")
        self._ensure_items_then(_go)
    def home_start_theme_edit(self):
        if self._lic_guard(): return
        def _go():
            row = next((x for x in THEMES if x[0] == self.home_theme), THEMES[0])
            self.set_home_ratio(self.home_ratio)
            lo, hi = self.theme_page.length.currentData()
            self.total_min.setValue(lo); self.total_max.setValue(hi)
            opening = self.theme_page.opening.text().strip()
            if opening: self.subtitle.setText(opening)
            if self.home_template:
                ci = self.color.findData(row[3])
                if ci >= 0: self.color.setCurrentIndex(ci)
                ti = self.transition.findData(row[4])
                if ti >= 0: self.transition.setCurrentIndex(ti)
            else:
                ci = self.color.findData("none")
                if ci >= 0: self.color.setCurrentIndex(ci)
                ti = self.transition.findData("none")
                if ti >= 0: self.transition.setCurrentIndex(ti)
            self.kind, self.value, self.opname = "mode", "batch_mix", f"{row[0]}自动剪辑"
            self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData("batch_mix")))
            self.show_workbench()
            self.log(f"按「{row[0]}」样子开剪（{self.home_ratio}，{lo}-{hi}秒）")
            self.start_export()
        self._ensure_items_then(_go)
    def on_login_success(self, info=None):
        self._lic_warned.clear()
        self.show_main()
    def begin_license_check(self, callback=None):
        """启动停登录页，后台验证本机卡：有效进主界面并回调（模型/教学/更新检查），无效/到期留登录页显示原因。"""
        if callback is not None:
            self._enter_callback = callback
        self.show_login("正在验证本机卡密，请稍候…")
        if self._login_check_worker is not None and self._login_check_worker.isRunning():
            return
        self.login_page.set_busy(True)
        worker = _FnWorker(check_license_status); self._login_check_worker = worker
        worker.done.connect(self._on_begin_license_check)
        worker.failed.connect(lambda e: self._on_begin_license_check((False, f"卡密验证失败：{e}，请重试或重新输入卡密登录。", {})))
        worker.start()
    def _on_begin_license_check(self, result):
        self.login_page.set_busy(False)
        ok, msg, _info = result if isinstance(result, tuple) and len(result) == 3 else (False, str(result), {})
        if ok:
            self.show_main()
            if msg:  # 离线宽限等提示进主界面后留在状态栏/日志，不弹窗打扰
                self.status_label.setText(msg); self.log(msg)
        else:
            self._set_lic_locked(True, msg or "卡密验证未通过，请输入卡密登录。", prompt=False)
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and isinstance(obj, (QSpinBox, QDoubleSpinBox, QComboBox)) and not obj.hasFocus():
            event.ignore(); return True
        return super().eventFilter(obj, event)
    def set_cat(self, cat):
        if getattr(self, "_lic_locked", False):
            self._lic_guard(); return
        for c, b in self.cat_btns: b.setChecked(c == cat)
        while self.card_grid.count():
            w = self.card_grid.takeAt(0).widget()
            if w: w.deleteLater()
        if getattr(self, "ui_mode", "full") == "simple":
            cards = sorted([x for x in CARDS if x[0] in SIMPLE_CARDS], key=lambda x: SIMPLE_CARDS.index(x[0]))
        else:
            cards = [x for x in CARDS if cat == "all" or x[4] == cat]
        self.card_btns = {}
        for i, (name, desc, kind, value, _c) in enumerate(cards):
            b = QPushButton(f"{name}\n{desc}")
            self.card_btns[name] = b
            b.setObjectName("cardBtn")
            b.setMinimumSize(176, 68)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _, k=kind, v=value, n=name: self.set_func(k, v, n))
            self.card_grid.addWidget(b, i // 4, i % 4)
    def set_func(self, kind, value, name):
        if self._lic_guard(): return
        self.func = name
        mix_cards = {"简易混剪": {}, "无序混剪与合成": {"front_n": 0}, "有序混剪与合成": {"tm_all": True, "front_n": 99}}
        if name == "替换插入混剪":
            ReplaceInsertDialog(self).exec(); return
        if kind == "dialog":
            {"timeline": TimelineDialog, "caption_editor": CaptionEditorDialog,
             "transcript": TranscriptDialog, "mediabin": MediaBinDialog,
             "shortcuts": ShortcutsDialog}[value](self).exec(); return
        if name in mix_cards:
            SimpleMixDialog(self, title=name, preset=mix_cards[name]).exec(); return
        ModuleDialog(self, name, kind, value).exec()

    def apply_ui_mode(self, mode):
        if getattr(self, "_lic_locked", False) and hasattr(self, "simple_btn"):
            self._lic_guard(); return
        self.ui_mode = mode; save_ui_mode(mode)
        self.simple_btn.setChecked(mode == "simple")
        self.full_btn.setChecked(mode == "full")
        if hasattr(self, "mode_note"):
            self.mode_note.setText(
                "简单模式：只显示常用功能，上手快、处理快" if mode == "simple" else
                "完整模式：专业剪辑工具全开，功能多、参数多，处理耗时比较长")
        if hasattr(self, "home_page"): self.home_page.refresh()
        if hasattr(self, "theme_page"): self.theme_page.refresh()
        simple = mode == "simple"
        self.right_panel.setVisible(not simple)
        for _cat, b in self.cat_btns:
            b.setVisible(not simple)
        self.set_cat("all")
    def start_tutorial(self, force=False):
        if self._lic_guard(): return
        if getattr(self, "_tutorial", None) is not None:
            return
        if not force and tutorial_done():
            return
        self.show_workbench()  # 教学高亮的是工作台控件，先切过去
        self._tutorial = TutorialOverlay(self)
        self._tutorial.finished.connect(lambda: setattr(self, "_tutorial", None))
        self._tutorial.show_step(0)
    def _lic_text(self):
        try:
            info = license_info_from_state(load_state())
            if info["permanent"]:
                return "卡密：永久有效"
            rem = info["remaining_seconds"]
            if rem is None:
                return "卡密到期：" + (_server_time_txt(info["expires"]) if info["expires"] else "未登录")
            if rem <= 0:
                return "卡密已到期，请续费"
            return f"卡密到期：{_server_time_txt(info['expires'])}（剩{format_remaining(rem)}）"
        except Exception as e:
            _log_swallowed("lic_text", e)
            return "卡密到期：读取失败"
    # ---------------- 卡密到期锁定 ----------------
    def _lic_expired_now(self):
        info = license_info_from_state(load_state())
        if info["permanent"]:
            return False
        rem = info["remaining_seconds"]
        return rem is not None and rem <= 0
    def _lic_guard(self):
        """未登录/已锁定时拦截功能入口并回登录页；返回 True 表示已拦截。"""
        if not getattr(self, "_lic_locked", False) and getattr(self, "_lic_verified", False):
            return False
        self._prompt_lic_locked()
        return True
    def _lockable_widgets(self):
        ws = [getattr(self, n, None) for n in (
            "tutorial_btn", "simple_btn", "full_btn", "settings_btn", "card_scroll",
            "folder_edit", "pick_btn", "listw", "del_btn", "clear_btn", "right_panel",
            "go_btn", "stop_btn", "unbind_btn", "open_out_btn")]
        ws += [b for _c, b in getattr(self, "cat_btns", [])]
        ws += list(getattr(self, "card_btns", {}).values())
        ws += [getattr(self, "home_page", None), getattr(self, "theme_page", None)]
        return [w for w in ws if w is not None]
    def _set_lic_locked(self, locked, reason="", prompt=True):
        was = getattr(self, "_lic_locked", False)
        self._lic_locked = locked
        if locked and reason:
            self._lic_lock_reason = reason
        if not locked:
            self._lic_lock_reason = ""
        for w in self._lockable_widgets():
            w.setEnabled(not locked)
        if not locked:
            # 解锁后恢复工作按钮的真实状态
            running = getattr(self, "worker", None) is not None and self.worker.isRunning()
            self.go_btn.setEnabled(not running)
            self.go_btn.setText("工作中…" if running else "开始工作")
            self.stop_btn.setEnabled(running)
        # 只保留：续费/输入新卡密、检查更新、退出（关窗口）
        if hasattr(self, "renew_btn"):
            self.renew_btn.setVisible(locked)
        if hasattr(self, "update_btn"):
            self.update_btn.setEnabled(True)
        if locked:
            if getattr(self, "worker", None) is not None and self.worker.isRunning():
                self.worker.request_stop()
            # 关掉已打开的功能弹窗，续费/更新弹窗保留
            if getattr(self, "_tutorial", None) is not None:
                self._tutorial.close(); self._tutorial = None
            for w in QApplication.topLevelWidgets():
                if isinstance(w, QDialog) and w.isVisible() and type(w).__name__ not in (
                        "RenewDialog", "UpdateDownloadDialog"):
                    w.reject()
            if hasattr(self, "status_label"):
                self.status_label.setText(reason or self._lic_lock_reason or "请先登录卡密")
            # 锁定一律回登录页显示原因，不再弹独立登录窗（prompt 参数保留兼容，行为已统一）
            self.show_login(reason or self._lic_lock_reason)
    def _prompt_lic_locked(self):
        if self._lic_prompting:
            return
        self._lic_prompting = True
        try:
            self.show_login(self._lic_lock_reason or "请先登录卡密后再使用。")
        finally:
            self._lic_prompting = False
    def _renew_from_main(self):
        self.show_login("请输入续费的新卡密激活。")
    def _refresh_lic_label(self):
        try:
            info = license_info_from_state(load_state())
            # 标题栏同步卡密到期提醒（每分钟随本函数刷新）；未激活只显示软件名
            base = f"AI可视化批量剪辑 v{APP_VERSION}"
            rem = info["remaining_seconds"]
            if info["permanent"]:
                title = f"{base} · 卡密：永久有效"
            elif info["expires"] and rem is not None and rem > 0:
                title = f"{base} · 卡密到期：{_server_time_txt(info['expires'])}（剩{format_remaining(rem)}）"
            elif info["expires"] and rem is not None:
                title = f"{base} · 卡密已到期，请续费"
            elif info["expires"]:
                title = f"{base} · 卡密到期：{_server_time_txt(info['expires'])}"
            else:
                title = base
            if self.windowTitle() != title:
                self.setWindowTitle(title)
            level = expiry_level(info["remaining_seconds"], info["permanent"])
            if level == "expired":
                # 已在登录页锁着就不每分钟重复刷消息区，免得盖掉用户正在看的提示
                if not self._lic_locked or self.stack.currentIndex() != 0:
                    self._set_lic_locked(True, "卡密已到期，软件功能已锁定。")
            elif self._lic_locked and self._lic_verified and not self._lic_expired_now():
                self._set_lic_locked(False)  # 未验证通过（还停登录页）时不凭本地状态自动解锁
        except Exception as e:
            # 每分钟跑一次：只记第一次，避免 crash.log 被刷爆；锁定状态保持原样
            if not getattr(self, "_lic_tick_err_logged", False):
                self._lic_tick_err_logged = True
                _log_swallowed("lic_tick", e)
    def _lic_periodic_check(self):
        if not lic_file().exists():
            return  # 本机没登录卡密（停在登录页）不周期校验，免得刷掉登录页提示
        if getattr(self, "_lic_worker", None) is not None and self._lic_worker.isRunning():
            return
        self._lic_worker = _LicenseCheckWorker()
        self._lic_worker.result.connect(self._on_lic_periodic_result)
        self._lic_worker.start()
    def _on_lic_periodic_result(self, ok, info):
        if ok:
            _save_license_state(info)
            self._refresh_lic_label()
            li = license_info_from_state(load_state())
            level = expiry_level(li["remaining_seconds"], li["permanent"])
            if level == "expired":
                self._set_lic_locked(True, "卡密已到期，软件功能已锁定。")
                return
            if self._lic_locked:
                self.show_main()  # 服务器校验通过：解锁并回主界面
            if level in ("warn3", "day", "hour") and level not in self._lic_warned:
                self._lic_warned.add(level)
                ExpiryWarnDialog(self, level, li).exec()
                self._refresh_lic_label()
            return
        err = str(info.get("error") or info) if isinstance(info, dict) else str(info)
        if "过期" in err or "到期" in err or "禁用" in err:
            self._refresh_lic_label()
            self._set_lic_locked(True, "卡密已到期或已被禁用，软件功能已锁定。")
            return
        # 网络失败：离线宽限（7天）内可用，宽限过锁定；永久卡不受影响
        st = load_state()
        li = license_info_from_state(st)
        if not li["permanent"] and time.time() - float(st.get("last_check") or 0) > 7 * 86400:
            self._set_lic_locked(True, "离线宽限已过，无法验证卡密，软件功能已锁定。请联网后输入新卡密或重新验证。")
        # 宽限内不打扰，下一周期再查
    def device_unbind(self):
        if self._lic_guard(): return
        f = lic_file(); key = f.read_text(encoding="utf-8").strip() if f.exists() else ""
        if not key:
            QMessageBox.information(self, "信息", "本机没有已登录的卡密"); return
        if QMessageBox.question(self, "设备解绑", "解绑将扣除3600秒，解绑后可在新电脑重新输入同一卡密登录。确定解绑吗？") != QMessageBox.Yes: return
        self.unbind_btn.setEnabled(False)
        worker = _FnWorker(lambda: license_core.unbind_key(key)); self._unbind_worker = worker
        worker.done.connect(self._device_unbind_done)
        worker.failed.connect(lambda e: (self.unbind_btn.setEnabled(True),
                                         QMessageBox.information(self, "信息", str(e))))
        worker.start()
    def _device_unbind_done(self, result):
        ok, info = result if isinstance(result, tuple) and len(result) == 2 else (False, result)
        if not ok:
            self.unbind_btn.setEnabled(True)
            QMessageBox.information(self, "信息",
                                    str(info.get("error") or info) if isinstance(info, dict) else str(info))
            return
        for p in (lic_file(), state_file()):
            if p.exists(): p.unlink()
        self.login_page.key_edit.clear(); self.login_page._key_cleared = True
        msg = (f"已解绑（扣除3600秒，本月已解绑{info.get('unbind_count', 0) if isinstance(info, dict) else 0}次）"
               "\n可在新电脑重新输入同一卡密登录")
        self._set_lic_locked(True, msg, prompt=False)  # 解绑后回登录页，不关窗重开
        QMessageBox.information(self, "信息", msg)

    def log(self, t):
        self.logw.append(t)
        panel = getattr(self, "_progress_panel", None)
        if panel is not None and panel.isVisible():
            panel.on_log(t)

    def pick_folder(self):
        if self._lic_guard(): return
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
        if hasattr(self, "home_page"): self.home_page.refresh()
        if hasattr(self, "theme_page"): self.theme_page.refresh()
        _after = getattr(self, "_after_import", None); self._after_import = None
        if _after is not None and items: _after()
    def delete_selected(self):
        if self._lic_guard(): return
        rows = sorted({self.listw.row(i) for i in self.listw.selectedItems()}, reverse=True)
        if not rows: self.log("先点选要删除的视频"); return
        for r in rows:
            self.listw.takeItem(r)
            if 0 <= r < len(self.items): self.items.pop(r)
        self.log(f"已删除 {len(rows)} 条，还剩 {len(self.items)} 条素材")
    def clear_items(self):
        if self._lic_guard(): return
        self.items = []; self.listw.clear(); self.log("素材列表已清空")
    def pick_dir(self, edit):
        if self._lic_guard(): return
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if d: edit.setText(d)
    def pick_outdir(self):
        if self._lic_guard(): return
        d = QFileDialog.getExistingDirectory(self, "选择保存目录")
        if d: self.outdir.setText(d)
    def pick_file(self, edit):
        if self._lic_guard(): return
        f, _ = QFileDialog.getOpenFileName(self, "选择文件")
        if f: edit.setText(f)
    def open_out(self):
        if self._lic_guard(): return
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
        _prefs = load_prefs()
        o.update({"transition_seconds": _prefs["transition_seconds"], "photo_seconds": _prefs["photo_seconds"],
                  "delete_fill_gap": _prefs["delete_fill_gap"]})
        o.update({"erchuang": True, "fx_sticker": True, "fx_sfx": True, "fx_speed": True,
                  "fx_zoom": True, "fx_pip": True, "fx_subtitle": True})
        for k, c in self.checks.items(): o[k] = c.isChecked()
        for k, (c, e) in self.add_dirs.items(): o[k + "_on"] = c.isChecked(); o[k + "_dir"] = e.text().strip()
        o["bgvol"] = self.bgvol.value()
        if self.kind == "op": o["op"] = self.value
        return o
    def start_export(self):
        if self._lic_guard(): return
        if not self.items and self.value not in ("image_to_video", "text_video"):
            QMessageBox.warning(self, "提示", "先选择文件夹导入素材"); return
        payload = {"items": [{"path": x["path"], "segments": x.get("segments")} for x in self.items], "options": self.options()}
        core.clear_stop()
        self.go_btn.setEnabled(False); self.go_btn.setText("工作中…"); self.stop_btn.setEnabled(True)
        self.status_label.setText("正在准备素材和片段…"); self.progress.setVisible(True)
        self.log(f"开始导出：{self.opname}")
        self._progress_panel = ProgressPanel(self)
        self._progress_panel.show()
        QApplication.processEvents()
        self.worker = Worker("op" if self.kind == "op" else "export", payload, self.opname)
        self.worker.log.connect(self.log); self.worker.done.connect(self.export_done); self.worker.failed.connect(self.failed); self.worker.stopped.connect(self.export_stopped)
        self.worker.start()
    def stop_work(self):
        if getattr(self, "worker", None) and self.worker.isRunning():
            self.worker.request_stop(); self.stop_btn.setEnabled(False); self.log("正在停止…")
    def export_stopped(self):
        if self.sender() is not getattr(self, "worker", None): return
        self.go_btn.setEnabled(not self._lic_locked); self.go_btn.setText("开始工作"); self.stop_btn.setEnabled(False)
        self.status_label.setText("已停止"); self.progress.setVisible(False)
        if getattr(self, "_progress_panel", None) is not None:
            self._progress_panel.finish_msg("已停下来，剪到一半的不会保留")
        self.log("已停止工作")
    def export_done(self, files):
        self.go_btn.setEnabled(not self._lic_locked); self.go_btn.set_success("完成"); self.stop_btn.setEnabled(False)
        self.status_label.setText("导出完成"); self.progress.setVisible(False)
        if getattr(self, "_progress_panel", None) is not None:
            self._progress_panel.finish_ok(files)
        self.log(f"导出完成，共 {len(files)} 个文件")
    def failed(self, e):
        self.go_btn.setEnabled(not self._lic_locked); self.go_btn.set_error("没剪成"); self.stop_btn.setEnabled(False)
        self.status_label.setText("导出失败"); self.progress.setVisible(False)
        if getattr(self, "_progress_panel", None) is not None:
            self._progress_panel.finish_msg("这次没剪成，看看日志里写的原因")
        self.log(f"失败：{e}")


class ActivationDialog(GlassDialog):
    def __init__(self, initial_msg=""):
        super().__init__(); self.setWindowTitle("卡密登录"); self.resize(520, 420)
        lay = QVBoxLayout(self)
        banner = QLabel("批量自动剪辑\n高效视频剪辑"); banner.setAlignment(Qt.AlignCenter)
        banner.setObjectName("banner")
        lay.addWidget(banner)
        row = QHBoxLayout(); row.addWidget(QLabel("卡密："))
        self.key_edit = QLineEdit(); self.key_edit.setPlaceholderText("请输入卡密（显示为 ***）")
        self.key_edit.setEchoMode(QLineEdit.Password)  # 保密显示，粘贴照常
        row.addWidget(self.key_edit)
        self.eye_btn = QPushButton("👁"); self.eye_btn.setObjectName("eyeBtn")
        self.eye_btn.setCheckable(True); self.eye_btn.setToolTip("显示/隐藏卡密")
        self.eye_btn.toggled.connect(self._toggle_eye)
        row.addWidget(self.eye_btn)
        lay.addLayout(row)
        lay.addWidget(QLabel("输入卡密后自动绑定本机；换电脑需先在原电脑解绑。"))
        self.agree = QCheckBox("已阅读并同意"); self.agree.toggled.connect(lambda on: self.login_btn.setEnabled(on))
        link = QPushButton("【用户协议】"); link.setFlat(True); link.clicked.connect(self._agreement)
        r2 = QHBoxLayout(); r2.addWidget(self.agree); r2.addWidget(link); r2.addStretch(); lay.addLayout(r2)
        self.msg = QLabel(initial_msg); lay.addWidget(self.msg)
        r3 = QHBoxLayout()
        unbind = QPushButton("解绑"); unbind.clicked.connect(self._unbind)
        self.login_btn = QPushButton("登录"); self.login_btn.setEnabled(False); self.login_btn.clicked.connect(self._activate)
        self.login_btn.setObjectName("loginBtn")
        r3.addWidget(unbind); r3.addWidget(self.login_btn); lay.addLayout(r3)
    def _toggle_eye(self, show):
        self.key_edit.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)
        self.eye_btn.setText("🙈" if show else "👁")
    def _warn(self, err):
        title, body = license_error_advice(err)
        self.msg.setText(str(err))
        QMessageBox.warning(self, title, body)
    def _agreement(self):
        d = GlassDialog(self); d.setWindowTitle("用户协议"); d.resize(560, 420)
        v = QVBoxLayout(d); t = QTextEdit(); t.setReadOnly(True)
        t.setPlainText("用户协议（批量剪辑软件许可协议）\n\n一、许可授予\n每张卡密原则上对应一台指定计算机使用，超出授权范围使用需另行购买相应授权。分发本软件时应保持软件完整真实，并附带相关文档与本协议。\n\n二、著作权归属\n本软件的知识产权归版权人所有；软件可接入内容的相关权利归各自权利人所有。\n\n三、保证\n本软件按现状提供，版权人不对准确性、适用性等作全面保证，使用风险由用户自行承担。\n\n四、账户管理与限制\n注册信息应真实、准确、完整；账户安全由用户负责，第三方登录服务的使用风险亦由用户承担。\n\n五、用户信息规范\n用户不得发布违法、侵权或不良信息，不得发布他人隐私信息；对第三方信息应自行甄别并承担责任。用户应使用自有或已获授权的素材进行剪辑。\n\n六、违约处理\n违反法规、本协议或相关规则时，版权人可采取删除信息、限制功能、暂停或终止服务等措施，并可追究法律责任。\n\n七、知识产权\n用户不得侵害他人知识产权；上传信息即视为授权版权人使用，侵权内容经投诉核实后可被处理，多次侵权可能导致账户受限。\n\n八、免责声明\n不可抗力、第三方链接与内容、使用软件产生的风险等主要由用户自行承担；本协议条款可修订，继续使用视为接受修订。\n\n九、其他权利和限制\n禁止反向工程、反向编译和反向汇编；软件组件不可分割使用；违反协议可被终止许可；版权人可进行替换、修改和升级；争议协商不成时，由版权人所在地仲裁机构或法院解决，版权人保留最终解释权。\n\n十、卡密与解绑\n卡密有效期内可正常使用，到期需续费或重新购买。设备解绑每次扣除3600秒，每月最多解绑10次。")
        v.addWidget(t); b = QPushButton("同意并关闭"); b.clicked.connect(d.accept); v.addWidget(b); d.exec()
    def _unbind(self):
        f = lic_file(); key = self.key_edit.text().strip() or (f.read_text(encoding="utf-8").strip() if f.exists() else "")
        if not key:
            self._warn("先输入要解绑的卡密"); return
        ok, info = license_core.unbind_key(key)
        if not ok:
            self._warn(info.get("error") or info if isinstance(info, dict) else info); return
        if f.exists(): f.unlink()
        if state_file().exists(): state_file().unlink()
        self.key_edit.clear(); self.msg.setText(f"已解绑（扣除3600秒，本月已解绑{info.get('unbind_count', 0)}次），可在新电脑重新输入同一卡密登录")
    def _activate(self):
        key = self.key_edit.text().strip()
        if not key:
            self._warn("请输入卡密"); return
        ok, info = license_core.activate_key(key)
        if ok:
            lic_file().write_text(key, encoding="utf-8")
            _save_license_state(info)
            QMessageBox.information(self, "信息", license_success_text(info))
            self.accept()
        else:
            self._warn(info.get("error") or info if isinstance(info, dict) else info)

# ---------------- 卡密到期警告 ----------------
def expiry_level(remaining_seconds, permanent=False):
    """弹窗等级：permanent/ok/warn3(<=3天)/day(<=1天)/hour(<=1小时)/expired。"""
    if permanent:
        return "permanent"
    if remaining_seconds is None:
        return "ok"
    if remaining_seconds <= 0:
        return "expired"
    if remaining_seconds <= 3600:
        return "hour"
    if remaining_seconds <= 86400:
        return "day"
    if remaining_seconds <= 3 * 86400:
        return "warn3"
    return "ok"

def format_remaining(sec):
    sec = max(0, int(sec))
    if sec >= 86400:
        d, h = divmod(sec, 86400); return f"{d}天{h // 3600}小时" if h >= 3600 else f"{d}天"
    if sec >= 3600:
        h, m = divmod(sec, 3600); return f"{h}小时{m // 60}分钟" if m >= 60 else f"{h}小时"
    if sec >= 60:
        return f"{sec // 60}分钟"
    return f"{sec}秒"

TIER_LABELS_CN = {"trial15": "青铜·15分钟试用", "experience1h": "白银·1小时体验",
                  "hour": "白银·1小时体验", "day": "黄金·1天", "month": "铂金·1个月",
                  "quarter": "钻石·1季度", "year": "星耀·1年", "forever": "王者·永久", "custom": "自定义"}
TIER_DURATION_CN = {"trial15": "15分钟", "experience1h": "1小时", "hour": "1小时", "day": "1天",
                    "month": "1个月（30天）", "quarter": "1季度（90天）", "year": "1年（365天）", "forever": "永久"}
def tier_label_of(info):
    info = info or {}
    tier = str(info.get("tier") or "")
    label = str(info.get("tier_label") or "").strip()
    # 服务端旧版 tier_label 可能是旧名，本地段位名优先
    return TIER_LABELS_CN.get(tier) or (label if label and label != tier else tier)

def _server_time_txt(v):
    """服务器时间是 UTC 字符串（worker fmt 用 toISOString），转本地时间显示。"""
    if v in (None, "", "永久"):
        return str(v or "")
    try:
        from datetime import datetime, timezone
        if isinstance(v, (int, float)) or str(v).strip().replace(".", "", 1).isdigit():
            ts = float(v); ts = ts / 1000 if ts > 1e12 else ts
            return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
        txt = str(v).strip().replace("T", " ").replace("Z", "+00:00")
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OverflowError, OSError):
        return str(v)  # 时间格式认不出就原样显示，不编造

def _remaining_seconds_of(info):
    if info.get("permanent"):
        return None
    rem = info.get("remaining_seconds")
    try:
        if rem is not None:
            return max(0.0, float(rem))
    except (TypeError, ValueError):
        pass  # remaining 不是数字就改用 expires 推算
    exp = info.get("expires", "")
    if exp and exp != "永久":
        try:
            from datetime import datetime, timezone
            dt = datetime.fromisoformat(str(exp).strip().replace("T", " ").replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return max(0.0, dt.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    return None

def license_success_text(info):
    """按卡密实际情况拼登录成功文案：档位中文、剩余实时算、时间转本地。"""
    info = info or {}
    tier = str(info.get("tier") or "")
    label = tier_label_of(info)
    if tier == "custom" and info.get("duration_seconds"):
        label = f"自定义（{format_remaining(info['duration_seconds'])}）"
    permanent = bool(info.get("permanent")) or tier == "forever"
    rem = _remaining_seconds_of(info)
    if permanent:
        rem_txt, exp_txt = "永久有效", "永久有效"
    else:
        rem_txt = format_remaining(rem) if rem is not None else "以服务器为准"
        if rem is not None and rem <= 0:
            rem_txt = "已到期"
        exp_txt = _server_time_txt(info.get("expires", "")) or "—"
    lines = ["登录成功！"]
    if label:
        lines.append(f"卡密档位：{label}")
    dur_txt = TIER_DURATION_CN.get(tier) or (format_remaining(info["duration_seconds"]) if info.get("duration_seconds") else "")
    if dur_txt:
        lines.append(f"档位时长：{dur_txt}")
    lines.append(f"剩余时间：{rem_txt}")
    lines.append(f"卡密创建时间：{_server_time_txt(info.get('created', '')) or '—'}")
    lines.append(f"卡密激活时间：{_server_time_txt(info.get('activated', '')) or '未激活'}")
    lines.append(f"卡密过期时间：{exp_txt}")
    # 服务器只返回 unbind_count，没有解绑扣除/每月上限字段，不写死假数
    lines.append(f"已解绑次数：{info.get('unbind_count', 0)}")
    return "\n".join(lines)

def license_info_from_state(st):
    """统一卡密信息：优先服务端 tier/remaining_seconds/permanent，缺失用 expires 推算。"""
    st = st or {}
    permanent = bool(st.get("permanent"))
    expires = st.get("expires", "") or ""
    rem = st.get("remaining_seconds")
    if permanent:
        rem = None
    elif rem is not None:
        # remaining 是上次校验时的值，按流逝时间扣减
        try:
            rem = float(rem) - max(0.0, time.time() - float(st.get("last_check") or time.time()))
        except (TypeError, ValueError):
            rem = None  # 改用 expires 推算
    if rem is None and not permanent and expires:
        ts = _exp_ts(expires)
        rem = ts - time.time() if ts else None
    return {"tier": st.get("tier", "") or "", "tier_label": st.get("tier_label", "") or "",
            "duration_seconds": st.get("duration_seconds"), "permanent": permanent,
            "remaining_seconds": rem, "expires": expires}

def _save_license_state(info):
    info = info or {}
    st = {"expires": info.get("expires", ""), "machine": license_core.machine_code(),
          "last_check": time.time(), "tier": info.get("tier", ""),
          "tier_label": info.get("tier_label", ""), "duration_seconds": info.get("duration_seconds"),
          "permanent": bool(info.get("permanent"))}
    if info.get("remaining_seconds") is not None:
        st["remaining_seconds"] = info.get("remaining_seconds")
    save_state(st)
    return st

def _buy_contact():
    try:
        cfg = json.loads((Path(__file__).resolve().parent / "cloud_config.json").read_text(encoding="utf-8"))
        return str(cfg.get("buy_contact") or "").strip() if isinstance(cfg, dict) else ""
    except (OSError, ValueError):
        return ""

class _LicenseCheckWorker(QThread):
    result = Signal(bool, dict)
    def run(self):
        try:
            f = lic_file()
            if not f.exists():
                self.result.emit(False, {"error": "本机没有已登录的卡密"}); return
            ok, info = license_core.check_key(f.read_text(encoding="utf-8").strip())
            self.result.emit(bool(ok), info if isinstance(info, dict) else {"error": str(info)})
        except Exception as e:
            self.result.emit(False, {"error": str(e)})

class RenewDialog(GlassDialog):
    """续费说明：联系方式（配置 buy_contact）+ 输入新卡密入口。"""
    def __init__(self, parent=None):
        super().__init__(parent); self.setWindowTitle("续费"); self.resize(480, 300)
        lay = QVBoxLayout(self)
        title = QLabel("卡密续费"); title.setStyleSheet("font-size:22px;font-weight:bold;color:#0284C7")
        lay.addWidget(title)
        contact = _buy_contact()
        lay.addWidget(QLabel(f"购买续费卡密请联系：{contact}" if contact else "请联系卖家购买续费卡密。"))
        lay.addWidget(QLabel("买到新卡密后，点下面按钮输入新卡密激活，时长从激活时开始算。\n段位档位有 青铜·15分钟试用 / 白银·1小时体验 / 黄金·1天 / 铂金·1个月 / 钻石·1季度 / 星耀·1年 / 王者·永久，按需购买。"))
        lay.addStretch()
        row = QHBoxLayout()
        b_close = QPushButton("关闭"); b_close.clicked.connect(self.reject)
        b_new = QPushButton("输入新卡密"); b_new.setObjectName("loginBtn"); b_new.clicked.connect(self._new_key)
        row.addWidget(b_close); row.addWidget(b_new); lay.addLayout(row)
    def _new_key(self):
        w = self.parent()
        while w is not None and not hasattr(w, "show_login"):
            w = w.parent() if hasattr(w, "parent") else None
        if w is not None:
            w.show_login("请输入续费的新卡密激活。")
        self.accept()

class ExpiryWarnDialog(GlassDialog):
    """到期警告窗：剩余大字+到期时间+档位，知道了/立即续费。"""
    def __init__(self, parent, level, info):
        super().__init__(parent); self.setWindowTitle("卡密到期提醒"); self.resize(500, 340)
        lay = QVBoxLayout(self)
        rem = info.get("remaining_seconds")
        if level == "hour":
            head = "卡密即将到期！"
        elif level == "day":
            head = "卡密明天到期"
        else:
            head = "卡密快到期了"
        title = QLabel(head); title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:24px;font-weight:bold;color:#0284C7")
        lay.addWidget(title)
        big = QLabel(f"剩余 {format_remaining(rem)}" if rem is not None else "")
        big.setAlignment(Qt.AlignCenter); big.setStyleSheet("font-size:36px;font-weight:bold")
        lay.addWidget(big)
        lines = []
        label = tier_label_of(info)
        if label:
            lines.append(f"当前档位：{label}")
        dur_txt = TIER_DURATION_CN.get(str(info.get("tier") or "")) or ""
        if dur_txt:
            lines.append(f"档位时长：{dur_txt}")
        if info.get("expires"):
            lines.append(f"到期时间：{_server_time_txt(info['expires'])}")
        lines.append("到期后软件将不能使用，请提前续费，避免耽误剪辑。")
        body = QLabel("\n".join(lines)); body.setAlignment(Qt.AlignCenter)
        lay.addWidget(body); lay.addStretch()
        row = QHBoxLayout()
        b_ok = QPushButton("知道了"); b_ok.clicked.connect(self.accept)
        b_renew = QPushButton("立即续费"); b_renew.setObjectName("loginBtn"); b_renew.clicked.connect(self._renew)
        row.addWidget(b_ok); row.addWidget(b_renew); lay.addLayout(row)
    def _renew(self):
        RenewDialog(self).exec()
        self.accept()


def lic_file():
    return Path(__file__).resolve().parent / "license.txt"

def state_file():
    return Path(__file__).resolve().parent / "license_state.json"

def load_state():
    try:
        st = json.loads(state_file().read_text(encoding="utf-8"))
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}  # 没状态/状态坏了按未登录处理，登录流程会明确报错

def save_state(st):
    state_file().write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")

def _exp_ts(v):
    try:
        n = float(v); return n / 1000 if n > 1e12 else n
    except (TypeError, ValueError):
        try:
            from datetime import datetime
            return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError, OverflowError, OSError):
            return 0  # 解析不了按已过期处理（离线宽限不放行）

def _offline_ok():
    """离线宽限：本机记录 + 7天内成功校验过 + 未到期（永久卡也算），返回到期文案否则 None。"""
    st = load_state()
    if st.get("machine") != license_core.machine_code(): return None
    try:
        if time.time() - float(st.get("last_check") or 0) > 7 * 86400: return None
    except (TypeError, ValueError):
        return None
    li = license_info_from_state(st)
    if li["permanent"]: return "永久有效"
    if li["remaining_seconds"] is not None and li["remaining_seconds"] > 0:
        return li["expires"] or "已登录"
    return None

def check_license_status():
    """只验证本机已保存卡密、不弹窗，返回 (ok, msg, info)；含离线宽限（宽限进入不刷新 last_check）。"""
    f = lic_file()
    if not f.exists():
        return False, "本机还没有登录卡密，请输入卡密登录。", {}
    try:
        key = f.read_text(encoding="utf-8").strip()
    except OSError as e:
        return False, f"本机卡密读取失败：{e}，请重新输入卡密登录。", {}
    if not key:
        return False, "本机还没有登录卡密，请输入卡密登录。", {}
    ok, info = license_core.check_key(key)
    info = info if isinstance(info, dict) else {"error": str(info)}
    if ok:
        _save_license_state(info)
        li = license_info_from_state(load_state())
        if expiry_level(li["remaining_seconds"], li["permanent"]) == "expired":
            return False, "卡密已到期，请输入续费的新卡密激活。", info
        return True, "", info
    err = str(info.get("error") or "卡密验证失败")
    if any(k in err for k in ("连接不上", "未配置云验证", "云验证服务器", "网络", "超时")):
        if _offline_ok():
            return True, "网络连接不上，已按离线宽限进入（联网后会自动重新验证）。", load_state()
        li = license_info_from_state(load_state())
        if expiry_level(li["remaining_seconds"], li["permanent"]) == "expired":
            return False, "卡密已到期，请输入续费的新卡密激活。", info
        return False, f"{err}。离线宽限已过或本机没有可用的登录记录，请联网后重试，或输入新卡密登录。", info
    if "过期" in err or "到期" in err:
        return False, "卡密已到期，请输入续费的新卡密激活。", info
    return False, err, info

def check_license():
    """兼容旧调用：只验证不弹窗，有效返回到期文案/永久有效，无效返回 None。"""
    ok, _msg, info = check_license_status()
    if not ok:
        return None
    if info.get("permanent"):
        return "永久有效"
    return info.get("expires") or "已登录"

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")  # 不用系统原生样式，底色/文字全由浅蓝调色板+SKIN_QSS 定
    _pal = QPalette()
    _pal.setColor(QPalette.Window, QColor("#EFF8FF")); _pal.setColor(QPalette.WindowText, QColor("#12314E"))
    _pal.setColor(QPalette.Base, QColor("#D3EBFF")); _pal.setColor(QPalette.AlternateBase, QColor("#E3F2FD"))
    _pal.setColor(QPalette.Text, QColor("#12314E")); _pal.setColor(QPalette.Button, QColor("#AEDBF8"))
    _pal.setColor(QPalette.PlaceholderText, QColor("#5B7E9E"))
    _pal.setColor(QPalette.ButtonText, QColor("#12314E")); _pal.setColor(QPalette.Highlight, QColor("#2563EB"))
    _pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    _pal.setColor(QPalette.Link, QColor("#0284C7")); _pal.setColor(QPalette.LinkVisited, QColor("#7C3AED"))
    _pal.setColor(QPalette.ToolTipBase, QColor("#F0F9FF")); _pal.setColor(QPalette.ToolTipText, QColor("#12314E"))
    _pal.setColor(QPalette.BrightText, QColor("#0284C7"))
    for _role, _c in [(QPalette.WindowText, "#7A9AB5"), (QPalette.Text, "#7A9AB5"),
                      (QPalette.ButtonText, "#7A9AB5"), (QPalette.Base, "#DCEFFB"),
                      (QPalette.Button, "#DCEFFB")]:
        _pal.setColor(QPalette.Disabled, _role, QColor(_c))
    app.setPalette(_pal)
    app.setStyleSheet(SKIN_QSS)
    app.setWindowIcon(app_icon())
    _tb_filter = _TitleBarFilter(app)
    app.installEventFilter(_tb_filter)
    app._tb_filter = _tb_filter  # 防回收
    def _start_main():
        w = Main(); app._main_win = w; w.show()  # 先开主窗口停在登录页，后台验证本机卡
        if "--selftest" in sys.argv:
            w.show_main()  # 自测不验卡，直接进主界面
            items = core.scan(sys.argv[sys.argv.index("--selftest") + 1])
            w.scan_done(items)
            w.total_min.setValue(5); w.total_max.setValue(8); w.output_count.setValue(2)
            payload = {"items": [{"path": x["path"], "segments": x.get("segments")} for x in items], "options": w.options()}
            files = core.do_export(payload)
            print("SELFTEST", [round(core.probe(f)["duration"], 2) for f in files])
            app.quit(); return
        def _on_enter_main():
            QTimer.singleShot(400, lambda: check_model_on_start(w))
            QTimer.singleShot(900, lambda: w.start_tutorial())
            QTimer.singleShot(800, lambda: w.check_update(manual=False))
        w.begin_license_check(_on_enter_main)
    _start_main()  # 打开直接进卡密登录/主界面，无启动特效
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
