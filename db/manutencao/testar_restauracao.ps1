# Teste de restauração de um backup do data_warehouse: restaura num servidor PostgreSQL DESCARTÁVEL, confere e registra o resultado.
#
# Um backup só vale depois de restaurado. Este script prova que o backup serve, sem encostar no banco em uso:
#   1. escolhe o backup (o mais recente completo da pasta de backups, ou o que você indicar com -Backup);
#   2. sobe um contêiner novo da imagem do PostGIS, com um servidor vazio dentro dele (db/manutencao/testar_restauracao.sh), e restaura o dump nele
#      (a pasta do backup entra no contêiner só para leitura);
#   3. confere: o pg_restore sem erros, todas as tabelas do índice do dump existem, e as tabelas grandes não vieram vazias;
#   4. descarta o contêiner (e com ele o banco de teste) e grava uma linha em catalogo.testes_restauracao, que o painel mostra na tela Backups.
#
# Não altera o banco em uso. Usa o disco do Docker para o banco de teste (do tamanho do banco) enquanto roda; leva de 15 a 40 minutos.
# Não roda junto com uma atualização das fontes (a trava de infra\logs\atualizar_fontes.lock): o teste disputaria o disco e o processador.
#
# Uso, a partir da raiz do repositório:
#   .\db\manutencao\testar_restauracao.ps1                      # testa o backup completo mais recente
#   .\db\manutencao\testar_restauracao.ps1 -Backup 20261214-183241-fase3
#   .\db\manutencao\testar_restauracao.ps1 -SemRegistro         # só testa e mostra, sem gravar no catálogo
# Código de saída: 0 = restauração conferida; 1 = o teste achou problema ou não pôde rodar.
param(
    [string]$Backup = "",
    [string]$Destino = "",           # pasta dos backups; vazio: DW_BACKUP_DIR, $DW_BackupLocal de infra\dw.local.ps1, ou D:\backups\data_warehouse
    [int]$Paralelo = 4,
    [string]$Imagem = "postgis/postgis:18-3.6",
    [switch]$SemRegistro
)
$ErrorActionPreference = "Stop"
$raizRepo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$localCfg = Join-Path $raizRepo "infra\dw.local.ps1"
if (Test-Path $localCfg) { . $localCfg }
if (-not $Destino) { $Destino = if ($env:DW_BACKUP_DIR) { $env:DW_BACKUP_DIR } elseif ($DW_BackupLocal) { $DW_BackupLocal } else { "D:\backups\data_warehouse" } }

function Falhar($msg) { Write-Host "ERRO: $msg" -ForegroundColor Red; exit 1 }

if (-not (Test-Path -LiteralPath $Destino)) { Falhar "pasta de backups nao encontrada: $Destino" }
$trava = Join-Path $raizRepo "infra\logs\atualizar_fontes.lock"
if ((Test-Path $trava) -and (((Get-Date) - (Get-Item $trava).LastWriteTime).TotalHours -lt 12)) {
    Falhar "ha uma atualizacao das fontes em andamento ($trava); rode o teste depois que ela terminar"
}

# --- escolhe o backup ---------------------------------------------------------
$completos = Get-ChildItem -LiteralPath $Destino -Directory | Where-Object {
    $PSItem.Name -match '^\d{8}-\d{6}' -and $PSItem.Name -notmatch '\.parcial$' -and
    (Test-Path (Join-Path $PSItem.FullName "MANIFESTO.txt")) -and (Test-Path (Join-Path $PSItem.FullName "dump\toc.dat"))
}
if ($Backup) {
    $escolhido = $completos | Where-Object { $PSItem.Name -eq $Backup } | Select-Object -First 1
    if (-not $escolhido) { Falhar "backup completo '$Backup' nao encontrado em $Destino" }
}
else {
    $escolhido = $completos | Sort-Object Name -Descending | Select-Object -First 1
    if (-not $escolhido) { Falhar "nenhum backup completo em $Destino" }
}
$nome = $escolhido.Name
$bytes = (Get-ChildItem -LiteralPath (Join-Path $escolhido.FullName "dump") -File | Measure-Object Length -Sum).Sum
$gb = [math]::Round($bytes / 1GB, 2)

$saude = docker inspect -f "{{.State.Health.Status}}" dw-postgis 2>$null
if ($saude -ne "healthy") { Falhar "dw-postgis nao esta healthy (estado: '$saude'); o Docker Desktop esta aberto?" }

