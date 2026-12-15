# analises/ponte_prodes_municipio — Ponte PRODES × município

Cruzamento pré-calculado entre os polígonos de desmatamento do PRODES (INPE) e os municípios do IBGE: `resultados.prodes_municipio`, uma linha por par (polígono, município que ele toca), e a view
`vetorial.v_prodes_municipio`, que expõe esses pares com o `id_municipio` como coluna comum e só os polígonos **vigentes** do PRODES.

**Para que serve.** Responder "o desmatamento do PRODES no município X" por filtro de chave (cerca de 0,2 s), em vez de um `ST_Intersects` contra milhões de polígonos a cada consulta; e publicar a view no GeoServer
como camada comum, em que o filtro por `id_municipio` funciona em qualquer cliente (ArcGIS, QGIS), sem `viewparams`. É uma tabela-ponte, e não uma coluna `id_municipio` no PRODES, porque cerca de 1,5% dos polígonos
cruzam a divisa entre municípios (uma coluna única esconderia o município vizinho) e porque assim a tabela do PRODES (16 GB) não é reescrita. Razões do desenho: `docs/ARQUITETURA.md`, "Padrão: relação espacial N:N".

É um **resultado derivado** (schema `resultados`): não é fonte, é calculado a partir de `vetorial.prodes_desmatamento` e `dim.municipios`.

```
analises/ponte_prodes_municipio/
├── sql/01_estrutura.sql                 tabela vazia, índices, chaves estrangeiras, view e permissões (a instalação do zero roda este arquivo)
├── sql/02_permissoes_etl.sql            o papel `etl` (executor do painel) pode acrescentar pares e registrar o resultado desta ponte (função própria, nada além)
└── scripts/
    ├── atualizar_ponte_municipio.ps1    completa a ponte com os polígonos vigentes que ainda não têm par (carga inicial e depois de cada atualização do PRODES)
    ├── atualizar_ponte_municipio.py     o mesmo em Python, pelo papel `etl` (é o que o executor do painel roda depois do PRODES; aceita --simular, --paralelo, --lote)
    ├── refazer_ponte_municipio.ps1      reconstrói tudo ao lado e troca depois de validar (quando a malha municipal mudar)
    └── construir_ponte_municipio.sql    o método e a estrutura originais, como documentação
```

## Instalar e manter

Depois de `db/instalar.ps1`, de carregar a malha municipal (`fontes/ibge/municipios`) e o PRODES (`fontes/prodes/desmatamento`):

```powershell
.\analises\ponte_prodes_municipio\scripts\atualizar_ponte_municipio.ps1 -Simular   # conta o que falta, por bioma; nada é gravado
.\analises\ponte_prodes_municipio\scripts\atualizar_ponte_municipio.ps1            # calcula e grava (lotes em paralelo), valida e registra
```

- **Pelo painel:** depois de atualizar o PRODES (botão ou agenda), o executor roda sozinho a versão `.py`. As duas versões fazem a mesma coisa; o `.ps1` continua sendo o que a tarefa agendada do Windows chama.
- **Só acrescenta.** Nenhum par existente é apagado ou alterado. Uma versão fechada do PRODES mantém os pares até a retenção (`db/retencao.yaml`) removê-la junto; a view só mostra polígonos vigentes.
- **Idempotente.** O índice único `(id_prodes, id_municipio)` e a checagem de existência impedem duplicata; um lote que falhou se refaz rodando de novo.
- **Quando rodar.** Na atualização agendada (`pipelines/atualizar_fontes.ps1`, fonte `ponte`) ela roda logo depois do PRODES, e `-Fontes ponte` roda só ela. À mão, depois de qualquer carga do PRODES que traga polígonos novos. Polígonos novos sem par ficam fora da `v_prodes_municipio` (e da camada do GeoServer) até o script rodar.
  `v_prodes_municipio` (e da camada do GeoServer) até este script rodar.
- **Registro.** Ao fim, a ponte é registrada em `catalogo.registrar_resultado` com a versão do PRODES usada; `catalogo.v_resultados` mostra `desatualizado` assim que o PRODES muda de versão.
- **Malha municipal nova.** Os pares existentes ficam velhos; use `refazer_ponte_municipio.ps1` (constrói ao lado, valida contra a atual e só troca com `-Trocar`).

Poucos polígonos (na casa de uma dezena) caem fora de qualquer município (litoral, fronteira); ficam sem par e aparecem como "sem par" a cada rodada.
