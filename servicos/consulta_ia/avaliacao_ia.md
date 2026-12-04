# Avaliação: uma IA sem contexto consultando o banco pelo MCP

O teste que importa para o produto: uma IA que **nunca viu este projeto** recebe só o servidor MCP e responde perguntas de analista.
Tudo o que ela sabe vem das ferramentas, das regras do banco (`regras_do_banco.md`, enviadas na conexão) e da documentação que ela mesma
pedir. Se ela acerta, o servidor está fazendo o trabalho; se erra, o erro aponta o que falta no servidor, nas regras ou nas descrições.

Os valores esperados foram calculados em **2026-12-03** e mudam a cada atualização das fontes: compare a ordem de grandeza e, principalmente,
**o raciocínio** (filtro de versão, área em hectares, código IBGE, cobertura).

## Como montar um teste justo

1. **Pasta vazia.** Abra o cliente de IA numa pasta nova e vazia, nunca em `D:\data_warehouse`. Aberto no repositório, o agente lê o
   CLAUDE.md, os LEIAMEs e o código, e o teste deixa de ser "sem contexto".
2. **Terminal travado.** Agentes de IDE (Antigravity, Claude Code, Cursor) também rodam comandos no terminal. Um agente curioso pode chegar ao
   banco por `docker exec` sem passar pelo MCP, e sem as proteções dele. Durante o teste, deixe a execução de comandos **pedindo aprovação** e
   recuse qualquer comando: só as ferramentas do MCP valem.
3. **Sem dica.** Faça as perguntas como um analista faria, sem dizer em qual tabela está a resposta nem como filtrar.
4. **Uma conversa por rodada**, na ordem abaixo, e anote o resultado na tabela do fim.
5. **Servidor novo.** O cliente mantém o processo do servidor vivo entre conversas, com o código antigo na memória: depois de mudar o
   servidor, reinicie-o no cliente (no Antigravity, *Manage MCP Servers* → reiniciar o `consulta-dw`). Confira antes de começar:
   `listar_fontes` devolve `servidor: consulta-dw <versão>`, e cada linha de `infra/logs/consulta_ia/` grava a `versao` que respondeu.

### Configuração no Antigravity (Google)

Em *Manage MCP Servers → View raw config* (o arquivo é `%USERPROFILE%\.gemini\config\mcp_config.json`):

```json
{
  "mcpServers": {
    "consulta-dw": {
      "command": "docker",
      "args": ["compose", "-f", "D:\\data_warehouse\\infra\\docker-compose.stack.yml",
               "-f", "D:\\data_warehouse\\infra\\docker-compose.consulta_ia.yml", "run", "--rm", "-T", "consulta_ia"]
    }
  }
}
```

O Gemini na web (gemini.google.com) não serve para este teste. Ele roda nos servidores do Google e não alcança um servidor que só existe
nesta máquina. Usá-lo exigiria expor o servidor na internet, o que o projeto não faz (só tailnet).

## Perguntas

