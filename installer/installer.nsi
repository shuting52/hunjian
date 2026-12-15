; AI批量混剪 NSIS 安装脚本（中文向导：欢迎→协议→选位置→进度→完成）
; 构建（流水线/本地）：
;   makensis -DAPP_VERSION=5.95 -DSRC_DIR=<便携包解压目录> -DOUT_FILE=<输出exe路径> installer.nsi
; SRC_DIR 是便携包根目录（含 gui.py/run.bat/python/ffmpeg/assets 等），全部装入 $INSTDIR。
;
; 静默安装（无人工干预，视为已接受用户协议；装完自动打开软件并创建桌面快捷方式）：
;   setup.exe /VERYSILENT
;   setup.exe /SILENT /DIR="D:\My Apps\AI批量混剪"
;   setup.exe /VERYSILENT /D=D:\My Apps\AI批量混剪
;   setup.exe /S
; 说明：/SILENT、/VERYSILENT 是本脚本在 .onInit 里解析后 SetSilent 的；
; /S 是 NSIS 原生静默开关。/DIR="..." 支持空格/中文路径；/D= 是 NSIS 原生开关，
; 必须放在命令行最后且路径不能加引号（即使含空格），只支持绝对路径。
; 可选 /NOLAUNCH：装完不自动打开（供更新器自己拉起新版时避免双开）。
; 静默失败不弹窗阻塞：写日志 %TEMP%\AI-batch-editor-install.log 并返回非零退出码；
; 交互安装失败则弹窗写明原因和日志路径。
;
; 默认目录优先级：
;   1) 命令行显式 /DIR= 或 /D=（永远尊重，不擅自改盘）；
;   2) 已有旧版且在非 C 盘：装回旧位置原地覆盖，保住全部用户数据；
;   3) 已有旧版在 C 盘且 D/E/F 有可写盘：默认迁到该盘 \AI批量混剪，
;      并把卡密/状态/预设/outputs/imports 补齐迁移过去（只补缺失，旧目录保留）；
;   4) 新装：D/E/F 首个存在且可写的盘；都没有才回落 %LOCALAPPDATA%\AI批量混剪。
; 不需要管理员权限（RequestExecutionLevel user，注册表/快捷方式都是当前用户）。
; 用户数据保留：license.txt、license_state.json、ui_state.json、tutorial_done.json、
; timeline_autosave.json、editor_prefs.json、presets、outputs、imports、
; knowledge_packs、extensions、AI作品。安装前自动卸载/清理旧版程序文件
; （CleanOldProgramFiles，只清确认是旧版的目录），装后再清残留（CleanResiduals）。
; 更新流程已取消静默自动安装：软件内下载完弹本向导，由用户手动点下一步安装。
Unicode True
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"

!ifndef APP_VERSION
  !define APP_VERSION "5.95"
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
; InstallDir 先放占位符：NSIS 会在 .onInit 前把 /D= 写进 $INSTDIR 并从命令行抹掉，
; 占位符没被替换 = 没给 /D=，被替换 = 显式指定目录。旧位置由 .onInit 手动读注册表，
; 不用 InstallDirRegKey（否则分不清 $INSTDIR 来自注册表还是 /D=）。
!define INSTDIR_PLACEHOLDER "C:\__AI_BATCH_EDITOR_DEFAULT_DIR__"

Name "${APP_NAME} v${APP_VERSION}"
OutFile "${OUT_FILE}"
InstallDir "${INSTDIR_PLACEHOLDER}"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${APP_NAME} v${APP_VERSION}"
; 文件写不进去时不许「忽略跳过」装出半成品：交互只给重试/取消，
; 静默自动取消并以失败退出（.onInstFailed 写日志、恢复用户数据）。
AllowSkipFiles off
FileErrorText "无法打开要写入的文件。$\r$\n$\r$\n可能原因：旧版 ${APP_NAME} 或杀毒软件正占用文件、安装目录权限不足、磁盘已满。$\r$\n请关闭 ${APP_NAME} 后点「重试」；仍失败请取消，换一个当前用户可写的目录（建议 D 盘）后重新运行。日志在 $TEMP\AI-batch-editor-install.log"

VIProductVersion "${APP_VERSION}.0.0"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "FileDescription" "${APP_NAME} 安装程序"
VIAddVersionKey "FileVersion" "${APP_VERSION}.0.0"
VIAddVersionKey "ProductVersion" "${APP_VERSION}.0.0"
VIAddVersionKey "CompanyName" "${APP_PUBLISHER}"
VIAddVersionKey "LegalCopyright" "${APP_PUBLISHER}"

Var OldDir
Var ExplicitDir
Var SilentMode
Var NoLaunch
Var CmdParams
Var CmdDirValue
Var LogFile
Var LogFile2
Var LogMsg
Var BackupDir
Var BackupOk
Var RestoreOk
Var RestoreDone
Var FailReason
Var FailCode
Var UserAborted
Var KillDir
Var KillExit
Var KillOutput
Var ClearExit
Var ClearOutput
Var ProbeDir
Var ProbeOk
Var ChosenDir
Var NormPath
Var ValidateOk
Var ValidateReason
Var LockedFiles
Var MigrateWarn
Var VerifyOk
Var VerifyMissing
Var CleanDir

!define MUI_ICON "..\assets\app_icon.ico"
!define MUI_UNICON "..\assets\app_icon.ico"
; MUI2 会自动生成 .onUserAbort 包装函数，手写同名函数必报重复定义。
; 取消确认改走 MUI 官方钩子 MUI_CUSTOMFUNCTION_ABORT（见 OnUserAbortCustom）：
; 不定义 MUI_ABORTWARNING，避免与钩子里的确认弹窗重复弹两次，
; 也保证 $UserAborted 只在用户确认取消后才置 1（.onInstFailed 靠它区分取消/失败）。
!define MUI_CUSTOMFUNCTION_ABORT OnUserAbortCustom
!define MUI_WELCOMEPAGE_TITLE "欢迎使用 ${APP_NAME} 安装向导"
!define MUI_WELCOMEPAGE_TEXT "本向导将引导你完成 ${APP_NAME} v${APP_VERSION} 的安装。$\r$\n$\r$\n新装默认到 D/E/F 盘（不占 C 盘）；已有旧版在其它盘默认装回原位置，在 C 盘默认迁到其它盘并迁移数据。卡密、素材、成片、自定义预设、知识包、扩充功能都会保留；安装前会自动卸载清理旧版程序文件。$\r$\n$\r$\n安装时会自动关闭正在运行的旧版。按「下一步」继续。"
!define MUI_DIRECTORYPAGE_TEXT_TOP "选择安装位置。新装默认优先 D/E/F 盘；已有旧版在其它盘默认装回原位置，在 C 盘默认迁到其它盘。也可以点「浏览」改到别处（路径含空格/中文都可以），但不要装到 Windows 或 Program Files 目录。"
!define MUI_FINISHPAGE_TITLE "安装完成"
!define MUI_FINISHPAGE_TEXT "${APP_NAME} v${APP_VERSION} 已安装到你的电脑，旧版程序文件已在安装前自动清理，卡密、素材、成片、知识包和扩充功能已保留。$\r$\n$\r$\n桌面和开始菜单里都有快捷方式。点「完成」将打开软件。"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "立即运行 ${APP_NAME}"
!define MUI_FINISHPAGE_RUN_FUNCTION "LaunchApp"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "用户协议.txt"
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE "DirectoryLeave"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "SimpChinese"

; ---------- 通用宏 ----------
; 命令行开关（无值）：找到则把变量置 1。GetOptions 找不到时置错误标志。
!macro CheckFlag FLAG VAR
  ClearErrors
  ${GetOptions} $CmdParams "${FLAG}" $R0
  ${IfNot} ${Errors}
    StrCpy ${VAR} "1"
  ${EndIf}
!macroend

