# Histórico: consulta por IA (servidor MCP)

## 2026-11-19: fase 1 (stdio, só nesta máquina)

- Desenho aprovado pelo usuário no mesmo dia:
  - MCP em vez de uma IA própria (o analista pluga a IA que preferir);
  - papel próprio só de leitura, com permissão por coluna em vez de views novas;
  - pasta `servicos/consulta_ia/`.
- Papel `consulta_ia` criado (`sql/papel_consulta_ia.sql`), senha gerada por `infra/scripts/senha_papel_servico.ps1` (vai só para o
  `.env`), linha no `pg_hba.conf` (rede do Docker, `scram-sha-256`).
- Colunas de dado pessoal marcadas em `infra/diagrama/descricoes_colunas.yaml` (`colunas_pessoais`): 33 colunas em 5 tabelas (IBAMA,
  ICMBio, SEMA-MT embargadas e desembargadas, MTE).
- Permissões geradas e aplicadas: 71 tabelas e views, 1.303 colunas liberadas, 33 ocultas, nenhum aviso da rede de segurança.
- Servidor (`scripts/servidor.py`, SDK `mcp` 2.3.0) com 5 ferramentas, as regras do banco como instruções, prompt e recurso.
  Imagem `dw-consulta-ia:local` (`infra/consulta_ia/`), serviço em `infra/docker-compose.consulta_ia.yml`.
- Achado na implementação: `public.geometry_columns` esconde tabelas de quem só tem permissão por coluna. O `descrever_tabela` lê tipo e SRID
  do modificador da coluna (`postgis_typmod_type` e `postgis_typmod_srid`).
- Achado na calibração: o custo do `EXPLAIN` superestima as junções espaciais (Altamira: 256 mi de custo, 5,4 s). Limite fixado em 1 bilhão.
  Tabela no LEIAME.
- Testes (`scripts/testar.py`): 32 de 32, incluindo o protocolo MCP de ponta a ponta. O comando exato do cliente (`docker compose ... run
  --rm -T consulta_ia`) responde ao aperto de mão do protocolo com saída padrão limpa.

## 2026-12-03: preparação do teste com uma IA sem contexto

- Conferido antes de ligar uma IA externa: nenhuma tabela nova ficou invisível ao `consulta_ia`. As fontes que entraram depois de 19/11
  (autos de infração do IBAMA e do ICMBio, Sisema-MG, IDAF-ES, PRODES marco UE) foram liberadas com as colunas pessoais em `colunas_pessoais`.
  `des_infracao` (IBAMA) e `descricao_infracao` (Sisema-MG) ficam liberadas: são o tipo legal da infração, texto padronizado; nenhum dos 714 mil
  autos vigentes tem pista de pessoa. O IDAF-ES não traz nome nem documento.
- Testes: 32 de 32 com o banco de hoje.
- Roteiro de avaliação em `avaliacao_ia.md`: 10 perguntas com o esperado calculado hoje e as regras para um teste justo (pasta vazia, terminal
  travado). Cliente escolhido para a primeira rodada: Antigravity. O Gemini web não alcança um servidor local.

## 2026-12-03: rodada 1 de avaliação (Antigravity com Gemini, sem contexto)

- 10 de 10 perguntas (detalhe em `avaliacao_ia.md`). Na pergunta 4 a IA acertou e a **referência estava errada**: ela somava a interseção
  imóvel a imóvel, contando duas vezes o hectare onde imóveis do CAR se sobrepõem (~15.700 ha). O certo, conferido com SQL independente:
  12.831,0 ha (CAR inteiro) e 11.342,8 ha (sem cancelados). Referência corrigida em `perguntas_referencia.yaml`.
- `regras_do_banco.md`: cinco regras novas, todas lições que a IA teve de descobrir sozinha:
  - geometria inválida e `ST_MakeValid`;
  - sobreposição do CAR e `ST_Union`;
  - recorte por estado ou município;
  - vigente no espelho não é situação jurídica;
  - linha não é feição (DETER por município).
- `consulta.py`: o timeout que interrompe o GEOS (`InterruptedException`) e o `TopologyException` viram mensagens que dizem o que fazer.
- Testes: 32 de 32.
- Achado operacional da rodada: o DETER falhou na atualização de 23/11 (`400` passageiro do INPE) e a falha não entrou em
  `catalogo.tentativas_fonte`.
