@echo off
rem Hor+ widescreen patch for UndergroundGVR.exe + sets gvr_settings.ini to your screen size.
rem   Apply-Widescreen.bat            apply
rem   Apply-Widescreen.bat -Revert    undo (back to stock 4:3)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Apply-Widescreen.ps1" %*
