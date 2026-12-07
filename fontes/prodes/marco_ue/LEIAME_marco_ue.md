# fontes/prodes/marco_ue — PRODES marco UE (supressão da vegetação nativa até 31/12/2020)

Espelho versionado, em `vetorial.prodes_marco_ue`, dos GeoPackages **"Marco UE"** que o INPE/TerraBrasilis publica por bioma para o Regulamento da UE sobre desmatamento (EUDR): a supressão da vegetação
nativa **até 31/12/2020**, a data de corte. **6.988.589 polígonos** nos 6 biomas (tabela de 8,6 GB). Mesma mecânica do PRODES (`fontes/prodes/desmatamento`) e das outras fontes vivas
(regras em `pipelines/dwlib/espelho.py`): polígono novo entra; alterado fecha a versão antiga e insere a nova; o que o INPE deixa de publicar tem a versão **fechada** (nada é apagado); o que sumiu e voltou
**idêntico** tem a versão **reaberta**. Vigente = `vigente_ate IS NULL`. Chave: `(bioma, camada_origem, uuid)`.

```
fontes/prodes/marco_ue/
├── LEIAME_marco_ue.md
├── config.yaml                          catálogo do TerraBrasilis, arquivo e camadas de cada bioma, limites de sanidade
├── sql/01_tabela.sql                    a tabela, índices, mapa de colunas e permissões (rodar como postgres)
├── scripts/marco_ue.py                  descobre a edição mais recente de cada bioma, baixa (retomável) e reconcilia
└── bruto/<bioma>/                       GeoPackage baixado + manifesto com sha256 (fora do git)
```

```powershell
.\infra\scripts\dw.ps1 etl fontes/prodes/marco_ue/scripts/marco_ue.py --verificar     # edição do INPE x edição do banco, sem baixar
.\infra\scripts\dw.ps1 etl fontes/prodes/marco_ue/scripts/marco_ue.py --biomas 'pampa,pantanal' --simular
.\infra\scripts\dw.ps1 etl fontes/prodes/marco_ue/scripts/marco_ue.py                 # os 6 biomas (~7 GB de download; 1 a 2 horas)
```

100% automático (catálogo `/business/api/v1/download/all` do TerraBrasilis). **Na agenda** (desde 01/12/2026): lê a edição do INPE (`vAAAAMMDD` no nome do arquivo) e a do banco; se forem iguais, **não baixa nada**.

## Camadas carregadas

Cada GeoPackage tem 4 a 8 camadas, **com nomes diferentes por bioma**; o `config.yaml` lista as de cada um:

| Camada | O que é | Biomas |
|---|---|---|
| `marco_eu_deforestation` (Amazônia: `marco_eu_deforestation_biome` e `_nf_biome`) | **o marco**: supressão da vegetação nativa até 31/12/2020, como o INPE define para a UE (traz o campo `def_prodes`) | todos |
| `accumulated_deforestation_2000[_marco]` (Amazônia: `accumulated_deforestation_2007_biome` e `..._2000_nf_biome`) | o desmatamento acumulado até o ano-base da série (2000; **2007 na floresta amazônica**) | todos |
| `residual[_marco]` (Amazônia: `residual_biome` e `residual_nf_biome`) | os resíduos | todos |

**Não carregada:** `yearly_deforestation[_marco]`, a série anual (já está em `vetorial.prodes_desmatamento`). **Fora de propósito:** `marco_amazonia_legal_*`, que repete a Amazônia e partes do Cerrado e do Pantanal.
`_nf` = vegetação não-florestal da Amazônia.

| Bioma | Polígonos | Edição |
|---|---|---|
| Amazônia | 1.873.471 | v20261119 |
| Cerrado | 2.011.446 | v20261016 |
| Mata Atlântica | 1.621.277 | v20260806 |
| Caatinga | 1.229.607 | v20260805 |
| Pampa | 237.029 | v20260807 |
| Pantanal | 15.759 | v20260717 |

## O que a fonte tem de particular

- **Por que as edições certas:** o INPE republicou as edições anteriores depois do marco UE (nota técnica de dez/2025); estes arquivos são todos de jul a nov/2026, posteriores a ela.
- **O mesmo `uuid` pode estar em camadas diferentes**, por isso a chave inclui a camada. Dois polígonos da Amazônia vieram sem geometria e ficam com `geom` NULL e o texto original.
- **`def_prodes`** só existe na camada do marco; nas outras fica NULL.
- **Tabela grande** (7 milhões de linhas): filtre por `camada_origem`, bioma, ano ou caixa antes de cruzar; os índices parciais cobrem só as versões vigentes.
- **Não está no GeoServer:** com cerca de 7 milhões de polígonos, desenhar a camada inteira não é prático; publique um recorte (bioma ou estado) se for preciso.
- Tudo em SIRGAS 2000 (4674), MultiPolygon.

## Licença

Dados abertos do INPE/TerraBrasilis; confirmar os termos antes de redistribuir.
