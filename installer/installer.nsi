; AI批量混剪 NSIS 安装脚本（中文向导：欢迎→协议→选位置→进度→完成）
; 构建（流水线/本地）：
;   makensis -DAPP_VERSION=5.80 -DSRC_DIR=<便携包解压目录> -DOUT_FILE=<输出exe路径> installer.nsi
; SRC_DIR 是便携包根目录（含 gui.py/run.bat/python/ffmpeg/assets 等），全部装入 $INSTDIR。
; 默认装到 %LOCALAPPDATA%\AI批量混剪，不需要管理员权限。
Unicode True
!include "MUI2.nsh"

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
!define MUI_WELCOMEPAGE_TEXT "本向导将引导你完成 ${APP_NAME} v${APP_VERSION} 的安装。$\r$\n$\r$\n安装前建议先关闭正在运行的 ${APP_NAME}。覆盖升级不会删除你的卡密、素材和输出文件。$\r$\n$\r$\n按「下一步」继续。"
!define MUI_FINISHPAGE_TITLE "安装完成"
!define MUI_FINISHPAGE_TEXT "${APP_NAME} v${APP_VERSION} 已安装到你的电脑。$\r$\n$\r$\n桌面和开始菜单里都有快捷方式，双击即可打开。"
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

Function LaunchApp
  ExecShell "open" "$INSTDIR\run.bat" "" SW_SHOWNORMAL
FunctionEnd

Section "主程序" SecMain
  SetOutPath "$INSTDIR"
  ; 装入便携包全部文件；用户数据不进包也不覆盖（覆盖升级保留卡密/输出/缓存）
  File /r /x license.txt /x license_state.json /x outputs /x cache /x imports /x tmp /x core2_logs /x updates "${SRC_DIR}\*.*"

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
SectionEnd

Section "Uninstall"
  ; 只删程序文件；用户数据保留：license.txt、license_state.json、
  ; outputs、cache、imports、tmp、core2_logs、updates
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\ffmpeg"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\__pycache__"
  RMDir /r "$INSTDIR\models"
  Delete "$INSTDIR\*.py"
  Delete "$INSTDIR\run.bat"
  Delete "$INSTDIR\start.bat"
  Delete "$INSTDIR\cloud_config.json"
  Delete "$INSTDIR\update.json"
  Delete "$INSTDIR\使用说明.txt"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\tutorial_done.json"
  Delete "$INSTDIR\Uninstall.exe"
  Delete "$DESKTOP\${APP_NAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APP_NAME}"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\${APP_NAME}"
  ; 数据目录还在时 $INSTDIR 删不掉是预期行为，提示用户数据已保留
  RMDir "$INSTDIR"
  IfFileExists "$INSTDIR\*.*" 0 +2
    MessageBox MB_OK|MB_ICONINFORMATION "程序已卸载。你的卡密、素材和输出文件保留在：$\r$\n$INSTDIR$\r$\n不需要了可手动删除该文件夹。"
SectionEnd
