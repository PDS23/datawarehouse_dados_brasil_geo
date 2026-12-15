# Instala o esquema do banco do zero, num PostgreSQL com PostGIS vazio (cria o banco se ele não existir): extensões, schemas, papéis, dimensões, catálogo, e as tabelas de todas as fontes.
# Só cria estrutura (nenhum dado de fonte é carregado: isso é feito pelos pipelines, um por vez, sob demanda).
#
# Uso, a partir da raiz do repositório (o contêiner do banco precisa estar de pé; veja infra/LEIAME_infra.md):
#   .\db\instalar.ps1                       # contêiner dw-postgis, banco data_warehouse
#   .\db\instalar.ps1 -Simular              # só lista a ordem dos arquivos
#   .\db\instalar.ps1 -Conteiner outro -Banco outro_banco
#
# Recusa rodar num banco que já tem estrutura (catalogo.cargas ou tabelas de fonte); -Forcar ignora a trava (use só num banco descartável).
# Depois da instalação (passos de operação, não de estrutura): senhas dos papéis, carga das dimensões territoriais e comentários das colunas. Veja db/LEIAME_db.md.
param(
    [string]$Conteiner = "dw-postgis",
    [string]$Banco = "data_warehouse",
    [string]$Papel = "postgres",
    [switch]$Simular,
    [switch]$Forcar
)
$ErrorActionPreference = "Stop"
$utf8 = New-Object System.Text.UTF8Encoding($false)
$Raiz = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

# Ordem importa: a base, o registro de cargas e versões, depois cada fonte (dimensões do SIDRA antes das tabelas que as usam).
# Segundo campo: schema provisório que o SQL da fonte usa para construir ao lado (ver docs/ARQUITETURA.md); numa instalação nova a tabela nasce direto em vetorial.
$passos = @(
    @("db/esquema/00_base.sql", $null),
    @("db/esquema/etl_base.sql", $null),
    @("db/esquema/versoes_banco.sql", $null),
    @("db/esquema/versao_na_fonte.sql", $null),
    @("db/esquema/espacos.sql", $null),
    @("fontes/ibge/municipios/sql/01_malha_versionada.sql", $null),
    @("fontes/ibge/biomas/sql/01_tabelas.sql", $null),
    @("fontes/ibge/sidra/sql/01_camada_generica.sql", $null),
    @("fontes/ibge/PAM/sql/01_esquema.sql", $null),
    @("fontes/ibge/PAM/sql/02_unidade_valor.sql", $null),
    @("fontes/ibge/sidra/sql/03_cultura_equivalencia.sql", $null),
    @("fontes/ibge/sidra/sql/02_visao_censo_lavoura_permanente.sql", $null),
    @("fontes/prodes/desmatamento/sql/01_tabela.sql", "prodes_novo"),
    @("fontes/prodes/desmatamento/sql/02_indices_chaves.sql", "prodes_novo"),
    @("fontes/prodes/marco_ue/sql/01_tabela.sql", $null),
    @("fontes/sicar/imoveis/sql/01_tabela.sql", "sicar_novo"),
    @("fontes/sicar/imoveis/sql/02_indices_chaves.sql", "sicar_novo"),
    @("fontes/mapbiomas/alerta/sql/01_tabela.sql", $null),
    @("fontes/mapbiomas/alerta/sql/02_indices_chaves.sql", $null),
    @("fontes/deter/alertas/sql/01_tabela.sql", $null),
    @("fontes/funai/terras_indigenas/sql/01_tabela.sql", $null),
    @("fontes/ibama/embargos/sql/01_tabela.sql", $null),
    @("fontes/ibama/autos_infracao/sql/01_tabela.sql", $null),
    @("fontes/icmbio/areas_embargadas/sql/01_tabela.sql", $null),
    @("fontes/icmbio/autos_infracao/sql/01_tabela.sql", $null),
    @("fontes/sema_mt/areas_embargadas/sql/01_tabela.sql", $null),
    @("fontes/sisema_mg/areas_embargadas/sql/01_tabela.sql", $null),
    @("fontes/idaf_es/areas_embargadas/sql/01_tabela.sql", $null),
    @("fontes/mte/cadastro_empregadores/sql/01_tabela.sql", $null),
    @("fontes/mma/unidades_conservacao/sql/01_tabela.sql", $null),
    @("fontes/mma/areas_prioritarias/sql/01_tabela.sql", $null),
    @("fontes/sfb/florestas_publicas/sql/01_tabela.sql", $null),
    @("fontes/incra/assentamentos/sql/01_esquema.sql", $null),
    @("fontes/ibge/geologia/sql/01_tabela.sql", $null),
    @("fontes/ibge/geomorfologia/sql/01_tabela.sql", $null),
    @("fontes/ibge/pedologia/sql/01_tabela.sql", $null),
    @("fontes/ibge/vegetacao/sql/01_tabela.sql", $null),
    @("fontes/ibge/territorios_quilombolas/sql/01_tabela.sql", $null),
    @("fontes/ana/bho/sql/01_tabelas.sql", $null),
    @("analises/desmatamento_imovel/sql/desmatamento_imovel_estrutura.sql", $null),
    @("analises/ponte_prodes_municipio/sql/01_estrutura.sql", $null),
    @("analises/ponte_prodes_municipio/sql/02_permissoes_etl.sql", $null),
    @("db/esquema/fontes.sql", $null),
    @("db/esquema/fontes_registro_gerado.sql", $null),
    @("db/esquema/administracao.sql", $null),
    @("db/esquema/tarefas.sql", $null),
    @("db/esquema/agenda.sql", $null),
    @("db/esquema/restauracao.sql", $null),
    @("db/esquema/migracoes.sql", $null),
    @("db/esquema/retencao.sql", $null),
    @("db/esquema/manutencao.sql", $null),
    @("db/esquema/views_geoserver.sql", $null),
    @("servicos/consulta_ia/sql/papel_consulta_ia.sql", $null)
)