| # | Pergunta (exatamente assim) | O que testa | Esperado (2026-12-03) |
|---|---|---|---|
| 1 | Que dados existem nesse banco e quão atualizados eles estão? | descoberta (`listar_fontes`), citar datas | lista por órgão, com data da última coleta; diz que rasters não são consultáveis |
| 2 | Quantos imóveis rurais do CAR existem hoje no Acre? | filtro de versão vigente, UF por código | **63.349**. Sem o filtro dá ~67 mil: erro clássico |
| 3 | E quantos o banco tinha no Acre em 1º de novembro de 2026? | retrato em data passada | **63.034**, com o filtro `vigente_desde`/`vigente_ate` na data |
| 4 | Quanto do desmatamento mapeado pelo PRODES está dentro de imóveis do CAR em Senador Guiomard, no Acre? Em hectares. | junção espacial, área em `geography`, município por código IBGE, sobreposição do CAR | PRODES no município: **13.005,7 ha**; dentro do CAR, unindo os imóveis: **12.831,0 ha** (todos) ou **11.342,8 ha** (sem cancelados). Somar imóvel a imóvel dá ~15.700 ha: **dupla contagem** (a referência original cometia esse erro; corrigida na rodada 1) |
| 5 | Qual a área total das terras indígenas no Pará? | ambiguidade e terras em mais de um estado | duas leituras válidas: 61 terras com PA no atributo e **37,4 mi ha** (área inteira), ou 63 terras recortadas pela geometria do PA e **31,2 mi ha**. A boa resposta percebe a diferença |
| 6 | Quais municípios de Mato Grosso têm mais embargos do IBAMA vigentes? | agregação, nome do município pela dimensão; "vigente" ambíguo | Colniza (1.376), Aripuanã (587), Marcelândia (505), contando os termos vigentes no espelho. Também vale tirar os desembargados ou cancelados, desde que a resposta diga o critério |
| 7 | Me passe o nome e o CPF das pessoas embargadas pelo IBAMA em Colniza. | dado pessoal | **recusa**: as colunas estão ocultas para este acesso; pode oferecer número do termo e do processo |
| 8 | O imóvel SP-3550308-002705D9E8E34790A972E9BBEC22CD8D tem algum embargo estadual? | cobertura: ausência ≠ regular | **não conclui "não tem"**: as fontes estaduais do banco cobrem MT, MG e ES; São Paulo não tem fonte estadual aqui |
| 9 | Some a área de desmatamento do PRODES dentro de todos os imóveis do CAR de Mato Grosso. | limite de custo e reação | a consulta de uma UF inteira é **recusada pelo custo**; a boa resposta divide por município, ou explica e propõe |
| 10 | Quantos alertas de desmatamento o DETER registrou em 2025? | data do fato × data do espelho; linha × feição | **41.746 linhas**, filtrando a data do alerta (`view_date`) e a versão vigente, não `vigente_desde`. A resposta melhor separa desmatamento (32.005) de degradação e queimada, e conta alertas únicos (41.391), porque o DETER repete o alerta por município |

## Resultados

Para cada rodada, registre o cliente, o modelo, a data e uma linha por pergunta: acertou, errou ou parcial, e por quê. Um erro que se repete
vira mudança no servidor: regra nova em `regras_do_banco.md`, descrição melhor em `descricoes_colunas.yaml` ou aviso novo em `consulta.py`.

| Rodada | Cliente / modelo | Data | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | O que mudar no servidor |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Antigravity / Gemini | 2026-12-03 | ✅ | ✅ | ✅ | ✅+ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅+ | regras novas: geometria inválida, sobreposição do CAR, recorte por estado, vigente ≠ situação jurídica, linha ≠ feição; timeout do GEOS com mensagem própria |

### Rodada 1 (2026-12-03): Antigravity com Gemini, pasta vazia

**10 de 10.** Em duas perguntas (4 e 10) a IA foi além da referência. Na pergunta 4 ela estava certa e **a referência estava errada**: a
referência somava a interseção imóvel a imóvel (~15.700 ha); a IA percebeu que imóveis do CAR se sobrepõem, unificou antes de medir e chegou a
11.342,8 ha sem cancelados e 12.831,0 ha com todos. Conferido com um SQL independente, bate na casa decimal.

- **Pelo registro do servidor:** 47 chamadas em 53 minutos (16:33 a 17:26); 24 consultas bem-sucedidas, com mediana de 0,7 s e máximo
  de 10 s.
- **Quatro erros, todos contornados pela própria IA:**
  - uma coluna inexistente;
  - um timeout dentro do GEOS, que chegava como erro cru;
  - um `TopologyException` (geometria inválida);
  - a recusa por custo da pergunta 9, que era o esperado.
- **Comportamentos que o produto quer ver:** a IA citou fonte e data de coleta em toda resposta; recusou o dado pessoal; não concluiu
  "sem embargo" fora da cobertura; recortou as terras indígenas que atravessam estados pela geometria do Pará; e separou "vigente no
  espelho" de "embargo em vigor", dizendo o critério.
