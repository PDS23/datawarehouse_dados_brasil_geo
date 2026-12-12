# Completa a ponte PRODES x município com os polígonos VIGENTES que ainda não têm nenhum par (carga inicial depois de instalar o banco, ou polígonos que uma
# atualização do PRODES trouxe). Só ACRESCENTA linhas: não apaga nem altera nenhum par existente. Versões fechadas do PRODES mantêm seus pares até a retenção
# (db/retencao.yaml) removê-los; a view v_prodes_municipio só mostra polígonos vigentes.
#
# Quando a malha de dim.municipios mudar, os pares existentes ficam velhos: use refazer_ponte_municipio.ps1 (reconstrói tudo ao lado e troca depois de validar).
#
# Roda como o usuário do Windows (docker exec no dw-postgis, como postgres pelo socket local):
#   .\analises\ponte_prodes_municipio\scripts\atualizar_ponte_municipio.ps1 -Simular   só conta o que falta, por bioma; nada é gravado
#   .\analises\ponte_prodes_municipio\scripts\atualizar_ponte_municipio.ps1            calcula e grava o que falta, valida e registra o resultado
#   -Paralelo 4 (lotes simultâneos)  -Lote 100000 (polígonos por lote)
# Idempotente: o índice único (id_prodes, id_municipio) e o NOT EXISTS impedem duplicata, e um lote que falhou pode ser refeito rodando de novo.
# Ao fim registra a ponte em catalogo.registrar_resultado com a versão do PRODES usada: catalogo.v_resultados passa a dizer se ela está em dia.
param([int]$Paralelo = 4, [int]$Lote = 100000, [switch]$Simular, [string]$Conteiner = 'dw-postgis', [string]$Banco = 'data_warehouse')

$ErrorActionPreference = 'Stop'
trap { Write-Host "ERRO: $_"; exit 1 }   # a agenda (atualizar_fontes.ps1) precisa do codigo de saida para registrar a falha
function Psql($sql) {
    $ErrorActionPreference = 'Continue'   # NOTICE do psql vem pelo stderr: não é erro; só o código de saída importa
    $r = $sql | docker exec -i $Conteiner psql -U postgres -d $Banco -v ON_ERROR_STOP=1 -A -t -F '|' 2>&1 | ForEach-Object { "$_" }
    $codigo = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($codigo -ne 0) { throw "psql falhou: $($r -join ' ')" }
    $r | Where-Object { $_ -notmatch '^(NOTICE|INSERT|CREATE|ALTER|ANALYZE|DROP|GRANT|BEGIN|COMMIT)' -and $_.Trim() }
}
function Log($m) { Write-Host ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m) }

if ((Psql "SELECT to_regclass('resultados.prodes_municipio') IS NOT NULL AND to_regclass('vetorial.prodes_desmatamento') IS NOT NULL;") -ne 't') {
    throw "falta resultados.prodes_municipio ou vetorial.prodes_desmatamento: instale o banco (db/instalar.ps1) e carregue o PRODES antes."
}
if ([int](Psql "SELECT count(*) FROM dim.municipios WHERE geom IS NOT NULL;") -eq 0) { throw "dim.municipios esta sem geometria: carregue a malha municipal (fontes/ibge/municipios) antes." }

