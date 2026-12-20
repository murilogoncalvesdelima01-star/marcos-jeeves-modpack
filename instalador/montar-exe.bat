@echo off
rem Gera o "Instalador Marcos Jeeves Edition.exe" (precisa de Python com pyinstaller, numpy e pillow)
cd /d "%~dp0"
python -m PyInstaller --noconfirm --onefile --windowed --name "Instalador Marcos Jeeves Edition" --icon "%~dp0icon.ico" --add-data "%~dp0assets;assets" --add-data "%~dp0icon.ico;." --exclude-module pygame --distpath dist --workpath build --specpath build installer.py
echo.
echo Pronto: instalador\dist\Instalador Marcos Jeeves Edition.exe
pause
