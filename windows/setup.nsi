; PauschPilot – Setup für Windows: installiert nur für den angemeldeten Benutzer, ohne Adminrechte.
; Gebaut von windows/paket_bauen.py --setup (NSIS 3, makensis -INPUTCHARSET UTF8). Erwartet per /D:
;   VERSION (1.2.3), VERSION4 (1.2.3.0), QUELLE (Ordner mit PauschPilot.exe, PauschPilot.ico, LICENSE.txt, app,
;   python, Lizenzen), BILD (setup-bild.bmp), AUSGABE (Setup-Datei), URHEBER, WEBSITE, EMAIL, GROESSE_KB
;
; Programm: %LOCALAPPDATA%\Programs\PauschPilot, darin im Ordner „Fenster“ Anmeldung und Zwischenspeicher des
; App-Fensters (bleibt beim Aktualisieren, geht beim Deinstallieren). Daten: %LOCALAPPDATA%\PauschPilot (legt
; PauschPilot selbst an; Setup und Deinstallation fassen sie nie an). Ein neues Setup beendet ein laufendes PauschPilot
; (Steuerfenster der Klasse FENSTERKLASSE, siehe rk/infobereich.py), ersetzt die Programmteile und lässt die Daten,
; wo sie sind.

Unicode true
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma
CRCCheck on

!include "MUI2.nsh"
!include "WinMessages.nsh"
!include "WinVer.nsh"
!include "x64.nsh"

!define FENSTERKLASSE "PauschPilotApp"
!define DEINSTALL "Software\Microsoft\Windows\CurrentVersion\Uninstall\PauschPilot"

Name "PauschPilot ${VERSION}"
OutFile "${AUSGABE}"
InstallDir "$LOCALAPPDATA\Programs\PauschPilot"
BrandingText "PauschPilot ${VERSION}"
ShowInstDetails hide
ShowUninstDetails hide

Var Aktualisierung

; ------------------------------------------------------------------ Seiten

!define MUI_ICON "${QUELLE}/PauschPilot.ico"
!define MUI_UNICON "${QUELLE}/PauschPilot.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${BILD}"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${BILD}"
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "Möchtest du die Installation von PauschPilot wirklich abbrechen?"

!define MUI_WELCOMEPAGE_TITLE "PauschPilot ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "Die clevere Abrechnung von Verpflegungspauschalen – direkt auf diesem PC, ohne Server.$\r$\n$\r$\nPauschPilot wird nur für dich installiert, Adminrechte brauchst du nicht. Deine Daten liegen getrennt vom Programm in %LOCALAPPDATA%\PauschPilot und bleiben bei jeder neuen Version erhalten.$\r$\n$\r$\nLäuft PauschPilot gerade, beendet das Setup es vorher.$\r$\n$\r$\nSteuerliche Angaben ohne Gewähr – PauschPilot ersetzt keine Steuerberatung."
!insertmacro MUI_PAGE_WELCOME

!define MUI_PAGE_HEADER_TEXT "Lizenz"
!define MUI_PAGE_HEADER_SUBTEXT "Bitte lies die Lizenzbedingungen, bevor du PauschPilot installierst."
!define MUI_LICENSEPAGE_TEXT_TOP "PauschPilot ist kostenlos. Es gilt die PolyForm Shield License 1.0.0:"
!define MUI_LICENSEPAGE_TEXT_BOTTOM "Wenn du die Bedingungen annimmst, klick auf „Annehmen“. Ohne Annahme lässt sich PauschPilot nicht installieren."
!insertmacro MUI_PAGE_LICENSE "${QUELLE}/LICENSE.txt"

!define MUI_PAGE_HEADER_TEXT "Installieren"
!define MUI_PAGE_HEADER_SUBTEXT "PauschPilot wird installiert …"
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "Fertig"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT "PauschPilot ist installiert."
!define MUI_INSTFILESPAGE_ABORTHEADER_TEXT "Abgebrochen"
!define MUI_INSTFILESPAGE_ABORTHEADER_SUBTEXT "PauschPilot wurde nicht installiert."
!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_TITLE "PauschPilot ist installiert"
!define MUI_FINISHPAGE_TEXT "Du findest PauschPilot im Startmenü. Es öffnet sich in einem eigenen Fenster; wenn du es schließt, ist PauschPilot beendet."
!define MUI_FINISHPAGE_RUN "$INSTDIR\PauschPilot.exe"
!define MUI_FINISHPAGE_RUN_TEXT "PauschPilot jetzt starten"
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Verknüpfung auf dem Desktop"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION DesktopVerknuepfung
!define MUI_FINISHPAGE_LINK "pauschpilot.de"
!define MUI_FINISHPAGE_LINK_LOCATION "${WEBSITE}"
!define MUI_FINISHPAGE_NOREBOOTSUPPORT
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FertigZeigen
!insertmacro MUI_PAGE_FINISH

