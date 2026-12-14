# AI批量混剪 · 手机端（mobile）

安卓 + iOS 一套代码（Flutter），手机上直接混剪出片。包名 `com.hunjian.hunjian_mobile`，应用名「AI批量混剪」，当前版本 0.1.0。

## 功能

- 导入多条素材视频，显示时长/分辨率
- 设置：成品时长范围、每段时长、生成条数、价格/卖点（补句用）
- 核心组装移植桌面端 core2 逻辑：整句入池、价格句只进尾区、结尾促单动作句、条内去重、钩子完整句、段间呼吸间隙、切点落静音防残字
- 自己的简体字幕 + 贴纸烧录，1080x1920 竖屏 30fps 导出到相册
- 卡密校验复用桌面端 license-server（输入卡密绑设备，一卡一机）
- 更新检测读仓库根目录 `mobile_update.json`（三路地址兜底，查不到静默跳过）

## 架构

| 文件 | 作用 |
|---|---|
| `lib/main.dart` | 界面：导入/设置/进度/导出/卡密/更新弹窗 |
| `lib/core_logic.dart` | 桌面 core2 逻辑移植：词表、整句判定、价格/促单/钩子分类、去重、角度组装、字幕分块 |
| `lib/pipeline.dart` | ffprobe 探测、抽 16kHz 音频、静音图、whisper 转写拆句、切点落静音、逐段渲染、拼接导出 |
| `lib/services.dart` | 卡密（license-server 接口）+ 更新检测 |

依赖：`ffmpeg_kit_flutter_new`（FFmpegKit 现行维护 fork，Full GPL）、`whisper_ggml`（whisper.cpp 端侧转写）、file_picker、gal、path_provider、shared_preferences、device_info_plus、crypto、http、url_launcher。

## 本地开发

```bash
# 需要 Flutter 3.41+（本工程按 3.50.3 生成）、JDK 17、Android SDK（platform 35/36）
flutter pub get
flutter analyze
flutter build apk --debug      # 安卓调试包
flutter build apk --release    # 安卓正式包（需配签名）
flutter run                    # 连真机调试
```

- 转写 tiny 模型约 75MB，首次使用时下载，不进仓库；下载/转写失败自动降级为静音切句组装，界面会明说降级，不假装有转写。
- 安卓最低 API 24（whisper_ggml 要求），iOS 最低 15.6。

## iOS 还差什么

- iOS 工程代码已生成（`ios/`），但编译必须用 **Mac + Xcode**（或云构建服务），Linux/Windows 出不了 iOS 包。
- 真机安装/上架需要 **Apple 开发者账号**（99 美元/年）；免费账号只能自签 7 天。
- 首次在 Mac 上跑：`cd ios && pod install`（或 Swift Package Manager），Xcode 里选开发团队签名后 Archive。

## 合规说明

- `ffmpeg_kit_flutter_new` 是 Full GPL 变体：内部自用无碍；对外分发 APK/IPA 需遵守 GPL（提供源码等），本仓库源码即对应分发。
- 卡密/更新接口走现有 license-server 与仓库清单，密钥不进仓库。

## 已知限制（0.1 首版）

- **未真机验证**：本机直连 TCP 被权限拦截，`flutter pub get`/Gradle 拉依赖被挡，APK 未能在此环境编译出包；代码未经 `flutter analyze` 全量验证（仅语法级检查），首次编译可能有小错要修。
- 手机性能弱于电脑：长素材转写+渲染耗时明显，机身发热、耗电高；建议素材先裁短、条数别一次开太多。
- tiny 模型中文转写准确率有限，整句判定可能误判；降级静音切句时无文案理解，价格/钩子分类靠静音段近似。
- 二创处理（贴纸/字幕）为基础版，无桌面端的变速/推近/画中画全套。
