# Restaura um backup do data_warehouse para um BANCO NOVO, ao lado do atual. Nunca mexe no banco em uso.
#
# Voltar a um backup nunca é feito por cima do banco em uso: este script cria um banco novo (por padrão data_warehouse_restaurado_AAAAMMDD-HHMMSS) no mesmo
# servidor PostgreSQL, restaura o backup nele, confere (erros do pg_restore, tabelas do índice do dump, linhas das tabelas grandes) e para. Você olha o
# banco novo, e só então decide trocar: db/manutencao/trocar_banco.ps1 (com confirmação digitada; o banco antigo é guardado, nunca apagado).
#
# Para provar que o backup serve sem criar nada no servidor em uso, use db/manutencao/testar_restauracao.ps1 (servidor descartável).
#
# Uso, a partir da raiz do repositório:
#   .\db\manutencao\restaurar_backup.ps1 -Simular                     # mostra o que faria (qual backup, qual nome de banco), sem criar nada
#   .\db\manutencao\restaurar_backup.ps1                              # restaura o backup completo mais recente
#   .\db\manutencao\restaurar_backup.ps1 -Backup 20261214-183241-fase3 -NomeBanco dw_volta
#   .\db\manutencao\restaurar_backup.ps1 -Conteiner outro_postgis -SemDonos    # num servidor novo (sem os papéis do banco original)
#
# Papéis: o dump guarda dono e permissões de cada objeto. No mesmo servidor os papéis já existem e tudo volta como era. Num servidor NOVO, use
# -AplicarGlobals (cria os papéis a partir de globals.sql, se o backup tiver; os backups do painel não têm, por não guardar hashes de senha) ou -SemDonos
# (ignora donos e permissões; os dados voltam, as permissões você refaz com db/instalar.ps1 e as senhas dos papéis).
#
# Gasta espaço do disco do Docker do tamanho do banco (e o do backup, copiado para dentro do contêiner durante a restauração) e leva de 15 a 40 minutos;
# o banco em uso continua funcionando, só mais lento. Não roda junto com uma atualização das fontes.
# Código de saída: 0 = restaurado e conferido; 1 = problema (o banco novo, se foi criado, fica para você olhar; apague-o com DROP DATABASE quando não precisar).
param(
    [string]$Backup = "",
    [string]$Destino = "",            # pasta dos backups; vazio: DW_BACKUP_DIR, $DW_BackupLocal de infra\dw.local.ps1, ou D:\backups\data_warehouse
    [string]$NomeBanco = "",          # vazio: data_warehouse_restaurado_AAAAMMDD-HHMMSS (com _ no lugar do -)
    [string]$Conteiner = "dw-postgis",
    [int]$Paralelo = 4,
    [switch]$SemDonos,
    [switch]$AplicarGlobals,
    [switch]$Simular
)
$ErrorActionPreference = "Stop"
$raizRepo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$localCfg = Join-Path $raizRepo "infra\dw.local.ps1"
if (Test-Path $localCfg) { . $localCfg }
if (-not $Destino) { $Destino = if ($env:DW_BACKUP_DIR) { $env:DW_BACKUP_DIR } elseif ($DW_BackupLocal) { $DW_BackupLocal } else { "D:\backups\data_warehouse" } }
function Falhar($msg) { Write-Host "ERRO: $msg" -ForegroundColor Red; exit 1 }
# docker escreve progresso no stderr: no PowerShell 5.1 isso viraria erro
function Nativo([scriptblock]$bloco) { $antes = $ErrorActionPreference; $ErrorActionPreference = "Continue"; try { & $bloco } finally { $ErrorActionPreference = $antes } }

if (-not (Test-Path -LiteralPath $Destino)) { Falhar "pasta de backups nao encontrada: $Destino" }
$trava = Join-Path $raizRepo "infra\logs\atualizar_fontes.lock"
if ((Test-Path $trava) -and (((Get-Date) - (Get-Item $trava).LastWriteTime).TotalHours -lt 12)) { Falhar "ha uma atualizacao das fontes em andamento ($trava); tente depois que ela terminar" }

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
$gb = [math]::Round(((Get-ChildItem -LiteralPath (Join-Path $escolhido.FullName "dump") -File | Measure-Object Length -Sum).Sum) / 1GB, 2)