$faltam = "FROM vetorial.prodes_desmatamento p WHERE p.vigente_ate IS NULL AND NOT EXISTS (SELECT 1 FROM resultados.prodes_municipio b WHERE b.id_prodes = p.id)"
$antes = Psql "SELECT (SELECT count(*) FROM resultados.prodes_municipio), (SELECT count(*) FROM vetorial.prodes_desmatamento WHERE vigente_ate IS NULL), (SELECT count(*) $faltam);"
$a = $antes -split '\|'
Log "ponte: $($a[0]) pares | poligonos vigentes do PRODES: $($a[1]) | sem nenhum par: $($a[2])"
$nada = ([long]$a[2] -eq 0)
if ($nada) {
    Log "nada a calcular: todo poligono vigente ja tem par."
    if ($Simular -or [int](Psql "SELECT count(*) FROM catalogo.resultados_registrados WHERE tabela = 'resultados.prodes_municipio';") -gt 0) { return }
    Log "a ponte ainda nao esta registrada em catalogo.resultados_registrados: registrando."
}
if (-not $nada) {
Psql "SELECT bioma, count(*) $faltam GROUP BY bioma ORDER BY 2 DESC;" | ForEach-Object { $p = $_ -split '\|'; Log ("  {0}: {1} poligonos" -f $p[0], $p[1]) }
if ($Simular) { Log "SIMULACAO: nada foi gravado."; return }

$lotes = Psql @"
SELECT bioma, min(id), max(id), count(*) FROM (
    SELECT bioma, id, (row_number() OVER (PARTITION BY bioma ORDER BY id) - 1) / $Lote AS lote
    FROM vetorial.prodes_desmatamento p WHERE p.vigente_ate IS NULL AND NOT EXISTS (SELECT 1 FROM resultados.prodes_municipio b WHERE b.id_prodes = p.id)
) t GROUP BY bioma, lote ORDER BY count(*) DESC, bioma, lote;
"@
$lista = @($lotes | ForEach-Object { $p = $_ -split '\|'; [pscustomobject]@{ Bioma = $p[0]; Min = [long]$p[1]; Max = [long]$p[2]; N = [long]$p[3] } })
Log "$($lista.Count) lotes de ate $Lote poligonos, $Paralelo em paralelo"

$bloco = {
    param($b, $tentativas, $conteiner, $banco)
    $sql = "INSERT INTO resultados.prodes_municipio (id_prodes, id_municipio) SELECT p.id, m.id_municipio FROM vetorial.prodes_desmatamento p JOIN dim.municipios m ON ST_Intersects(p.geom, m.geom) WHERE p.vigente_ate IS NULL AND p.bioma = '$($b.Bioma)' AND p.id BETWEEN $($b.Min) AND $($b.Max) AND NOT EXISTS (SELECT 1 FROM resultados.prodes_municipio x WHERE x.id_prodes = p.id) ON CONFLICT DO NOTHING;"
    for ($t = 1; $t -le $tentativas; $t++) {
        $t0 = Get-Date
        $r = $sql | docker exec -i $conteiner psql -U postgres -d $banco -v ON_ERROR_STOP=1 -At 2>&1
        if ($LASTEXITCODE -eq 0) { return [pscustomobject]@{ Ok = $true; Bioma = $b.Bioma; Min = $b.Min; Max = $b.Max; N = $b.N; Seg = [int]((Get-Date) - $t0).TotalSeconds; Msg = ($r -join ' ') } }
        Start-Sleep 20
    }
    return [pscustomobject]@{ Ok = $false; Bioma = $b.Bioma; Min = $b.Min; Max = $b.Max; N = $b.N; Seg = 0; Msg = ($r -join ' ') }
}
$pendentes = New-Object System.Collections.Queue; $lista | ForEach-Object { $pendentes.Enqueue($_) }
$ativos = @(); $feitos = 0; $falhas = @(); $t0 = Get-Date
while ($pendentes.Count -gt 0 -or $ativos.Count -gt 0) {
    while ($pendentes.Count -gt 0 -and $ativos.Count -lt $Paralelo) { $ativos += Start-Job -ScriptBlock $bloco -ArgumentList $pendentes.Dequeue(), 2, $Conteiner, $Banco }
    $pronto = Wait-Job -Job $ativos -Any
    $res = Receive-Job $pronto; Remove-Job $pronto
    $ativos = @($ativos | Where-Object { $_.Id -ne $pronto.Id })
    $feitos++
    if ($res.Ok) { Log ("lote {0}/{1} ok: {2} {3}-{4} ({5} poligonos, {6} s)" -f $feitos, $lista.Count, $res.Bioma, $res.Min, $res.Max, $res.N, $res.Seg) }
    else { $falhas += $res; Log "lote FALHOU: $($res.Bioma) $($res.Min)-$($res.Max): $($res.Msg)" }
}
Log ("carga terminou em {0:N1} min; lotes com falha: {1}" -f ((Get-Date) - $t0).TotalMinutes, $falhas.Count)
Psql "ANALYZE resultados.prodes_municipio;" | Out-Null

$d = (Psql "SELECT (SELECT count(*) FROM resultados.prodes_municipio), (SELECT count(*) $faltam);") -split '\|'
Log "depois: $($d[0]) pares | poligonos vigentes ainda sem par: $($d[1]) (esperado: so os que ficam fora de qualquer municipio)"
if ($falhas.Count) { throw "$($falhas.Count) lote(s) falharam: rode de novo (so o que falta e refeito). O resultado NAO foi registrado." }
}

if ((Psql "SELECT count(*) FROM catalogo.versoes_fonte WHERE dataset = 'vetorial.prodes_desmatamento';") -eq '0') {
    Log "AVISO: o PRODES ainda nao tem versao em catalogo.versoes_fonte (nao foi carregado por fontes/prodes/desmatamento); o resultado NAO foi registrado."
    return
}
$reg = Psql "SELECT catalogo.registrar_resultado('resultados.prodes_municipio', ARRAY['vetorial.prodes_desmatamento'], 'Ponte PRODES x municipio: um par por poligono vigente do PRODES e municipio de dim.municipios que ele toca (ST_Intersects).');"
Log "resultado registrado em catalogo.resultados_registrados (id $reg)"
Psql "SELECT tabela || ' | ' || situacao FROM catalogo.v_resultados WHERE tabela = 'resultados.prodes_municipio';" | ForEach-Object { Log "  v_resultados: $_" }
