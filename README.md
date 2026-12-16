# Data Warehouse GIS Brasil

Data warehouse geoespacial de dados públicos do Brasil em **PostgreSQL 18 + PostGIS 3.6**, alimentado por pipelines Python que coletam
direto das fontes oficiais, publicado pelo **GeoServer** (WFS/WMS/WCS) e consultável por **IA** por meio de um servidor **MCP**.
Tudo roda em Docker.

- **Pipelines reexecutáveis:** cada fonte tem um pipeline que baixa do órgão produtor e grava no banco; atualizar é rodar o mesmo comando.
- **Histórico das fontes:** fontes vivas são espelhadas com versões (`vigente_desde` / `vigente_ate`), então é possível ver o que a fonte dizia em outra data.
- **Rastreabilidade:** toda carga, coleta e versão fica em `catalogo.*`; todo dado aponta para a sua fonte.
- **Menor privilégio:** papéis separados para carga, leitura e consulta por IA; dado pessoal nunca é exposto.
- **Consulta por IA (MCP):** qualquer IA compatível descobre as fontes, lê a documentação, escreve o SQL e responde com fonte e data da coleta.

```mermaid
flowchart LR
    F["Fontes oficiais<br/>SICAR · INPE · IBGE · IBAMA · MapBiomas ..."] -->|pipelines Python| B[("PostgreSQL + PostGIS<br/>vetorial · tabular · dim · catalogo")]
    B --> G["GeoServer<br/>WFS · WMS · WCS"]
    B --> M["Servidor MCP<br/>consulta por IA"]
    B --> Q["QGIS · SQL · Python"]
```

O esquema completo do banco, gerado do catálogo do PostgreSQL, está em [`db/diagrama/modelo_banco.svg`](db/diagrama/modelo_banco.svg).

## Consulta por IA (servidor MCP)

O [servidor MCP](servicos/consulta_ia/LEIAME_consulta_ia.md) deixa a IA que você já usa (Claude, Gemini, Copilot, Cursor ou outro cliente
MCP) consultar o banco em linguagem natural, somente leitura e sem dado pessoal. Não há modelo nem chave de API no projeto: o servidor
entrega as ferramentas e as regras do banco, e o cliente de IA decide quando usá-las.

**Exemplo.** Pergunta: *"Quantos alertas do DETER foram vistos em 2025?"*

| Passo | Ferramenta chamada pela IA | Resultado |
|---|---|---|
| 1 | `listar_fontes(fonte="deter")` | `vetorial.deter_alertas`, cobertura (biomas Amazônia e Cerrado) e data da última coleta |
| 2 | `descrever_tabela("vetorial.deter_alertas")` | colunas com descrição, chaves, índices e o aviso de que a tabela é versionada |
| 3 | `consultar(sql)` | a contagem, com as tabelas lidas e a data da coleta de cada uma |

```sql
SELECT count(*) AS alertas
FROM vetorial.deter_alertas
WHERE vigente_ate IS NULL                       -- só a versão vigente de cada registro
  AND view_date >= DATE '2025-01-01' AND view_date < DATE '2026-01-01';
-- 41.744  (fonte: vetorial.deter_alertas, coleta de 07/12/2026)
```

| Ferramenta | O que faz |
|---|---|
| `listar_fontes` | datasets do catálogo: órgão, última coleta, cobertura real (UFs e biomas) e tamanho |
| `listar_tabelas` | tabelas e views liberadas, com descrição e se são versionadas ou espaciais |
| `descrever_tabela` | colunas, tipos, descrições, chaves estrangeiras, índices, geometria e colunas ocultas |
| `ler_documentacao` | LEIAMEs das fontes e guias, por documento e por seção |
| `consultar` | um `SELECT` somente leitura, com proveniência e avisos |

**Segurança, em camadas** (detalhes e testes no [LEIAME do servidor](servicos/consulta_ia/LEIAME_consulta_ia.md)):

1. **Privilégio no banco:** papel próprio com `SELECT` coluna a coluna; as colunas de dado pessoal ficam de fora e uma coluna nova só aparece
   depois de liberada (falha fechada).
2. **Cada chamada** roda em transação somente leitura, com o SQL embrulhado em subconsulta (um comando por chamada), tempo e linhas limitados,
   custo conferido pelo `EXPLAIN` antes de executar e geometria resumida.
3. **Contêiner** sem root e com o repositório montado somente leitura; cada chamada é registrada (inclusive quem chamou, no modo HTTP).
4. **Testes:** 42 testes automáticos, entre eles os ataques que precisam ser barrados (escrita, vários comandos, coluna pessoal, leitura de
   arquivo, consulta cara).