# --- nome do banco novo -------------------------------------------------------
if (-not $NomeBanco) { $NomeBanco = "data_warehouse_restaurado_" + (Get-Date -Format "yyyyMMdd_HHmmss") }
if ($NomeBanco -notmatch '^[a-z][a-z0-9_]{0,62}$') { Falhar "nome de banco invalido: use minusculas, numeros e _ (comecando por letra, ate 63)" }
if ($NomeBanco -in @("postgres", "template0", "template1", "template_postgis")) { Falhar "nome reservado: $NomeBanco" }

# healthy, ou em execucao quando o contêiner nao tem verificacao de saude (servidor de teste)
$saude = (Nativo { docker inspect -f "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}" $Conteiner 2>$null }) -join ""
if ($saude -ne "running|healthy" -and $saude -ne "running|") { Falhar "$Conteiner nao esta de pe e saudavel (estado: '$saude'); o Docker esta aberto?" }
$existe = (Nativo { docker exec $Conteiner psql -U postgres -d postgres -At -c "SELECT 1 FROM pg_database WHERE datname = '$NomeBanco'" 2>$null }) -join ""
if ($existe.Trim() -eq "1") { Falhar "ja existe um banco chamado $NomeBanco em ${Conteiner}: escolha outro -NomeBanco (este script nunca restaura por cima de banco existente)" }

Write-Host "=== restaurar backup para um banco novo ==="
Write-Host "backup:     $nome ($gb GB)"
Write-Host "servidor:   $Conteiner"
Write-Host "banco novo: $NomeBanco   (o banco em uso NAO sera tocado)"
Write-Host ("modo:       paralelo $Paralelo; {0}" -f $(if ($SemDonos) { "sem donos e permissoes" } else { "com donos e permissoes (os papeis precisam existir no servidor)" }))
if ($Simular) { Write-Host "(simulacao: nada foi criado)"; exit 0 }

$temGlobals = Test-Path (Join-Path $escolhido.FullName "globals.sql")
if ($AplicarGlobals -and -not $temGlobals) { Falhar "este backup nao tem globals.sql (os backups do painel nao guardam); use -SemDonos ou crie os papeis a mao" }

