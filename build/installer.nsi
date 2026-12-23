Unicode true
!include MUI2.nsh
!include x64.nsh
!include WinVer.nsh
!include Sections.nsh
!define APP "LimitDial"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\LimitDial"
!define OLDAPP "Monitor Widget"
!define OLDID "MonitorWidget"
!define OLDUNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MonitorWidget"
!define RUNKEY "Software\Microsoft\Windows\CurrentVersion\Run"
Name "${APP}"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\LimitDial"
RequestExecutionLevel user
AllowSkipFiles off
SetCompressor /SOLID lzma
BrandingText "${APP} ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "${APP} Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" ""
!define MUI_ICON "app.ico"
!define MUI_UNICON "app.ico"
!define MUI_COMPONENTSPAGE_NODESC
!define MUI_FINISHPAGE_RUN "$INSTDIR\LimitDial.exe"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Indonesian"


; Tutup widget lalu kosongkan folder program. Windows bisa menahan file beberapa detik setelah program ditutup
; (antivirus, proses yang belum selesai), jadi dicoba berulang dan baru lanjut kalau semua file benar-benar lepas.
!macro CLEARAPP ID
  DetailPrint "Closing ${APP}..."
  ${If} ${FileExists} "$LOCALAPPDATA\Programs\${ID}\*.*"
    CreateDirectory "$APPDATA\${ID}"
    FileOpen $1 "$APPDATA\${ID}\quit" w         ; minta widget menutup sendiri: riwayat tersimpan dulu
    FileClose $1
    StrCpy $2 0
    ${Do}
      ClearErrors                                       ; program yang masih berjalan tidak bisa dibuka untuk ditulis
      FileOpen $1 "$LOCALAPPDATA\Programs\${ID}\${ID}.exe" a
      ${IfNot} ${Errors}
        FileClose $1
        RMDir /r "$LOCALAPPDATA\Programs\${ID}"
        ${IfNot} ${FileExists} "$LOCALAPPDATA\Programs\${ID}\*.*"
          ${ExitDo}
        ${EndIf}
      ${EndIf}
      ${If} $2 >= 8                                     ; 4 detik tidak menutup sendiri: tutup paksa
        nsExec::Exec 'taskkill /F /T /IM ${ID}.exe'
        Pop $0
      ${EndIf}
      Sleep 500
      IntOp $2 $2 + 1
      ${If} $2 >= 30
        StrCpy $2 0
        MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${APP} is still open and could not be closed.$\n$\nRight-click the widget and choose Quit, then click Retry." /SD IDCANCEL IDRETRY +4
        Delete "$APPDATA\${ID}\quit"
        SetErrorLevel 2
        Abort "${APP} is still open. Nothing was changed."
      ${EndIf}
    ${Loop}
    Delete "$APPDATA\${ID}\quit"
  ${EndIf}
  nsExec::Exec 'taskkill /F /T /IM ${ID}.exe'   ; jaga-jaga: folder sudah hilang tetapi widget lama masih berjalan
  Pop $0
!macroend

Section "${APP}" SEC_APP
  SectionIn RO
  ; sampai 0.6.3 aplikasi ini bernama Monitor Widget: tutup, pindahkan pengaturannya, lalu hapus versi lamanya
  !insertmacro CLEARAPP "${OLDID}"
  ${If} ${FileExists} "$APPDATA\${OLDID}\*.*"
  ${AndIfNot} ${FileExists} "$APPDATA\LimitDial\config.ini"
    CreateDirectory "$APPDATA\LimitDial"
    ClearErrors
    CopyFiles /SILENT "$APPDATA\${OLDID}\*.*" "$APPDATA\LimitDial"
    ${IfNot} ${Errors}
      RMDir /r "$APPDATA\${OLDID}"
    ${EndIf}
  ${EndIf}
  Delete "$SMPROGRAMS\${OLDAPP}.lnk"
  Delete "$DESKTOP\${OLDAPP}.lnk"
  DeleteRegValue HKCU "${RUNKEY}" "${OLDID}"
  DeleteRegKey HKCU "${OLDUNKEY}"
  !insertmacro CLEARAPP "LimitDial"       ; hanya folder milik aplikasi ini (lokasinya tetap, tidak bisa diganti)
  SetOutPath "$INSTDIR"
  File /r "${STAGE}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\LimitDial.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\LimitDial.exe"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" ${SIZEKB}
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
SectionEnd
Section "Start with Windows" SEC_RUN
  WriteRegStr HKCU "${RUNKEY}" "LimitDial" '"$INSTDIR\LimitDial.exe"'
SectionEnd
Section /o "Desktop shortcut" SEC_DESK
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\LimitDial.exe"
SectionEnd

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "${APP} needs 64-bit Windows 10 or 11."
    Abort
  ${EndIf}
  ; memperbarui versi yang sudah terpasang: pilihan pengguna sebelumnya dipertahankan
  ReadRegStr $0 HKCU "${UNKEY}" "DisplayVersion"
  ${If} $0 != ""
    ReadRegStr $1 HKCU "${RUNKEY}" "LimitDial"
    ${If} $1 == ""
      !insertmacro UnselectSection ${SEC_RUN}
    ${EndIf}
    ${If} ${FileExists} "$DESKTOP\${APP}.lnk"
      !insertmacro SelectSection ${SEC_DESK}
    ${EndIf}
  ${Else}
    ReadRegStr $0 HKCU "${OLDUNKEY}" "DisplayVersion"
    ${If} $0 != ""
      ReadRegStr $1 HKCU "${RUNKEY}" "${OLDID}"
      ${If} $1 == ""
        !insertmacro UnselectSection ${SEC_RUN}
      ${EndIf}
      ${If} ${FileExists} "$DESKTOP\${OLDAPP}.lnk"
        !insertmacro SelectSection ${SEC_DESK}
      ${EndIf}
    ${EndIf}
  ${EndIf}
FunctionEnd

Section "Uninstall"
  !insertmacro CLEARAPP "LimitDial"
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  DeleteRegValue HKCU "${RUNKEY}" "LimitDial"
  DeleteRegKey HKCU "${UNKEY}"
  RMDir /r "$LOCALAPPDATA\Programs\LimitDial"
  MessageBox MB_YESNO|MB_DEFBUTTON2 "Also delete your widget settings?" /SD IDNO IDNO keep
  RMDir /r "$APPDATA\LimitDial"
  keep:
SectionEnd
