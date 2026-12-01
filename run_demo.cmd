@echo off
rem Windows double-click / Command Prompt / PowerShell wrapper for Jal Drishti.
rem Usage: run_demo.cmd [-DryRun] [-NoInteractive] [-NoLogWindow] [other run_demo.ps1 options]
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_demo.ps1" %*
exit /b %ERRORLEVEL%
