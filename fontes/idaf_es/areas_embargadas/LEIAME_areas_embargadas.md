# fontes/idaf_es/areas_embargadas — áreas com embargo do IDAF (Espírito Santo)

Espelho versionado, em `vetorial.idaf_es_areas_embargadas`, do **recorte de embargo** da camada `geonode:idaf_gelcof_fiscalizacao_area` ("áreas fiscalizadas") do Instituto de Defesa Agropecuária e Florestal
do Espírito Santo (IDAF), publicada na IDE do ES (`ide.geobases.es.gov.br`, WFS aberto). Entram **só os polígonos com `n_iuf_embg` preenchido** (número do auto de embargo, sufixo `-E`):
**11.434 polígonos, 7.582 processos, fiscalizações de 2018 a 2026**, cerca de 10 mil hectares. Mesma mecânica das outras fontes vivas (regras em `pipelines/dwlib/espelho.py`). Vigente = `vigente_ate IS NULL`.

```
fontes/idaf_es/areas_embargadas/
├── LEIAME_areas_embargadas.md
├── config.yaml                          endereço do WFS, camada, filtro de embargo, caixa do ES, limites de sanidade
├── sql/01_tabela.sql                    a tabela, índices, mapa de colunas e permissões (rodar como postgres)
├── scripts/areas_embargadas.py          lê o estado da fonte, baixa o recorte em páginas e reconcilia (usa dwlib/espelho.py)
└── bruto/wfs/                           GeoJSON da última coleta (fora do git)
```

```powershell
.\infra\scripts\dw.ps1 etl fontes/idaf_es/areas_embargadas/scripts/areas_embargadas.py --verificar   # só lê o estado da fonte e diz se baixaria
.\infra\scripts\dw.ps1 etl fontes/idaf_es/areas_embargadas/scripts/areas_embargadas.py --simular
.\infra\scripts\dw.ps1 etl fontes/idaf_es/areas_embargadas/scripts/areas_embargadas.py               # carga (~10 s); --forcar baixa mesmo se a fonte for igual ao banco
```

**Na agenda** (desde 01/12/2026): lê o estado da fonte (impressão dos atributos, sem geometria, `dwlib/impressao.py`) e o do banco; se forem iguais, **não baixa nada**. A coleta completa é refeita se a última
tem mais de 30 dias (pega mudança só de geometria).

## O que esta fonte NÃO diz (leia antes de usar na legalidade)

- **Camada estadual: só vale para imóveis do Espírito Santo** (coluna `uf` = `ES`).
- **Serve ao cruzamento por polígono, e só.** A camada **não traz autuado, nome nem documento** (CPF/CNPJ): não há busca por pessoa.
- **Sem situação do embargo.** Os campos que indicariam a conclusão ou o termo (`dt_concl`, `num_ai`, `num_tei`, `num_tad`) **nunca vieram preenchidos** (0 de 15.027 na camada inteira em 01/12/2026); ficam na tabela para o
  dia em que vierem. Hoje a única pista é a versão fechada (a área saiu da camada), que **não prova desembargo**.
- **É a camada de áreas fiscalizadas filtrada**: o filtro `n_iuf_embg` é a leitura mais plausível de "embargo", mas não foi confirmado com o IDAF que ele equivale à lista oficial de embargos. A camada tem 15.027
  polígonos; 11.434 têm auto de embargo.
- **A outra camada do ES (`iema_fiscalizacao_ambiental`) não entra:** são 10.031 **pontos** de fiscalizações de 2012 a 2016, sem indicação de embargo.
- Sem dado pessoal; vai ao GeoServer inteira (`v_idaf_es_areas_embargadas`, estilo `embargo`).

## Licença

Dados abertos do Governo do Espírito Santo (IDE); confirmar os termos de uso e a citação exigida antes de redistribuir.