; D/E/F 候选盘：存在且可写才选。已有候选目录就测目录内，否则测盘根能否建目录。
!macro TryDrive DRIVE
  ${If} $ChosenDir == ""
    ${If} ${FileExists} "${DRIVE}:\*.*"
      ${If} ${FileExists} "${DRIVE}:\${APP_NAME}\*.*"
        StrCpy $ProbeDir "${DRIVE}:\${APP_NAME}"
      ${Else}
        StrCpy $ProbeDir "${DRIVE}:\"
      ${EndIf}
      Call ProbeWritableDir
      ${If} $ProbeOk == "1"
        StrCpy $ChosenDir "${DRIVE}:\${APP_NAME}"
        StrCpy $LogMsg "候选盘 ${DRIVE}: 存在且可写，默认目录 $ChosenDir"
        Call LogLine
      ${Else}
        StrCpy $LogMsg "候选盘 ${DRIVE}: 存在但不可写（权限/只读介质/未就绪），跳过"
        Call LogLine
      ${EndIf}
    ${Else}
      StrCpy $LogMsg "候选盘 ${DRIVE}: 不存在或未就绪，跳过"
      Call LogLine
    ${EndIf}
  ${EndIf}
!macroend

; 禁止装进系统目录（当前用户权限写不进去，硬装必失败）
!macro ForbiddenPrefix DIRVAR LABEL
  ${If} "${DIRVAR}" != ""
    StrLen $R0 "${DIRVAR}\"
    StrCpy $R1 $INSTDIR $R0
    ${If} $R1 == "${DIRVAR}\"
      StrCpy $ValidateOk "0"
      StrCpy $ValidateReason "不能安装到 ${LABEL} 目录（${DIRVAR}）里面，当前用户没有写入权限。请改到 D/E/F 盘的普通文件夹，例如 D:\${APP_NAME}。"
    ${EndIf}
    ${If} $INSTDIR == "${DIRVAR}"
      StrCpy $ValidateOk "0"
      StrCpy $ValidateReason "不能直接安装到 ${LABEL} 目录（${DIRVAR}），当前用户没有写入权限。请改到 D/E/F 盘的普通文件夹，例如 D:\${APP_NAME}。"
    ${EndIf}
  ${EndIf}
!macroend

; 关键旧文件占用预检：能以追加方式打开才算没被锁（不改内容、不改修改时间）
!macro TestLocked RELPATH
  ${If} ${FileExists} "$INSTDIR\${RELPATH}"
    ClearErrors
    FileOpen $R0 "$INSTDIR\${RELPATH}" a
    ${If} ${Errors}
      StrCpy $LockedFiles "$LockedFiles$\r$\n- $INSTDIR\${RELPATH}"
    ${Else}
      FileClose $R0
    ${EndIf}
  ${EndIf}
!macroend

!macro BackupFile NAME
  ${If} ${FileExists} "$INSTDIR\${NAME}"
    ClearErrors
    CopyFiles /SILENT "$INSTDIR\${NAME}" "$BackupDir\${NAME}"
    ${If} ${Errors}
      StrCpy $BackupOk "0"
      StrCpy $LogMsg "备份用户文件失败：$INSTDIR\${NAME}"
      Call LogLine
    ${Else}
      StrCpy $LogMsg "已备份用户文件：${NAME}"
      Call LogLine
    ${EndIf}
  ${EndIf}
!macroend

!macro RestoreFile NAME
  ${If} ${FileExists} "$BackupDir\${NAME}"
    ClearErrors
    CopyFiles /SILENT "$BackupDir\${NAME}" "$INSTDIR\${NAME}"
    ${If} ${Errors}
      StrCpy $RestoreOk "0"
      StrCpy $LogMsg "恢复用户文件失败：${NAME}（备份仍在 $BackupDir）"
      Call LogLine
    ${Else}
      StrCpy $LogMsg "已恢复用户文件：${NAME}"
      Call LogLine
    ${EndIf}
  ${EndIf}
!macroend

; 从旧位置迁移小文件：只补目标缺失的，绝不覆盖目标已有数据
!macro MigrateFile NAME
  ${IfNot} ${FileExists} "$INSTDIR\${NAME}"
    ${If} ${FileExists} "$OldDir\${NAME}"
      ClearErrors
      CopyFiles /SILENT "$OldDir\${NAME}" "$INSTDIR\${NAME}"
      ${If} ${Errors}
        StrCpy $MigrateWarn "1"
        StrCpy $LogMsg "迁移用户文件失败：${NAME}（旧文件仍在 $OldDir）"
        Call LogLine
      ${Else}
        StrCpy $LogMsg "已从旧位置迁移：${NAME}"
        Call LogLine
      ${EndIf}
    ${EndIf}
  ${EndIf}
!macroend

; 从旧位置迁移大目录：robocopy 只补缺失文件（/XC /XN /XO），旧目录原样保留；
; 路径全程加引号，空格/中文安全。退出码 0-7 成功，>=8 部分失败只警告不中断安装。
!macro MigrateDir NAME
  ${If} ${FileExists} "$OldDir\${NAME}\*.*"
    CreateDirectory "$INSTDIR\${NAME}"
    StrCpy $LogMsg "迁移 ${NAME}（只补缺失文件，旧目录保留）：$OldDir\${NAME} -> $INSTDIR\${NAME}，文件多时需要等待"
    Call LogLine
    ClearErrors
    nsExec::ExecToLog 'robocopy "$OldDir\${NAME}" "$INSTDIR\${NAME}" /E /XC /XN /XO /XJ /R:1 /W:1 /NP'
    Pop $R0
    StrCpy $LogMsg "robocopy ${NAME} 退出码 $R0（0-7 成功，>=8 部分失败，旧目录数据仍保留）"
    Call LogLine
    ${If} $R0 == "error"
      StrCpy $MigrateWarn "1"
    ${ElseIf} $R0 == "timeout"
      StrCpy $MigrateWarn "1"
    ${ElseIf} $R0 >= 8
      StrCpy $MigrateWarn "1"
    ${EndIf}
  ${EndIf}
!macroend

!macro CheckRequired RELPATH
  ${IfNot} ${FileExists} "$INSTDIR\${RELPATH}"
    StrCpy $VerifyOk "0"
    StrCpy $VerifyMissing "$VerifyMissing$\r$\n- $INSTDIR\${RELPATH}"
  ${EndIf}
!macroend

; ---------- 日志 ----------
; LogLine 用 $LogMsg 传参，只占用 $R9，调用方不要跨 LogLine 保存 $R9。
Function LogLine
  DetailPrint "$LogMsg"
  ${If} $LogFile != ""
    ClearErrors
    FileOpen $R9 "$LogFile" a
    ${IfNot} ${Errors}
      FileWrite $R9 "$LogMsg$\r$\n"
      FileClose $R9
    ${EndIf}
  ${EndIf}
  ${If} $LogFile2 != ""
    ClearErrors
    FileOpen $R9 "$LogFile2" a
    ${IfNot} ${Errors}
      FileWrite $R9 "$LogMsg$\r$\n"
      FileClose $R9
    ${EndIf}
  ${EndIf}
  ClearErrors
FunctionEnd

Function InitLog
  StrCpy $LogFile "$TEMP\AI-batch-editor-install.log"
  StrCpy $LogFile2 ""
  ${GetTime} "" "L" $0 $1 $2 $3 $4 $5 $6
  ClearErrors
  FileOpen $R9 "$LogFile" a
  ${If} ${Errors}
    ; 固定日志被占用时退到唯一临时文件，保证失败原因总有地方写
    GetTempFileName $LogFile
    ClearErrors
    FileOpen $R9 "$LogFile" a
    ${If} ${Errors}
      StrCpy $LogFile ""
      Return
    ${EndIf}
  ${EndIf}
  FileWrite $R9 "$\r$\n==== ${APP_NAME} v${APP_VERSION} 安装日志 $2-$1-$0 $4:$5:$6 ====$\r$\n"
  FileClose $R9
  ClearErrors
FunctionEnd

