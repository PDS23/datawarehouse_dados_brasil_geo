# Troca o banco em uso por um banco restaurado (feito por db/manutencao/restaurar_backup.ps1). O banco antigo é GUARDADO, nunca apagado.
#
# O que faz, depois de você digitar a confirmação:
#   1. confere que os dois bancos existem e que não há tarefa do painel rodando ou na fila;
#   2. para os serviços que usam o banco (painel, executor, servidor de consulta por IA, GeoServer) e fecha as conexões que sobraram;
#   3. renomeia o banco em uso para <banco>_anterior_AAAAMMDD_HHMMSS e o restaurado para o nome do banco em uso, os dois renomes numa transação só
#      (se algo falhar, nada muda de nome e o banco em uso volta a aceitar conexões);
#   4. sobe os serviços de novo e confere o painel.
# O banco antigo continua no servidor, com todos os dados, para você voltar atrás (é só trocar de novo) ou apagar quando tiver certeza (DROP DATABASE, a mão).
# Os papéis (logins e senhas) são do servidor e não mudam; as configurações guardadas só dentro do banco (ALTER DATABASE ... SET) não vêm no backup.
#
# Uso, a partir da raiz do repositório:
#   .\db\manutencao\trocar_banco.ps1 -Restaurado data_warehouse_restaurado_20261215_170000 -Simular   # mostra o plano, sem tocar em nada
#   .\db\manutencao\trocar_banco.ps1 -Restaurado data_warehouse_restaurado_20261215_170000            # pede a confirmação digitada
# -ConfirmarComTexto TROCAR responde a confirmação por você: serve para testar num servidor descartável; não use no banco de verdade sem ler o plano.
# -SemServicos: não para nem sobe serviços (só para servidor de teste, onde nenhum serviço do projeto usa o banco).
param(
    [Parameter(Mandatory = $true)][string]$Restaurado,
    [string]$Banco = "data_warehouse",
    [string]$Conteiner = "dw-postgis",
    [switch]$SemServicos,
    [string]$ConfirmarComTexto = "",
    [switch]$Simular
)
$ErrorActionPreference = "Stop"
function Falhar($msg) { Write-Host "ERRO: $msg" -ForegroundColor Red; exit 1 }
function Nativo([scriptblock]$bloco) { $antes = $ErrorActionPreference; $ErrorActionPreference = "Continue"; try { & $bloco } finally { $ErrorActionPreference = $antes } }
function Psql([string]$sql, [string]$db = "postgres", [string[]]$extra = @()) {
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("dw_troca_" + [guid]::NewGuid().ToString("N") + ".sql")
    [System.IO.File]::WriteAllText($tmp, $sql, (New-Object System.Text.UTF8Encoding($false)))
    docker cp $tmp "${Conteiner}:/tmp/dw_troca.sql" 2>&1 | Out-Null
    Remove-Item -LiteralPath $tmp -Force
    $saida = Nativo { docker exec $Conteiner psql -U postgres -d $db -v ON_ERROR_STOP=1 -q -At @extra -f /tmp/dw_troca.sql 2>&1 | ForEach-Object { "$_" } }
    $codigo = $LASTEXITCODE
    Nativo { docker exec -u root $Conteiner rm -f /tmp/dw_troca.sql 2>&1 | Out-Null }
    return @{ Codigo = $codigo; Saida = ($saida -join "`n").Trim() }
}

foreach ($n in @($Restaurado, $Banco)) { if ($n -notmatch '^[a-z][a-z0-9_]{0,62}$') { Falhar "nome de banco invalido: $n" } }
if ($Restaurado -eq $Banco) { Falhar "o banco restaurado e o banco em uso tem o mesmo nome" }
if ($Restaurado -in @("postgres", "template0", "template1", "template_postgis")) { Falhar "nome reservado: $Restaurado" }

# healthy, ou em execucao quando o contêiner nao tem verificacao de saude (servidor de teste)
$saude = (Nativo { docker inspect -f "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}" $Conteiner 2>$null }) -join ""
if ($saude -ne "running|healthy" -and $saude -ne "running|") { Falhar "$Conteiner nao esta de pe e saudavel (estado: '$saude')" }
$r = Psql "SELECT (SELECT count(*) FROM pg_database WHERE datname = '$Banco') || ',' || (SELECT count(*) FROM pg_database WHERE datname = '$Restaurado');"
if ($r.Codigo -ne 0) { Falhar "nao consegui falar com o servidor: $($r.Saida)" }
if ($r.Saida -ne "1,1") { Falhar "esperava os dois bancos no servidor ($Banco e $Restaurado); contagem encontrada: $($r.Saida)" }
$r = Psql "SELECT to_regclass('catalogo.tarefas') IS NOT NULL;" $Banco
if ($r.Codigo -ne 0) { Falhar "nao consegui falar com o banco ${Banco}: $($r.Saida)" }
if ($r.Saida -eq "t") {
    $r = Psql "SELECT count(*) FROM catalogo.tarefas WHERE status IN ('pendente','rodando');" $Banco
    if ($r.Codigo -ne 0) { Falhar "nao consegui ler a fila de tarefas de ${Banco}: $($r.Saida)" }
    if ($r.Saida -ne "0") { Falhar "ha $($r.Saida) tarefa(s) do painel na fila ou rodando em $Banco; espere terminarem" }
}
$trava = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path "infra\logs\atualizar_fontes.lock"
if ((Test-Path $trava) -and (((Get-Date) - (Get-Item $trava).LastWriteTime).TotalHours -lt 12)) { Falhar "ha uma atualizacao das fontes em andamento ($trava)" }

