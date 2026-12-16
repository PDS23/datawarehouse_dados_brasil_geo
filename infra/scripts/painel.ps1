# Sobe, para e acompanha o painel de administracao do banco (servicos/painel).
#
#   .\infra\scripts\painel.ps1 up        # constroi a imagem (1a vez) e sobe em http://127.0.0.1:8088
#   .\infra\scripts\painel.ps1 restart   # depois de mudar o codigo do painel (o repositorio e montado, nao copiado)
#   .\infra\scripts\painel.ps1 logs
#   .\infra\scripts\painel.ps1 down
#
# A pasta dos backups (so para listar) vem de $DW_BackupLocal em infra\dw.local.ps1 (modelo: dw.local.ps1.exemplo), ou da variavel de ambiente
# DW_BACKUP_DIR; sem nenhuma das duas, usa a mesma pasta padrao de db\manutencao\backup_banco.ps1.
param(
    [Parameter(Position = 0, Mandatory = $true)][ValidateSet("up", "down", "restart", "logs", "status")][string]$Comando
)
$ErrorActionPreference = "Continue"      # o docker escreve progresso no stderr (no PowerShell 5.1 isso viraria erro)
$infra = Split-Path -Parent $PSScriptRoot
$local = Join-Path $infra "dw.local.ps1"
if (Test-Path $local) { . $local }
if (-not $env:DW_BACKUP_DIR) { $env:DW_BACKUP_DIR = if ($DW_BackupLocal) { $DW_BackupLocal } else { "D:\backups\data_warehouse" } }

Push-Location $infra
try {
    $base = @("compose", "-f", "docker-compose.stack.yml", "-f", "docker-compose.painel.yml", "--profile", "painel")
    switch ($Comando) {
        "up"      {
        & docker @base up -d --build painel executor
        if ($LASTEXITCODE -eq 0) {
            $porta = if ($env:PAINEL_PORT) { $env:PAINEL_PORT } else { "8088" }
            $linha = Select-String -Path (Join-Path $infra ".env") -Pattern "^\s*PAINEL_PORT\s*=" -ErrorAction SilentlyContinue | Select-Object -First 1     # so esta variavel (nunca as senhas)
            if ($linha) { $porta = ($linha.Line -split "=", 2)[1].Trim() }
            Write-Host "Painel em http://127.0.0.1:$porta (entre com o login de administrador do banco)." -ForegroundColor Green
        }
    }
        "down"    { & docker @base stop painel executor; & docker @base rm -f painel executor }
        "restart" { & docker restart dw-painel dw-executor }
        "logs"    { & docker logs --tail 60 dw-painel; & docker logs --tail 60 dw-executor }
        "status"  { & docker ps --filter "name=dw-painel" --filter "name=dw-executor" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" }
    }
    exit $LASTEXITCODE
}
finally { Pop-Location }