; ---------- 路径处理 ----------
; 规范化 $NormPath：/ 转 \，去掉尾部 \、空格、点（盘根如 D:\ 保持原样由校验拦截）
Function NormalizePath
  StrCpy $R3 ""
  StrCpy $R4 "0"
  norm_loop:
    StrCpy $R2 $NormPath 1 $R4
    ${If} $R2 == ""
      Goto norm_done
    ${EndIf}
    ${If} $R2 == "/"
      StrCpy $R3 "$R3\"
    ${Else}
      StrCpy $R3 "$R3$R2"
    ${EndIf}
    IntOp $R4 $R4 + 1
    Goto norm_loop
  norm_done:
  StrCpy $NormPath $R3
  StrLen $R0 $NormPath
  ${While} $R0 > 3
    IntOp $R1 $R0 - 1
    StrCpy $R2 $NormPath 1 $R1
    ${If} $R2 == "\"
    ${OrIf} $R2 == " "
    ${OrIf} $R2 == "."
      IntOp $R0 $R0 - 1
      StrCpy $NormPath $NormPath $R0
    ${Else}
      ${Break}
    ${EndIf}
  ${EndWhile}
FunctionEnd

; 校验 $INSTDIR 语法（不创建、不探测，供目录页实时校验和安装前共用）
Function ValidateInstDir
  StrCpy $ValidateOk "1"
  StrCpy $ValidateReason ""
  StrLen $R0 $INSTDIR
  ${If} $R0 < 4
    StrCpy $ValidateOk "0"
    StrCpy $ValidateReason "安装路径太短或为空：$INSTDIR。请填写完整路径，例如 D:\${APP_NAME}。"
    Return
  ${EndIf}
  ${If} $R0 > 200
    StrCpy $ValidateOk "0"
    StrCpy $ValidateReason "安装路径过长（$R0 个字符）：$INSTDIR。路径太深会导致软件内部文件超过 Windows 路径长度限制，请改到较短的路径，例如 D:\${APP_NAME}。"
    Return
  ${EndIf}
  StrCpy $R1 $INSTDIR 1 1
  ${If} $R1 == ":"
    StrCpy $R2 $INSTDIR 1 2
    ${If} $R2 != "\"
      StrCpy $ValidateOk "0"
      StrCpy $ValidateReason "安装路径必须是绝对路径，例如 D:\${APP_NAME}，不能是相对路径：$INSTDIR"
      Return
    ${EndIf}
    StrCpy $R3 $INSTDIR 3
    ${IfNot} ${FileExists} "$R3*.*"
      StrCpy $ValidateOk "0"
      StrCpy $ValidateReason "目标盘不存在或未就绪：$R3。请确认该盘已插入/解锁，或换一个盘安装。"
      Return
    ${EndIf}
  ${Else}
    StrCpy $R1 $INSTDIR 2
    ${If} $R1 != "\\"
      StrCpy $ValidateOk "0"
      StrCpy $ValidateReason "安装路径必须是绝对路径，例如 D:\${APP_NAME}，不能是相对路径：$INSTDIR"
      Return
    ${EndIf}
  ${EndIf}
  ; 非法字符与 UNC 层级检查（\\服务器\共享\文件夹 至少 4 个反斜杠，不能装到共享根）
  StrCpy $R4 "0"
  StrCpy $R6 "0"
  char_loop:
    StrCpy $R5 $INSTDIR 1 $R4
    ${If} $R5 == ""
      Goto char_done
    ${EndIf}
    ${If} $R5 == "\"
      IntOp $R6 $R6 + 1
    ${EndIf}
    ${If} $R5 == "<"
    ${OrIf} $R5 == ">"
    ${OrIf} $R5 == '"'
    ${OrIf} $R5 == "|"
    ${OrIf} $R5 == "?"
    ${OrIf} $R5 == "*"
      StrCpy $ValidateOk "0"
      StrCpy $ValidateReason "安装路径含有 Windows 不允许的字符（< > $\" | ? *）：$INSTDIR"
      Return
    ${EndIf}
    ${If} $R4 > 1
    ${AndIf} $R5 == ":"
      StrCpy $ValidateOk "0"
      StrCpy $ValidateReason "安装路径格式不正确（冒号只能出现在盘符后）：$INSTDIR"
      Return
    ${EndIf}
    IntOp $R4 $R4 + 1
    Goto char_loop
  char_done:
  StrCpy $R1 $INSTDIR 2
  ${If} $R1 == "\\"
  ${AndIf} $R6 < 4
    StrCpy $ValidateOk "0"
    StrCpy $ValidateReason "不能直接安装到网络共享根目录：$INSTDIR。请在共享里建一个文件夹再装，例如 \\服务器\共享\${APP_NAME}。"
    Return
  ${EndIf}
  !insertmacro ForbiddenPrefix "$WINDIR" "Windows"
  !insertmacro ForbiddenPrefix "$PROGRAMFILES" "Program Files"
  !insertmacro ForbiddenPrefix "$PROGRAMFILES64" "Program Files"
FunctionEnd

; 探测 $ProbeDir 能否创建并写入（结果 $ProbeOk）。探针是唯一临时文件，写完即删。
Function ProbeWritableDir
  StrCpy $ProbeOk "0"
  ${If} $ProbeDir == ""
    Return
  ${EndIf}
  ClearErrors
  CreateDirectory "$ProbeDir"
  ${If} ${Errors}
    Return
  ${EndIf}
  ${IfNot} ${FileExists} "$ProbeDir\*.*"
    Return
  ${EndIf}
  ClearErrors
  GetTempFileName $R0 "$ProbeDir"
  ${If} ${Errors}
    Return
  ${EndIf}
  ${If} $R0 == ""
    Return
  ${EndIf}
  ClearErrors
  FileOpen $R1 $R0 a
  ${If} ${Errors}
    Delete $R0
    Return
  ${EndIf}
  FileWrite $R1 "write-test"
  FileClose $R1
  Delete $R0
  StrCpy $ProbeOk "1"
  ClearErrors
FunctionEnd

Function ChooseCandidateDrive
  StrCpy $ChosenDir ""
  !insertmacro TryDrive "D"
  !insertmacro TryDrive "E"
  !insertmacro TryDrive "F"
FunctionEnd

; ---------- 用户数据备份/恢复 ----------
; 覆盖写入前把小文件和 presets 备份到 %TEMP% 唯一目录，装完恢复（用户版本优先于
; 包内同名文件）；outputs/imports 不进包、不清理，原地保留，不做大文件拷贝。
Function RestoreUserData
  StrCpy $RestoreOk "1"
  StrCpy $RestoreDone "1"
  ${If} $BackupDir == ""
    Return
  ${EndIf}
  ${IfNot} ${FileExists} "$BackupDir\*.*"
    Return
  ${EndIf}
  CreateDirectory "$INSTDIR"
  !insertmacro RestoreFile "license.txt"
  !insertmacro RestoreFile "license_state.json"
  !insertmacro RestoreFile "ui_state.json"
  !insertmacro RestoreFile "tutorial_done.json"
  !insertmacro RestoreFile "timeline_autosave.json"
  !insertmacro RestoreFile "editor_prefs.json"
  ${If} ${FileExists} "$BackupDir\presets\*.json"
    CreateDirectory "$INSTDIR\presets"
    ClearErrors
    CopyFiles /SILENT "$BackupDir\presets\*.*" "$INSTDIR\presets\"
    ${If} ${Errors}
      StrCpy $RestoreOk "0"
      StrCpy $LogMsg "恢复 presets 失败（备份仍在 $BackupDir\presets）"
      Call LogLine
    ${Else}
      StrCpy $LogMsg "已恢复 presets（自定义预设优先于包内同名预设）"
      Call LogLine
    ${EndIf}
  ${EndIf}
FunctionEnd

