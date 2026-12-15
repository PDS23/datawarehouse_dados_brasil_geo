# Atualiza este computador para a versão mais nova do repositório: código, estrutura do banco e serviços (painel, executor, ETL).
#
# Passos, nesta ordem (para no primeiro problema e diz onde parou; nada é feito pela metade sem aviso):
#   1. confere que não há tarefa do painel na fila nem atualização das fontes em andamento, e que não há mudança sua não salva no código;
#   2. `git fetch` e `git pull --ff-only` (só avança; se o seu código divergiu do GitHub, não mexe e avisa);
#   3. se houver migrações do esquema pendentes (db/migracoes): BACKUP com a etiqueta "antes-atualizar" e então as migrações (db/manutencao/migrar_esquema.ps1);
#   4. reconstrói a imagem do ETL e reconstrói/reinicia o painel e o executor, e confere que o painel responde.
# O banco de dados em si nunca é substituído; os dados das fontes não são tocados.
#
# Uso, a partir da raiz do repositório:
#   .\infra\scripts\atualizar_sistema.ps1 -Simular     # mostra o que mudaria (busca no GitHub, mas não puxa nem altera nada)
#   .\infra\scripts\atualizar_sistema.ps1              # atualiza
#   .\infra\scripts\atualizar_sistema.ps1 -SemBackup   # pula o backup antes das migrações (não recomendado)
# Código de saída: 0 = atualizado (ou já estava); 1 = parou num problema.
param(
    [switch]$Simular,
    [switch]$SemBackup,
    [string]$Conteiner = "dw-postgis",
    [string]$Banco = "data_warehouse"
)
$ErrorActionPreference = "Stop"
$raiz = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$infra = Join-Path $raiz "infra"
function Falhar($msg) { Write-Host "PAROU: $msg" -ForegroundColor Red; exit 1 }
function Passo($t) { Write-Host "`n--- $t" -ForegroundColor Cyan }
# git e docker escrevem progresso no stderr: no PowerShell 5.1 isso viraria erro
function Nativo([scriptblock]$bloco) { $antes = $ErrorActionPreference; $ErrorActionPreference = "Continue"; try { & $bloco } finally { $ErrorActionPreference = $antes } }

Set-Location $raiz
Write-Host "=== atualizar o sistema $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')$(if ($Simular) { ' (SIMULACAO)' }) ==="

