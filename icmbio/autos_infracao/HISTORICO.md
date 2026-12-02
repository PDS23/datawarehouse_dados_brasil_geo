# icmbio/autos_infracao — histórico

- **2026-12-02** — pedido do usuário: autos de infração do IBAMA e do ICMBio (achado do levantamento da INDE de 30/10, `ICMBio:autos_infracao_icmbio`). O servidor da INDE (`geoservicos.inde.gov.br`) recusava
  conexão HTTPS nesse dia; a mesma conta do ArcGIS Online que já alimenta as áreas embargadas publica a camada `autos_infracoes_icmbio` (42.452 pontos, 30 campos), canal da própria fonte.
  Descobertas: `numero_ai` repete (4.024), mas `numero_ai|serie|origem` é único; 2 autos sem ponto; 34 mil CPFs (só hash), 3,3 mil CNPJs, 1.333 documentos com dígito verificador errado; 5.056 autos casam com os embargos
  do ICMBio por `numero_ai`. Pipeline criado (`scripts/autos_infracao.py`, com leitura prévia por total + data de edição da camada) e primeira carga: 42.452 autos; segunda execução "iguais; nada a baixar". Fica fora da
  atualização agendada até o usuário decidir (regra 7).
- **2026-12-02** — entra na atualização agendada (`atualizar_fontes.ps1`), decisão do usuário.
