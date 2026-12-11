# Consulta por IA: servidor MCP do data warehouse

Um **servidor MCP** (Model Context Protocol) que deixa a IA que o analista já usa (Claude, ChatGPT, um modelo local) consultar o banco em
linguagem natural: a IA descobre o que existe, lê a documentação de cada fonte, escreve o SQL e devolve a resposta **com a fonte e a data da
coleta**. Somente leitura e **sem dado pessoal**.

Por que MCP e não "uma IA nossa": o MCP é um protocolo aberto. O servidor é escrito uma vez e qualquer cliente compatível o usa, então o
projeto não mantém modelo, chave de API nem interface de chat. O que é específico do projeto (as regras do banco, as proteções, o
catálogo) fica aqui, versionado, e vale para todas as IAs.

Estado: **fase 2** (2026-12-07, versão 0.3.0). O mesmo servidor atende de dois jeitos: por **stdio**, nesta máquina (fase 1, 2026-11-19), e
por **HTTP na tailnet**, para a equipe, com a identidade de cada pessoa vinda do Tailscale. Ver "Fase 2" no fim deste documento.

## Como o MCP funciona, em uma página

- O servidor declara **ferramentas**: funções com nome, descrição e parâmetros. O cliente de IA lê essa lista ao conectar e **decide sozinho**
  quando chamar cada uma. A docstring de cada função em `scripts/servidor.py` é exatamente o texto que a IA lê: é instrução, não comentário.
- Além de ferramentas, o servidor entrega **instruções** (lidas na conexão), **prompts** (textos prontos que o usuário escolhe) e **recursos**
  (documentos legíveis). Aqui os três carregam `regras_do_banco.md`.
- **Transporte stdio:** o cliente inicia o processo (aqui, um contêiner) e troca mensagens JSON-RPC pela entrada e saída padrão. Regra de
  ouro: nada pode ir para a saída padrão além do protocolo; avisos vão para a saída de erro.
- **Transporte Streamable HTTP:** as mesmas mensagens JSON-RPC, em `POST` para uma URL (`/mcp`). O servidor fica ligado o tempo todo e várias
  pessoas o usam ao mesmo tempo; o cliente só precisa da URL. O texto que chega à IA é o mesmo nos dois transportes.
- A lógica fica em `scripts/consulta.py`, funções Python comuns testáveis sem MCP. O `servidor.py` só as expõe (SDK oficial `mcp`, versão 2.3.0:
  no 2.x a classe se chama `MCPServer`; o `FastMCP` dos tutoriais antigos é o 1.x).

## Ferramentas

| Ferramenta | O que faz |
|---|---|
| `listar_fontes` | datasets do `catalogo.datasets`: tabela, órgão, última coleta, **cobertura real** e tamanho. Filtro `fonte` (órgão, tabela ou nome); `detalhado=true` acrescenta licença, URL, observações, primeira coleta e retenção por tabela |
| `listar_tabelas` | tabelas e views liberadas, com a primeira frase da descrição, tamanho estimado e se são versionadas ou espaciais. As views `vetorial.v_*` do GeoServer vêm só como lista de nomes (`incluir_views_geoserver=true` para descrevê-las) |
| `descrever_tabela` | colunas com tipo e descrição (de `db/diagrama/descricoes_colunas.yaml`), chaves, chaves estrangeiras, índices, geometria e SRID, colunas ocultas separadas em **dado pessoal** e **ainda não liberada** (coluna nova sem regenerar as permissões) |
| `ler_documentacao` | LEIAMEs das fontes, `docs/ARQUITETURA.md`, `docs/GUIA_DE_USO.md`, `README.md` (nunca `projetos/`, segredos ou a infraestrutura interna). Documento de até 8 mil caracteres vem inteiro; maior vem com o início e o sumário, e a IA pede a `secao` (título ou número) |
| `consultar` | um SELECT somente leitura; devolve colunas, linhas, **proveniência** (tabelas lidas, dataset, fonte, última coleta) e avisos |

As **regras do banco** (`regras_do_banco.md`) vão junto na conexão: versão vigente e retrato por data, área em hectares e não em graus,
território pelos códigos IBGE, **ausência de dado só vale dentro da cobertura da fonte**, sempre citar fonte e data.