Write-Host "=== teste de restauracao: $nome ($gb GB) ==="
$inicio = Get-Date
$linhas = @{}; $info = @{}; $amostras = @()
$script:saida = @()
$sh = Join-Path $PSScriptRoot "testar_restauracao.sh"
# O .sh pode estar com fim de linha do Windows: o tr tira o \r. O stdin do bash fica fechado (</dev/null) para o psql nao comer o script.
$cmd = "tr -d '\r' < /teste.sh > /tmp/t.sh; bash /tmp/t.sh < /dev/null"
$ErrorActionPreference = "Continue"   # o stderr do initdb/pg_restore nao pode virar erro (PowerShell 5.1)
docker run --rm --shm-size=1g -e "PARALELO=$Paralelo" -v "$($escolhido.FullName)\dump:/backup/dump:ro" -v "${sh}:/teste.sh:ro" --entrypoint bash $Imagem -c $cmd 2>&1 | ForEach-Object {
    $l = "$PSItem"
    if ($l -match '^@@([a-z_]+)=(.*)$') {
        $k = $Matches[1]; $v = $Matches[2]
        if ($k -eq "linhas") { $p = $v -split ":"; $linhas[$p[0]] = [long]$p[1] }
        elseif ($k -eq "amostra_erro") { $amostras += $v }
        else { $info[$k] = $v }
        Write-Host "  $k = $v"
    }
    else { Write-Host "  $l" }
}
$ErrorActionPreference = "Stop"
$fim = Get-Date
$min = [math]::Round(($fim - $inicio).TotalMinutes, 1)

# --- avalia -------------------------------------------------------------------
$problemas = @()
if ($info["erro"]) { $problemas += $info["erro"] }
if ($info["fim"] -ne "1") { $problemas += "o teste nao chegou ao fim" }
if ([int]$info["tabelas_no_dump"] -le 0) { $problemas += "indice do dump sem tabelas" }
if ([int]$info["erros_restauracao"] -gt 0) { $problemas += "$($info['erros_restauracao']) erro(s) no pg_restore" }
if ([int]$info["tabelas_ausentes"] -gt 0) { $problemas += "$($info['tabelas_ausentes']) tabela(s) do dump ausentes depois de restaurar" }
if ($linhas.Count -eq 0) { $problemas += "nenhuma tabela grande encontrada para conferir" }
foreach ($k in $linhas.Keys) { if ($linhas[$k] -le 0) { $problemas += "$k veio vazia" } }
$ok = ($problemas.Count -eq 0)
$detalhe = if ($ok) { "restauracao conferida" } else { ($problemas + $amostras) -join " | " }
if ($ok) { Write-Host ("RESTAURACAO OK: {0} em {1} min" -f $nome, $min) -ForegroundColor Green }
else { Write-Host ("RESTAURACAO COM PROBLEMA: {0}" -f $detalhe) -ForegroundColor Red }

# --- registra -----------------------------------------------------------------
if (-not $SemRegistro) {
    $q = { param($t) "'" + ($t -replace "'", "''") + "'" }
    $json = ($linhas.GetEnumerator() | ForEach-Object { '"' + $_.Key + '": ' + $_.Value }) -join ", "
    $sql = "INSERT INTO catalogo.testes_restauracao (backup, iniciado_em, concluido_em, ok, duracao_min, tamanho_gb, tabelas_no_dump, tabelas_ausentes, erros_restauracao, linhas_tabelas_grandes, detalhe) VALUES (" +
        (& $q $nome) + ", " + (& $q $inicio.ToString("o")) + ", " + (& $q $fim.ToString("o")) + ", " + $ok.ToString().ToLower() + ", $min, $gb, " +
        [int]$info["tabelas_no_dump"] + ", " + [int]$info["tabelas_ausentes"] + ", " + [int]$info["erros_restauracao"] + ", " + (& $q ("{" + $json + "}")) + "::jsonb, " + (& $q $detalhe) + ");"
    $arq = Join-Path $env:TEMP "dw_teste_restauracao.sql"
    [System.IO.File]::WriteAllText($arq, $sql, (New-Object System.Text.UTF8Encoding($false)))
    # redirecionamento do cmd: o pipe do PowerShell 5.1 troca acentos por ?
    cmd /c "docker exec -i dw-postgis psql -U postgres -d data_warehouse -v ON_ERROR_STOP=1 -q < `"$arq`""
    if ($LASTEXITCODE -ne 0) { Write-Host "AVISO: nao consegui gravar o resultado em catalogo.testes_restauracao (esquema aplicado? db/esquema/restauracao.sql)" -ForegroundColor Yellow }
    else { Write-Host "resultado gravado em catalogo.testes_restauracao" }
    Remove-Item -LiteralPath $arq -Force -ErrorAction SilentlyContinue
}
exit $(if ($ok) { 0 } else { 1 })
