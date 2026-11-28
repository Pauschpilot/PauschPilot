@echo off
rem PauschPilot: Passwort des Kontos "admin" neu festlegen (Passwort vergessen).
title PauschPilot - Passwort zuruecksetzen
cd /d "%~dp0"
echo.
echo Das Konto "admin" verliert sein bisheriges Passwort. Danach startet PauschPilot,
echo und du legst im Browser ein neues Passwort fest.
echo Die Zwei-Faktor-Anmeldung von "admin" wird dabei ausgeschaltet.
echo Deine Reisen, Abrechnungen und Belege bleiben unveraendert.
echo.
choice /c JN /m "Jetzt zuruecksetzen"
if errorlevel 2 exit /b 0
call "%~dp0PauschPilot starten.bat" --passwort-zuruecksetzen