; 统一失败出口：恢复用户数据、写日志、定退出码；交互弹窗说明原因，
; 静默靠 /SD IDOK 不弹窗阻塞。调用前设置 $FailReason / $FailCode。
Function FailInstall
  ${If} $FailCode == ""
    StrCpy $FailCode "1"
  ${EndIf}
  StrCpy $LogMsg "安装失败（退出码 $FailCode）：$FailReason"
  Call LogLine
  ${If} $BackupDir != ""
    ${If} $RestoreDone != "1"
      Call RestoreUserData
    ${EndIf}
    ${If} $RestoreOk == "1"
      RMDir /r "$BackupDir"
      ${If} ${FileExists} "$BackupDir\*.*"
        Sleep 500
        RMDir /r "$BackupDir"
      ${EndIf}
      ${If} ${FileExists} "$BackupDir\*.*"
        StrCpy $LogMsg "警告：临时备份目录未能删除（内含卡密副本），请手动删除：$BackupDir"
        Call LogLine
        StrCpy $FailReason "$FailReason$\r$\n$\r$\n临时备份目录未能自动删除（内含卡密副本），请手动删除：$BackupDir"
      ${Else}
        StrCpy $BackupDir ""
      ${EndIf}
    ${Else}
      StrCpy $FailReason "$FailReason$\r$\n$\r$\n用户数据备份保留在：$BackupDir$\r$\n请勿删除，可手动把其中文件拷回 $INSTDIR。"
    ${EndIf}
  ${EndIf}
  StrCpy $LogMsg "失败日志文件：$LogFile"
  Call LogLine
  SetErrorLevel $FailCode
  MessageBox MB_OK|MB_ICONSTOP "安装失败，未完成。$\r$\n$\r$\n$FailReason$\r$\n$\r$\n安装目录：$INSTDIR$\r$\n日志文件：$LogFile$\r$\n$\r$\n请按上面原因处理后重新运行安装程序。卡密、素材、成片等用户数据不会被删除。" /SD IDOK
  Abort
FunctionEnd

Function BackupUserData
  StrCpy $BackupOk "1"
  StrCpy $RestoreOk "1"
  StrCpy $RestoreDone "0"
  GetTempFileName $BackupDir
  Delete $BackupDir
  CreateDirectory "$BackupDir"
  ${IfNot} ${FileExists} "$BackupDir\*.*"
    StrCpy $BackupDir ""
    StrCpy $FailReason "无法在临时目录创建用户数据备份目录，安装已中止以免覆盖卡密等数据。请清理 %TEMP% 后重试。"
    StrCpy $FailCode "14"
    Call FailInstall
  ${EndIf}
  StrCpy $LogMsg "用户数据备份目录：$BackupDir"
  Call LogLine
  !insertmacro BackupFile "license.txt"
  !insertmacro BackupFile "license_state.json"
  !insertmacro BackupFile "ui_state.json"
  !insertmacro BackupFile "tutorial_done.json"
  !insertmacro BackupFile "timeline_autosave.json"
  !insertmacro BackupFile "editor_prefs.json"
  ${If} ${FileExists} "$INSTDIR\presets\*.json"
    CreateDirectory "$BackupDir\presets"
    ClearErrors
    CopyFiles /SILENT "$INSTDIR\presets\*.*" "$BackupDir\presets\"
    ${If} ${Errors}
      StrCpy $BackupOk "0"
      StrCpy $LogMsg "备份 presets 失败"
      Call LogLine
    ${Else}
      StrCpy $LogMsg "已备份 presets"
      Call LogLine
    ${EndIf}
  ${EndIf}
  ${If} $BackupOk != "1"
    StrCpy $FailReason "备份现有卡密/状态/预设失败，安装已中止，未覆盖任何用户数据。可能原因：文件被占用或磁盘已满。请关闭旧版、清理磁盘后重试。"
    StrCpy $FailCode "14"
    Call FailInstall
  ${EndIf}
FunctionEnd

; ---------- 启动软件 ----------
Function LaunchApp
  ${If} $NoLaunch == "1"
    StrCpy $LogMsg "已指定 /NOLAUNCH，装完不自动打开软件"
    Call LogLine
    Return
  ${EndIf}
  ${IfNot} ${FileExists} "$INSTDIR\run.bat"
    StrCpy $LogMsg "警告：启动脚本不存在，无法自动打开：$INSTDIR\run.bat"
    Call LogLine
    Return
  ${EndIf}
  SetOutPath "$INSTDIR"
  ClearErrors
  ExecShell "open" "$INSTDIR\run.bat" "" SW_SHOWNORMAL
  ${If} ${Errors}
    StrCpy $LogMsg "警告：自动打开软件失败，请双击桌面快捷方式打开：$INSTDIR\run.bat"
    Call LogLine
  ${Else}
    StrCpy $LogMsg "已自动打开软件：$INSTDIR\run.bat"
    Call LogLine
  ${EndIf}
  ClearErrors
FunctionEnd

; ---------- 关闭旧版进程 / 清只读（安装与卸载共用宏） ----------
; 只杀 $KillDir 目录内的已知软件进程（python/pythonw/ffmpeg/ffprobe，
; 可执行文件在目录内，或命令行明确在跑该目录的 gui.py/app.py），
; 不误杀其他 python；同名前缀的兄弟目录（如 AI批量混剪-old）不会误杀。
; 目录路径以参数传入 PowerShell，空格/中文/单引号/$ 都安全；脚本本身纯 ASCII。
!macro KillAppFunc UN
Function ${UN}KillRunningApp
  DetailPrint "正在关闭运行中的 ${APP_NAME}（如有）：$KillDir"
  GetTempFileName $R0
  FileOpen $R1 $R0 w
  FileWrite $R1 "param([string]$$InstallDir)$\r$\n"
  FileWrite $R1 "$$ErrorActionPreference = 'SilentlyContinue'$\r$\n"
  FileWrite $R1 "$$dir = [IO.Path]::GetFullPath($$InstallDir).TrimEnd('\') + '\'$\r$\n"
  FileWrite $R1 "$$names = @('python.exe','pythonw.exe','ffmpeg.exe','ffprobe.exe')$\r$\n"
  FileWrite $R1 "function Get-AppProcs {$\r$\n"
  FileWrite $R1 "  Get-CimInstance Win32_Process | Where-Object {$\r$\n"
  FileWrite $R1 "    if ($$names -notcontains $$_.Name) { return $$false }$\r$\n"
  FileWrite $R1 "    if ($$_.ProcessId -eq $$PID) { return $$false }$\r$\n"
  FileWrite $R1 "    if ($$_.ExecutablePath -and $$_.ExecutablePath.StartsWith($$dir, [System.StringComparison]::OrdinalIgnoreCase)) { return $$true }$\r$\n"
  FileWrite $R1 "    if ($$_.CommandLine -and $$_.CommandLine.IndexOf($$dir + 'gui.py', [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { return $$true }$\r$\n"
  FileWrite $R1 "    if ($$_.CommandLine -and $$_.CommandLine.IndexOf($$dir + 'app.py', [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { return $$true }$\r$\n"
  FileWrite $R1 "    return $$false$\r$\n"
  FileWrite $R1 "  }$\r$\n"
  FileWrite $R1 "}$\r$\n"
  FileWrite $R1 "for ($$attempt = 0; $$attempt -lt 6; $$attempt++) {$\r$\n"
  FileWrite $R1 "  $$procs = @(Get-AppProcs)$\r$\n"
  FileWrite $R1 "  if ($$procs.Count -eq 0) { break }$\r$\n"
  FileWrite $R1 "  foreach ($$p in $$procs) {$\r$\n"
  FileWrite $R1 "    Write-Output ('Killing PID ' + $$p.ProcessId + ' ' + $$p.Name + ' ' + $$p.ExecutablePath)$\r$\n"
  FileWrite $R1 "    Stop-Process -Id $$p.ProcessId -Force -ErrorAction SilentlyContinue$\r$\n"
  FileWrite $R1 "  }$\r$\n"
  FileWrite $R1 "  Start-Sleep -Milliseconds 800$\r$\n"
  FileWrite $R1 "}$\r$\n"
  FileWrite $R1 "$$left = @(Get-AppProcs)$\r$\n"
  FileWrite $R1 "if ($$left.Count -gt 0) {$\r$\n"
  FileWrite $R1 "  foreach ($$p in $$left) { Write-Output ('Still running PID ' + $$p.ProcessId + ' ' + $$p.Name + ' ' + $$p.ExecutablePath) }$\r$\n"
  FileWrite $R1 "  exit 2$\r$\n"
  FileWrite $R1 "}$\r$\n"
  FileWrite $R1 "Write-Output 'No running app process in install dir.'$\r$\n"
  FileWrite $R1 "exit 0$\r$\n"
  FileClose $R1
  nsExec::ExecToStack 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$R0" -InstallDir "$KillDir"'
  Pop $KillExit
  Pop $KillOutput
  Delete $R0
  Sleep 500