## Segurança: defesa em camadas

1. **Privilégio do banco (a camada que não depende do código).** Papel próprio, `consulta_ia` (`sql/papel_consulta_ia.sql`): só `SELECT`,
   **coluna a coluna**, nos schemas `catalogo`, `dim`, `resultados`, `tabular` e `vetorial`. Nenhum `CREATE`; nada dos espaços da equipe (`espaco_<login>`).
   - As colunas de **dado pessoal** (nome, CPF/CNPJ, hash de CPF, tipo e validade do documento, texto livre) das fontes de embargo e da lista
     suja ficam de fora. Elas estão listadas em `colunas_pessoais`, no fim de `db/diagrama/descricoes_colunas.yaml`, a mesma regra das
     views do GeoServer. Importa porque o que a IA lê vai para o provedor de IA que o analista escolheu.
   - **Falha fechada:** as permissões são geradas por `scripts/gerar_permissoes.py` para toda tabela, coluna a coluna. Tabela ou coluna nova só
     aparece para a IA depois de rodar o gerador de novo: o erro possível é a IA não ver um dado, nunca ver um dado pessoal por esquecimento.
     O gerador avisa se uma coluna listada não existe (erro de digitação) e se alguma coluna liberada tem cara de dado pessoal.
   - Lê **todas as versões** (vigentes e fechadas): o histórico é o diferencial do banco. O papel `leitura` não serve aqui: ele lê tudo.
2. **Limites do papel:** sessão somente leitura, `statement_timeout` de 120 s, `temp_file_limit` de 5 GB, no máximo 10 conexões (eram 5
   até a fase 2).
3. **O servidor** (`scripts/consulta.py`):
   - uma conexão nova por chamada, em transação `READ ONLY` que termina em `ROLLBACK`: nada do que a consulta fizer sobrevive à chamada,
     nem um `set_config`;
   - o SQL vai **embrulhado como subconsulta** e com parâmetro, pelo protocolo estendido do PostgreSQL, que aceita um comando só:
     `; DROP ...` e `; SET ...` viram erro;
   - `SET LOCAL statement_timeout` de 60 s a cada chamada;
   - **`EXPLAIN` antes**, recusando custo acima de 1 bilhão com a explicação de como reescrever (ver "Calibração");
   - no máximo 500 linhas e 400 caracteres por célula;
   - **geometria resumida** (tipo, área em ha, comprimento em km, centroide) em vez do WKB, que estouraria o contexto da IA;
   - avisos quando a consulta lê tabela versionada sem filtrar a versão, ou usa `ST_Area` em graus.
4. **Contêiner:** repositório montado **somente leitura**, processo sem root; a única pasta com escrita é o registro.
5. **Registro:** cada chamada vira uma linha JSONL em `infra/logs/consulta_ia/AAAA-MM.jsonl`, fora do git: ferramenta, SQL, ok ou erro, tempo,
   linhas, tabelas lidas, versão do servidor, origem (`stdio` ou `tailnet`) e, na tailnet, o login do Tailscale de quem chamou.

## Instalação (uma vez, como administrador do banco)

```powershell
.\infra\scripts\dw.ps1 psql -Arquivo servicos\consulta_ia\sql\papel_consulta_ia.sql               # cria o papel (sem senha)
.\infra\scripts\senha_papel_servico.ps1 -Papel consulta_ia -Variavel CONSULTA_IA_PASSWORD         # senha gerada, vai só para o .env
.\infra\scripts\dw.ps1 etl servicos/consulta_ia/scripts/gerar_permissoes.py                       # escreve sql/permissoes_consulta_ia.sql
.\infra\scripts\dw.ps1 psql -Arquivo servicos\consulta_ia\sql\permissoes_consulta_ia.sql          # aplica (transação única)
```

- **Senha:** é de máquina, como a do `etl`: gerada, nunca impressa, só no `.env` e no banco.
- **Entrada pela rede do Docker:** no `pg_hba.conf`, a linha `host data_warehouse consulta_ia samenet scram-sha-256` antes do `reject`,
  seguida de `SELECT pg_reload_conf();`.
