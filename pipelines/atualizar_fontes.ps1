# Atualizacao periodica das fontes vivas do data warehouse (decidida em 2026-10-23: a cada 15 dias).
#
# Roda em sequencia (decidido em 2026-10-23: backup antes e depois):
#   0. BACKUP ANTES (backup_banco.ps1, so local), SALVO se ja existe backup completo de menos de 24 h (reaproveita, ex.: o das 00:10). Se falhar, NADA e atualizado.
#   cada fonte roda no conteiner etl (infra/scripts/dw.ps1 etl ...):
#   1. PRODES        (so baixa e grava o bioma cuja edicao do INPE mudou; os demais sao pulados)
#   1b. PRODES marco UE, Sisema-MG, IDAF-ES, IBGE quilombolas (incluidos em 2026-12-01) e CNUC pelo WFS (2026-12-11, so poligonos; as UCs so com ponto nao mudam): ANTES de baixar, cada pipeline le o estado da fonte e o do banco (edicao do arquivo, ou
#       impressao dos atributos: dwlib/impressao.py); se forem iguais, NAO baixa nada e segue para a proxima. A coleta completa e refeita se a ultima tem mais de 30 dias.
#   1a. Ponte PRODES x municipio (2026-12-12): completa resultados.prodes_municipio com os poligonos vigentes que o PRODES trouxe e ainda nao tem par (so acrescenta; sem isso
#       eles ficam fora da camada v_prodes_municipio do GeoServer) e registra o resultado em catalogo.v_resultados.
#   2. MapBiomas Alerta
#   2b. FUNAI (terras indigenas, ~10 s)
#   2c. DETER (alertas do INPE, Amazonia e Cerrado, ~8 min na primeira carga; depois so as mudancas)
#   3. SICAR         (as 27 UFs; ~25 min com o PC ligado)
#   4. retencao      (apaga as versoes fechadas alem do prazo de db/retencao.yaml; trava de 20% por tabela)
#   5. BACKUP DEPOIS (backup_banco.ps1; com copia externa se quem cuida do banco configurou um destino: DW_BACKUP_EXTERNO ou infra\dw.local.ps1). Como acontece no domingo, o backup agendado das 03:00 (DW-Backup-Domingo-3h)
#      usa -PularSeRecenteHoras 6 e nao duplica. Backups sem etiqueta seguem a retencao (-Manter) do backup_banco.ps1.
# O SIDRA NAO entra: so roda sob demanda, por produto pedido. INCRA (assentamentos e SIGEF) fica de fora enquanto o servidor
# do Acervo Fundiario nao voltar.
#
# Uma fonte que falha NAO derruba as outras: o erro vai para catalogo.cargas (status 'falhou') e para o log, e o codigo de saida
# final e 1. O ANALYZE de cada tabela ja roda ao fim de cada pipeline (dwlib.catalogo.Carga). Nao usa --aceitar-queda: se uma
# fonte entregar muito menos do que o banco tem, ela NAO e gravada e fica registrada como falha para voce conferir.
#
# Uso:
#   .\pipelines\atualizar_fontes.ps1                 # tudo, de verdade (e o que a tarefa agendada roda)
#   .\pipelines\atualizar_fontes.ps1 -Simular        # pipelines com --simular e retencao so em relatorio
#   .\pipelines\atualizar_fontes.ps1 -Fontes prodes,mapbiomas   # so algumas (prodes, ponte, marco_ue, mapbiomas, funai, deter, ibama, ibama_autos, icmbio, icmbio_autos, sema, mte, sisema_mg, idaf_es, quilombolas, cnuc, sicar, retencao)
# Log: infra\logs\atualizacao_AAAAMMDD-HHMMSS.log
param(
    [string[]]$Fontes = @("prodes", "ponte", "marco_ue", "mapbiomas", "funai", "deter", "ibama", "ibama_autos", "icmbio", "icmbio_autos", "sema", "mte", "sisema_mg", "idaf_es", "quilombolas", "cnuc", "sicar", "retencao"),
    [switch]$Simular,
    [switch]$SemBackup,         # para testes: nao faz os backups
    [Alias("SemDrive")][switch]$SemCopiaExterna   # para testes: o backup de depois nao faz a copia externa
)

$ErrorActionPreference = "Continue"
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8

