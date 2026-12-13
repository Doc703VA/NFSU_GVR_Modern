@echo off
rem NFS Underground GlobalVR - one-run Windows 10/11 install.
rem Put the two disc .iso files in this folder, then double-click this file.
rem Options are passed to the installer, e.g.  Install-Windows.bat -InstallRoot D:\NFSU_GVR
setlocal
cd /d "%~dp0"
fltmc >nul 2>&1
if errorlevel 1 (
    echo Asking Windows for administrator rights...
    set "SELF=%~f0"
    set "ARGS=%*"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "if($env:ARGS){Start-Process -FilePath $env:SELF -ArgumentList $env:ARGS -Verb RunAs}else{Start-Process -FilePath $env:SELF -Verb RunAs}"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0addon\Setup-Windows.ps1" %*
echo.
echo You can close this window.
pause >nul
