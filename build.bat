@echo off
echo Building Daily Planner...
cd /d "%~dp0"
pyinstaller --onefile --windowed --name "planner" planner.py
echo.
echo Done! Updated exe is in the dist folder.
pause