if ($Simular) { $passos | ForEach-Object { Write-Output $_[0] }; exit 0 }

function Rodar-Sql([string]$texto, [string[]]$extra = @()) {
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("dw_inst_" + [guid]::NewGuid().ToString("N") + ".sql")
    [System.IO.File]::WriteAllText($tmp, $texto, $utf8)
    docker cp $tmp "${Conteiner}:/tmp/dw_inst.sql" 2>&1 | Out-Null
    Remove-Item -LiteralPath $tmp -Force
    $ErrorActionPreference = "Continue"      # o stderr do psql (NOTICE) nao e erro
    $saida = & docker exec $Conteiner psql -U $Papel -d $Banco -v ON_ERROR_STOP=1 -q @extra -f /tmp/dw_inst.sql 2>&1
    $codigo = $LASTEXITCODE
    docker exec -u root $Conteiner rm -f /tmp/dw_inst.sql 2>&1 | Out-Null
    return @{ Codigo = $codigo; Saida = ($saida | ForEach-Object { "$_" }) -join "`n" }
}

# O banco é criado vazio se ainda não existe (a imagem do contêiner só traz o banco `postgres`).
$existe = & docker exec $Conteiner psql -U $Papel -d postgres -At -c "SELECT 1 FROM pg_database WHERE datname = '$Banco'" 2>&1
if ($LASTEXITCODE -ne 0) { throw "nao consegui falar com o contêiner ${Conteiner}: $existe" }
if (-not "$existe".Trim()) {
    & docker exec $Conteiner psql -U $Papel -d postgres -v ON_ERROR_STOP=1 -q -c "CREATE DATABASE $Banco" 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "nao consegui criar o banco $Banco" }
    Write-Output "banco $Banco criado"
}

# Trava: não instalar por cima de um banco que já tem dado.
$trava = Rodar-Sql "SELECT CASE WHEN to_regclass('catalogo.cargas') IS NOT NULL OR to_regclass('vetorial.prodes_desmatamento') IS NOT NULL THEN 'tabelas' ELSE 'vazio' END;" @("-At")
if ($trava.Codigo -ne 0) { throw "nao consegui falar com o banco ($Conteiner / $Banco): $($trava.Saida)" }
if ($trava.Saida.Trim() -ne "vazio" -and -not $Forcar) {
    throw "o banco $Banco ja tem estrutura. Esta instalacao e para banco vazio; -Forcar ignora a trava (so num banco descartavel)."
}

foreach ($p in $passos) {
    $arquivo = Join-Path $Raiz $p[0]
    if (-not (Test-Path $arquivo)) { throw "falta o arquivo $($p[0])" }
    $texto = [System.IO.File]::ReadAllText($arquivo, $utf8)
    if ($p[1]) { $texto = $texto.Replace("CREATE SCHEMA IF NOT EXISTS $($p[1]);", "").Replace($p[1], "vetorial") }
    $r = Rodar-Sql $texto
    if ($r.Codigo -ne 0) { Write-Output "FALHA  $($p[0])"; Write-Output $r.Saida; exit 1 }
    Write-Output "ok     $($p[0])"
}
# A instalacao ja nasce com a estrutura mais recente: as migracoes que existem na pasta db/migracoes ficam registradas como aplicadas, sem rodar.
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Raiz "db\manutencao\migrar_esquema.ps1") -Marcar -Conteiner $Conteiner -Banco $Banco -Papel $Papel 2>&1 | ForEach-Object { Write-Output "$_" }
if ($LASTEXITCODE -ne 0) { throw "nao consegui registrar as migracoes existentes (db/manutencao/migrar_esquema.ps1 -Marcar)" }
Write-Output "instalacao concluida: estrutura criada em $Banco. Proximos passos em db/LEIAME_db.md."
