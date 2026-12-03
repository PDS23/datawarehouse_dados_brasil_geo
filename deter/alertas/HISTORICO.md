# deter/alertas — histórico

- **2026-10-25** — pipeline criado (`scripts/deter_alertas.py`) a partir do levantamento de fontes de 2026-10-23. Descobertas: o GeoJSON do servidor corta as coordenadas
  em 4 casas (usamos SHAPE-ZIP, com campos truncados em 10 letras); o `gid` não é único (repete entre os biomas, entre os municípios que um polígono cruza e é reutilizado por alertas diferentes), então a chave é (`id_bioma`, `gid`, `chave_linha`) (ver LEIAME); `publish_month` é nulo em 2 alertas do Cerrado (fatia própria). Teste com `--a-partir 2026-09 --simular`:
  9.756 linhas, todas casadas com o anunciado.
- **2026-10-25 (mais tarde)** — a primeira carga completa usou (`id_bioma`, `gid`, município) e descartou 10.152 alertas legítimos da Amazônia (454.201 de 464.353 gravados);
  percebido ao comparar lidos x gravados. Tabela refeita com a chave (`id_bioma`, `gid`, `chave_linha`) e recarregada.
- **2026-12-03** — a atualização agendada de 23/11 falhou: o TerraBrasilis devolveu `400` depois de ~4 min na consulta que ordena a camada por `publish_month`
  (`extremos`), a mesma falha de 09/11 às 18:24. Como caiu antes de abrir a carga, não entrou em `catalogo.tentativas_fonte`, e o DETER ficou com a coleta
  de 13/11 sem nenhum registro de tentativa depois dela. Quem notou foi uma IA sem contexto, na avaliação do servidor MCP (`servicos/consulta_ia/avaliacao_ia.md`).
  Correções: `extremos` tenta 3 vezes com 2 min de espera; o lançador comum `dwlib.rodar` registra a falha anterior à carga de qualquer pipeline; as três
  falhas sem registro (09/11 18:19 e 19:00, 23/11) entraram como `historico` (tiradas dos logs; `infra/postgres/versoes_banco.sql`). DETER atualizado no mesmo dia, já pelo lançador: 34.558 versões inseridas, 31.920 fechadas por ausência e 15 reabertas, em 9,5 min (versão 4 da fonte); vigentes = anunciado (471.691 Amazônia, 136.955 Cerrado). A troca grande é o padrão da camada da Amazônia (13/11: 33.856 e 27.400).
