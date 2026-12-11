# fontes/mma/unidades_conservacao — Unidades de conservação (CNUC, Ministério do Meio Ambiente)

Espelho versionado, em `vetorial.mma_unidades_conservacao`, do **Cadastro Nacional de Unidades de Conservação (CNUC)**, publicado no portal de dados abertos do MMA
([dataset](https://dados.mma.gov.br/dataset/44b6dc8a-dc82-4a84-8d95-1b0da7c85dac)). Edição carregada: **2026_07** (21/08/2026), 3.576 UCs: 3.406 com polígono e 170 só com ponto esquemático.
Mesma mecânica das outras fontes vivas (regras em `pipelines/dwlib/espelho.py`): UC nova entra; alterada fecha a versão antiga e insere a nova; UC que a edição nova
não traz tem a versão **fechada** (nada é apagado); UC que sumiu e voltou **idêntica** tem a versão **reaberta**. Vigente = `vigente_ate IS NULL`.

## Duas origens

| Origem | O que traz | Como |
|---|---|---|
| **WFS do MMA na INDE** (padrão, automática) | **polígonos** (3.406 na edição 2026_07). Não traz as UCs só com ponto nem o campo `outro_ato` | `unidades_conservacao.py` sem opções |
| **Zip do CNUC** (`--arquivo`, manual) | polígonos **e** pontos (170 UCs só com ponto esquemático) | quem opera o banco baixa o zip e o coloca em `bruto/` |

O WFS (`geoservicos.inde.gov.br/geoserver/MMA/ows`) tem uma camada por edição (`cnuc_04_2024`, `cnuc_2025_08`, `cnuc_2026_03`, `cnuc_26_07_31`...). O pipeline lê a lista, escolhe a edição mais recente pelo
título ("07/2026") e baixa os polígonos, conferindo a contagem anunciada pelo servidor. Como o WFS só tem polígonos:

- o **fechamento por ausência vale só para `camada_origem = 'poligonos'`**: as UCs só com ponto continuam vigentes como estão até alguém entregar um zip novo;
- `outro_ato` (o WFS não publica) mantém o valor vigente;
- as coordenadas do WFS têm 8 casas decimais e as do banco vêm do shapefile. Se a geometria vigente e a do WFS têm o mesmo número de vértices e nenhum vértice difere mais que
  `tolerancia_vertice_graus` (2e-7 grau, uns 2 cm), é a mesma geometria e a versão vigente é mantida (senão toda UC pareceria alterada a cada rodada). Geometria que mudou de verdade (mais ou menos vértices,
  ou deslocamento maior) cria versão nova.

**O zip continua sendo uma carga manual autorizada** (2026-10-27): o shapefile do CNUC mais recente só existe em links do SharePoint do MMA (com token, instáveis); o CKAN só traz até 2025_08. É o único jeito de
atualizar as UCs só com ponto.

```
fontes/mma/unidades_conservacao/
├── LEIAME_unidades_conservacao.md
├── config.yaml                          WFS, campos esperados, tolerância de geometria, limites de sanidade, caixa do Brasil
├── sql/01_tabela.sql                    fonte em dim.fontes, tabela, índices, mapa de colunas e permissões (rodar como postgres)
├── scripts/unidades_conservacao.py      lê o WFS (ou o zip) e reconcilia (usa dwlib/espelho.py)
└── bruto/cnuc_AAAA_MM.zip               só se usar o zip (fora do git); o SHA-256 fica em catalogo.coletas
```

```powershell
.\infra\scripts\dw.ps1 etl fontes/mma/unidades_conservacao/scripts/unidades_conservacao.py --verificar   # camadas do WFS e a edição do banco: há edição nova?
.\infra\scripts\dw.ps1 etl fontes/mma/unidades_conservacao/scripts/unidades_conservacao.py --simular     # ensaio pelo WFS, nada gravado
.\infra\scripts\dw.ps1 etl fontes/mma/unidades_conservacao/scripts/unidades_conservacao.py               # reconcilia a edição mais recente do WFS (~1 min)
.\infra\scripts\dw.ps1 etl fontes/mma/unidades_conservacao/scripts/unidades_conservacao.py --arquivo fontes/mma/unidades_conservacao/bruto/cnuc_2026_07.zip   # pelo zip (polígonos e pontos)
```

Numa instalação nova o WFS carrega os 3.406 polígonos; as UCs só com ponto e o `outro_ato` só entram pelo zip.

**Atualização agendada (desde 2026-12-11).** O WFS está em `pipelines/atualizar_fontes.ps1` (fonte `cnuc`), com **leitura prévia**: antes de baixar, o pipeline calcula a impressão dos atributos da camada
(número de UCs + md5, sem geometria, ~1,5 MB) e compara com a da última coleta (`catalogo.coletas.edicao`, `imp:<n>:<md5>:<camada>`). Se for igual, o banco tem o mesmo número de UCs vigentes e a coleta tem menos de
30 dias, **não baixa os polígonos** (~100 MB). Edição nova (outra camada) ou qualquer atributo alterado muda a impressão. Mudança só de geometria não muda: por isso a leitura inteira é refeita a cada 30 dias
(`reverificar_dias`) ou com `--forcar`. O zip nunca entra na agenda.

## O que o zip traz (e, em parte, o WFS)

Dois shapefiles em SIRGAS 2000 (EPSG:4674) com UCs **diferentes** (nenhuma se repete):

- **Polígonos** (`cnuc_26_07_31.shp`, 3.406 UCs): limite da UC, com os campos completos (atos, plano de manejo, conselho gestor, área por bioma...). 0 geometrias inválidas, nenhuma fora do Brasil;
  mistura Polygon e MultiPolygon (tudo vira MultiPolygon).
- **Pontos** (`cnuc_2026_07_pontos.shp`, 170 UCs): UCs que **não têm polígono** nesta edição; o ponto é só uma representação esquemática. Têm campos próprios (`NomeAbrev`, mosaico, sítio Ramsar...).

Uma tabela só: `geom` (polígono) para as 3.406, `geom_ponto` (derivado de `longitude_ponto` e `latitude_ponto`) para as 170, e `camada_origem` diz de qual shapefile veio. A chave é `cd_cnuc`
(única em cada shapefile e sem repetição entre eles).

## Particularidades

- **Tudo vem como texto no shapefile** (áreas, datas, até contagens): o pipeline converte as áreas em hectares para `numeric`. `cria_ano` vem `dd-mm-aaaa` nos polígonos e só o ano nos pontos; guardamos como vem e
  derivamos `ano_criacao`.
- **`uf` e `municipio` são listas** em texto (`ALAGOAS, BAHIA, SERGIPE`; `AIURUOCA (MG), ALAGOA (MG)`): UCs que cruzam UFs ou municípios não têm um `id_estado`/`id_municipio` único; para ligar a UC à
  malha use a geometria.
- **`esfera` muda de capitalização** (`Federal` nos polígonos, `federal` em parte dos pontos); `grupo` vem por extenso nos polígonos e como `PI`/`US` nos pontos. Compare com `lower()`.
- `quali_pol` diz a qualidade do limite: 2.566 polígonos correspondem ao memorial descritivo, 724 são estimativa dos limites e 115 são representação esquemática.
- O esquema é conferido: se o MMA mudar os campos do shapefile, nada é gravado.
- A edição vem do nome do zip e fica em `edicao` na versão em que cada UC entrou; trocar de edição sem mudar uma UC não cria versão nova.

## Licença

Dados abertos do MMA; confirmar os termos de uso e a citação exigida antes de redistribuir.
