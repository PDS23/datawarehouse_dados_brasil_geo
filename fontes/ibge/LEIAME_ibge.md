# ibge/ — IBGE (várias camadas de referência)

Diferente das outras fontes do projeto (1 fonte = 1 dataset), o IBGE
contribui com **várias camadas temáticas independentes**, cada uma na sua
própria subpasta, todas seguindo o mesmo padrão interno
(`bruto/processado`).

> **Estado:** as fontes do IBGE com pipeline completo (padrão de docs/ARQUITETURA.md) são **`municipios/`** (malha municipal e estadual
> versionada), **`biomas/`** (domínios e regiões naturais), **`PAM/`** (SIDRA 5457), **`censo_agropecuario/`** (SIDRA 6956, edição 2017), **`sidra/`** (camada genérica),
> **`territorios_quilombolas/`** e o BDiA (**`geologia/`**, **`geomorfologia/`**, **`pedologia/`** e **`vegetacao/`**). O clima ainda não
> tem pasta (importar só sob demanda).

## Organização

```
ibge/
├── LEIAME_ibge.md              este arquivo (índice das fontes do IBGE)
├── municipios/                 malha municipal e estadual (dim.municipios, dim.estados) — pipeline
├── PAM/                        Produção Agrícola Municipal — pipeline
├── censo_agropecuario/         Censo Agropecuário (hoje a edição 2017) — pipeline
└── (a criar, sob demanda)      geologia, geomorfologia, pedologia, vegetação, clima: uma pasta por camada, no padrão
```

## Status por camada

| Camada | Status | Onde foi parar no PostGIS |
|---|---|---|
| estados (hoje em `municipios/`) | ✅ Importado; malha 2025 aplicada em 2026-10-20 | `dim.estados` (27 UF) |
| `biomas/` (domínios e regiões naturais, edição 2025) | ✅ Pipeline automático (2026-12-11), [`biomas/`](biomas/LEIAME_biomas.md) | `vetorial.ibge_dominios_naturais`, `vetorial.ibge_regioes_naturais`, `dim.biomas` (união dos domínios) |
| `municipios/` | ✅ Pipeline; malha 2025 (5.573) aplicada em 2026-10-20 | `dim.municipios` (`id_municipio` = código IBGE) |
| territórios quilombolas (polígonos, edição 2022) | ✅ Pipeline automático (2026-11-12), [`territorios_quilombolas/`](territorios_quilombolas/LEIAME_territorios_quilombolas.md) | `vetorial.ibge_territorios_quilombolas` (495) |
| `geol_area/` (geologia) | ✅ Pipeline automático, edição 2026 (2026-10-30), [`geologia/`](geologia/LEIAME_geologia.md) | `vetorial.ibge_geologia` (131.547) |
| `geom_area/` (geomorfologia) | ✅ Pipeline automático, edição 2026 (2026-10-30), [`geomorfologia/`](geomorfologia/LEIAME_geomorfologia.md) | `vetorial.ibge_geomorfologia` (120.218) |
| `pedo_area/` (pedologia) | ✅ Pipeline automático, edição 2026 (2026-10-30), [`pedologia/`](pedologia/LEIAME_pedologia.md) | `vetorial.ibge_pedologia` (114.658) |
| `vege_area/` (vegetação) | ✅ Pipeline automático, edição 2026 (2026-10-30), [`vegetacao/`](vegetacao/LEIAME_vegetacao.md) | `vetorial.ibge_vegetacao` (145.458) |
| `PAM/` (produção agrícola) | ✅ Pipeline sob demanda (por produto) | `tabular.ibge_pam` |
| `censo_agropecuario/` | ✅ Pipeline sob demanda (por produto; hoje laranja) | `tabular.ibge_censoagro2017_estab_lavoura_perm` |
| `Clima_5000mil/` | ⏳ Baixado, nunca investigado | — |

## Versões e links verificados (2026-10-13)