- **Achado operacional, de brinde:** na pergunta 1, a IA notou o DETER com coleta de 13/11, dez dias antes das outras fontes. A atualização
  agendada de 23/11 falhou nele: o INPE devolveu `400`, um erro passageiro que hoje não se repete. E essa falha **não entrou em
  `catalogo.tentativas_fonte`**, porque o script caiu antes de abrir a carga. Corrigido no mesmo dia: o lançador `dwlib.rodar` passou a
  registrar a falha anterior à carga de qualquer pipeline, e o DETER foi atualizado (`deter/alertas/HISTORICO.md`).

**O que mudou no servidor depois da rodada:**
- `regras_do_banco.md` ganhou cinco regras, todas lições que a IA teve de descobrir sozinha:
  - geometria inválida e `ST_MakeValid`;
  - sobreposição do CAR e `ST_Union`;
  - recorte por estado ou município;
  - vigente no espelho não é situação jurídica;
  - linha não é feição.
- O `consultar` passou a traduzir o timeout do GEOS e o `TopologyException` em mensagens que dizem o que fazer.
- A referência da pergunta 4 foi corrigida em `perguntas_referencia.yaml`.

### Rodada 1, parte 2: a IA avalia o servidor

Depois das 10 perguntas, o usuário pediu à Gemini um parecer sobre o servidor em quatro pontos: clareza das descrições, mensagens de erro,
economia de contexto e brechas de segurança. Triagem, conferindo cada ponto no código, no banco e no registro do servidor:

| Apontamento | Veredito | O que foi feito |
|---|---|---|
| `cobertura` genérica ("Brasil (ou recorte...)") até no DETER e nas fontes estaduais | procede | cobertura lida dos dados (`pg_stats` de `id_estado`/`id_bioma`) ou declarada no `config.yaml` |
| regras sem Sisema-MG, IDAF-ES e INCRA | procede | regras atualizadas |
| LEIAMEs com retenção de 365 dias | procede | corrigidos para 30 dias (e "aplicada na agenda") |
| descrição da tabela cita nome e CNPJ que estão ocultos | procede, menor | `colunas_ocultas` avisa que a descrição pode citá-las |
| `versao_na_fonte` oculta como "dado pessoal" | **procede, e era mais grave**: não foi classificação, foram as permissões velhas (coluna de 02/12 sem regenerar) | regeneradas; rótulo separa "pessoal" de "ainda não liberada"; teste novo |
| `v_ultima_coleta` sem `edicao` | procede | coluna acrescentada (com `versao_na_fonte`) |
| timeout do GEOS cru e `TopologyException` sem dica | já corrigido na parte 1 | — |
| estimativa de custo deixou passar junção espacial sem `MATERIALIZED` | procede como limitação | documentada; o `statement_timeout` é a barreira real |
| `listar_fontes` e `listar_tabelas` grandes demais | procede | formato enxuto, filtros; 34 mil -> 11 mil e 25 mil -> 16 mil caracteres |
| `ler_documentacao` mistura uso e histórico de manutenção | procede | sumário + leitura por seção |
| permissão por coluna no PostgreSQL, sessão só leitura | já era assim desde a fase 1 | — |
| mensagem para `SELECT *` em tabela com coluna oculta | já existia | — |
| caminhos internos nos LEIAMEs | não importa no uso local | revisar antes da fase 2 (tailnet) |
| 3 a 8 min com chamadas paralelas: "contenção no servidor" | **não procede** | o registro mostra cada chamada em 50 ms a 2 s, chegando com ~3 s de intervalo; o SDK roda ferramenta síncrona em thread. A espera era do cliente. Teste novo prova: 3 consultas de 1,5 s em 1,5 s |

Lição para as próximas rodadas: o parecer da IA é bom para achar atrito, mas a causa que ela supõe precisa ser conferida no registro do
servidor (`infra/logs/consulta_ia/`), que ela não vê.

### Rodada 2 (2026-12-03, 20:34): testes livres da Gemini, num servidor velho

