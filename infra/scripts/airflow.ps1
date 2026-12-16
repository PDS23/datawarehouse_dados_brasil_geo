# Sobe, para e acompanha o módulo opcional Apache Airflow (servicos/airflow; veja o LEIAME de lá).
#
#   .\infra\scripts\airflow.ps1 up        # na primeira vez cria servicos\airflow\.env (segredos aleatórios) e constrói a imagem; depois sobe em http://127.0.0.1:8089
#   .\infra\scripts\airflow.ps1 restart   # depois de mudar o código de um DAG não precisa (o Airflow relê sozinho); reinicia os serviços do Airflow
#   .\infra\scripts\airflow.ps1 logs
#   .\infra\scripts\airflow.ps1 status
#   .\infra\scripts\airflow.ps1 down      # para e remove os contêineres; o histórico (volumes) fica
#
# A interface escuta só em 127.0.0.1. O usuário e a senha do administrador ficam em servicos\airflow\.env (o script não os mostra: abra o arquivo).
# Este script nunca lê nem mostra infra\.env; o compose lê ETL_PASSWORD de lá sozinho.
param(
    [Parameter(Position = 0, Mandatory = $true)][ValidateSet("up", "down", "restart", "logs", "status")][string]$Comando
)
$ErrorActionPreference = "Continue"      # o docker escreve progresso no stderr (no PowerShell 5.1 isso viraria erro)
$infra = Split-Path -Parent $PSScriptRoot
$raiz = Split-Path -Parent $infra
$envAirflow = Join-Path $raiz "servicos\airflow\.env"
$servicos = @("airflow-apiserver", "airflow-scheduler", "airflow-dag-processor")

function Aleatorio([int]$bytes) {
    $b = New-Object byte[] $bytes
    [System.Security.Cryptography.RNGCryptoServiceProvider]::new().GetBytes($b)
    return $b
}
function Hex([int]$bytes) { return (($(Aleatorio $bytes) | ForEach-Object { $_.ToString("x2") }) -join "") }

function Criar-EnvSeFaltar {
    if (Test-Path $envAirflow) { return }
    $senhaDb = Hex 16
    $fernet = [Convert]::ToBase64String((Aleatorio 32)).Replace("+", "-").Replace("/", "_")
    $linhas = @(
        "# Segredos do Airflow, gerados por infra/scripts/airflow.ps1 em $(Get-Date -Format 'yyyy-MM-dd'). Fora do git. Apague o arquivo e o volume do banco para recomeçar.",
        "POSTGRES_PASSWORD=$senhaDb",
        "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN=postgresql+psycopg://airflow:$senhaDb@airflow-db/airflow",
        "AIRFLOW__CORE__FERNET_KEY=$fernet",
        "AIRFLOW__API_AUTH__JWT_SECRET=$(Hex 32)",
        "_AIRFLOW_WWW_USER_USERNAME=admin",
        "_AIRFLOW_WWW_USER_PASSWORD=$(Hex 12)"
    )
    [System.IO.File]::WriteAllText($envAirflow, (($linhas -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Criado $envAirflow com segredos aleatorios (usuario e senha do administrador estao nele; abra o arquivo)." -ForegroundColor Green
}

Push-Location $infra
try {
    $base = @("compose", "-f", "docker-compose.stack.yml", "-f", "docker-compose.airflow.yml", "--profile", "airflow")
    switch ($Comando) {
        "up" {
            Criar-EnvSeFaltar
            & docker @base up -d --build @servicos
            if ($LASTEXITCODE -eq 0) { Write-Host "Airflow em http://127.0.0.1:8089 (usuario e senha em servicos\airflow\.env). Os DAGs novos nascem pausados." -ForegroundColor Green }
        }
        "down" { & docker @base stop @servicos airflow-db; & docker @base rm -f @servicos airflow-db airflow-init }
        "restart" { & docker restart dw-airflow-scheduler dw-airflow-dag-processor dw-airflow-apiserver }
        "logs" { foreach ($c in "dw-airflow-apiserver", "dw-airflow-scheduler", "dw-airflow-dag-processor") { Write-Host "== $c"; & docker logs --tail 40 $c } }
        "status" { & docker ps -a --filter "name=dw-airflow" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" }
    }
    exit $LASTEXITCODE
}
finally { Pop-Location }
