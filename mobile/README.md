# AI批量混剪 · 手机端（mobile）v0.2.0

安卓 + iOS 一套代码（Flutter），手机上直接混剪出片。包名 `com.hunjian.hunjian_mobile`，应用名「AI批量混剪」，液态玻璃皮肤（与桌面/boli 同语言），图标与桌面版同款。

## 卡密系统（与桌面版同一套）

- 服务端 `https://license.chengshuting.eu.cc`（Cloudflare），六档：**1小时 / 1天 / 1个月 / 1季度 / 1年 / 永久**，每张卡对应一个档位，桌面买的卡手机也能用（一卡一机）。
- 启动先验卡；输入框打码 `***` + 小眼睛切换；设备码 = Android ID / iOS identifierForVendor 哈希（拿不到用持久化 UUID）。
- 激活后显示档位与剩余（永久有效 / 剩 X 天 / 剩 X 分钟），临期（≤3天）弹续费警告窗；错误卡密弹警告窗写清原因（无效/禁用/到期/已绑其他设备/断网）；有「设备解绑」入口（扣1小时、每月10次，服务端规则）。
- 老卡过渡：主服判无效时自动试旧腾讯云服。代码只含验卡逻辑，**不含后台密码**，发卡仍用桌面卡密后台。

## 功能清单

- **简易混剪**：多素材整句入池组装（桌面 core2 逻辑移植）、价格/卖点补句、条数/时长设置、字幕+贴纸烧录
- **替换插入**：主视频中段替换为副视频（前两条素材）
- **静音剪除**：自动去掉长静音段
- **字幕生成烧录**：卖点文案烧录（混剪内含 whisper 转写字幕）
- **长视频切片**：按 60 秒切多条
- **主题成片**：多素材拼接 + 主题标题字幕
- **转场选择**：淡入淡出/溶解/擦除/滑动/圆形展开等 9 种 xfade
- **滤镜选择**：鲜艳/清新/暖阳/冷调/复古/黑白/胶片/锐化/柔光
- **导出规格**：9:16 / 16:9 / 1:1 / 3:4，1080p 30fps
- 素材多选导入、进度显示、成片自动存相册「混剪成品」
- 更新检测读仓库 `mobile_update.json`（三路兜底，查不到静默）

## 架构

| 文件 | 作用 |
|---|---|
| `lib/main.dart` | 液态玻璃界面：卡密登录/素材/设置/工具/进度/成品 |
| `lib/services.dart` | 卡密（CF 六档）+ 更新检测 |
| `lib/tools.dart` | 工具功能 ffmpeg 实现：替换插入/静音/字幕/切片/主题/转场/滤镜/规格 |
| `lib/pipeline.dart` | 探测/静音图/whisper 转写/逐段渲染/拼接 |
| `lib/core_logic.dart` | 桌面 core2 组装逻辑移植 |

依赖：`ffmpeg_kit_flutter_new`（Full GPL）、`whisper_ggml`、file_picker、gal、path_provider、shared_preferences、device_info_plus、crypto、http、url_launcher。

## 本地打包（Android Studio）

1. 装 Flutter SDK + Android Studio，打开 `mobile/` 目录
2. 等右下角 Pub get 完成（或终端 `flutter pub get`）
3. 连手机（开 USB 调试）点绿色 ▶ Run 直接装到手机；或菜单 Build → Flutter → Build APK 出安装包（`build/app/outputs/flutter-apk/app-release.apk`）
4. 命令行等价：`flutter analyze` / `flutter build apk --release`（正式分发需配签名，debug 包可直接装）

- 转写 tiny 模型约 75MB，首次混剪下载，不进仓库；失败自动降级静音切句并明说。
- 安卓最低 API 24，iOS 最低 15.6；iOS 编译需 Mac + Xcode + Apple 开发者账号。

## 合规与限制

- `ffmpeg_kit_flutter_new` 是 Full GPL：对外分发 APK 需遵守 GPL。
- **未编译验证**：本环境无 Flutter/Dart，未跑 `flutter analyze`、未出 APK；代码做过语法自查，首次编译可能有小错要修。真机效果（玻璃皮肤、转场、卡密弹窗）待实测。
- 手机性能弱于电脑：长素材转写+渲染慢、发热；tiny 模型中文准确率有限。