FunctionEnd
!macroend
!insertmacro KillAppFunc ""
!insertmacro KillAppFunc "un."

; 清目标目录只读/隐藏/系统属性（旧文件带只读时覆盖写会失败）；
; outputs/imports 是用户大文件目录，不动其属性、也不遍历，避免拖慢和改用户文件。
!macro ClearReadOnlyFunc UN
Function ${UN}ClearReadOnly
  DetailPrint "正在清除旧文件只读属性：$INSTDIR"
  GetTempFileName $R0
  FileOpen $R1 $R0 w
  FileWrite $R1 "param([string]$$InstallDir)$\r$\n"
  FileWrite $R1 "$$ErrorActionPreference = 'SilentlyContinue'$\r$\n"
  FileWrite $R1 "$$dir = [IO.Path]::GetFullPath($$InstallDir).TrimEnd('\')$\r$\n"
  FileWrite $R1 "$$count = 0$\r$\n"
  FileWrite $R1 "$$failed = 0$\r$\n"
  FileWrite $R1 "function Clear-Attrs($$item) {$\r$\n"
  FileWrite $R1 "  try {$\r$\n"
  FileWrite $R1 "    $$clear = [IO.FileAttributes]::ReadOnly -bor [IO.FileAttributes]::Hidden -bor [IO.FileAttributes]::System$\r$\n"
  FileWrite $R1 "    if ($$item.Attributes -band $$clear) {$\r$\n"
  FileWrite $R1 "      $$item.Attributes = $$item.Attributes -band (-bnot $$clear)$\r$\n"
  FileWrite $R1 "      $$script:count++$\r$\n"
  FileWrite $R1 "    }$\r$\n"
  FileWrite $R1 "  } catch { $$script:failed++ }$\r$\n"
  FileWrite $R1 "}$\r$\n"
  FileWrite $R1 "$$root = Get-Item -LiteralPath $$dir -Force -ErrorAction SilentlyContinue$\r$\n"
  FileWrite $R1 "if (-not $$root) { Write-Output 'Install dir does not exist yet.'; exit 0 }$\r$\n"
  FileWrite $R1 "Clear-Attrs $$root$\r$\n"
  FileWrite $R1 "Get-ChildItem -LiteralPath $$dir -Force -ErrorAction SilentlyContinue | Where-Object { $$_.Name -ne 'outputs' -and $$_.Name -ne 'imports' } | ForEach-Object {$\r$\n"
  FileWrite $R1 "  Clear-Attrs $$_$\r$\n"
  FileWrite $R1 "  if ($$_.PSIsContainer -and -not ($$_.Attributes -band [IO.FileAttributes]::ReparsePoint)) {$\r$\n"
  FileWrite $R1 "    Get-ChildItem -LiteralPath $$_.FullName -Recurse -Force -ErrorAction SilentlyContinue | ForEach-Object { Clear-Attrs $$_ }$\r$\n"
  FileWrite $R1 "  }$\r$\n"
  FileWrite $R1 "}$\r$\n"
  FileWrite $R1 "Write-Output ('Cleared readonly/hidden/system on ' + $$count + ' items, failed ' + $$failed + '.')$\r$\n"
  FileWrite $R1 "if ($$failed -gt 0) { exit 2 }$\r$\n"
  FileWrite $R1 "exit 0$\r$\n"
  FileClose $R1
  nsExec::ExecToStack 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$R0" -InstallDir "$INSTDIR"'
  Pop $ClearExit
  Pop $ClearOutput
  Delete $R0
FunctionEnd
!macroend
!insertmacro ClearReadOnlyFunc ""
!insertmacro ClearReadOnlyFunc "un."

; ---------- 安装前检查 ----------
; 写入前验：路径合法、目录可创建可写、磁盘空间、关键旧文件未被占用。
; 不行就在写入前明确失败，不装到一半留半成品。
Function CheckWritable
  StrCpy $NormPath $INSTDIR
  Call NormalizePath
  StrCpy $INSTDIR $NormPath
  Call ValidateInstDir
  ${If} $ValidateOk != "1"
    StrCpy $FailReason $ValidateReason
    StrCpy $FailCode "13"
    Call FailInstall
  ${EndIf}
  StrLen $R0 $INSTDIR
  ${If} $R0 > 160
    StrCpy $LogMsg "警告：安装路径较长（$R0 个字符），软件内部深层文件可能接近 Windows 路径长度上限：$INSTDIR"
    Call LogLine
  ${EndIf}
  StrCpy $ProbeDir $INSTDIR
  Call ProbeWritableDir
  ${If} $ProbeOk != "1"
    StrCpy $FailReason "安装目录不可写：$\r$\n$INSTDIR$\r$\n$\r$\n可能原因：该盘/文件夹对当前用户没有写入权限、是只读介质，或被杀毒软件拦截。$\r$\n请换一个当前用户可写的目录（建议 D:\${APP_NAME}），或先给该文件夹添加当前用户的写入权限后重试。不要装到 Windows / Program Files 目录。"
    StrCpy $FailCode "10"
    Call FailInstall
  ${EndIf}
  StrCpy $LogMsg "安装目录可写：$INSTDIR"
  Call LogLine
  ClearErrors
  StrCpy $R1 $INSTDIR 3
  ${DriveSpace} $R1 "/D=F /S=M" $R0
  ${If} ${Errors}
    StrCpy $LogMsg "未能读取目标盘剩余空间，跳过空间检查：$INSTDIR"
    Call LogLine
  ${ElseIf} $R0 < 100
    StrCpy $FailReason "目标盘剩余空间不足（约 $R0 MB）：$INSTDIR$\r$\n请清理磁盘或换一个盘安装。"
    StrCpy $FailCode "12"
    Call FailInstall
  ${ElseIf} $R0 < 1024
    StrCpy $LogMsg "警告：目标盘剩余空间约 $R0 MB，迁移成片/素材时可能不够：$INSTDIR"
    Call LogLine
  ${Else}
    StrCpy $LogMsg "目标盘剩余空间约 $R0 MB"
    Call LogLine
  ${EndIf}
  ClearErrors
  StrCpy $LockedFiles ""
  !insertmacro TestLocked "gui.py"
  !insertmacro TestLocked "app.py"
  !insertmacro TestLocked "core2.py"
  !insertmacro TestLocked "run.bat"
  !insertmacro TestLocked "README.md"
  !insertmacro TestLocked "assets\app_icon.ico"
  !insertmacro TestLocked "python\pythonw.exe"
  !insertmacro TestLocked "ffmpeg\bin\ffmpeg.exe"
  !insertmacro TestLocked "Uninstall.exe"
  ${If} $LockedFiles != ""
    StrCpy $FailReason "旧版文件仍被占用，无法覆盖写入：$LockedFiles$\r$\n$\r$\n已尝试自动关闭运行中的 ${APP_NAME} 并清除只读属性，但文件仍被锁。可能原因：旧版以管理员身份运行（当前安装程序无权关闭）、杀毒软件占用，或文件权限受限。$\r$\n请手动关闭 ${APP_NAME}（含托盘/后台进程）后重新运行安装程序，或换一个安装目录。"
    StrCpy $FailCode "11"
    Call FailInstall
  ${EndIf}
  StrCpy $LogMsg "关键旧文件占用检查通过"
  Call LogLine
FunctionEnd

