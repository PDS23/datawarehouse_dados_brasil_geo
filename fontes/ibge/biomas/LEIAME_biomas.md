# fontes/ibge/biomas — Domínios e regiões naturais dos biomas do Brasil (IBGE)

Camadas de referência do IBGE, escala 1:250.000, **edição 2025**, direto do servidor de arquivos do IBGE
([`biomas/dominios_regioes_naturais_do_brasil/`](https://geoftp.ibge.gov.br/informacoes_ambientais/estudos_ambientais/biomas/dominios_regioes_naturais_do_brasil/)).
Um zip traz duas camadas de polígonos (SIRGAS 2000, EPSG:4674), que viram duas tabelas, e a geometria dos sete biomas da dimensão `dim.biomas`.

| Camada do IBGE | Feições | Tabela no PostGIS | Chave |
|---|---|---|---|
| domínios naturais | 52 | `vetorial.ibge_dominios_naturais` | `codigo_dominio` |
| regiões naturais (com geologia, geomorfologia, vegetação e solo dominantes) | 271 | `vetorial.ibge_regioes_naturais` | `codigo_regiao_natural` |
| união dos domínios de cada bioma | 7 | `dim.biomas.geom` | `id_bioma` (= código do bioma do IBGE) |

```
fontes/ibge/biomas/
├── LEIAME_biomas.md
├── config.yaml                  URL, camadas, mapa de campos do shapefile para colunas do banco, limites de sanidade
├── sql/01_tabelas.sql           tabelas, índices, comentários e permissões (rodar como administrador; o instalador do banco já roda)
└── scripts/biomas.py
```

```powershell
.\infra\scripts\dw.ps1 etl fontes/ibge/biomas/scripts/biomas.py --verificar   # edições do IBGE e o que o banco tem (não baixa o zip)
.\infra\scripts\dw.ps1 etl fontes/ibge/biomas/scripts/biomas.py --simular     # ensaio: baixa e lê, nada é gravado
.\infra\scripts\dw.ps1 etl fontes/ibge/biomas/scripts/biomas.py               # baixa o zip (~53 MB) e carrega (~15 s)
```

## O que faz e o que não faz

São camadas de referência de uma publicação, não uma fonte que muda todo dia; por isso **não** são espelho versionado, e valem as mesmas regras de `dim.municipios`:

- **tabela vazia:** carrega a edição inteira (instalação nova);
- **tabela já com dados:** **não altera nada**; compara com a edição lida e relata feições novas, ausentes, atributos e geometrias diferentes (a geometria é comparada pela área da diferença simétrica);
- **`dim.biomas.geom`:** preenche a geometria de quem está sem, com a união dos domínios do bioma (Ilhas Oceânicas, código 7, só existe nesta publicação; o produto "Biomas 1:250.000" do IBGE traz seis). Quem já tem geometria só é comparado;
- **nunca apaga**. Trocar uma edição por outra é decisão de quem opera o banco (faça um backup antes).

Cada camada é uma execução registrada em `catalogo.cargas`, com a edição e o SHA-256 do zip nos parâmetros e em `catalogo.coletas`. Fica fora da atualização agendada: o IBGE publica uma edição nova a cada poucos anos.

## Conferência

Numa instalação nova, a carga reproduz o que a instalação em uso já tinha: mesmas 52 e 271 feições e as mesmas áreas por bioma (Amazônia 4.215.444 km², Cerrado 2.004.423 km², Mata Atlântica 1.086.938 km²...). Rodar de novo
relata "geometria igual" nas 323 feições.
