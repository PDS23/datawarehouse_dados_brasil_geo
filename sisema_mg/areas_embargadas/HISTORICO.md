# sisema_mg/areas_embargadas — histórico

- **2026-12-01** — pedido da conversa da pré-análise de legalidade (ROADMAP 16.6): embargos de Minas Gerais, "antes de 18/12". Levantamento: a camada `IDE:ide_2304_mg_areas_embargadas_sisema_pol` tem 11.470 polígonos,
  **sem campo de situação ou desembargo**, e o CPF de pessoa física já vem mascarado (`XXX.999.999-XX`) com o nome só em iniciais.
- **2026-12-01** — pipeline criado (`scripts/areas_embargadas.py`) e carga: 11.470 polígonos, 7.723 autos, 811 CNPJ, 10.659 CPF mascarados, 14 chaves repetidas (ordinal), 341 polígonos inválidos pelo PostGIS, 0 anômalos
  fora de MG; segunda execução sem nenhuma mudança (idempotente). View sem nome nem documento no GeoServer (`v_sisema_mg_areas_embargadas`, estilo `embargo`). Fora da atualização agendada, à espera da decisão do usuário.
- **2026-12-01** — o usuário decidiu colocar na agenda, com a leitura prévia do estado da fonte: o pipeline calcula a impressão da camada (11.470 polígonos, md5 dos atributos) e só baixa se mudou; teste: segunda execução "fonte igual ao banco", nada baixado.