# 1. pre-condicoes ---------------------------------------------------------------
Passo "1. conferindo antes de mexer"
$trava = Join-Path $infra "logs\atualizar_fontes.lock"
if ((Test-Path $trava) -and (((Get-Date) - (Get-Item $trava).LastWriteTime).TotalHours -lt 12)) { Falhar "ha uma atualizacao das fontes em andamento ($trava); tente depois que ela terminar" }
$saude = Nativo { docker inspect -f "{{.State.Health.Status}}" $Conteiner 2>$null }
if ($saude -ne "healthy") { Falhar "$Conteiner nao esta healthy (estado: '$saude'); o Docker Desktop esta aberto?" }
$fila = Nativo { docker exec $Conteiner psql -U postgres -d $Banco -At -c "SELECT count(*) FROM catalogo.tarefas WHERE status IN ('pendente','rodando')" 2>$null }
if ($LASTEXITCODE -eq 0 -and "$fila".Trim() -ne "0" -and "$fila".Trim() -ne "") { Falhar "ha $("$fila".Trim()) tarefa(s) do painel na fila ou rodando; espere terminarem (reiniciar o executor interromperia)" }
$sujo = @(Nativo { git status --porcelain --untracked-files=no })
if ($sujo.Count) { Falhar "ha mudancas suas nao salvas no codigo (git status); salve (commit) ou guarde (stash) antes:`n$($sujo -join "`n")" }
$ramo = (Nativo { git branch --show-current }).Trim()
if (-not $ramo) { Falhar "o repositorio esta sem ramo (HEAD solto); entre num ramo (ex.: git switch main)" }
Write-Host "ok: sem tarefa na fila, sem mudanca local, ramo $ramo"

# 2. codigo -----------------------------------------------------------------------
Passo "2. codigo novo no GitHub"
Nativo { git fetch origin 2>&1 | ForEach-Object { "$_" } } | Out-Null
if ($LASTEXITCODE -ne 0) { Falhar "git fetch falhou (sem internet ou sem acesso ao repositorio?)" }
$remoto = "origin/$ramo"
Nativo { git rev-parse --verify --quiet $remoto } | Out-Null
if ($LASTEXITCODE -ne 0) { Falhar "o ramo $remoto nao existe no GitHub" }
$chegando = @(Nativo { git log --oneline "HEAD..$remoto" })
$adiantados = @(Nativo { git log --oneline "$remoto..HEAD" })
if ($adiantados.Count -and $chegando.Count) { Falhar "o seu codigo e o do GitHub divergiram ($($adiantados.Count) commit(s) so aqui, $($chegando.Count) so la); resolva com git a mao" }
if ($chegando.Count) {
    Write-Host "$($chegando.Count) mudanca(s) novas no GitHub:"
    $chegando | Select-Object -First 25 | ForEach-Object { Write-Host "  $PSItem" }
    if ($chegando.Count -gt 25) { Write-Host "  ... e mais $($chegando.Count - 25)" }
    if (-not $Simular) {
        Nativo { git pull --ff-only origin $ramo 2>&1 | ForEach-Object { "$_" } } | Out-Null
        if ($LASTEXITCODE -ne 0) { Falhar "git pull --ff-only falhou" }
        Write-Host "codigo atualizado" -ForegroundColor Green
    }
}
else { Write-Host "o codigo ja esta na versao mais nova do GitHub" }
if ($adiantados.Count) { Write-Host "(aviso: $($adiantados.Count) commit(s) seu(s) ainda nao estao no GitHub)" -ForegroundColor Yellow }

# 3. esquema ------------------------------------------------------------------------
Passo "3. estrutura do banco (migracoes)"
$migrar = Join-Path $raiz "db\manutencao\migrar_esquema.ps1"
$estado = @(Nativo { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $migrar -Status -Conteiner $Conteiner -Banco $Banco 2>&1 | ForEach-Object { "$_" } })
$estado | ForEach-Object { Write-Host $PSItem }
if ($LASTEXITCODE -ne 0) { Falhar "nao consegui ler as migracoes pendentes" }
$linhaPend = $estado | Where-Object { $PSItem -match '^pendentes: (\d+)' } | Select-Object -Last 1
$pendentes = if ($linhaPend -match '(\d+)') { [int]$Matches[1] } else { 0 }
if ($pendentes -gt 0) {
    if ($Simular) { Write-Host "(simulacao) faria um backup com a etiqueta antes-atualizar e aplicaria $pendentes migracao(oes)" }
    else {
        if (-not $SemBackup) {
            Write-Host "backup antes de mexer na estrutura (etiqueta antes-atualizar) ..."
            Nativo { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $raiz "db\manutencao\backup_banco.ps1") -Etiqueta "antes-atualizar" 2>&1 | ForEach-Object { Write-Host "    $PSItem" } }
            if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 2) { Falhar "o backup falhou; as migracoes NAO foram aplicadas" }
        }
        Nativo { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $migrar -Conteiner $Conteiner -Banco $Banco 2>&1 | ForEach-Object { Write-Host "    $PSItem" } }
        if ($LASTEXITCODE -ne 0) { Falhar "uma migracao falhou (o backup 'antes-atualizar' esta na pasta de backups); veja a mensagem acima" }
    }
}

# 4. servicos -----------------------------------------------------------------------
Passo "4. servicos (ETL, painel, executor)"
if ($Simular) { Write-Host "(simulacao) reconstruiria a imagem do ETL e reconstruiria/reiniciaria o painel e o executor" }
elseif (-not $chegando.Count -and $pendentes -eq 0) { Write-Host "nada mudou: servicos mantidos como estao" }
else {
    Push-Location $infra
    try {
        Nativo { docker compose -f docker-compose.stack.yml -f docker-compose.etl.yml build etl 2>&1 | ForEach-Object { "$_" } } | Out-Null
        if ($LASTEXITCODE -ne 0) { Falhar "a imagem do ETL nao reconstruiu (docker compose build etl)" }
        Write-Host "imagem do ETL ok"
    }
    finally { Pop-Location }
    $painel = docker ps -a --filter "name=^dw-painel$" --format "{{.Names}}"
    if ($painel) {
        Nativo { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "painel.ps1") up 2>&1 | ForEach-Object { "$_" } } | Out-Null
        if ($LASTEXITCODE -ne 0) { Falhar "o painel nao subiu (infra\scripts\painel.ps1 logs)" }
        $ok = $false
        for ($i = 0; $i -lt 20 -and -not $ok; $i++) {
            Start-Sleep -Seconds 3
            try { $ok = ((Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8088/saude" -TimeoutSec 3).StatusCode -eq 200) } catch { $ok = $false }
        }
        if (-not $ok) { Falhar "o painel subiu, mas /saude nao responde (infra\scripts\painel.ps1 logs)" }
        Write-Host "painel e executor ok" -ForegroundColor Green
    }
    else { Write-Host "(o painel nao esta instalado neste computador: nada a reiniciar)" }
}
Write-Host "`n=== concluido $(Get-Date -Format 'HH:mm:ss') ===" -ForegroundColor Green
exit 0