**Ligar a uma IA** (modo local, por stdio; troque `<repo>` pelo caminho do repositório):

```bash
claude mcp add consulta-dw -- docker compose -f <repo>/infra/docker-compose.stack.yml -f <repo>/infra/docker-compose.consulta_ia.yml run --rm -T consulta_ia
```

Para outros clientes (Claude Desktop, Antigravity, Gemini CLI, VS Code, Cursor) e para o **modo equipe**, em que o mesmo servidor atende por
HTTP numa rede privada (Tailscale) com a identidade de cada pessoa no registro, veja o [guia do servidor](servicos/consulta_ia/LEIAME_consulta_ia.md).

## Fontes de dados

| Órgão | Dados | Atualização |
|---|---|---|
| CAR / SICAR | imóveis rurais de todas as UFs | espelho versionado, WFS público |
| INPE | PRODES (desmatamento, incluindo o marco da UE), DETER (alertas) | espelho versionado, por edição ou diário |
| MapBiomas | alertas de desmatamento validados; cobertura e uso do solo (raster) | espelho versionado; COG |
| IBAMA, ICMBio | termos de embargo e autos de infração | espelho versionado, dados abertos; CPF só como hash |
| SEMA-MT, Sisema-MG, IDAF-ES | áreas embargadas estaduais | espelho versionado, WFS aberto |
| MTE | Cadastro de Empregadores | espelho versionado, CSV oficial; CPF só como hash |
| FUNAI, INCRA, IBGE | terras indígenas, assentamentos, territórios quilombolas | espelho versionado |
| MMA, SFB | unidades de conservação, áreas prioritárias, florestas públicas | por edição |
| IBGE | malhas territoriais, domínios naturais, geologia, geomorfologia, pedologia, vegetação | por edição |
| IBGE / SIDRA | Censo Agropecuário, Produção Agrícola Municipal | sob demanda, por tabela e recorte |
| ANA | hidrografia (BHO 1:250.000) | por edição |
| INPE | altitude e declividade (TOPODATA, raster) | por demanda |

A lista completa de tabelas, com órgão, URL, licença e data da última coleta de cada uma, está em `catalogo.datasets` e na ferramenta
`listar_fontes` do MCP. Cada fonte tem o seu `LEIAME_<fonte>.md` com origem, método, campos e limitações.

## Instalação

**Requisitos:** Windows 10 ou 11 (os scripts de operação são PowerShell 5.1, que já vem no Windows) e internet. O Docker Desktop o instalador confere e, se faltar, oferece instalar.
Espaço em disco: poucos GB para começar; cada fonte grande (PRODES, SICAR) usa cerca de 9 GB depois de carregada, e a tela de instalação mostra o espaço e o tempo de cada fonte antes de você escolher.

### Instalação guiada (recomendada)

Clone o repositório (prefira clonar a baixar o ZIP) e dê **dois cliques em `Instalar.cmd`**, na raiz. Uma janela mostra o andamento, passo a passo:

| Passo | O que faz |
|---|---|
| 1 e 2 | confere o computador e o **Docker** (se faltar, pergunta antes de instalar; se estiver parado, abre; se precisar reiniciar o Windows, avisa e você roda de novo) |
| 3 | cria o `infra/.env` com senhas aleatórias e portas livres (e ajusta a memória do PostgreSQL ao Docker da máquina), as regras de entrada do banco e a pasta dos backups |
| 4 e 5 | sobe o banco (PostgreSQL 18 + PostGIS) e cria a estrutura de todas as fontes, vazia |
| 6 | cria as contas de serviço (coleta e backup) com senhas geradas, que ninguém precisa ver |
| 7 | cria **o administrador do painel**: você escolhe o nome e digita a senha |
| 8 | carrega os dados básicos de que as demais fontes dependem (municípios com a malha, estados, biomas) e cria a chave do hash de CPF |
| 9 e 10 | sobe o painel de administração e o abre no navegador |

Na primeira tela do painel (**Instalar**) você escolhe quais fontes carregar, por tema ou uma a uma, vê o tempo e o espaço de cada uma e o total, confirma, e acompanha o andamento. **Nada é carregado sem você pedir.**
Fontes que precisam de uma escolha sua (recorte, ano) ou que a origem bloqueou aparecem na tela com o motivo.