!define MUI_PAGE_HEADER_TEXT "PauschPilot deinstallieren"
!define MUI_PAGE_HEADER_SUBTEXT "PauschPilot wird von diesem PC entfernt."
!define MUI_UNCONFIRMPAGE_TEXT_TOP "PauschPilot wird entfernt. Deine Daten in %LOCALAPPDATA%\PauschPilot – Reisen, Abrechnungen und Belege – bleiben erhalten. Lösch diesen Ordner nur, wenn du sie nicht mehr aufbewahren musst."
!insertmacro MUI_UNPAGE_CONFIRM

; MUI vergisst nicht alle Texte der Installationsseite – vor der Seite der Deinstallation selbst aufräumen
!macro TEXT_VERGESSEN NAME
  !ifdef ${NAME}
    !undef ${NAME}
  !endif
!macroend
!insertmacro TEXT_VERGESSEN MUI_INSTFILESPAGE_FINISHHEADER_TEXT
!insertmacro TEXT_VERGESSEN MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT
!insertmacro TEXT_VERGESSEN MUI_INSTFILESPAGE_ABORTHEADER_TEXT
!insertmacro TEXT_VERGESSEN MUI_INSTFILESPAGE_ABORTHEADER_SUBTEXT
!define MUI_PAGE_HEADER_TEXT "Deinstallieren"
!define MUI_PAGE_HEADER_SUBTEXT "PauschPilot wird entfernt …"
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "Fertig"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT "PauschPilot ist entfernt. Deine Daten sind noch da."
!define MUI_INSTFILESPAGE_ABORTHEADER_TEXT "Abgebrochen"
!define MUI_INSTFILESPAGE_ABORTHEADER_SUBTEXT "PauschPilot wurde nicht vollständig entfernt."
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "German"

VIProductVersion "${VERSION4}"
VIFileVersion "${VERSION4}"
VIAddVersionKey /LANG=${LANG_GERMAN} "ProductName" "PauschPilot"
VIAddVersionKey /LANG=${LANG_GERMAN} "FileDescription" "PauschPilot ${VERSION} – Setup"
VIAddVersionKey /LANG=${LANG_GERMAN} "CompanyName" "${URHEBER}"
VIAddVersionKey /LANG=${LANG_GERMAN} "LegalCopyright" "© ${JAHR} ${URHEBER}"
VIAddVersionKey /LANG=${LANG_GERMAN} "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=${LANG_GERMAN} "ProductVersion" "${VERSION}"

; ------------------------------------------------------------------ Gemeinsam für Setup und Deinstallation

; Laufendes PauschPilot beenden: WM_CLOSE an sein Steuerfenster schließt das PauschPilot-Fenster und hält es an.
!macro LAUFENDES_BEENDEN PREFIX
Function ${PREFIX}LaufendesBeenden
  FindWindow $0 "${FENSTERKLASSE}"
  StrCmp $0 0 fertig
  IfSilent schliessen
  MessageBox MB_OKCANCEL|MB_ICONINFORMATION "PauschPilot läuft gerade und wird jetzt beendet.$\r$\n$\r$\nDeine Daten bleiben erhalten." IDOK schliessen
  Abort
  schliessen:
  StrCpy $1 0
  schleife:
    FindWindow $0 "${FENSTERKLASSE}"
    StrCmp $0 0 fertig
    SendMessage $0 ${WM_CLOSE} 0 0 /TIMEOUT=10000
    Sleep 500
    IntOp $1 $1 + 1
    IntCmp $1 40 aufgeben schleife aufgeben
  aufgeben:
  MessageBox MB_OK|MB_ICONSTOP "PauschPilot ließ sich nicht beenden. Bitte das PauschPilot-Fenster schließen und es dann noch einmal versuchen."
  Abort
  fertig:
FunctionEnd
!macroend
!insertmacro LAUFENDES_BEENDEN ""
!insertmacro LAUFENDES_BEENDEN "un."

; Programmteile entfernen – mit Wiederholung, falls PauschPilot sich gerade noch beendet. Nur bekannte Unterordner
; des Programmordners, nie die Daten.
!macro PROGRAMMTEILE_ENTFERNEN PREFIX
Function ${PREFIX}ProgrammteileEntfernen
  StrCpy $1 0
  nochmal:
    RMDir /r "$INSTDIR\python"
    RMDir /r "$INSTDIR\app"
    RMDir /r "$INSTDIR\Lizenzen"
    Delete "$INSTDIR\PauschPilot.exe"
    IfFileExists "$INSTDIR\python\*.*" belegt
    IfFileExists "$INSTDIR\app\*.*" belegt
    IfFileExists "$INSTDIR\PauschPilot.exe" belegt
    Goto fertig
  belegt:
    IntOp $1 $1 + 1
    IntCmp $1 20 aufgeben
    Sleep 500
    Goto nochmal
  aufgeben:
  MessageBox MB_OK|MB_ICONSTOP "Einige Dateien von PauschPilot sind noch in Benutzung. Bitte PauschPilot beenden (oder den PC neu starten) und es dann noch einmal versuchen."
  Abort
  fertig:
FunctionEnd
!macroend
!insertmacro PROGRAMMTEILE_ENTFERNEN ""
!insertmacro PROGRAMMTEILE_ENTFERNEN "un."

; ------------------------------------------------------------------ Setup

Function .onInit
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "PauschPilot braucht Windows 10 oder 11."
    Abort
  ${EndIf}
  ${If} ${IsNativeIA32}
    MessageBox MB_OK|MB_ICONSTOP "PauschPilot braucht ein 64-Bit-Windows."
    Abort
  ${EndIf}
  StrCpy $Aktualisierung 0
  ReadRegStr $0 HKCU "${DEINSTALL}" "InstallLocation"
  StrCmp $0 "" +2
  StrCpy $Aktualisierung 1
FunctionEnd

Section "PauschPilot"
  SectionIn RO
  Call LaufendesBeenden
  Call ProgrammteileEntfernen
  SetOutPath "$INSTDIR"
  File "${QUELLE}/PauschPilot.exe"
  File "${QUELLE}/PauschPilot.ico"
  File "${QUELLE}/LICENSE.txt"
  File /r "${QUELLE}/Lizenzen"
  File /r "${QUELLE}/app"
  File /r "${QUELLE}/python"
  WriteUninstaller "$INSTDIR\Deinstallieren.exe"

  CreateShortcut "$SMPROGRAMS\PauschPilot.lnk" "$INSTDIR\PauschPilot.exe" "" "$INSTDIR\PauschPilot.ico" 0 \
    SW_SHOWNORMAL "" "Verpflegungspauschalen abrechnen"
  Delete "$SMPROGRAMS\PauschPilot Passwort zurücksetzen.lnk"  ; gab es nur in Testständen – ein Passwort braucht es nicht

  WriteRegStr HKCU "${DEINSTALL}" "DisplayName" "PauschPilot"
  WriteRegStr HKCU "${DEINSTALL}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${DEINSTALL}" "Publisher" "${URHEBER}"
  WriteRegStr HKCU "${DEINSTALL}" "DisplayIcon" "$INSTDIR\PauschPilot.exe,0"
  WriteRegStr HKCU "${DEINSTALL}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${DEINSTALL}" "UninstallString" '"$INSTDIR\Deinstallieren.exe"'
  WriteRegStr HKCU "${DEINSTALL}" "QuietUninstallString" '"$INSTDIR\Deinstallieren.exe" /S'
  WriteRegStr HKCU "${DEINSTALL}" "URLInfoAbout" "${WEBSITE}"
  WriteRegStr HKCU "${DEINSTALL}" "HelpLink" "mailto:${EMAIL}"
  WriteRegDWORD HKCU "${DEINSTALL}" "NoModify" 1
  WriteRegDWORD HKCU "${DEINSTALL}" "NoRepair" 1
  WriteRegDWORD HKCU "${DEINSTALL}" "EstimatedSize" ${GROESSE_KB}
SectionEnd

; Beim Aktualisieren ohne Desktop-Verknüpfung (hat man sie gelöscht) keine neue vorschlagen
Function FertigZeigen
  StrCmp $Aktualisierung 1 0 fertig
  IfFileExists "$DESKTOP\PauschPilot.lnk" fertig
  ${NSD_Uncheck} $mui.FinishPage.ShowReadme
  fertig:
FunctionEnd

Function DesktopVerknuepfung
  CreateShortcut "$DESKTOP\PauschPilot.lnk" "$INSTDIR\PauschPilot.exe" "" "$INSTDIR\PauschPilot.ico" 0 \
    SW_SHOWNORMAL "" "Verpflegungspauschalen abrechnen"
FunctionEnd

; ------------------------------------------------------------------ Deinstallation

Section "Uninstall"
  Call un.LaufendesBeenden
  Call un.ProgrammteileEntfernen
  Delete "$INSTDIR\PauschPilot.ico"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\Deinstallieren.exe"
  Sleep 1000  ; Prozesse des Fensters (WebView2) enden kurz nach PauschPilot
  RMDir /r "$INSTDIR\Fenster"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\PauschPilot.lnk"
  Delete "$SMPROGRAMS\PauschPilot Passwort zurücksetzen.lnk"
  Delete "$DESKTOP\PauschPilot.lnk"
  DeleteRegKey HKCU "${DEINSTALL}"
SectionEnd
