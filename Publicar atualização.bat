@echo off
chcp 65001 >nul
echo Publicando o modpack Marcos Jeeves no GitHub...
echo (feche o Minecraft antes, pra as configs estarem salvas)
echo.
python "%~dp0ferramentas\publicar.py"
echo.
pause