O instalador confere o que já está feito em cada passo, então **pode ser rodado de novo** (por exemplo depois de reiniciar o Windows ou se a internet cair) e continua de onde parou.
Opções, no terminal: `.\Instalar.cmd -Simular` (só mostra os passos), `-SemNavegador`, `-PularDadosBasicos` e `-RecomecarBanco` (a estrutura parou no meio: apaga o banco **vazio** e refaz; recusa se já houver carga).

**Guarde uma cópia** (não vão para o GitHub e não têm como ser recuperados): `infra/.env` (senhas) e `fontes/ibama/embargos/segredo/chave_hash_cpf.key` (chave do hash de CPF: sem ela, o mesmo CPF passa a gerar outro hash). Os backups do banco não incluem esses arquivos.

### Instalação manual

É o que o instalador faz, passo a passo (útil para entender, ou para um servidor sem o Docker Desktop):

1. **Configurar as senhas e as regras de entrada.** Copie os modelos e preencha (o `.env` nunca vai para o repositório):

   ```powershell
   Copy-Item infra\.env.example infra\.env
   Copy-Item infra\postgres\pg_hba.padrao.conf infra\postgres\pg_hba.conf
   ```

2. **Subir o banco** (a partir de `infra/`; o GeoServer, se quiser publicar mapas, é `docker compose -f docker-compose.stack.yml up -d` sem o nome do serviço):

   ```powershell
   docker compose -f docker-compose.stack.yml up -d postgis
   ```

3. **Criar a estrutura do banco** (num banco vazio): extensões, schemas, papéis de leitura, dimensões, catálogo e as tabelas de todas as fontes. Não carrega dado de fonte.
   Depois, gere a senha do papel de serviço dos pipelines, que só escreve nas tabelas que alimenta (ela é gerada e não é exibida):

   ```powershell
   .\db\instalar.ps1
   .\infra\scripts\criar_papel_etl.ps1
   ```

4. **Carregar os dados básicos e escolher as fontes.** O primeiro comando carrega municípios, biomas e a chave do hash de CPF; depois cada pipeline carrega só o que você pedir (rode sempre
   `--simular` antes: faz tudo numa transação que é desfeita, sem gravar nada):

   ```powershell
   .\infra\scripts\dw.ps1 etl db/manutencao/instalar_nucleo.py
   .\infra\scripts\dw.ps1 etl fontes/mapbiomas/alerta/scripts/mapbiomas_alerta.py --simular
   .\infra\scripts\dw.ps1 etl fontes/mapbiomas/alerta/scripts/mapbiomas_alerta.py
   ```

