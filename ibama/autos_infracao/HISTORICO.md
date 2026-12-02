# ibama/autos_infracao — histórico

- **2026-12-02** — pedido do usuário: autos de infração do IBAMA e do ICMBio (achado do levantamento da INDE de 30/10). O WFS do SISCOM (`ibama_autos_de_infracao_p`) existe, mas o IBAMA publica o mesmo dado em lote
  no portal de dados abertos (zip de CSVs, o mesmo canal dos embargos): escolhido o zip (124 MB, 84 colunas, metadados com descrição de cada campo).
  Descobertas: 714.139 autos; `SEQ_AUTO_INFRACAO` vazio em 7.333 (aplicativo AI-e), chave de reserva `AIE|num|série|origem|processo`; CPF vem com pontuação; coordenada (0,0) em 45 mil autos; só 3.652 têm polígono;
  96,7 mil embargos ligam a um auto por `seq_auto_infracao` (99,94% casam). Pipeline criado (`scripts/autos_infracao.py`) e primeira carga: 714.139 autos (460 mil CPFs só como hash, 221 mil CNPJs);
  segunda execução sem nenhuma mudança. Fica fora da atualização agendada até o usuário decidir (regra 7).
- **2026-12-02** — entra na atualização agendada (`atualizar_fontes.ps1`), decisão do usuário.