Servidor de arquivos do IBGE: <https://geoftp.ibge.gov.br/>. Os caminhos abaixo
foram abertos e responderam HTTP 200; o ano das camadas BDiA foi inferido pela
data de atualização gravada no `.dbf` de cada arquivo (`ogrinfo`, campo
`DBF_DATE_LAST_UPDATE`) cruzada com as pastas `versao_AAAA` do IBGE.

| Camada local | O que é | Ano | Escala | Download |
|---|---|---|---|---|
| `estados/` | `BR_UF_2025` | 2025 | n/d | `organizacao_do_territorio/malhas_territoriais/malhas_municipais/municipio_2025/Brasil/BR_UF_2025.zip` |
| `municipios/` | malha municipal, 5.572 unidades | **2022–2024** (sem Boa Esperança do Norte/MT, instalado em 2025; a malha 2025 tem 5.573) | n/d | `.../malhas_municipais/` (pastas `municipio_AAAA`) |
| `biomas/` | domínios e regiões naturais | 2025 | 1:250.000 | `informacoes_ambientais/estudos_ambientais/biomas/dominios_regioes_naturais_do_brasil/2025/dados_geoespaciais/dmRgNtTrBmBr_v2025_vetor_e250K.zip` |
| `geol_area/` | BDiA geologia | 2026 (`.dbf` 22/07/2026) | 1:250.000 | `informacoes_ambientais/geologia/levantamento_geologico/vetores/escala_250_mil/versao_2026/geol_area.zip` |
| `geom_area/` | BDiA geomorfologia | 2021 (`.dbf` 23/06/2021) | 1:250.000 | `informacoes_ambientais/geomorfologia/vetores/escala_250_mil/versao_2021/geom_area.zip` |
| `pedo_area/` | BDiA pedologia | 2021 (`.dbf` 24/06/2021) | 1:250.000 | `informacoes_ambientais/pedologia/vetores/escala_250_mil/versao_2021/pedo_area.zip` |
| `vege_area/` | BDiA vegetação | 2026 (`.dbf` 08/06/2026) | 1:250.000 | `informacoes_ambientais/vegetacao/vetores/escala_250_mil/versao_2026/vege_area.zip` |
| `Clima_5000mil/` | Mapa de Climas do Brasil | 2002 | 1:5.000.000 | `informacoes_ambientais/climatologia/vetores/brasil/Clima_5000mil.zip` |
| `PAM/scripts/mate_rs_2023_2025_ibge_pam.csv` | SIDRA Tabela 1613 (erva-mate, RS; coleta manual usada só como teste de regressão do PAM) | 2023–2025 | n/a | <https://sidra.ibge.gov.br/tabela/1613> |

Pastas de versão existentes hoje para geologia, geomorfologia, pedologia e
vegetação: 2017, 2018, 2019, 2021, 2023, 2025 e 2026. **Geomorfologia e
pedologia locais são da versão 2021 (há 2023, 2025 e 2026 mais novas)**; vale
atualizar antes de importar. O registro de metadados do IBGE para o clima lista
denominador 15.000.000, provável erro de digitação (o título do produto é
1:5.000.000).

As 4 camadas pendentes de vetor (geologia/geomorfologia/pedologia/
vegetação) já foram inspecionadas uma vez (confirmado: todas UTF-8 via
`.cpg`, todas EPSG:4674, extensão Brasil inteiro) — faltou só decidir
dimensões/FKs e importar de fato, seguindo a regra "dimensão antes de
fato" do docs/ARQUITETURA.md.

## Pegadinha já conhecida (herdada do SICAR, vale aqui também)

Camadas de vetor do IBGE até agora sempre vieram em **Shapefile**, que tem
largura de coluna fixa no `.dbf` — mesmo risco de truncagem silenciosa que
já mordeu o SICAR (`state varchar(2)`). Antes de pré-criar qualquer tabela
nova a partir dessas camadas, usar `text` pras colunas de texto (nunca
`varchar(n)` curto), independente do que o `ogrinfo` reportar de largura
declarada.