; ---------- 旧位置数据迁移 ----------
Function MigrateOldData
  StrCpy $MigrateWarn "0"
  ${If} $OldDir == ""
    Return
  ${EndIf}
  ${If} $OldDir == $INSTDIR
    Return
  ${EndIf}
  ${IfNot} ${FileExists} "$OldDir\*.*"
    Return
  ${EndIf}
  StrCpy $LogMsg "检测到旧位置 $OldDir，开始补齐迁移用户数据到 $INSTDIR（只补缺失，旧目录保留）"
  Call LogLine
  !insertmacro MigrateFile "license.txt"
  !insertmacro MigrateFile "license_state.json"
  !insertmacro MigrateFile "ui_state.json"
  !insertmacro MigrateFile "tutorial_done.json"
  !insertmacro MigrateFile "timeline_autosave.json"
  !insertmacro MigrateFile "editor_prefs.json"
  ; presets 只补缺失的自定义预设，不用旧版内置预设覆盖新版内置预设
  ${If} ${FileExists} "$OldDir\presets\*.json"
    CreateDirectory "$INSTDIR\presets"
    ClearErrors
    FindFirst $0 $1 "$OldDir\presets\*.json"
    ${IfNot} ${Errors}
      migrate_preset_loop:
        StrCmp $1 "" migrate_preset_done
        ${IfNot} ${FileExists} "$INSTDIR\presets\$1"
          ClearErrors
          CopyFiles /SILENT "$OldDir\presets\$1" "$INSTDIR\presets\$1"
          ${If} ${Errors}
            StrCpy $MigrateWarn "1"
            StrCpy $LogMsg "迁移自定义预设失败：$1（旧文件仍在 $OldDir\presets）"
            Call LogLine
          ${Else}
            StrCpy $LogMsg "已迁移自定义预设：$1"
            Call LogLine
          ${EndIf}
        ${EndIf}
        FindNext $0 $1
        Goto migrate_preset_loop
      migrate_preset_done:
      FindClose $0
    ${EndIf}
  ${EndIf}
  !insertmacro MigrateDir "outputs"
  !insertmacro MigrateDir "imports"
  !insertmacro MigrateDir "knowledge_packs"
  !insertmacro MigrateDir "extensions"
  !insertmacro MigrateDir "AI作品"
  ${If} $MigrateWarn == "1"
    StrCpy $LogMsg "警告：部分用户数据未能迁移，旧数据仍完整保留在 $OldDir，可手动拷贝；软件本体已安装成功。"
    Call LogLine
  ${Else}
    StrCpy $LogMsg "旧位置用户数据迁移完成，旧目录 $OldDir 可确认无误后手动删除"
    Call LogLine
  ${EndIf}
  ClearErrors
FunctionEnd

; ---------- 残留清理 ----------
; 清除旧版本残留垃圾。保留：license.txt、license_state.json、ui_state.json、
; tutorial_done.json、timeline_autosave.json、outputs、imports、presets。
; 注意：根目录 .py 白名单必须与新版程序文件同步，新增根目录 .py 时要加进白名单，
; 否则装完会被当旧残留删掉。
; 安装前自动卸载/清理旧版程序文件（$CleanDir 传参）：只清确认是本软件旧版的
; 目录（有 gui.py+version.py 或 Uninstall.exe），新目录/别人的文件夹一律不动，
; 防误删。保留全部用户数据：卡密/状态/偏好/presets/outputs/imports/
; knowledge_packs/extensions/AI作品，只删程序本体与残留垃圾。
Function CleanOldProgramFiles
  ${If} $CleanDir == ""
    Return
  ${EndIf}
  ${IfNot} ${FileExists} "$CleanDir\gui.py"
  ${AndIfNot} ${FileExists} "$CleanDir\Uninstall.exe"
    StrCpy $LogMsg "目录不是旧版安装目录，跳过装前清理：$CleanDir"
    Call LogLine
    Return
  ${EndIf}
  StrCpy $LogMsg "安装前自动清理旧版程序文件（用户数据保留）：$CleanDir"
  Call LogLine
  RMDir /r "$CleanDir\python"
  RMDir /r "$CleanDir\ffmpeg"
  RMDir /r "$CleanDir\assets"
  RMDir /r "$CleanDir\models"
  RMDir /r "$CleanDir\asr"
  RMDir /r "$CleanDir\updates"
  RMDir /r "$CleanDir\tmp"
  RMDir /r "$CleanDir\cache"
  RMDir /r "$CleanDir\core2_logs"
  RMDir /r "$CleanDir\__pycache__"
  Delete "$CleanDir\*.py"
  Delete "$CleanDir\*.pyc"
  Delete "$CleanDir\*.pyo"
  Delete "$CleanDir\run.bat"
  Delete "$CleanDir\start.bat"
  Delete "$CleanDir\cloud_config.json"
  Delete "$CleanDir\update.json"
  Delete "$CleanDir\mobile_update.json"
  Delete "$CleanDir\使用说明.txt"
  Delete "$CleanDir\README.md"
  Delete "$CleanDir\install.log"
  Delete "$CleanDir\*.part"
  Delete "$CleanDir\*.tmp"
  Delete "$CleanDir\Uninstall.exe"
  ClearErrors
  StrCpy $LogMsg "旧版程序文件清理完成（卡密/素材/成片/预设/知识包/扩充保留）：$CleanDir"
  Call LogLine
FunctionEnd

Function CleanResiduals
  StrCpy $LogMsg "正在清除旧版本残留垃圾（卡密、状态、素材、成片、自定义预设保留）"
  Call LogLine
  RMDir /r "$INSTDIR\updates"
  RMDir /r "$INSTDIR\tmp"
  RMDir /r "$INSTDIR\cache"
  RMDir /r "$INSTDIR\core2_logs"
  RMDir /r "$INSTDIR\__pycache__"
  Delete "$INSTDIR\*.pyc"
  Delete "$INSTDIR\*.pyo"
  Delete "$INSTDIR\*.part"
  Delete "$INSTDIR\*.tmp"
  Delete "$INSTDIR\*.log"
  ClearErrors
  FindFirst $0 $1 "$INSTDIR\*.py"
  ${IfNot} ${Errors}
    loop_py:
      StrCmp $1 "" done_py
      StrCmp $1 "app.py" next_py
      StrCmp $1 "core2.py" next_py
      StrCmp $1 "gui.py" next_py
      StrCmp $1 "license_core.py" next_py
      StrCmp $1 "update_check.py" next_py
      StrCmp $1 "version.py" next_py
      StrCpy $LogMsg "清除旧版程序文件：$1"
      Call LogLine
      Delete "$INSTDIR\$1"
      next_py:
      FindNext $0 $1
      Goto loop_py
    done_py:
    FindClose $0
  ${EndIf}
  ClearErrors
  StrCpy $LogMsg "残留清理完成"
  Call LogLine
FunctionEnd

Function VerifyInstalled
  StrCpy $VerifyOk "1"
  StrCpy $VerifyMissing ""
  !insertmacro CheckRequired "run.bat"
  !insertmacro CheckRequired "gui.py"
  !insertmacro CheckRequired "assets\app_icon.ico"
  !insertmacro CheckRequired "python\pythonw.exe"
  ${If} $VerifyOk != "1"
    StrCpy $FailReason "安装包不完整，关键文件缺失：$VerifyMissing$\r$\n请重新下载安装包后重试，用户数据未被删除。"
    StrCpy $FailCode "16"
    Call FailInstall
  ${EndIf}
  StrCpy $LogMsg "关键文件完整性检查通过（run.bat/gui.py/图标/pythonw）"
  Call LogLine
FunctionEnd

; ---------- 页面回调 ----------
; 目录页点「下一步」时先验合法+可写，不行就留在本页改目录，不等装到一半才失败
Function DirectoryLeave
  StrCpy $NormPath $INSTDIR
  Call NormalizePath
  StrCpy $INSTDIR $NormPath
  Call ValidateInstDir
  ${If} $ValidateOk != "1"
    StrCpy $LogMsg "目录页校验不通过：$ValidateReason"
    Call LogLine
    MessageBox MB_OK|MB_ICONSTOP "$ValidateReason" /SD IDOK
    Abort
  ${EndIf}
  StrCpy $ProbeDir $INSTDIR
  Call ProbeWritableDir
  ${If} $ProbeOk != "1"
    StrCpy $LogMsg "目录页写入探测失败：$INSTDIR"
    Call LogLine
    MessageBox MB_OK|MB_ICONSTOP "安装目录不可写：$\r$\n$INSTDIR$\r$\n$\r$\n可能原因：该盘/文件夹对当前用户没有写入权限、是只读介质，或被杀毒软件拦截。$\r$\n请换一个当前用户可写的目录（建议 D:\${APP_NAME}），或先给该文件夹添加当前用户的写入权限。" /SD IDOK
    Abort
  ${EndIf}
  StrCpy $LogMsg "用户确认安装目录：$INSTDIR"
  Call LogLine