$carimbo = Get-Date -Format "yyyyMMdd_HHmmss"
$antigo = "${Banco}_anterior_$carimbo"
$servicos = @()
if (-not $SemServicos) {
    $ativos = @(Nativo { docker ps --format "{{.Names}}" })
    $servicos = @("dw-painel", "dw-executor", "dw-consulta-ia-http", "dw-geoserver") | Where-Object { $ativos -contains $PSItem }
}

Write-Host "=== trocar o banco em uso por um banco restaurado ==="
Write-Host "servidor:               $Conteiner"
Write-Host "banco em uso (hoje):    $Banco   -> passa a se chamar $antigo (guardado, com todos os dados)"
Write-Host "banco restaurado:       $Restaurado   -> passa a se chamar $Banco"
Write-Host ("servicos a parar e subir: {0}" -f $(if ($servicos) { $servicos -join ", " } else { "(nenhum)" }))
Write-Host "Enquanto durar a troca (alguns segundos a poucos minutos) o banco fica fora do ar."
if ($Simular) { Write-Host "(simulacao: nada foi tocado)"; exit 0 }

$digitado = if ($ConfirmarComTexto) { $ConfirmarComTexto } else { Read-Host "Para trocar de verdade, digite TROCAR" }
if ($digitado -cne "TROCAR") { Write-Host "Nada foi feito (confirmacao diferente de TROCAR)."; exit 1 }

# --- troca -------------------------------------------------------------------------
foreach ($s in $servicos) { Write-Host "parando $s ..."; Nativo { docker stop $s 2>&1 | Out-Null } }
$trocou = $false
try {
    $r = Psql "ALTER DATABASE $Banco ALLOW_CONNECTIONS false; SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname IN ('$Banco', '$Restaurado') AND pid <> pg_backend_pid();"
    if ($r.Codigo -ne 0) { throw "nao consegui fechar as conexoes: $($r.Saida)" }
    Start-Sleep -Seconds 3
    $r = Psql "ALTER DATABASE $Banco RENAME TO $antigo; ALTER DATABASE $Restaurado RENAME TO $Banco; ALTER DATABASE $antigo ALLOW_CONNECTIONS true;" "postgres" @("--single-transaction")
    if ($r.Codigo -ne 0) { throw "os renomes falharam (nada foi renomeado): $($r.Saida)" }
    $trocou = $true
    Write-Host "bancos renomeados: o restaurado agora e $Banco; o anterior ficou como $antigo" -ForegroundColor Green
}
catch {
    Write-Host "ERRO: $($_.Exception.Message)" -ForegroundColor Red
    $volta = Psql "ALTER DATABASE $Banco ALLOW_CONNECTIONS true;"
    if ($volta.Codigo -eq 0) { Write-Host "o banco em uso voltou a aceitar conexoes; nada mudou de nome." }
    else { Write-Host "ATENCAO: nao consegui reabrir as conexoes de ${Banco}: rode ALTER DATABASE $Banco ALLOW_CONNECTIONS true;" -ForegroundColor Yellow }
}
finally {
    foreach ($s in $servicos) { Write-Host "subindo $s ..."; Nativo { docker start $s 2>&1 | Out-Null } }
}
if (-not $trocou) { exit 1 }

if ($servicos -contains "dw-painel") {
    $ok = $false
    for ($i = 0; $i -lt 20 -and -not $ok; $i++) {
        Start-Sleep -Seconds 3
        try { $ok = ((Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8088/saude" -TimeoutSec 3).StatusCode -eq 200) } catch { $ok = $false }
    }
    if ($ok) { Write-Host "painel respondendo" -ForegroundColor Green } else { Write-Host "AVISO: o painel nao respondeu em /saude; veja infra\scripts\painel.ps1 logs" -ForegroundColor Yellow }
}
Write-Host "`nTroca concluida. O banco anterior ($antigo) continua no servidor."
Write-Host "Para voltar atras: .\db\manutencao\trocar_banco.ps1 -Restaurado $antigo -Conteiner $Conteiner"
exit 0
