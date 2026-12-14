; AI批量混剪 NSIS 安装脚本（中文向导：欢迎→协议→选位置→进度→完成）
; 构建（流水线/本地）：
;   makensis -DAPP_VERSION=5.80 -DSRC_DIR=<便携包解压目录> -DOUT_FILE=<输出exe路径> installer.nsi
; SRC_DIR 是便携包根目录（含 gui.py/run.bat/python/ffmpeg/assets 等），全部装入 $INSTDIR。
; 默认目录：优先 D/E/F 盘（不占 C 盘），都没有才回落 %LOCALAPPDATA%\AI批量混剪；
; 不需要管理员权限。安装成功后自动清除旧版本残留垃圾（见 CleanResiduals）。
Unicode True
!include "MUI2.nsh"
!include "FileFunc.nsh"

!ifndef APP_VERSION
  !define APP_VERSION "5.80"
!endif
!ifndef SRC_DIR
  !define SRC_DIR "..\portable"
!endif
!ifndef OUT_FILE
  !define OUT_FILE "ai-batch-editor-v${APP_VERSION}-setup.exe"
!endif

!define APP_NAME "AI批量混剪"
!define APP_PUBLISHER "AI批量混剪"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}"

Name "${APP_NAME} v${APP_VERSION}"
OutFile "${OUT_FILE}"
InstallDir "$LOCALAPPDATA\${APP_NAME}"
InstallDirRegKey HKCU "Software\${APP_NAME}" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${APP_NAME} v${APP_VERSION}"

VIProductVersion "${APP_VERSION}.0.0"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "FileDescription" "${APP_NAME} 安装程序"
VIAddVersionKey "FileVersion" "${APP_VERSION}.0.0"
VIAddVersionKey "ProductVersion" "${APP_VERSION}.0.0"
VIAddVersionKey "CompanyName" "${APP_PUBLISHER}"
VIAddVersionKey "LegalCopyright" "${APP_PUBLISHER}"

!define MUI_ICON "..\assets\app_icon.ico"
!define MUI_UNICON "..\assets\app_icon.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "欢迎使用 ${APP_NAME} 安装向导"
!define MUI_WELCOMEPAGE_TEXT "本向导将引导你完成 ${APP_NAME} v${APP_VERSION} 的安装。$\r$\n$\r$\n默认装到 D/E/F 盘（不占 C 盘），没有其他盘才装到 C 盘用户目录。安装后会自动清除旧版本残留垃圾；卡密、素材和输出文件保留。$\r$\n$\r$\n安装前建议先关闭正在运行的 ${APP_NAME}。按「下一步」继续。"
!define MUI_DIRECTORYPAGE_TEXT_TOP "选择安装位置。默认优先 D/E/F 盘，没有其他盘才用 C 盘用户目录；也可以点「浏览」改到别处。"
!define MUI_FINISHPAGE_TITLE "安装完成"
!define MUI_FINISHPAGE_TEXT "${APP_NAME} v${APP_VERSION} 已安装到你的电脑，旧版本残留垃圾已清除。$\r$\n$\r$\n桌面和开始菜单里都有快捷方式，双击即可打开。"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "立即运行 ${APP_NAME}"
!define MUI_FINISHPAGE_RUN_FUNCTION "LaunchApp"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "用户协议.txt"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "SimpChinese"

Var OldDir

Function .onInit
  ; InstallDirRegKey 已把旧安装目录读进 $INSTDIR，先存下来（迁移卡密用）
  StrCpy $OldDir $INSTDIR
  ; 默认不装 C 盘：依次检测 D/E/F 盘，第一个存在的作为默认目录
  IfFileExists "D:\*.*" 0 +3
    StrCpy $INSTDIR "D:\${APP_NAME}"
    Goto done
  IfFileExists "E:\*.*" 0 +3
    StrCpy $INSTDIR "E:\${APP_NAME}"
    Goto done
  IfFileExists "F:\*.*" 0 +3
    StrCpy $INSTDIR "F:\${APP_NAME}"
    Goto done
  ; 没有其他盘才回落 C 盘用户目录（目录页文案已提示）
  StrCpy $INSTDIR "$LOCALAPPDATA\${APP_NAME}"
  done:
FunctionEnd

Function LaunchApp
  ExecShell "open" "$INSTDIR\run.bat" "" SW_SHOWNORMAL
FunctionEnd