FunctionEnd

; 目录输入实时校验：不合法时禁用「下一步」（只验语法，不创建不探测）
Function .onVerifyInstDir
  Call ValidateInstDir
  ${If} $ValidateOk != "1"
    Abort
  ${EndIf}
FunctionEnd

; ---------- 初始化 ----------
Function .onInit
  SetShellVarContext current
  StrCpy $OldDir ""
  StrCpy $ExplicitDir "0"
  StrCpy $SilentMode "0"
  StrCpy $NoLaunch "0"
  StrCpy $CmdDirValue ""
  StrCpy $BackupDir ""
  StrCpy $RestoreOk "1"
  StrCpy $RestoreDone "0"
  StrCpy $FailReason ""
  StrCpy $FailCode ""
  StrCpy $UserAborted "0"
  StrCpy $MigrateWarn "0"
  ; 解析命令行：/SILENT /VERYSILENT（Inno 风格）与 NSIS 原生 /S 都进静默
  ${GetParameters} $CmdParams
  StrCpy $R1 "0"
  !insertmacro CheckFlag "/SILENT" $R1
  !insertmacro CheckFlag "/silent" $R1
  !insertmacro CheckFlag "/VERYSILENT" $R1
  !insertmacro CheckFlag "/verysilent" $R1
  ${If} $R1 == "1"
    SetSilent silent
  ${EndIf}
  IfSilent 0 +2
    StrCpy $SilentMode "1"
  !insertmacro CheckFlag "/NOLAUNCH" $NoLaunch
  !insertmacro CheckFlag "/nolaunch" $NoLaunch
  ; /DIR="路径" /INSTDIR="路径"（支持空格/中文）；/D= 已由 NSIS 写进 $INSTDIR
  ClearErrors
  ${GetOptions} $CmdParams "/DIR=" $CmdDirValue
  ${If} ${Errors}
    ClearErrors
    ${GetOptions} $CmdParams "/INSTDIR=" $CmdDirValue
    ${If} ${Errors}
      StrCpy $CmdDirValue ""
    ${EndIf}
  ${EndIf}
  ClearErrors
  Call InitLog
  StrCpy $LogMsg "启动安装：版本 v${APP_VERSION}，静默模式 $SilentMode，不自动打开 $NoLaunch，命令行参数：$CmdParams"
  Call LogLine
  ; 旧位置（注册表），规范化后备用
  ReadRegStr $OldDir HKCU "Software\${APP_NAME}" "InstallDir"
  ${If} $OldDir == ""
    ReadRegStr $OldDir HKCU "${UNINST_KEY}" "InstallLocation"
  ${EndIf}
  ${If} $OldDir != ""
    StrCpy $NormPath $OldDir
    Call NormalizePath
    StrCpy $OldDir $NormPath
  ${EndIf}
  ; 显式目录优先：/DIR= 最优先，其次 /D=（$INSTDIR 已被 NSIS 替换占位符）
  ${If} $CmdDirValue != ""
    StrCpy $INSTDIR $CmdDirValue
    StrCpy $ExplicitDir "1"
  ${ElseIf} $INSTDIR != "${INSTDIR_PLACEHOLDER}"
    StrCpy $ExplicitDir "1"
  ${EndIf}
  ${If} $ExplicitDir == "1"
    StrCpy $NormPath $INSTDIR
    Call NormalizePath
    StrCpy $INSTDIR $NormPath
    StrCpy $LogMsg "使用命令行显式指定目录：$INSTDIR（旧位置：$OldDir）"
    Call LogLine
    Return
  ${EndIf}
  ; 无显式目录：按旧位置/候选盘决定默认目录
  ${If} $OldDir != ""
  ${AndIf} ${FileExists} "$OldDir\*.*"
    StrCpy $R0 $OldDir 1
    ${If} $R0 != "C"
      StrCpy $INSTDIR $OldDir
      StrCpy $LogMsg "已有旧版在非 C 盘，默认装回原位置覆盖：$INSTDIR"
      Call LogLine
      Return
    ${EndIf}
    Call ChooseCandidateDrive
    ${If} $ChosenDir != ""
      StrCpy $INSTDIR $ChosenDir
      StrCpy $LogMsg "已有旧版在 C 盘（$OldDir），默认迁到 $INSTDIR，用户数据将补齐迁移"
      Call LogLine
    ${Else}
      StrCpy $INSTDIR $OldDir
      StrCpy $LogMsg "已有旧版在 C 盘且无可写其它盘，默认装回原位置覆盖：$INSTDIR"
      Call LogLine
    ${EndIf}
    Return
  ${EndIf}
  Call ChooseCandidateDrive
  ${If} $ChosenDir != ""
    StrCpy $INSTDIR $ChosenDir
  ${Else}
    StrCpy $INSTDIR "$LOCALAPPDATA\${APP_NAME}"
    StrCpy $LogMsg "D/E/F 均不存在或不可写，回落用户目录：$INSTDIR"
    Call LogLine
  ${EndIf}
  StrCpy $LogMsg "默认安装目录：$INSTDIR（旧位置：$OldDir）"
  Call LogLine
  ClearErrors
FunctionEnd

Function OnUserAbortCustom
  ; MUI_CUSTOMFUNCTION_ABORT 钩子：由 MUI2 生成的 .onUserAbort 调用，
  ; 不要改回 .onUserAbort（与 MUI2 自动生成的同名函数重复定义，makensis 报错）。
  ; 取消确认（静默时 /SD 直接确认不阻塞）；
  ; 点「否」Abort 阻止退出，点「是」置标志写日志后正常取消。
  MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "确定要取消 ${APP_NAME} 的安装吗？" /SD IDYES IDYES user_abort_confirmed
  Abort
  user_abort_confirmed:
  StrCpy $UserAborted "1"
  StrCpy $LogMsg "用户取消安装"
  Call LogLine
FunctionEnd

Function .onInstSuccess
  StrCpy $LogMsg "安装成功：${APP_NAME} v${APP_VERSION} -> $INSTDIR"
  Call LogLine
  SetErrorLevel 0
  ; 静默装完自动打开；交互安装由完成页「立即运行」勾选框负责，避免双开
  ${If} $SilentMode == "1"
    Call LaunchApp
  ${EndIf}
FunctionEnd

Function .onInstFailed
  ${If} $UserAborted == "1"
    StrCpy $LogMsg "安装已取消，未完成。日志：$LogFile"
    Call LogLine
    SetErrorLevel 2
    Return
  ${EndIf}
  ${If} $FailReason != ""
    ; FailInstall 已写日志并（交互时）弹窗，这里只定退出码
    StrCpy $LogMsg "安装失败已记录，日志：$LogFile"
    Call LogLine
    ${If} $FailCode == ""
      StrCpy $FailCode "1"
    ${EndIf}
    SetErrorLevel $FailCode
    Return
  ${EndIf}
  ; 文件写入中途失败等未走 FailInstall 的路径：恢复用户数据、写日志、明确原因
  StrCpy $FailReason "安装文件写入失败或被中断。可能原因：旧版进程/杀毒软件占用文件、安装目录权限不足、磁盘已满，或安装包损坏。$\r$\n请关闭 ${APP_NAME} 后重新运行安装程序；仍失败请换一个当前用户可写的目录（建议 D:\${APP_NAME}），并查看日志。"
  StrCpy $FailCode "15"
  StrCpy $LogMsg "安装失败（退出码 $FailCode）：$FailReason"
  Call LogLine
  ${If} $BackupDir != ""
    ${If} $RestoreDone != "1"
      Call RestoreUserData
    ${EndIf}
    ${If} $RestoreOk == "1"
      RMDir /r "$BackupDir"
      StrCpy $BackupDir ""
    ${Else}
      StrCpy $FailReason "$FailReason$\r$\n$\r$\n用户数据备份保留在：$BackupDir$\r$\n请勿删除，可手动把其中文件拷回 $INSTDIR。"
    ${EndIf}
  ${EndIf}
  SetErrorLevel $FailCode
  MessageBox MB_OK|MB_ICONSTOP "安装失败，未完成。$\r$\n$\r$\n$FailReason$\r$\n$\r$\n安装目录：$INSTDIR$\r$\n日志文件：$LogFile" /SD IDOK
