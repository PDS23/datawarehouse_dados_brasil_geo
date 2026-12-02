# ibama/autos_infracao — Autos de infração (IBAMA)

Espelho versionado, em `vetorial.ibama_autos_infracao`, do zip `auto_infracao_csv.zip` dos dados abertos do IBAMA (pacote "Fiscalização - Auto de infração" no portal
`dadosabertos.ibama.gov.br`): **714.139 autos**, de 1977 a 2026, em todas as UFs. O zip (~124 MB, um CSV por ano do auto) fica no armazenamento público do IBAMA, sem login, e é
**regerado todo dia**. Mesma mecânica dos embargos do IBAMA, do SICAR e do DETER (regras em `scripts_comuns/dwlib/espelho.py`): auto novo entra; alterado fecha a versão antiga e
insere a nova; auto que o IBAMA deixou de publicar tem a versão **fechada** (nada é apagado na coleta); auto que sumiu e voltou **idêntico** tem a versão **reaberta**. Vigente = `vigente_ate IS NULL`.

```
ibama/autos_infracao/
├── LEIAME_autos_infracao.md · HISTORICO.md
├── config.yaml                  URL do zip, limites de sanidade, caixa do Brasil, caminho da chave do hash
├── sql/01_tabela.sql            tabela, índices, mapa de colunas e permissões (rodar como postgres)
└── scripts/autos_infracao.py    baixa o zip e reconcilia (usa dwlib/espelho.py)
```

```powershell
.\infra\scripts\dw.ps1 etl ibama/autos_infracao/scripts/autos_infracao.py     # baixa (~10 s) e reconcilia (~100 s)
```

## O que é (e o que não é)

Um auto de infração é a **autuação administrativa** do IBAMA (multa, advertência). Não é o embargo: um auto pode gerar termos de embargo e de apreensão
(`cd_termos_embargos`, `cd_termos_apreensao`), e o embargo já está em `vetorial.ibama_embargos`. **A ligação entre as duas tabelas é `seq_auto_infracao`:** dos 96.751 embargos vigentes
que citam um auto, 96.692 (99,94%) o encontram aqui. Também liga por pessoa: o CPF vira o **mesmo hash** nas duas tabelas (mesma chave).

- Um auto **pode estar cancelado** (`sit_cancelado = 'S'`, ~26 mil) ou excluído/substituído (`des_status_formulario`). **Quem quiser "autos válidos" precisa filtrar**; a tabela guarda tudo como o IBAMA publica.
- A localização é fraca: só ~35% dos autos têm ponto válido (`geom_ponto`, 253 mil) e apenas **3.652 têm a área autuada** (`geom`, polígono). O município (`id_municipio`) existe em quase todos
  (778 sem). Para análise espacial de legalidade, o auto serve mais como **registro por pessoa/processo/município** do que como feição.
- **Coordenada (0, 0) e fora do Brasil não viram ponto**: 45 mil autos trazem esse placeholder; ficam em `coordenada_suspeita = true` e os valores originais seguem em `num_longitude_auto`/`num_latitude_auto`.

## Dado pessoal (mesma decisão dos embargos, 2026-10-26)

O IBAMA publica nome e CPF/CNPJ completos do infrator (460 mil CPFs, 221 mil CNPJs; não vem mascarado). **Entra tudo como a fonte publica, exceto o CPF de pessoa física**, que é guardado só como
**hash**: `cpf_infrator_hash` = HMAC-SHA256 do CPF com a **mesma chave dos embargos** (`ibama/embargos/segredo/chave_hash_cpf.key`, ou `DW_CHAVE_HASH_CPF`). Esta carga **nunca cria a chave**: se ela não
existir, para (criar outra impediria cruzar as duas tabelas). O CPF vem com pontuação (`999.999.999-99`) e sem; os dois são reconhecidos.

- `nome_infrator`, `num_pessoa_infrator` e o CNPJ (`cpf_cnpj_infrator`) entram como vêm. Os textos livres (`des_auto_infracao`, `des_local_infracao`, `justificativa_alteracao`...) podem citar pessoas.
- Tudo isso está em `colunas_pessoais` (`infra/diagrama/descricoes_colunas.yaml`): **o servidor MCP (IA) não vê essas colunas**. **Não publique esta tabela no GeoServer sem tirá-las.**
- O zip não é guardado por padrão (traz o CPF completo); `--guardar-bruto` guarda em `bruto/`, fora do git e do Drive.

## Como baixamos (e o que o arquivo tem de particular)

- **Cabeçalho conferido em cada CSV do zip:** exatamente as 84 colunas esperadas; se o IBAMA mudar o esquema, nada é gravado. Também aborta se o zip vier truncado (menos de 60 MB ou 500 mil linhas).
- **Chave:** `SEQ_AUTO_INFRACAO`. Os **7.333 autos do aplicativo AI-e** (origens "AI-e Aplicativo" e "AI-e Cadastro de Formulários") vêm sem ele; para esses a chave é `AIE|número|série|origem|processo`
  (única nas 714.139 linhas; `NUM_AUTO_INFRACAO` + série repete 2.844 vezes, então não serve sozinha).
- **`ULTIMA_ATUALIZACAO_RELATORIO` muda em todas as linhas todo dia** (hora em que o IBAMA gerou o arquivo). É guardada, mas **não entra na comparação**; senão toda carga alteraria 714 mil linhas.
- Números com vírgula decimal (`VAL_AUTO_INFRACAO`, `QT_AREA`, longitude/latitude) e ids no formato `1186000.0` são convertidos; datas vêm com ou sem hora.
- **Não há leitura prévia barata:** o arquivo é regerado todo dia (a data de modificação e o ETag mudam sempre), então a "leitura do estado da fonte" é o próprio download (7 s); sem diferença, a reconciliação não grava nada
  (conferido: 2ª execução com 714.139 inalterados).
- O mesmo dado sai pelo WFS do SISCOM (`SISCOM:ibama_autos_de_infracao_p`, 714.090 pontos na sondagem de 02/12, com geometria vazia em boa parte). O zip é o canal em lote, o mesmo dos embargos.

## Retenção e agenda

Retenção de 30 dias das versões fechadas em `infra/retencao.yaml` (chave `chave_auto`). **Na atualização agendada desde 02/12/2026** (decisão do usuário; passo `ibama_autos`/`icmbio_autos` de `infra/scripts/atualizar_fontes.ps1`, domingos alternados às 00:10).