; 安装/卸载前自动结束正在运行的混剪进程：只杀安装目录下启动的
; python/pythonw（可执行文件在 $INSTDIR 内，或命令行含 $INSTDIR 且跑 gui.py/app.py），
; 不误杀其他 python。旧版开着时文件被占用，是 D 盘覆盖装报
; 「无法打开要写入的文件」的主因，装前先关掉它。
!macro KillAppFunc UN
Function ${UN}KillRunningApp
  DetailPrint "正在关闭运行中的 ${APP_NAME}（如有）…"
  GetTempFileName $0
  FileOpen $1 $0 w
  FileWrite $1 "$$dir = '$INSTDIR'$\r$\n"
  FileWrite $1 "$$procs = Get-CimInstance Win32_Process | Where-Object { ($$_.Name -eq 'python.exe' -or $$_.Name -eq 'pythonw.exe') -and (($$_.ExecutablePath -and $$_.ExecutablePath.StartsWith($$dir)) -or ($$_.CommandLine -and $$_.CommandLine.Contains($$dir) -and $$_.CommandLine -match 'gui\.py|app\.py')) }$\r$\n"
  FileWrite $1 "foreach ($$p in $$procs) { Stop-Process -Id $$p.ProcessId -Force -ErrorAction SilentlyContinue }$\r$\n"
  FileWrite $1 "Start-Sleep -Milliseconds 800$\r$\n"
  FileClose $1
  nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$0"'
  Pop $2
  Delete $0
  Sleep 500
FunctionEnd
!macroend
!insertmacro KillAppFunc ""
!insertmacro KillAppFunc "un."

; 写入前清目标目录只读属性（旧文件带只读时覆盖写会失败）
Function ClearReadOnly
  IfFileExists "$INSTDIR\*.*" 0 done_ro
    DetailPrint "正在清除旧文件只读属性…"
    nsExec::ExecToLog 'attrib -R "$INSTDIR\*.*" /S /D'
    Pop $2
  done_ro:
FunctionEnd

; 写入前先验目录可写、关键旧文件未被占用；不行就明确弹窗说明并停在写入前，
; 不装到一半才 Abort 留半成品。
Function CheckWritable
  CreateDirectory "$INSTDIR"
  ClearErrors
  FileOpen $0 "$INSTDIR\.hunjian_write_test" w
  IfErrors not_writable
  FileWrite $0 "ok"
  FileClose $0
  Delete "$INSTDIR\.hunjian_write_test"
  ; 已有旧版时试开 README.md 追加写，占用/只读未清掉会在这里暴露
  IfFileExists "$INSTDIR\README.md" 0 writable_ok
    ClearErrors
    FileOpen $0 "$INSTDIR\README.md" a
    IfErrors file_locked
    FileClose $0
  writable_ok:
    Return
  not_writable:
    MessageBox MB_OK|MB_ICONSTOP "安装目录不可写：$\r$\n$INSTDIR$\r$\n$\r$\n可能原因：该盘/文件夹权限受限，或被杀毒软件拦截。$\r$\n请点「上一步」换一个安装目录（建议 D 盘根目录下的新文件夹），或右键安装程序选「以管理员身份运行」后重试。"
    Abort
  file_locked:
    MessageBox MB_OK|MB_ICONSTOP "旧版文件仍被占用，无法覆盖写入：$\r$\n$INSTDIR\README.md$\r$\n$\r$\n已尝试自动关闭运行中的 ${APP_NAME}，但文件仍被锁。$\r$\n请手动关闭 ${APP_NAME}（含托盘/后台进程）后重新运行安装程序，或换一个安装目录。"
    Abort
FunctionEnd

; 清除旧版本残留垃圾。保留：license.txt、license_state.json、outputs 成片、
; imports 素材、presets 自定义预设、ui_state.json、tutorial_done.json。
Function CleanResiduals
  DetailPrint "正在清除旧版本残留垃圾…"
  ; 旧更新包/半成品下载
  IfFileExists "$INSTDIR\updates\*.*" 0 +2
    DetailPrint "清除旧更新包：$INSTDIR\updates"
  RMDir /r "$INSTDIR\updates"
  ; 临时文件、旧缓存、旧日志（不保留）
  IfFileExists "$INSTDIR\tmp\*.*" 0 +2
    DetailPrint "清除临时文件：$INSTDIR\tmp"
  RMDir /r "$INSTDIR\tmp"
  IfFileExists "$INSTDIR\cache\*.*" 0 +2
    DetailPrint "清除旧缓存：$INSTDIR\cache"
  RMDir /r "$INSTDIR\cache"
  IfFileExists "$INSTDIR\core2_logs\*.*" 0 +2
    DetailPrint "清除旧日志：$INSTDIR\core2_logs"
  RMDir /r "$INSTDIR\core2_logs"
  ; Python 字节码缓存
  RMDir /r "$INSTDIR\__pycache__"
  Delete "$INSTDIR\*.pyc"
  Delete "$INSTDIR\*.pyo"
  ; 根目录散落垃圾
  Delete "$INSTDIR\*.part"
  Delete "$INSTDIR\*.tmp"
  Delete "$INSTDIR\*.log"
  ; 白名单外的旧程序 .py（新版只有这几个，其余都是旧版残留）
  FindFirst $0 $1 "$INSTDIR\*.py"
  loop_py:
    StrCmp $1 "" done_py
    StrCmp $1 "app.py" next_py
    StrCmp $1 "core2.py" next_py
    StrCmp $1 "gui.py" next_py
    StrCmp $1 "license_core.py" next_py
    StrCmp $1 "update_check.py" next_py
    StrCmp $1 "version.py" next_py
    DetailPrint "清除旧版程序文件：$1"
    Delete "$INSTDIR\$1"
    next_py:
    FindNext $0 $1
    Goto loop_py
  done_py:
  FindClose $0
  DetailPrint "残留清理完成（卡密、素材、成片、自定义预设已保留）"
