@echo off
rem Build a standalone PC_Cleaner.exe with PyInstaller
pyinstaller PC_Cleaner.spec
echo.
echo Done. The exe is in dist\PC_Cleaner.exe
pause
