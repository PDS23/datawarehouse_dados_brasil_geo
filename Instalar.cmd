@echo off
rem Instalador guiado do data warehouse: de dois cliques neste arquivo. Ele chama infra\scripts\instalar_dw.ps1
rem (a politica de execucao do PowerShell e ignorada so nesta chamada) e espera uma tecla no fim, para a janela nao fechar.
rem Opcoes (digite no terminal): Instalar.cmd -Simular | -SemNavegador | -PularDadosBasicos | -RecomecarBanco
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0infra\scripts\instalar_dw.ps1" %*
set CODIGO=%ERRORLEVEL%
echo.
if "%CODIGO%"=="0" (
    echo O instalador terminou.
) else if "%CODIGO%"=="3" (
    echo Falta so o Docker: siga as instrucoes acima e rode Instalar.cmd de novo.
) else (
    echo O instalador parou ^(codigo %CODIGO%^). Leia a mensagem acima e rode Instalar.cmd de novo: ele continua de onde parou.
)
pause
exit /b %CODIGO%