FunctionEnd

Section "主程序" SecMain
  ; 先关旧版进程、清只读、验可写，再开始写文件（避免中途 Abort）
  Call KillRunningApp
  Call ClearReadOnly
  Call CheckWritable
  SetOutPath "$INSTDIR"
  ; 装入便携包全部文件；用户数据不进包也不覆盖（覆盖升级保留卡密/输出/缓存）
  File /r /x license.txt /x license_state.json /x outputs /x cache /x imports /x tmp /x core2_logs /x updates "${SRC_DIR}\*.*"

  ; 旧版装在别处（如 C 盘）而这次装到新盘：把卡密和标记迁过来，免得重新激活
  StrCmp $OldDir "" skip_migrate
  StrCmp $OldDir $INSTDIR skip_migrate
  IfFileExists "$OldDir\license.txt" 0 +3
    IfFileExists "$INSTDIR\license.txt" +2 0
      CopyFiles /SILENT "$OldDir\license.txt" "$INSTDIR\license.txt"
  IfFileExists "$OldDir\license_state.json" 0 +3
    IfFileExists "$INSTDIR\license_state.json" +2 0
      CopyFiles /SILENT "$OldDir\license_state.json" "$INSTDIR\license_state.json"
  IfFileExists "$OldDir\ui_state.json" 0 +3
    IfFileExists "$INSTDIR\ui_state.json" +2 0
      CopyFiles /SILENT "$OldDir\ui_state.json" "$INSTDIR\ui_state.json"
  IfFileExists "$OldDir\tutorial_done.json" 0 +3
    IfFileExists "$INSTDIR\tutorial_done.json" +2 0
      CopyFiles /SILENT "$OldDir\tutorial_done.json" "$INSTDIR\tutorial_done.json"
  IfFileExists "$OldDir\presets\*.json" 0 +3
    CreateDirectory "$INSTDIR\presets"
    CopyFiles /SILENT "$OldDir\presets\*.json" "$INSTDIR\presets\"
  DetailPrint "已从旧位置迁移卡密等文件：$OldDir（旧文件夹可手动删除，成片在旧 outputs 里）"
  skip_migrate:

  ; 快捷方式（指向启动脚本，图标用软件图标）
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\run.bat" "" "$INSTDIR\assets\app_icon.ico" 0 SW_SHOWNORMAL "" "${APP_NAME}"
  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\run.bat" "" "$INSTDIR\assets\app_icon.ico" 0 SW_SHOWNORMAL "" "${APP_NAME}"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\卸载 ${APP_NAME}.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\assets\app_icon.ico" 0

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\${APP_NAME}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\assets\app_icon.ico"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1

  ; 安装成功后自动清除旧版本残留垃圾
  Call CleanResiduals
SectionEnd

Section "Uninstall"
  ; 先结束运行中的混剪进程，避免文件占用删不干净
  Call un.KillRunningApp
  ; 删程序文件+残留垃圾；用户数据保留：license.txt、license_state.json、
  ; outputs、imports、presets 自定义预设
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\ffmpeg"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\models"
  RMDir /r "$INSTDIR\__pycache__"
  RMDir /r "$INSTDIR\updates"
  RMDir /r "$INSTDIR\tmp"
  RMDir /r "$INSTDIR\cache"
  RMDir /r "$INSTDIR\core2_logs"
  Delete "$INSTDIR\*.py"
  Delete "$INSTDIR\*.pyc"
  Delete "$INSTDIR\*.pyo"
  Delete "$INSTDIR\*.part"
  Delete "$INSTDIR\*.tmp"
  Delete "$INSTDIR\*.log"
  Delete "$INSTDIR\run.bat"
  Delete "$INSTDIR\start.bat"
  Delete "$INSTDIR\cloud_config.json"
  Delete "$INSTDIR\update.json"
  Delete "$INSTDIR\mobile_update.json"
  Delete "$INSTDIR\使用说明.txt"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\tutorial_done.json"
  Delete "$INSTDIR\ui_state.json"
  Delete "$INSTDIR\Uninstall.exe"
  Delete "$DESKTOP\${APP_NAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APP_NAME}"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\${APP_NAME}"
  ; 数据目录还在时 $INSTDIR 删不掉是预期行为，提示用户数据已保留
  RMDir "$INSTDIR"
  IfFileExists "$INSTDIR\*.*" 0 +2
    MessageBox MB_OK|MB_ICONINFORMATION "程序已卸载，残留垃圾已清除。你的卡密、素材和输出文件保留在：$\r$\n$INSTDIR$\r$\n不需要了可手动删除该文件夹。"
SectionEnd