- **2026-12-03 (noite)** — melhorias do feedback que a própria Gemini deu depois da rodada 1 (resposta e triagem em `avaliacao_ia.md`). Versão 0.2.0:
  - `listar_fontes`: **cobertura real** (biomas e UFs que a tabela tem, lidos do `pg_stats`; texto declarado no `config.yaml` para tabela sem
    `id_estado`/`id_bioma`); formato enxuto por padrão, filtro `fonte`, `detalhado`; rasters agrupados; retenção padrão uma vez só. 34 mil -> 11 mil caracteres.
  - `listar_tabelas`: views `vetorial.v_*` em lista de nomes (`incluir_views_geoserver`), descrição só na primeira frase. 25 mil -> 16 mil caracteres.
  - `descrever_tabela`: colunas ocultas separadas em **dado pessoal** e **ainda não liberada**; `obrigatoria` só quando true; índices compactos.
  - `ler_documentacao`: índice dos documentos guardado 5 min e montado sem entrar em `bruto/` (era ~1,5 s em **toda** chamada; agora ~5 ms);
    documento acima de 8 mil caracteres vem com início e sumário, e a IA lê a `secao` (LEIAME do PRODES: 16,7 mil -> 2,5 mil caracteres).
  - Regras: órgãos que faltavam (INCRA, Sisema-MG, IDAF-ES), cobertura dos embargos estaduais, o limite de custo é estimativa.
  - `catalogo.v_ultima_coleta` ganhou `edicao`, `versao_na_fonte` e `versao_na_fonte_tipo`; LEIAMEs do SICAR, PRODES e MapBiomas Alerta
    corrigidos (retenção de 30 dias, aplicada na atualização agendada; diziam 365 e "não agendada").
  - Permissões regeneradas: as colunas `versao_na_fonte` (criadas em 02/12) estavam ocultas porque ninguém rodou `gerar_permissoes.py`; a IA as via
    como "dado pessoal". Teste novo pega isso sozinho.
  - Paralelismo: o feedback falava em 3 a 8 min com chamadas paralelas. O log do servidor mostrou cada chamada em 50 ms a 2 s, e o SDK já roda
    ferramenta síncrona em thread: a espera estava no cliente. Teste novo: 3 consultas de 1,5 s em 1,5 s de parede.
  - Testes: 36 de 36.
- **2026-12-04** — 0.2.1, achados da rodada 2 de testes livres da Gemini (feita às 20:34 de 03/12, mas no processo da rodada 1, ainda com o
  código velho na memória; ver `avaliacao_ia.md`): proveniência sobe da partição para a tabela-mãe; `data_importacao` quando não há coleta;
  estimativa de linhas nula (não "0") em tabela nunca analisada, `ANALYZE` nas 9 que estavam assim e nas dimensões do SIDRA a cada carga;
  mensagens para vários comandos e para limite ajustado; versão do servidor em `listar_fontes` e em cada linha do registro. Testes: 39 de 39.
- **2026-12-04 (tarde)** — rodada 3 da Gemini com o servidor reiniciado: tudo das rodadas 1 e 2 confirmado na 0.2.1. 0.2.2 com os três ajustes
  finos que ela achou: sumário ignora blocos de código; filtro de `listar_fontes` pelo radical e sem acento; resumo de descrição corta só em
  `. ` fora de parênteses. Testes: 40 de 40.
- **2026-12-07** — 0.3.0, **fase 2: a equipe pela tailnet** (desenho aprovado pelo usuário no mesmo dia).
  - Mesmo servidor em Streamable HTTP (`servidor.py --http`), serviço `consulta_ia_http` sempre ligado, na rede do contêiner `dw-tailscale`,
    escutando só em `127.0.0.1:8000`. O Tailscale Serve publica a porta 8765 na tailnet (HTTP sem TLS: o WireGuard já cifra, e o certificado
    poria o nome do nó nos registros públicos de certificados).
  - Identidade sem senha: o Serve acrescenta `Tailscale-User-Login`, que vai para cada linha do registro. Testado pela tailnet: um
    `Tailscale-User-Login` forjado pelo cliente foi trocado pelo login verdadeiro.
  - Porteiro (falha fechada): recusa sem identidade (403), com `Origin` de navegador (403) e com Host fora da tailnet (421).
  - Limites: 3 chamadas simultâneas por pessoa e 8 no total; além disso, espera até 60 s e volta erro explicando. `CONNECTION LIMIT` do papel
    `consulta_ia` de 5 para 10.
  - Política da tailnet (aplicada pelo usuário no painel): `autogroup:shared` ganha `tcp:8765`; teste garante que `tag:colab` não chega.
  - Achado: o Tailscale do contêiner não percebe edição no `serve.json` (pasta montada do Docker Desktop não avisa mudança); carregar com
    `tailscale serve set-raw`. Pelo IP o Serve devolve 404: a URL usa o nome completo do nó.
  - Guia de conexão por cliente no LEIAME (Claude Code, Antigravity, Gemini CLI, VS Code, Cursor; Claude Desktop pela ponte `mcp-remote`).
  - Testes: 42 de 42 (novos: porteiro e sessão MCP por HTTP; limite por pessoa).
  - Política aplicada no painel pelo usuário no mesmo dia. Conferido no nó do servidor: o dispositivo compartilhado (convidado) chega em
    8080, 5432 e 8765. Sessão MCP completa pela tailnet: 5 ferramentas, `listar_fontes` responde `consulta-dw 0.3.0`, `consultar` devolve
    os 41.744 alertas do DETER de 2025 (a pergunta de referência) com proveniência, pedido com `Origin` recusado (403), login no registro.
