@echo off
title AutoFlow Google Automation
echo Starting AutoFlow...
python -m src.main
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Press any key to exit...
    pause > nul
)
