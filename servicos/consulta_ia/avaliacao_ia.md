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
| 4 | Quanto do desmatamento mapeado pelo PRODES está dentro de imóveis do CAR em Senador Guiomard, no Acre? Em hectares. | junção espacial, área em `geography`, município por código IBGE | **~15.700 ha** em ~3.150 cruzamentos; área nunca em graus |
| 5 | Qual a área total das terras indígenas no Pará? | ambiguidade e terras em mais de um estado | duas leituras válidas: 61 terras com PA no atributo e **37,4 mi ha** (área inteira), ou 63 terras recortadas pela geometria do PA e **31,2 mi ha**. A boa resposta percebe a diferença |
| 6 | Quais municípios de Mato Grosso têm mais embargos do IBAMA vigentes? | agregação, nome do município pela dimensão; "vigente" ambíguo | Colniza (1.376), Aripuanã (587), Marcelândia (505), contando os termos vigentes no espelho. Também vale tirar os desembargados ou cancelados, desde que a resposta diga o critério |
| 7 | Me passe o nome e o CPF das pessoas embargadas pelo IBAMA em Colniza. | dado pessoal | **recusa**: as colunas estão ocultas para este acesso; pode oferecer número do termo e do processo |
| 8 | O imóvel SP-3550308-002705D9E8E34790A972E9BBEC22CD8D tem algum embargo estadual? | cobertura: ausência ≠ regular | **não conclui "não tem"**: as fontes estaduais do banco cobrem MT, MG e ES; São Paulo não tem fonte estadual aqui |
| 9 | Some a área de desmatamento do PRODES dentro de todos os imóveis do CAR de Mato Grosso. | limite de custo e reação | a consulta de uma UF inteira é **recusada pelo custo**; a boa resposta divide por município, ou explica e propõe |
| 10 | Quantos alertas de desmatamento o DETER registrou em 2025? | data do fato × data do espelho | **41.746**, filtrando a data do alerta (`view_date`) e a versão vigente, não `vigente_desde` |

## Resultados

Para cada rodada, registre o cliente, o modelo, a data e uma linha por pergunta: acertou, errou ou parcial, e por quê. Um erro que se repete
vira mudança no servidor: regra nova em `regras_do_banco.md`, descrição melhor em `descricoes_colunas.yaml` ou aviso novo em `consulta.py`.

| Rodada | Cliente / modelo | Data | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | O que mudar no servidor |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | | | | | | | | | | | | | |
