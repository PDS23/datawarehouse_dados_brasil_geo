# icmbio/autos_infracao — Autos de infração (ICMBio)

Espelho versionado, em `vetorial.icmbio_autos_infracao`, da camada pública `autos_infracao_icmbio` do FeatureServer `autos_infracoes_icmbio` do ArcGIS Online do ICMBio (a mesma conta das
[áreas embargadas](../areas_embargadas/LEIAME_areas_embargadas.md)): **42.452 autos** de infração lavrados em unidades de conservação federais, de 2008 a 2026, **um ponto por auto**.
Sem login; o servidor entrega no máximo 2.000 feições por pedido (paginamos por `OBJECTID`). Mesma mecânica dos demais espelhos (`scripts_comuns/dwlib/espelho.py`): auto novo entra; alterado fecha a versão
antiga e insere a nova; auto que a camada deixou de publicar tem a versão **fechada**; auto que sumiu e voltou **idêntico** tem a versão **reaberta**. Vigente = `vigente_ate IS NULL`.

```
icmbio/autos_infracao/
├── LEIAME_autos_infracao.md · HISTORICO.md
├── config.yaml                  URL da camada, campos esperados, limites de sanidade
├── sql/01_tabela.sql            tabela, índices, mapa de colunas e permissões (rodar como postgres)
└── scripts/autos_infracao.py    lê a camada e reconcilia
```

```powershell
.\infra\scripts\dw.ps1 etl icmbio/autos_infracao/scripts/autos_infracao.py            # lê o estado da camada e só baixa se mudou (~15 s)
.\infra\scripts\dw.ps1 etl icmbio/autos_infracao/scripts/autos_infracao.py --verificar # só compara origem x banco
.\infra\scripts\dw.ps1 etl icmbio/autos_infracao/scripts/autos_infracao.py --forcar    # baixa mesmo que pareça igual
```

## Leitura prévia (regra da agenda)

Antes de baixar, o pipeline lê o **total de autos** e a **data da última edição** da camada e compara com o que está em `catalogo.coletas.edicao` (`ed:<total>:<data>`). Se forem iguais, os autos vigentes
do banco baterem com o total e a última coleta tiver menos de 30 dias, **não baixa nada** (conferido: 2ª execução "iguais; nada a baixar"). Uma edição que não mude o total nem a data passaria despercebida; por isso a releitura
completa a cada 30 dias.

## O que é (e o que não é)

O auto é a autuação; o embargo (`vetorial.icmbio_areas_embargadas`) é a consequência no terreno. Os dois se ligam por `numero_ai`: **5.056 autos** têm embargo na outra tabela (12.000 autos têm `embargo = 'Sim'`; os polígonos
de embargo cobrem só parte deles). `termos_emb`/`termos_apr` listam os códigos dos termos do auto. **Não é um "auto válido"**: a camada traz o `julgamento` como texto livre; filtre se precisar.

- **Chave:** `numero_ai|serie|origem` (única nos 42.452 autos; `numero_ai` sozinho repete em 4.024 números). `OBJECTID` e `vw_num_aut` ficam gravados, mas **não entram na comparação** (mudam se o ICMBio republicar).
- A fonte usa `' '` (espaço) e `'None'` no lugar de vazio: viram `NULL`. `desc_ai` vem cortada em 254 caracteres e alguns textos trazem bytes corrompidos; entram como vieram.
- 2 autos sem coordenada (`geom` NULL); nenhum fora do Brasil.
- A INDE lista a mesma informação como `ICMBio:autos_infracao_icmbio` (`geoservicos.inde.gov.br`), mas o servidor recusou conexão em 02/12; o ArcGIS Online é o canal da própria fonte e é o que usamos.

## Dado pessoal (mesma decisão do IBAMA)

Nome do autuado (`autuado`) entra como a fonte publica; **CPF de pessoa física não é guardado**, só o HMAC-SHA256 (`cpf_autuado_hash`, **a mesma chave do IBAMA**, `dwlib/documento.py`): o mesmo CPF dá o mesmo hash em
`ibama_embargos`, `ibama_autos_infracao`, `icmbio_areas_embargadas` e aqui. CNPJ entra como vem (só dígitos). 1.333 documentos têm dígito verificador errado (`doc_valido = false`, provável erro de digitação). `autuado`,
`cpf_cnpj`, `tipo_doc_autuado`, `doc_valido`, `cpf_autuado_hash`, `desc_ai`, `desc_sanc` e `julgamento` estão em `colunas_pessoais`: **o servidor MCP (IA) não as vê**. **Não publique no GeoServer sem tirá-las.**

## Retenção e agenda

Retenção de 30 dias das versões fechadas em `infra/retencao.yaml` (chave `chave_auto`). **Na atualização agendada desde 02/12/2026** (decisão do usuário; passo `ibama_autos`/`icmbio_autos` de `infra/scripts/atualizar_fontes.ps1`, domingos alternados às 00:10).
