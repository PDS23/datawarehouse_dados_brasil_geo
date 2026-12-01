# idaf_es/areas_embargadas — histórico

- **2026-12-01** — levantamento (só leitura): a camada `geonode:idaf_gelcof_fiscalizacao_area` tem 15.027 polígonos, 11.434 com `n_iuf_embg`; sem autuado, sem documento e sem situação (`dt_concl` vazio em todos).
  A outra camada do ES (IEMA) são pontos de fiscalizações antigas, sem embargo: descartada.
- **2026-12-01** — decisão do usuário: entra **só o IDAF**, para cruzamento por polígono. Pipeline criado (`scripts/areas_embargadas.py`) e carga: 11.434 polígonos, 7.582 processos, 0 chaves repetidas, 0 geometrias
  inválidas ou fora do ES; segunda execução sem mudança (a leitura do estado respondeu "fonte igual ao banco" e não baixou nada). Entra na atualização agendada com a leitura prévia do estado da fonte.