5. **(Opcional) Painel de administração:** crie o administrador e suba o painel, como em [`db/LEIAME_db.md`](db/LEIAME_db.md#administradores-do-banco-e-o-painel).

6. **(Opcional) Habilitar o servidor MCP:** crie o papel `consulta_ia` e as permissões por coluna, seguindo
   "Instalação" no [LEIAME do servidor](servicos/consulta_ia/LEIAME_consulta_ia.md#instalação-uma-vez-como-administrador-do-banco).

## Configuração

| O quê | Onde |
|---|---|
| Senhas, portas e endereços de escuta | `infra/.env` (modelo em `infra/.env.example`); por padrão tudo escuta só em `127.0.0.1` |
| Parâmetros de cada fonte (URL, tolerâncias, tabelas de destino) | `fontes/<órgão>/<fonte>/config.yaml` |
| Prazo de retenção das versões fechadas | `db/retencao.yaml` |
| Limites do servidor MCP (tempo, linhas, custo, conexões) | `servicos/consulta_ia/config.yaml` |
| Quais colunas são dado pessoal (ficam fora do MCP e do GeoServer) | `db/diagrama/descricoes_colunas.yaml`, seção `colunas_pessoais` |

## Uso no dia a dia

`infra/scripts/dw.ps1` reúne os comandos:

```powershell
.\infra\scripts\dw.ps1 status                                   # contêineres e últimas cargas
.\infra\scripts\dw.ps1 consulta -Sql "SELECT * FROM catalogo.versao_banco_atual()"   # SQL somente leitura
.\infra\scripts\dw.ps1 etl fontes/<órgão>/<fonte>/scripts/<pipeline>.py   # roda um pipeline (aceita --simular)
.\infra\scripts\dw.ps1 backup                                   # backup conferido do banco
.\pipelines\atualizar_fontes.ps1                            # atualização das fontes vivas (agendável)
```

Para consultar o banco (versão vigente, `ST_MakeValid`, áreas em hectares, armadilhas por fonte), veja o [guia de uso](docs/GUIA_DE_USO.md).
O guia de como escrever um pipeline novo está em [`pipelines/LEIAME_pipelines.md`](pipelines/LEIAME_pipelines.md).

## Administração e orquestração (opcionais)

Dois módulos opcionais ficam em `servicos/` e usam o mesmo repositório e o mesmo banco. Quem não quer nenhum deles continua usando só o `dw.ps1` e o `atualizar_fontes.ps1`.

- **Painel de administração** (`servicos/painel/`, em `http://127.0.0.1:8088`): para quem cuida do banco sem programar. Mostra o estado de cada fonte, compara a fonte com o banco, atualiza fontes, faz e testa backups e acompanha as versões do sistema. Quem entra é quem tem login no banco no grupo `administradores`; o painel não tem senha própria.
  Veja [`servicos/painel/LEIAME_painel.md`](servicos/painel/LEIAME_painel.md).
- **Orquestração com Apache Airflow** (`servicos/airflow/`, em `http://127.0.0.1:8089`): roda os pipelines como DAGs, com tentativas, dependências, histórico de execuções e uma interface para acompanhar e refazer o que falhou. Cada fonte vira um DAG gerado a partir do `fonte.yaml` dela, e há um DAG da atualização agendada que nasce pausado.
  O Airflow só orquestra: o que foi carregado continua registrado em `catalogo.cargas` pelos próprios pipelines, e o banco de metadados do Airflow é separado do `data_warehouse`.
  Veja [`servicos/airflow/LEIAME_airflow.md`](servicos/airflow/LEIAME_airflow.md).

```powershell
.\infra\scripts\painel.ps1 up       # painel de administração
.\infra\scripts\airflow.ps1 up      # Airflow (na primeira vez gera os segredos em servicos\airflow\.env)
```

As duas interfaces escutam só em `127.0.0.1`; abri-las para outras máquinas é decisão de quem instala. A atualização agendada pode ser feita por **um** destes caminhos (a trava `infra/logs/atualizar_fontes.lock` impede que rodem ao mesmo tempo, mas não que cada um faça a sua atualização): a tarefa do sistema que chama `atualizar_fontes.ps1`, a agenda do painel ou o DAG `atualizacao_agendada` do Airflow. Escolha um e deixe os outros desligados.

## Estrutura do repositório

```
.
├── fontes/<órgão>/<fonte>/     uma pasta por fonte de dados, sempre com a mesma estrutura:
│   ├── LEIAME_<fonte>.md       origem, método, tabelas, como rodar e limites conhecidos
│   ├── config.yaml · sql/ · scripts/
│   └── bruto/                  dado baixado como veio (fora do git)
├── db/                         o banco: núcleo do projeto
│   ├── esquema/                SQL de administração (papel `etl`, retenção, versões do banco, views do GeoServer)
│   ├── diagrama/               diagrama do esquema (gerado do catálogo) e descrição de cada coluna
│   ├── retencao.yaml           prazo de retenção das versões fechadas
│   └── manutencao/             backup, retenção, geração do diagrama
├── pipelines/                  coleta: biblioteca `dwlib`, atualização periódica das fontes, Dockerfile do contêiner de ETL
├── servicos/
│   ├── consulta_ia/            servidor MCP de consulta por IA (e Dockerfile)
│   ├── painel/                 painel web de administração do banco (opcional)
│   ├── airflow/                orquestração com Apache Airflow: DAGs das fontes e da atualização agendada (opcional)
│   └── geoserver/              estilos e script de publicação do catálogo WMS/WFS/WCS
├── analises/                   resultados derivados, calculados sob demanda (ex.: desmatamento por imóvel)
├── infra/                      implantação: Docker Compose, `.env`, atalhos de operação (`dw.ps1`)
└── docs/                       ARQUITETURA.md (convenções) e GUIA_DE_USO.md (como consultar o banco)
```

## Dados e licenças

Este repositório guarda **código, SQL e configuração**, não os dados. Cada fonte tem os seus termos de uso (por exemplo, o servidor de mapas
do INCRA veda uso comercial): confira o LEIAME da fonte e `catalogo.datasets.licenca` antes de redistribuir qualquer dado derivado. As
fontes públicas mudam sem aviso: os pipelines têm travas contra carga parcial (não gravam se a fonte entregar bem menos do que o banco já tem) e registram toda falha.

O código é distribuído sob a licença [MIT](LICENSE).

## Tecnologias

PostgreSQL 18 · PostGIS 3.6 · GeoServer · Docker · Python 3.13 (psycopg, requests) · MCP (SDK oficial) · FastAPI (painel) · Apache Airflow 3 (opcional) · GDAL · PowerShell · QGIS (estilos).