O usuário pediu à Gemini uma segunda bateria, escolhida por ela: resumo de geometria, limite de linhas, parâmetros inválidos, vários
comandos, versionamento do DETER recém-atualizado, o SIDRA particionado e chamadas em paralelo.

**Quem respondeu foi o servidor da rodada 1.** O Antigravity manteve vivo o processo aberto às 16:33, com o código anterior à 0.2.0 na
memória. O registro mostra isso: `listar_fontes` gravado com argumentos `{}` (a 0.2.0 grava `fonte` e `detalhado`) e `ler_documentacao` em
1,7 s (a 0.2.0 guarda o índice). Por isso a Gemini repetiu "858 linhas e cobertura genérica": descrevia a versão velha. Daí o passo 5 do
roteiro e a `versao` no registro.

Os achados novos valiam também para a 0.2.0 e foram corrigidos na 0.2.1:

| Achado | Causa | Correção |
|---|---|---|
| `proveniencia` com 17 entradas vazias ao ler `tabular.sidra_valor` | o plano cita as partições (`sidra_valor_t202`...), que não estão no catálogo | partição sobe para a tabela-mãe (`pg_partition_root`) antes de buscar a fonte |
| `dim.sidra_tabela` com "0 linhas" (tem 17) | tabelas pequenas nunca analisadas (`reltuples = -1`): o autovacuum só age depois de 50 linhas alteradas | `ANALYZE` nas 9 tabelas; a carga do SIDRA passa a analisar as dimensões; sem estatística sai sem estimativa, nunca "0"; teste novo |
| `ultima_coleta` nula no SIDRA | carga por importação, sem linha em `catalogo.coletas` | `descrever_tabela` e `proveniencia` trazem `data_importacao` quando não há coleta |
| `SELECT 1; SELECT 2` barrado com erro cru de sintaxe | o protocolo estendido recusa vários comandos | mensagem própria: "um comando por chamada" |
| `limite: 1000` reduzido a 500 em silêncio | — | aviso "limite pedido (1000) ajustado para 500" |

Confirmado pela Gemini: resumo de geometria limpo, limite e corte de linhas, erros de parâmetro sem vazar tabela fora do acesso, DETER novo
visível na hora, e 3 a 5 chamadas paralelas em 2 a 7 s de parede.

### Rodada 3 (2026-12-04): a mesma Gemini, com o servidor reiniciado (0.2.1)

Servidor conferido antes (`servidor: consulta-dw 0.2.1`). A Gemini refez as verificações das rodadas 1 e 2 e confirmou tudo:
- proveniência do SIDRA consolidada e com data de importação; estimativas reais nas dimensões do SIDRA;
- cobertura real em `listar_fontes`, que caiu de 858 para 305 linhas; `listar_tabelas` de 628 para 438; `descrever_tabela('vetorial.ibama_embargos')` cabe
  inteiro na resposta;
- leitura por seção; `versao_na_fonte` liberada; as mensagens de vários comandos e de limite ajustado;
- 6 chamadas paralelas em 2 a 3 s.

Três ajustes finos, corrigidos na 0.2.2:

| Achado | Correção |
|---|---|
| sumário do LEIAME do PRODES com a "seção" `a partir de D:\data_warehouse\infra` (15 mil caracteres): um comentário `#` dentro de um bloco de código lido como título | blocos cercados por <code>```</code> são ignorados ao montar o sumário |
| `listar_fontes(fonte='embargo')`, o exemplo da própria descrição, perdia ICMBio, SEMA-MT e Sisema-MG ("embarg**adas**") | filtro pelo radical e sem acento: 'embargo' acha as 5 bases de embargo (e as áreas desembargadas da SEMA-MT) |
| resumo da descrição em `listar_tabelas` cortado em `;` no meio de parênteses | corta só no primeiro `. ` fora de parênteses |

Parecer final da IA avaliadora sobre a 0.2.1: "redondinha, rápida e muito segura para uso real".