FunctionEnd

; ---------- 主安装 ----------
Section "主程序" SecMain
  SectionIn RO
  SetShellVarContext current
  StrCpy $NormPath $INSTDIR
  Call NormalizePath
  StrCpy $INSTDIR $NormPath
  StrCpy $LogMsg "开始安装到：$INSTDIR（旧位置：$OldDir，显式指定：$ExplicitDir，静默：$SilentMode）"
  Call LogLine
  ; 先关旧版进程（安装目录 + 注册表旧位置，都是本软件进程）、清只读、验可写
  StrCpy $KillDir $INSTDIR
  Call KillRunningApp
  StrCpy $LogMsg "关闭安装目录进程结果（退出码 $KillExit）：$KillOutput"
  Call LogLine
  ${If} $OldDir != ""
  ${AndIf} $OldDir != $INSTDIR
    StrCpy $KillDir $OldDir
    Call KillRunningApp
    StrCpy $LogMsg "关闭旧位置进程结果（退出码 $KillExit）：$KillOutput"
    Call LogLine
  ${EndIf}
  Call ClearReadOnly
  StrCpy $LogMsg "清只读属性结果（退出码 $ClearExit）：$ClearOutput"
  Call LogLine
  Call CheckWritable
  ; 先备份用户数据，再自动卸载清理旧版程序文件，然后写新版
  Call BackupUserData
  StrCpy $CleanDir $INSTDIR
  Call CleanOldProgramFiles
  SetOutPath "$INSTDIR"
  SetOverwrite on
  StrCpy $LogMsg "正在写入程序文件到 $INSTDIR（用户数据目录 outputs/imports 不覆盖）"
  Call LogLine
  ClearErrors
  File /r /x license.txt /x license_state.json /x ui_state.json /x tutorial_done.json /x timeline_autosave.json /x editor_prefs.json /x outputs /x imports /x knowledge_packs /x extensions /x AI作品 /x cache /x tmp /x core2_logs /x updates "${SRC_DIR}\*.*"
  ${If} ${Errors}
    StrCpy $FailReason "程序文件写入失败。可能原因：文件被旧版进程/杀毒软件占用、目录权限不足、磁盘已满，或安装包损坏。$\r$\n请关闭 ${APP_NAME} 后重试；仍失败请换一个当前用户可写的目录（建议 D:\${APP_NAME}）。"
    StrCpy $FailCode "15"
    Call FailInstall
  ${EndIf}
  ClearErrors
  ; 恢复用户数据（用户版本优先），再验关键文件、迁移旧数据、清残留
  Call RestoreUserData
  ${If} $RestoreOk != "1"
    StrCpy $FailReason "程序文件已写入，但恢复卡密/状态/预设失败。备份仍保留，请按下面路径手动拷回后打开软件。"
    StrCpy $FailCode "14"
    Call FailInstall
  ${EndIf}
  Call VerifyInstalled
  Call MigrateOldData
  ${If} $OldDir != ""
  ${AndIf} $OldDir != $INSTDIR
    StrCpy $CleanDir $OldDir
    Call CleanOldProgramFiles
  ${EndIf}
  Call CleanResiduals
  CreateDirectory "$INSTDIR\outputs"
  CreateDirectory "$INSTDIR\imports"
  CreateDirectory "$INSTDIR\presets"
  CreateDirectory "$INSTDIR\knowledge_packs"
  CreateDirectory "$INSTDIR\extensions"
  ; 快捷方式：指向启动脚本，图标跟软件图标一致，工作目录为安装目录
  SetOutPath "$INSTDIR"
  StrCpy $R0 "$INSTDIR\assets\app_icon.ico"
  Delete "$DESKTOP\${APP_NAME}.lnk"
  ClearErrors
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\run.bat" "" "$R0" 0 SW_SHOWNORMAL "" "${APP_NAME}"
  ${If} ${Errors}
    StrCpy $LogMsg "警告：桌面快捷方式创建失败：$DESKTOP\${APP_NAME}.lnk（可从开始菜单或安装目录打开软件）"
    Call LogLine
  ${Else}
    StrCpy $LogMsg "已创建桌面快捷方式：$DESKTOP\${APP_NAME}.lnk（图标 $R0）"
    Call LogLine
  ${EndIf}
  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  ClearErrors
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\run.bat" "" "$R0" 0 SW_SHOWNORMAL "" "${APP_NAME}"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\卸载 ${APP_NAME}.lnk" "$INSTDIR\Uninstall.exe" "" "$R0" 0 SW_SHOWNORMAL "" "卸载 ${APP_NAME}"
  ${If} ${Errors}
    StrCpy $LogMsg "警告：开始菜单快捷方式创建失败：$SMPROGRAMS\${APP_NAME}"
    Call LogLine
  ${EndIf}
  ClearErrors
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  ${If} ${Errors}
    StrCpy $FailReason "卸载程序写入失败：$INSTDIR\Uninstall.exe$\r$\n可能被占用或目录权限不足。请关闭相关程序后重新运行安装程序。"
    StrCpy $FailCode "17"
    Call FailInstall
  ${EndIf}
  ClearErrors
  WriteRegStr HKCU "Software\${APP_NAME}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\assets\app_icon.ico"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
  ${If} ${Errors}
    StrCpy $LogMsg "警告：注册表写入失败，软件本体已安装，但控制面板卸载入口可能缺失"
    Call LogLine
  ${EndIf}
  ClearErrors
  ; 成功后删除含卡密副本的临时备份
  ${If} $BackupDir != ""
    RMDir /r "$BackupDir"
    ${If} ${FileExists} "$BackupDir\*.*"
      Sleep 500
      RMDir /r "$BackupDir"
    ${EndIf}
    ${If} ${FileExists} "$BackupDir\*.*"
      StrCpy $LogMsg "警告：临时备份目录未能删除（内含卡密副本），请手动删除：$BackupDir"
      Call LogLine
    ${Else}
      StrCpy $LogMsg "已删除临时用户数据备份"
      Call LogLine
      StrCpy $BackupDir ""
    ${EndIf}
  ${EndIf}
  StrCpy $LogMsg "程序文件、快捷方式、卸载入口已就绪"
  Call LogLine
  ; 日志副本放安装目录（主日志仍在 %TEMP%，失败时以主日志为准）
  ClearErrors
  CopyFiles /SILENT "$LogFile" "$INSTDIR\install.log"
  ${If} ${Errors}
    StrCpy $LogMsg "警告：安装目录日志副本写入失败，主日志仍在 $LogFile"
    Call LogLine
  ${Else}
    StrCpy $LogFile2 "$INSTDIR\install.log"
    StrCpy $LogMsg "日志副本：$INSTDIR\install.log（主日志 $LogFile）"
    Call LogLine
  ${EndIf}
  ClearErrors
  SetErrorLevel 0
SectionEnd

; ---------- 卸载 ----------
; 删程序文件+残留垃圾；用户数据保留：license.txt、license_state.json、
; timeline_autosave.json、editor_prefs.json、outputs、imports、presets、
; knowledge_packs、extensions、AI作品。
Section "Uninstall"
  SetShellVarContext current
  StrCpy $KillDir $INSTDIR
  Call un.KillRunningApp
  Call un.ClearReadOnly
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
  ; 数据目录还在时 $INSTDIR 删不掉是预期行为，提示用户数据已保留（静默卸载不弹窗）
  RMDir "$INSTDIR"
  ${If} ${FileExists} "$INSTDIR\*.*"
    MessageBox MB_OK|MB_ICONINFORMATION "程序已卸载，残留垃圾已清除。你的卡密、素材和输出文件保留在：$\r$\n$INSTDIR$\r$\n不需要了可手动删除该文件夹。" /SD IDOK
  ${EndIf}
SectionEnd
