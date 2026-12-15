# Aplica as migrações do esquema (db/migracoes/NNNN_nome.sql) que ainda não foram aplicadas neste banco.
#
# Cada migração roda UMA vez, em ordem, numa transação só (se falhar, nada fica pela metade e o script para), e é registrada em catalogo.migracoes
# com o hash do arquivo. Como escrever uma migração: db/migracoes/LEIAME_migracoes.md. Roda no computador, com o papel administrador do banco (postgres).
#
# Uso, a partir da raiz do repositório:
#   .\db\manutencao\migrar_esquema.ps1 -Status      # lista aplicadas e pendentes, sem mudar nada (e sem criar a tabela de controle)
#   .\db\manutencao\migrar_esquema.ps1 -Simular     # mostra o que rodaria
#   .\db\manutencao\migrar_esquema.ps1              # aplica as pendentes (faça um backup antes: infra\scripts\atualizar_sistema.ps1 faz)
#   .\db\manutencao\migrar_esquema.ps1 -Marcar      # registra as pendentes como já aplicadas SEM rodá-las (instalação nova; db/instalar.ps1 usa)
# Código de saída: 0 = em dia (ou aplicou tudo); 1 = falhou ou não pôde rodar.
param(
    [string]$Conteiner = "dw-postgis",
    [string]$Banco = "data_warehouse",
    [string]$Papel = "postgres",
    [switch]$Status,
    [switch]$Simular,
    [switch]$Marcar
)
$ErrorActionPreference = "Stop"
$utf8 = New-Object System.Text.UTF8Encoding($false)
$raiz = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

function Falhar($msg) { Write-Host "ERRO: $msg" -ForegroundColor Red; exit 1 }

# Roda um texto SQL no banco (por arquivo copiado para o conteiner: o pipe do PowerShell 5.1 troca acentos por ?). Devolve @{Codigo; Saida}.
function Rodar-Sql([string]$texto, [string[]]$extra = @()) {
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("dw_migr_" + [guid]::NewGuid().ToString("N") + ".sql")
    [System.IO.File]::WriteAllText($tmp, $texto, $utf8)
    docker cp $tmp "${Conteiner}:/tmp/dw_migr.sql" 2>&1 | Out-Null
    Remove-Item -LiteralPath $tmp -Force
    $ErrorActionPreference = "Continue"      # o stderr do psql (NOTICE) nao e erro
    $saida = & docker exec $Conteiner psql -U $Papel -d $Banco -v ON_ERROR_STOP=1 -q @extra -f /tmp/dw_migr.sql 2>&1
    $codigo = $LASTEXITCODE
    docker exec -u root $Conteiner rm -f /tmp/dw_migr.sql 2>&1 | Out-Null
    $ErrorActionPreference = "Stop"
    return @{ Codigo = $codigo; Saida = (($saida | ForEach-Object { "$_" }) -join "`n").Trim() }
}

# SHA-256 do conteudo com fim de linha normalizado (o git do Windows troca CRLF por LF) e sem BOM: o mesmo valor em qualquer computador.
function Hash-Arquivo([string]$caminho) {
    $texto = [System.IO.File]::ReadAllText($caminho, $utf8).TrimStart([char]0xFEFF).Replace("`r`n", "`n")
    $sha = [System.Security.Cryptography.SHA256]::Create()
    return (($sha.ComputeHash($utf8.GetBytes($texto)) | ForEach-Object { $_.ToString("x2") }) -join "")
}

# --- o banco e a pasta ---------------------------------------------------------
$tem = Rodar-Sql "SELECT CASE WHEN to_regnamespace('catalogo') IS NULL THEN 'sem_catalogo' WHEN to_regclass('catalogo.migracoes') IS NULL THEN 'sem_tabela' ELSE 'ok' END;" @("-At")
if ($tem.Codigo -ne 0) { Falhar "nao consegui falar com o banco ($Conteiner / $Banco): $($tem.Saida)" }
if ($tem.Saida -eq "sem_catalogo") { Falhar "o banco $Banco nao tem estrutura (schema catalogo): instale primeiro com db\instalar.ps1" }
$temTabela = ($tem.Saida -eq "ok")

$pasta = Join-Path $raiz "db\migracoes"
$arquivos = @()
if (Test-Path $pasta) {
    $arquivos = @(Get-ChildItem -LiteralPath $pasta -File -Filter "*.sql" | Sort-Object Name)
    foreach ($a in $arquivos) {
        if ($a.Name -notmatch '^\d{4}_[a-z0-9_]+\.sql$') { Falhar "nome de migracao invalido: $($a.Name) (use NNNN_descricao.sql, so minusculas, numeros e _)" }
    }
}

# --- o que ja foi aplicado ------------------------------------------------------
$aplicadas = @{}
if ($temTabela) {
    $r = Rodar-Sql "SELECT arquivo || '|' || hash FROM catalogo.migracoes;" @("-At")
    if ($r.Codigo -ne 0) { Falhar "nao consegui ler catalogo.migracoes: $($r.Saida)" }
    foreach ($l in ($r.Saida -split "`n")) { if ($l.Trim()) { $p = $l.Trim() -split "\|"; $aplicadas[$p[0]] = $p[1] } }
}

$pendentes = @(); $alteradas = @()
foreach ($a in $arquivos) {
    $h = Hash-Arquivo $a.FullName
    if (-not $aplicadas.ContainsKey($a.Name)) { $pendentes += @{ Nome = $a.Name; Hash = $h; Caminho = $a.FullName } }
    elseif ($aplicadas[$a.Name] -ne $h) { $alteradas += $a.Name }
}
$semArquivo = @($aplicadas.Keys | Where-Object { $PSItem -notin ($arquivos | ForEach-Object { $PSItem.Name }) } | Sort-Object)

Write-Host "=== migracoes do esquema ($Banco) ==="
if (-not $temTabela) { Write-Host "controle (catalogo.migracoes): ainda nao iniciado neste banco" }
foreach ($a in $arquivos) {
    $estado = if ($pendentes.Nome -contains $a.Name) { "PENDENTE" } elseif ($alteradas -contains $a.Name) { "APLICADA, mas o arquivo mudou depois" } else { "aplicada" }
    Write-Host ("  {0}  {1}" -f $a.Name, $estado)
}
if (-not $arquivos) { Write-Host "  (nenhuma migracao na pasta: o esquema instalado e a base)" }
foreach ($n in $semArquivo) { Write-Host "  $n  registrada no banco, mas o arquivo nao existe mais nesta pasta" -ForegroundColor Yellow }
if ($alteradas) { Write-Host "AVISO: $($alteradas.Count) migracao(oes) foi(ram) editada(s) depois de aplicada(s); migracao publicada nao se edita (escreva outra)." -ForegroundColor Yellow }
Write-Host "pendentes: $($pendentes.Count)"

if ($Status -or (($pendentes.Count -eq 0) -and -not $Marcar)) { exit 0 }
if ($Simular) { Write-Host "(simulacao: nada foi aplicado)"; exit 0 }

# --- a tabela de controle -------------------------------------------------------
if (-not $temTabela) {
    $sqlTabela = [System.IO.File]::ReadAllText((Join-Path $raiz "db\esquema\migracoes.sql"), $utf8)
    $r = Rodar-Sql $sqlTabela
    if ($r.Codigo -ne 0) { Falhar "nao consegui criar catalogo.migracoes: $($r.Saida)" }
    Write-Host "criada a tabela de controle catalogo.migracoes"
}
if ($pendentes.Count -eq 0) { exit 0 }

# --- aplica (ou marca) -----------------------------------------------------------
foreach ($m in $pendentes) {
    $texto = [System.IO.File]::ReadAllText($m.Caminho, $utf8).TrimStart([char]0xFEFF)
    $marca = "INSERT INTO catalogo.migracoes (arquivo, hash, marcada_sem_rodar) VALUES ('$($m.Nome)', '$($m.Hash)', $($Marcar.IsPresent.ToString().ToLower()));"
    if ($Marcar) { $sql = $marca; $extra = @() }
    else { $sql = $texto + "`n;`n" + $marca; $extra = @("--single-transaction") }
    $r = Rodar-Sql $sql $extra
    if ($r.Codigo -ne 0) {
        Write-Host "FALHOU: $($m.Nome) (nada desta migracao foi gravado)" -ForegroundColor Red
        Write-Host $r.Saida
        Write-Host "As migracoes seguintes NAO foram aplicadas. Corrija e rode de novo." -ForegroundColor Red
        exit 1
    }
    Write-Host $(if ($Marcar) { "marcada: $($m.Nome)" } else { "aplicada: $($m.Nome)" }) -ForegroundColor Green
}
exit 0