- **Imagem:** `docker compose -f infra/docker-compose.stack.yml -f infra/docker-compose.consulta_ia.yml --profile consulta_ia build consulta_ia`.
- **Depois de criar ou alterar tabela ou coluna:** marque em `colunas_pessoais` o que for dado pessoal e rode de novo o gerador e o SQL
  (passos 3 e 4).

## Ligar a uma IA

**Claude Desktop:** em `%APPDATA%\Claude\claude_desktop_config.json`, dentro de `"mcpServers"`, e reinicie o aplicativo:

```json
"consulta-dw": {
  "command": "docker",
  "args": ["compose", "-f", "D:\\data_warehouse\\infra\\docker-compose.stack.yml",
           "-f", "D:\\data_warehouse\\infra\\docker-compose.consulta_ia.yml", "run", "--rm", "-T", "consulta_ia"]
}
```

**Claude Code** (no terminal):

```bash
claude mcp add consulta-dw -- docker compose -f D:/data_warehouse/infra/docker-compose.stack.yml -f D:/data_warehouse/infra/docker-compose.consulta_ia.yml run --rm -T consulta_ia
```

Outros clientes MCP usam o mesmo comando. O `-T` é obrigatório: sem ele o Docker abre um terminal virtual e mistura caracteres no protocolo.

**Pela tailnet (colegas, de qualquer máquina com o Tailscale e o nó do servidor compartilhado):** a URL é
`http://datawarehouse.<nome-da-tailnet>.ts.net:8765/mcp`, sempre com o **nome completo** do nó. Pelo IP não funciona, porque o Tailscale
Serve atende pelo nome. O nome curto só resolve para quem é membro da tailnet. Não há senha nem chave: quem a política deixa chegar na
porta 8765 entra, identificado pelo login do Tailscale.

| Cliente | Onde | Configuração |
|---|---|---|
| Claude Code | terminal | `claude mcp add --transport http consulta-dw <URL>` |
| Antigravity | `%USERPROFILE%\.gemini\config\mcp_config.json` | `"consulta-dw": {"serverUrl": "<URL>"}` dentro de `"mcpServers"` |
| Gemini CLI | `~/.gemini/settings.json` | `"consulta-dw": {"httpUrl": "<URL>"}` dentro de `"mcpServers"` |
| VS Code (Copilot) | `.vscode/mcp.json` | `"consulta-dw": {"type": "http", "url": "<URL>"}` dentro de `"servers"` |
| Cursor | `~/.cursor/mcp.json` | `"consulta-dw": {"url": "<URL>"}` dentro de `"mcpServers"` |
| Claude Desktop | `claude_desktop_config.json` | ainda não liga direto em URL HTTP local: use a ponte `mcp-remote` (precisa do Node.js): `"consulta-dw": {"command": "npx", "args": ["-y", "mcp-remote", "<URL>", "--allow-http"]}` |

Os chats na web (claude.ai, gemini.google.com, chatgpt.com) **não alcançam a tailnet**: rodam nos servidores do provedor, não na máquina da
pessoa. Depois de ligar, peça à IA "liste as fontes do banco": `listar_fontes` responde com `servidor: consulta-dw 0.3.0`.

## Testes

```bash
docker compose -f infra/docker-compose.stack.yml -f infra/docker-compose.consulta_ia.yml run --rm -T --entrypoint python consulta_ia servicos/consulta_ia/scripts/testar.py
```

O `scripts/testar.py` roda 42 testes (entre eles: cobertura real, permissões e estatísticas em dia com o banco, proveniência de tabela particionada, três chamadas paralelas sem fila e o modo HTTP), sem IA, e sai com código 1 se algum falhar:
- **as ferramentas**;
- **os ataques que precisam ser barrados:**
  - coluna pessoal, `SELECT *` em tabela com dado pessoal, hash de CPF;
  - `DELETE` e `CREATE`;
  - dois comandos, e fechar a subconsulta para emendar um `SET`;
  - os espaços da equipe (`espaco_<login>`);
  - `pg_read_file`;
  - cruzamento de uma UF inteira (custo);
  - `pg_sleep` (tempo);
  - `set_config` vazando para a chamada seguinte;