$Raiz = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Dw = Join-Path $Raiz "infra\scripts\dw.ps1"
$PastaLog = Join-Path $Raiz "infra\logs"
New-Item -ItemType Directory -Force -Path $PastaLog | Out-Null
$Log = Join-Path $PastaLog ("atualizacao_{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
$Trava = Join-Path $PastaLog "atualizar_fontes.lock"
$UFs = "AC,AL,AM,AP,BA,CE,DF,ES,GO,MA,MG,MS,MT,PA,PB,PE,PI,PR,RJ,RN,RO,RR,RS,SC,SE,SP,TO"

function Escrever([string]$texto) {
    $linha = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $texto
    Write-Output $linha
    [System.IO.File]::AppendAllText($Log, $linha + [Environment]::NewLine, $utf8)
}

# evita duas atualizacoes ao mesmo tempo (a trava de uma execucao morta expira em 12 h)
if (Test-Path $Trava) {
    if (((Get-Date) - (Get-Item $Trava).LastWriteTime).TotalHours -lt 12) {
        Escrever "Ja ha uma atualizacao em andamento (trava $Trava). Nada feito."
        exit 3
    }
    Remove-Item -LiteralPath $Trava -Force
}
Set-Content -LiteralPath $Trava -Value $PID

try {
    Escrever ("=== atualizacao das fontes | fontes: {0} | simular: {1} ===" -f ($Fontes -join ","), $Simular.IsPresent)

    # o Docker precisa estar no ar e o banco saudavel
    $estado = docker inspect -f "{{.State.Health.Status}}" dw-postgis 2>$null
    if ($LASTEXITCODE -ne 0 -or $estado -ne "healthy") {
        Escrever "ERRO: dw-postgis nao esta saudavel (estado: '$estado'). Docker Desktop ligado? Abortado."
        exit 2
    }

    $falhas = @()
    # Registra no catalogo (catalogo.tentativas_fonte) a tentativa que NAO abriu carga: o servidor da fonte caiu antes, ou nao havia nada a fazer.
    # Se a carga ja registrou a tentativa, a funcao nao duplica. Falha em registrar nunca derruba a atualizacao.
    function Registrar-Tentativa([string[]]$datasets, [string]$nome, [string]$status, [string]$motivo, [datetime]$inicio) {
        if ($Simular -or -not $datasets) { return }
        $m = ($motivo -replace "'", "''"); if ($m.Length -gt 500) { $m = $m.Substring($m.Length - 500) }
        $ini = $inicio.ToString("yyyy-MM-ddTHH:mm:sszzz")
        foreach ($d in $datasets) {
            $sql = "SELECT catalogo.registrar_tentativa('$d', '$nome', '$status', '$m', '$ini'::timestamptz);"
            try { & $Dw psql -Papel etl -Sql $sql 2>&1 | Out-Null } catch { Escrever "AVISO: nao consegui registrar a tentativa de $d ($($_.Exception.Message))" }
        }
    }
    function Passo([string]$nome, [string[]]$argumentos, [string[]]$datasets = @(), [string]$exe = $Dw, [hashtable]$nomeados = @{}) {
        Escrever "--- $nome"
        $inicio = Get-Date
        $saida = New-Object System.Collections.Generic.List[string]
        & $exe @argumentos @nomeados 2>&1 | ForEach-Object { $saida.Add([string]$_); Escrever ("    " + $_) }
        $codigo = $LASTEXITCODE
        $min = [math]::Round(((Get-Date) - $inicio).TotalMinutes, 1)
        if ($codigo -ne 0) {
            Escrever "FALHOU: $nome (codigo $codigo, $min min)"; $script:falhas += $nome
            $erros = @($saida | Where-Object { $_ -match "Error|Exception|ERRO|Traceback|FALHOU|falhou" -and $_ -notmatch "^\s*File " })
            $motivo = if ($erros.Count) { ($erros | Select-Object -Last 2) -join " | " } else { "codigo de saida $codigo" }
            Registrar-Tentativa $datasets $nome "falhou" $motivo $inicio
        }
        else {
            Escrever "ok: $nome ($min min)"
            Registrar-Tentativa $datasets $nome "sem_mudanca" "terminou sem abrir carga: fonte sem edicao nova ou nada a fazer" $inicio
        }
    }
    $sim = if ($Simular) { @("--simular") } else { @() }
    $fazerBackup = -not $Simular -and -not $SemBackup
    $Backup = Join-Path $Raiz "db\manutencao\backup_banco.ps1"
    # Copia externa e opcional: so quando ha destino configurado (variavel de ambiente ou infra\dw.local.ps1; nomes antigos DW_DRIVE_BACKUP e $DW_DriveBackup valem).
    $cfgLocal = Join-Path $Raiz "infra\dw.local.ps1"
    if (Test-Path $cfgLocal) { . $cfgLocal }
    $temDestinoExterno = [bool]($env:DW_BACKUP_EXTERNO -or $env:DW_DRIVE_BACKUP -or $DW_BackupExterno -or $DW_DriveBackup)
    function Fazer-Backup([string]$rotulo, [bool]$externa) {
        Escrever "--- Backup $rotulo"
        $inicio = Get-Date
        $extra = @{ Manter = 6 }                      # hashtable: parametros NOMEADOS (uma lista viraria argumentos posicionais)
        if ($externa) { $extra.CopiarExterno = $true }
        if ($rotulo -eq "antes") { $extra.PularSeRecenteHoras = 24 }   # ja existe backup completo de menos de 24 h (ex.: o de 00:10)? reaproveita
        & $Backup @extra 2>&1 | ForEach-Object { Escrever ("    " + $_) }
        $codigo = $LASTEXITCODE
        $min = [math]::Round(((Get-Date) - $inicio).TotalMinutes, 1)
        # 0 = ok; 2 = backup local ok, so a copia externa falhou (segue, mas avisa)
        if ($codigo -eq 2) { Escrever "AVISO: backup $rotulo local ok, copia externa falhou ($min min)"; $script:falhas += "Backup $rotulo (copia externa)" }
        elseif ($codigo -ne 0) { Escrever "FALHOU: Backup $rotulo (codigo $codigo, $min min)"; $script:falhas += "Backup $rotulo" }
        else { Escrever "ok: Backup $rotulo ($min min)" }
        $script:codigoBackup = $codigo                # variavel de script: `return` misturaria a saida de Escrever com o codigo
    }

    if ($fazerBackup) {
        Fazer-Backup "antes" $false
        if ($codigoBackup -ne 0 -and $codigoBackup -ne 2) {
            Escrever "=== ABORTADO: sem o backup de antes nada e atualizado. RESULTADO: FALHAS em: $($falhas -join ', ') ==="
            exit 1
        }
    }

    if ($Fontes -contains "prodes")    { Passo "PRODES"            (@("etl", "fontes/prodes/desmatamento/scripts/prodes_desmatamento.py") + $sim) @("vetorial.prodes_desmatamento") }
    if ($Fontes -contains "ponte")     { Passo "Ponte PRODES x municipio" @() @() (Join-Path $Raiz "analises\ponte_prodes_municipio\scripts\atualizar_ponte_municipio.ps1") @{ Simular = $Simular.IsPresent } }   # derivado do PRODES: so acrescenta os poligonos vigentes sem par; registra o resultado no catalogo
    if ($Fontes -contains "marco_ue")  { Passo "PRODES marco UE" (@("etl", "fontes/prodes/marco_ue/scripts/marco_ue.py") + $sim) @("vetorial.prodes_marco_ue") }   # le a edicao do INPE e so baixa (~7 GB) se mudou
    if ($Fontes -contains "mapbiomas") { Passo "MapBiomas Alerta" (@("etl", "fontes/mapbiomas/alerta/scripts/mapbiomas_alerta.py") + $sim) @("vetorial.mapbiomas_alerta") }
    if ($Fontes -contains "funai")     { Passo "FUNAI (terras indigenas)" (@("etl", "fontes/funai/terras_indigenas/scripts/terras_indigenas.py") + $sim) @("vetorial.funai_terras_indigenas") }
    if ($Fontes -contains "deter")     { Passo "DETER (alertas)" (@("etl", "fontes/deter/alertas/scripts/deter_alertas.py", "--paralelo", "2") + $sim) @("vetorial.deter_alertas") }   # 2 (nao 4): o INPE devolve 429 a 4 ao mesmo tempo (09/11/2026)
    if ($Fontes -contains "ibama")     { Passo "IBAMA (embargos)" (@("etl", "fontes/ibama/embargos/scripts/embargos.py") + $sim) @("vetorial.ibama_embargos") }
    if ($Fontes -contains "ibama_autos") { Passo "IBAMA (autos de infracao)" (@("etl", "fontes/ibama/autos_infracao/scripts/autos_infracao.py") + $sim) @("vetorial.ibama_autos_infracao") }   # zip regerado todo dia: o download (~10 s) e a leitura previa
    if ($Fontes -contains "icmbio")    { Passo "ICMBio (areas embargadas)" (@("etl", "fontes/icmbio/areas_embargadas/scripts/areas_embargadas.py") + $sim) @("vetorial.icmbio_areas_embargadas") }
    if ($Fontes -contains "icmbio_autos") { Passo "ICMBio (autos de infracao)" (@("etl", "fontes/icmbio/autos_infracao/scripts/autos_infracao.py") + $sim) @("vetorial.icmbio_autos_infracao") }   # le total + data de edicao da camada e so baixa se mudou
    if ($Fontes -contains "sema")      { Passo "SEMA-MT (areas embargadas e desembargadas)" (@("etl", "fontes/sema_mt/areas_embargadas/scripts/areas_embargadas.py") + $sim) @("vetorial.sema_mt_areas_embargadas", "vetorial.sema_mt_areas_desembargadas") }
    if ($Fontes -contains "mte")       { Passo "MTE (cadastro de empregadores)" (@("etl", "fontes/mte/cadastro_empregadores/scripts/cadastro_empregadores.py") + $sim) @("tabular.mte_cadastro_empregadores") }
    if ($Fontes -contains "sisema_mg") { Passo "Sisema-MG (areas embargadas)" (@("etl", "fontes/sisema_mg/areas_embargadas/scripts/areas_embargadas.py") + $sim) @("vetorial.sisema_mg_areas_embargadas") }
    if ($Fontes -contains "idaf_es")   { Passo "IDAF-ES (areas com embargo)" (@("etl", "fontes/idaf_es/areas_embargadas/scripts/areas_embargadas.py") + $sim) @("vetorial.idaf_es_areas_embargadas") }
    if ($Fontes -contains "quilombolas") { Passo "IBGE (territorios quilombolas)" (@("etl", "fontes/ibge/territorios_quilombolas/scripts/territorios_quilombolas.py") + $sim) @("vetorial.ibge_territorios_quilombolas") }
    if ($Fontes -contains "cnuc")      { Passo "CNUC (unidades de conservacao, WFS)" (@("etl", "fontes/mma/unidades_conservacao/scripts/unidades_conservacao.py") + $sim) @("vetorial.mma_unidades_conservacao") }   # leitura previa: so baixa se a impressao dos atributos mudou
    if ($Fontes -contains "sicar")     { Passo "SICAR"             (@("etl", "fontes/sicar/imoveis/scripts/atualizar_imoveis_sicar.py", "--ufs", $UFs) + $sim) @("vetorial.sicar_imoveis") }
    if ($Fontes -contains "retencao") {
        $apagar = if ($Simular) { @() } else { @("--apagar") }
        Passo "Retencao de versoes fechadas" (@("etl", "db/manutencao/limpar_versoes_fechadas.py") + $apagar)
    }

    # versao do banco: fecha uma versao nova SO se alguma fonte mudou desde a ultima (catalogo.versoes_banco)
    if (-not $Simular) {
        $v = & $Dw psql -Papel etl -Sql "SELECT 'versao do banco: ' || catalogo.fechar_versao_banco('atualizacao das fontes em ' || to_char(now(), 'YYYY-MM-DD HH24:MI'));"  6>&1 2>&1
        if ($LASTEXITCODE -eq 0) { Escrever "--- versao do banco fechada (consulte: SELECT * FROM catalogo.versao_banco_atual())" } else { Escrever "AVISO: nao consegui fechar a versao do banco (codigo $LASTEXITCODE)"; $script:falhas += "Versao do banco" }
    }

    if ($fazerBackup) { Fazer-Backup "depois" ($temDestinoExterno -and -not $SemCopiaExterna) }

    Escrever "--- ultimas cargas registradas"
    & $Dw status 2>&1 | ForEach-Object { Escrever ("    " + $_) }
    if ($falhas.Count) { Escrever ("=== RESULTADO: FALHAS em: " + ($falhas -join ", ") + " ==="); exit 1 }
    Escrever "=== RESULTADO: tudo ok ==="
    exit 0
}
finally {
    Remove-Item -LiteralPath $Trava -Force -ErrorAction SilentlyContinue
}
