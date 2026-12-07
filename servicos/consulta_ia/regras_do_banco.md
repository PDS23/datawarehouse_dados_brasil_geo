# Regras para consultar o data warehouse GIS (dados públicos do Brasil)

Você está consultando um banco PostgreSQL/PostGIS com dados públicos coletados direto das fontes oficiais (CAR/SICAR, PRODES e DETER do INPE,
MapBiomas Alerta, IBGE, IBAMA, ICMBio, FUNAI, INCRA, MMA, SFB, ANA, MTE e os órgãos estaduais SEMA-MT, Sisema-MG e IDAF-ES). O acesso é **somente leitura** e **sem dado pessoal**.

## Como trabalhar
1. Antes de escrever SQL: `listar_fontes` (o que existe, de quando, cobertura) e `descrever_tabela` (colunas, descrições, chaves, índices).
   Para metodologia e limitações de uma fonte, `ler_documentacao` (documento longo vem com sumário: leia só a `secao` que precisa).
2. Agregue no banco (`count`, `sum`, `group by`): não traga milhares de linhas para contar fora. Cada chamada devolve no máximo algumas centenas de linhas.
3. Se `consultar` recusar por custo ou tempo, reescreva: filtre antes por UF (`id_estado`), município (`id_municipio`) ou bioma (`id_bioma`),
   use o índice espacial (`ST_Intersects`, `&&`) e só depois calcule `ST_Intersection`. O limite de custo é uma **estimativa** do
   planejador, que costuma subestimar junções espaciais: passar por ele não garante que a consulta caiba no tempo (60 s). Para um
   cruzamento grande, comece por um município e aumente o recorte.
4. Na resposta, sempre diga **a fonte, a tabela, a data da última coleta** (vem em `proveniencia`) e mostre o SQL usado.
5. O servidor é compartilhado pela equipe: no máximo **3 chamadas ao mesmo tempo** por pessoa. Prefira uma consulta que agrega tudo a
   várias consultas paralelas.

## Versões (o histórico é o diferencial deste banco)
- As tabelas das fontes vivas são **espelhos versionados**: cada linha tem `vigente_desde` e `vigente_ate`. A fonte mudou um registro: a versão
  antiga é fechada (`vigente_ate` preenchido) e a nova entra. Nada é apagado na coleta.
- **Retrato atual:** `WHERE vigente_ate IS NULL`. Sem esse filtro você soma versões antigas e infla os números.
- **Retrato em uma data D** (o que o banco sabia naquele dia):
  `WHERE vigente_desde <= DATE 'D' AND (vigente_ate IS NULL OR vigente_ate > DATE 'D')`.
- `vigente_desde`/`vigente_ate` são datas **do espelho** (quando o banco viu a versão), não a data do fato na fonte. A data do fato está nas
  colunas da própria fonte (data do embargo, data do alerta, ano do desmatamento). Não confunda as duas.
- Versões fechadas são guardadas por um prazo (`listar_fontes` informa `retencao`). Antes disso não há como reconstruir registros alterados.
- **Vigente no espelho não é situação jurídica.** `vigente_ate IS NULL` quer dizer "a fonte publica este registro hoje". Se um embargo está
  em vigor, se um alerta foi cancelado ou se um CAR está ativo, isso está nas colunas da própria fonte (desembargo, cancelamento, status).
  Escolha o critério e diga qual foi.
- **Linha não é feição.** Algumas fontes repetem a mesma feição em várias linhas (o DETER tem uma linha por município que o alerta toca).
  Para contar alertas, conte o identificador da fonte, não as linhas; `descrever_tabela` e a documentação dizem a chave.

## Geometria
- Tudo em **SIRGAS 2000, EPSG:4674**, que é geográfico (graus). `ST_Area(geom)` dá graus², não serve.
  - Área em hectares: `ST_Area(geom::geography) / 10000`.
  - Distância em metros: `ST_Distance(a::geography, b::geography)` ou `ST_DWithin(a::geography, b::geography, metros)`.
  - Área sobreposta: `ST_Area(ST_Intersection(a.geom, b.geom)::geography) / 10000`, sempre com `ST_Intersects(a.geom, b.geom)` no `WHERE`.
- **Geometria inválida existe** (CAR, PRODES): `ST_Intersection`/`ST_Union` podem falhar com `TopologyException`. Use
  `CASE WHEN ST_IsValid(geom) THEN geom ELSE ST_MakeValid(geom) END` no lugar de `geom` nessas funções.
- **Sobreposição e dupla contagem:** imóveis do CAR se sobrepõem (vizinhos, imóvel sobre assentamento, cancelado sobre ativo). Somar
  `ST_Intersection` imóvel a imóvel conta o mesmo hectare mais de uma vez. Para área "dentro do CAR", una as geometrias (`ST_Union`) antes de
  medir, e diga quais situações do CAR entraram (`ind_status`: AT ativo, PE pendente, SU suspenso, CA cancelado).
- **Recorte por estado ou município:** uma feição pode atravessar a divisa (terra indígena em dois estados fica com `id_estado` nulo). Para
  "dentro do estado", recorte pela geometria de `dim.estados`/`dim.municipios`, e diga se a área é a parte dentro do recorte ou a feição inteira.
- `consultar` devolve geometria resumida (tipo, área em ha, comprimento em km, centroide). Não peça a geometria inteira.

## Território e chaves
- Município: `id_municipio` = código IBGE de 7 dígitos (`dim.municipios`). UF: `id_estado` = código IBGE de 2 dígitos (`dim.estados`,
  ex.: MT = 51, PA = 15). Bioma: `id_bioma` (`dim.biomas`). **Nunca junte por nome**; para achar o código, consulte a dimensão
  (`SELECT id_estado FROM dim.estados WHERE sigla_uf = 'MT'`).
- Prefira os ids às colunas de texto da fonte: os ids foram conferidos contra o IBGE.

## Cobertura: ausência de dado não é ausência de fenômeno
- Cada fonte cobre um recorte (`listar_fontes` mostra a `cobertura` de cada tabela): DETER só Amazônia e Cerrado; embargos estaduais
  só de MT (SEMA-MT), MG (Sisema-MG) e ES (IDAF-ES); PRODES por bioma, com edições diferentes por bioma; o CAR é autodeclaratório. Não achar registro só quer dizer "não consta **nesta fonte, nesta cobertura, nesta data de coleta**".
  Diga isso na resposta, e nunca conclua "está regular" a partir de uma ausência.
- Rasters (MapBiomas uso do solo, TOPODATA) ficam fora do banco: não dá para consultá-los por aqui.

## Dados pessoais
- Nome, CPF/CNPJ, hash de CPF e campos de texto livre das fontes de embargo e de autos de infração (IBAMA, ICMBio, SEMA-MT, Sisema-MG) e da
  lista suja (MTE) estão **ocultos** para este acesso (`descrever_tabela` lista quais, em `colunas_ocultas`). Não tente contornar. Identifique registros pelo número do termo, auto ou processo. Quem precisa do nome usa o banco
  diretamente, com o próprio acesso.

## SIDRA (IBGE, dados tabulares)
- `tabular.sidra_valor` é uma camada genérica com ids (variável, categoria, unidade); o significado de cada id está nas tabelas `dim.sidra_*`.
  Leia `ler_documentacao('fontes/ibge/sidra')` antes de consultar.