# --- restaura -------------------------------------------------------------------
$carimbo = Get-Date -Format "yyyyMMddHHmmss"
$tmp = "/tmp/dwrestaurar_$carimbo"
$inicio = Get-Date
$criado = $false
try {
    Nativo { docker exec $Conteiner sh -c "rm -rf $tmp && mkdir -p $tmp" } | Out-Null
    Write-Host "copiando o backup para dentro do contêiner ($gb GB) ..."
    Nativo { docker cp (Join-Path $escolhido.FullName "dump") "${Conteiner}:$tmp/dump" 2>&1 | ForEach-Object { "$_" } } | Out-Null
    if ($LASTEXITCODE -ne 0) { Falhar "docker cp do dump falhou" }
    Nativo { docker cp (Join-Path $PSScriptRoot "conferir_banco_restaurado.sh") "${Conteiner}:$tmp/conferir.sh" 2>&1 | ForEach-Object { "$_" } } | Out-Null
    if ($AplicarGlobals) {
        Nativo { docker cp (Join-Path $escolhido.FullName "globals.sql") "${Conteiner}:$tmp/globals.sql" 2>&1 | ForEach-Object { "$_" } } | Out-Null
        Write-Host "aplicando globals.sql (papeis que ja existem dao erro e sao ignorados) ..."
        Nativo { docker exec $Conteiner psql -U postgres -d postgres -q -f "$tmp/globals.sql" 2>&1 | Out-Null }
    }

    Write-Host "criando o banco $NomeBanco ..."
    Nativo { docker exec $Conteiner createdb -U postgres -T template0 -E UTF8 $NomeBanco 2>&1 | ForEach-Object { "$_" } } | Out-Null
    if ($LASTEXITCODE -ne 0) { Falhar "createdb falhou" }
    $criado = $true

    Write-Host "pg_restore -j $Paralelo (isso leva de 15 a 40 minutos) ..."
    $opcoes = if ($SemDonos) { "--no-owner --no-acl" } else { "" }
    $saidaRestore = Nativo { docker exec $Conteiner sh -c "pg_restore -U postgres -d $NomeBanco -j $Paralelo $opcoes $tmp/dump 2> $tmp/erros.txt; echo CODIGO=`$?; grep -c '^pg_restore: error' $tmp/erros.txt; grep '^pg_restore: error' $tmp/erros.txt | head -5" 2>&1 | ForEach-Object { "$_" } }
    $codigoRestore = ($saidaRestore | Where-Object { $PSItem -match '^CODIGO=' } | Select-Object -First 1) -replace 'CODIGO=', ''
    $linhasSaida = @($saidaRestore | Where-Object { $PSItem -notmatch '^CODIGO=' })
    $erros = if ($linhasSaida.Count -and $linhasSaida[0] -match '^\d+$') { [int]$linhasSaida[0] } else { -1 }
    $amostras = @($linhasSaida | Select-Object -Skip 1)
    Write-Host "pg_restore: codigo $codigoRestore, $erros erro(s)"
    $amostras | ForEach-Object { Write-Host "    $PSItem" -ForegroundColor Yellow }

    Write-Host "conferindo (ANALYZE, tabelas do indice, linhas das tabelas grandes) ..."
    $info = @{}; $linhas = @{}
    Nativo { docker exec $Conteiner bash -c "tr -d '\r' < $tmp/conferir.sh > $tmp/c.sh; bash $tmp/c.sh $tmp/dump $NomeBanco" 2>&1 | ForEach-Object { "$_" } } | ForEach-Object {
        if ($PSItem -match '^@@([a-z_]+)=(.*)$') {
            if ($Matches[1] -eq "linhas") { $p = $Matches[2] -split ":"; $linhas[$p[0]] = [long]$p[1] } else { $info[$Matches[1]] = $Matches[2] }
            Write-Host "  $($Matches[1]) = $($Matches[2])"
        }
    }
}
finally {
    Nativo { docker exec $Conteiner rm -rf $tmp 2>&1 | Out-Null }
}

# --- avalia ---------------------------------------------------------------------
$problemas = @()
if ($info["erro"]) { $problemas += $info["erro"] }
if ($info["fim"] -ne "1") { $problemas += "a conferencia nao chegou ao fim" }
if ($erros -ne 0) { $problemas += "$erros erro(s) no pg_restore" }
if ([int]$info["tabelas_ausentes"] -gt 0) { $problemas += "$($info['tabelas_ausentes']) tabela(s) do dump ausentes" }
if ($linhas.Count -eq 0) { $problemas += "nenhuma tabela grande encontrada para conferir" }
foreach ($k in $linhas.Keys) { if ($linhas[$k] -le 0) { $problemas += "$k veio vazia" } }
$min = [math]::Round(((Get-Date) - $inicio).TotalMinutes, 1)
if ($problemas.Count -eq 0) {
    Write-Host ("`nRESTAURADO E CONFERIDO: banco {0} em {1} min. O banco em uso nao foi tocado." -f $NomeBanco, $min) -ForegroundColor Green
    Write-Host "Olhe o banco novo (por exemplo: .\infra\scripts\dw.ps1 psql -Sql ""..."" apontando para ele). Para trocar pelo atual:"
    Write-Host "  .\db\manutencao\trocar_banco.ps1 -Restaurado $NomeBanco -Conteiner $Conteiner"
    exit 0
}
Write-Host ("`nRESTAURACAO COM PROBLEMA: {0}" -f ($problemas -join " | ")) -ForegroundColor Red
if ($criado) { Write-Host "O banco $NomeBanco ficou no servidor para voce olhar; apague-o quando nao precisar (DROP DATABASE $NomeBanco;)." }
exit 1