- **as perguntas de referência** (`perguntas_referencia.yaml`): o SQL que uma IA bem orientada deveria escrever e a faixa esperada do
  resultado. Servem também para avaliar uma IA: faça a pergunta e compare;
- **o protocolo MCP de ponta a ponta:** sobe o servidor por stdio, como o Claude Desktop, lista as ferramentas, chama uma e confere o erro
  legível;
- **o modo HTTP:** sobe o mesmo app HTTP em 127.0.0.1 e confere o porteiro (sem identidade, navegador e Host de fora são recusados), uma
  sessão MCP com o cabeçalho que o Tailscale acrescenta (e o login no registro) e o limite de chamadas simultâneas por pessoa.

Em 2026-12-07, os 42 passaram.

## Calibração do limite de custo (2026-11-19)

O custo do `EXPLAIN` não é tempo: o planejador superestima bastante as junções espaciais. Medido com PRODES × CAR por município (soma da área
de interseção, `ST_Intersects` + `ST_Intersection`):

| Recorte | Custo estimado | Tempo real |
|---|---|---|
| Senador Guiomard (AC) | 74 mi | 1,0 s |
| Sorriso (MT) | 74 mi | 2,3 s |
| Rio Branco (AC) | 74 mi | 3,0 s |
| Altamira (PA), o maior município | 256 mi | 5,4 s |
| Mato Grosso inteiro | 4,4 bi | recusado |

Com limite de **1 bilhão**, qualquer município passa e UF ou Brasil inteiros são recusados com a orientação de dividir. O teto de 60 s segura o
que o custo não prevê. Os dois valores estão em `config.yaml`.

## Limitações conhecidas

- Os rasters (MapBiomas uso do solo, TOPODATA) ficam fora do banco e não são consultáveis por aqui.
- Os avisos de versão e de área são heurísticas de texto: ajudam a IA, não garantem o SQL certo. A garantia é a IA mostrar o SQL e a
  proveniência, e o analista conferir.
- A IA não grava nada (nem nos espaços da equipe). Quem grava o resultado é a equipe, pelo próprio login (veja `db/LEIAME_db.md`).
- **Cobertura** em `listar_fontes`: sai das estatísticas do planejador (`pg_stats` de `id_estado` e `id_bioma`, renovadas pelo `ANALYZE` de cada
  carga), sem varrer tabela. Conta todas as versões, não só as vigentes; tabela sem essas colunas usa o texto de `cobertura:` no `config.yaml`.
- **O limite de custo é estimativa.** O planejador subestima junções espaciais: uma junção grande sem `MATERIALIZED` pode passar pelo limite
  (rodada 1: um cruzamento de MT passou e caiu em 4 s por geometria inválida). Quem segura de verdade é o `statement_timeout` (60 s).
- O schema temporário (`CREATE TEMP TABLE`) continua possível, porque o PostgreSQL o concede a todos (`PUBLIC`). Não toca em dado nenhum; o
  `statement_timeout` limita o tamanho.

## Fase 2: equipe pela tailnet (2026-12-07)

```
IA da colega (Claude Code, Antigravity...)            desktop do servidor (Docker)
   │  HTTP POST /mcp, dentro do túnel WireGuard    ┌───────────────────────────────────────────────────────────────┐
   └──────── tailnet (porta 8765) ──────────────▶  │ dw-tailscale: Tailscale Serve                                 │
                                                   │   a política da tailnet já decidiu se ela chega na 8765;      │
                                                   │   apaga Tailscale-User-* forjado e põe o login verdadeiro     │
                                                   │   └▶ proxy para 127.0.0.1:8000 (rede DO MESMO contêiner)      │
                                                   │        dw-consulta-ia-http: porteiro ▶ ferramentas ▶ PostGIS  │
                                                   └───────────────────────────────────────────────────────────────┘
```

- **Transporte:** Streamable HTTP do MCP, `servidor.py --http`, serviço `consulta_ia_http` em `infra/docker-compose.consulta_ia.yml`, sempre
  ligado (`restart: unless-stopped`). Ele usa a **rede do contêiner `dw-tailscale`** (`network_mode: container:`) e escuta só em
  `127.0.0.1:8000`: não aparece nas portas do Windows nem na rede do compose (os outros contêineres não o alcançam).
- **Por que dentro do contêiner do Tailscale:** o Tailscale Serve só acrescenta os cabeçalhos de identidade quando o proxy aponta para
  `127.0.0.1`. Na porta da tailnet ele publica `HTTP` (sem TLS): o tráfego já vai cifrado pelo WireGuard da tailnet, e o certificado HTTPS
  publicaria o nome do nó nos registros públicos de certificados (Certificate Transparency).
- **Identidade sem senha:** o Serve põe `Tailscale-User-Login` em cada requisição (também para quem recebeu o nó compartilhado) e apaga esse
  cabeçalho se vier forjado do cliente (testado em 2026-12-07). O login vai para cada linha do registro.
- **Porteiro** (`servidor.py`, falha fechada): recusa requisição **sem identidade** (403; dispositivo com etiqueta, como o do Colab, não tem
  identidade), **com `Origin`** (403; navegador, contra uma página maliciosa usando o navegador da colega) e com **Host fora da tailnet**
  (421).
- **Limites por pessoa** (`config.yaml`, seção `http`): até 3 chamadas simultâneas por pessoa e 8 no total (o papel tem 10 conexões; sobram 2
  para o stdio desta máquina). Chamada além do limite espera até 60 s por uma vaga e depois volta um erro que explica à IA o que fazer.
- **Quem chega na porta 8765** é a política de acesso da tailnet, aplicada no painel do Tailscale: os convidados do nó compartilhado
  (`autogroup:shared`) ganham `tcp:8765`, e o teste da política garante que `tag:colab` **não** chega. A configuração do Serve
  (`infra/tailscale/serve/serve.json`) e a política ficam fora do git, como o resto da rede.
- **Operação:**
  - subir ou atualizar: `docker compose -f infra/docker-compose.stack.yml -f infra/docker-compose.consulta_ia.yml up -d consulta_ia_http`;
  - **código novo:** `docker restart dw-consulta-ia-http`, porque o processo fica vivo e o código é montado, não copiado. Confira a versão
    em `listar_fontes.servidor` ou no campo `versao` do registro;
  - **se o `dw-tailscale` reiniciar ou for recriado**, a rede dele muda: `docker restart dw-consulta-ia-http`;
  - **mudou o `serve.json`:** o Tailscale do contêiner não percebe a edição, porque a pasta montada do Docker Desktop não avisa mudança.
    Carregue com `docker exec -i dw-tailscale tailscale serve set-raw < infra/tailscale/serve/serve.json` (rodar no `cmd`) ou reinicie o
    `dw-tailscale`.
- **Custo:** os tokens são de quem usa a IA, na assinatura ou chave dela. Aqui o custo é CPU e conexões do banco, que os limites acima
  seguram.

Configuração da rede, com o nome da tailnet trocado por `<tailnet>`. O `serve.json` ganha a porta 8765 e o proxy:

```json
{
  "TCP": { "8080": { "TCPForward": "geoserver:8080" }, "5432": { "TCPForward": "postgis:5432" }, "8765": { "HTTP": true } },
  "Web": { "datawarehouse.<tailnet>.ts.net:8765": { "Handlers": { "/": { "Proxy": "http://127.0.0.1:8000" } } } }
}
```

Na política de acesso, a regra dos convidados e os testes:

```hujson
{"src": ["autogroup:shared"], "dst": ["datawarehouse"], "ip": ["tcp:8080", "tcp:5432", "tcp:8765"]},
// em "tests": o dono chega na 8765; o Colab (tag:colab) não
{"src": "<dono>", "accept": ["datawarehouse:8080", "datawarehouse:5432", "datawarehouse:8765"]},
{"src": "tag:colab", "accept": ["datawarehouse:5432"], "deny": ["datawarehouse:8080", "datawarehouse:22", "datawarehouse:8765"]},
```
