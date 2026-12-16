# db/ — o banco de dados (núcleo do projeto)

PostgreSQL 18 com PostGIS 3.6. O banco é o produto; tudo o mais (pipelines, servidor MCP, GeoServer) lê ou grava nele. Esta pasta guarda o que define e mantém o banco:
o SQL de administração, o diagrama do esquema com a descrição de cada coluna, o prazo de retenção e as rotinas de manutenção. As tabelas de cada fonte ficam no `sql/` da própria
fonte, em [`fontes/`](../fontes/); as convenções (schemas, nomes, versionamento) estão em [`docs/ARQUITETURA.md`](../docs/ARQUITETURA.md).

```
db/
├── LEIAME_db.md
├── instalar.ps1                   instala a estrutura do zero num banco vazio (ordem dos SQL de db/ e de cada fonte)
├── esquema/                       SQL de administração (rodar como administrador do banco)
│   ├── espacos.sql                  espaço de trabalho de cada colega (`espaco_<login>`) e registro dos resultados com a versão do banco
│   ├── 00_base.sql                  extensões, schemas, papéis de leitura, as 27 UFs, os 7 biomas, `dim.fontes`, `dim.municipios` e o catálogo (datasets, coletas)
│   ├── etl_base.sql                 papel de serviço `etl`, registro de cargas (`catalogo.cargas`) e permissões base
│   ├── versoes_banco.sql            versão por fonte e versão do banco (`catalogo.versoes_*`)
│   ├── versao_na_fonte.sql          versão publicada pelo próprio órgão (edição, data de publicação), distinta da data da coleta
│   ├── retencao.sql · manutencao.sql  permissões da retenção e da manutenção (ANALYZE)
│   ├── views_geoserver.sql          views `vetorial.v_*` publicadas no GeoServer (só versão vigente, sem dado pessoal)
│   ├── prodes_tipar_geometria.sql · ajustes_2026-10-15.sql   ajustes pontuais já aplicados
├── diagrama/
│   ├── descricoes_colunas.yaml      o que é cada coluna e de onde vem (vira comentário no banco e balão do diagrama); lista `colunas_pessoais`
│   ├── modelo_banco.json · .svg · _pagina.html   diagrama do esquema, GERADO do catálogo do PostgreSQL
├── retencao.yaml                  prazo da retenção das versões fechadas dos espelhos (hoje 30 dias)
└── manutencao/
    ├── backup_banco.ps1             pg_dump em formato de diretório, conferido, com retenção e cópia externa opcional
    ├── instalar_nucleo.py           dados básicos de uma instalação nova (municípios com a malha, biomas, chave do hash de CPF); chamado por Instalar.cmd
    ├── limpar_versoes_fechadas.py   retenção: apaga, depois do prazo, o que a fonte retirou e não voltou; sem --apagar só relata
    ├── gerar_diagrama_banco.py      lê o catálogo do PostgreSQL e gera o diagrama
    └── aplicar_descricoes_colunas.py  grava as descrições de `descricoes_colunas.yaml` como comentários no banco
```

## Instalar do zero

`instalar.ps1` aplica, nesta ordem: `esquema/00_base.sql`, `etl_base.sql`, `versoes_banco.sql`, `versao_na_fonte.sql`, o `sql/` de cada fonte, a estrutura dos resultados derivados, as permissões
de retenção e de manutenção, as views do GeoServer e o papel do servidor MCP. Só cria estrutura; os dados entram pelos pipelines, sob demanda.

```powershell
.\db\instalar.ps1                          # banco `data_warehouse` no contêiner `dw-postgis`
.\db\instalar.ps1 -Simular                 # só lista a ordem dos arquivos
.\db\instalar.ps1 -Conteiner outro         # outro contêiner PostGIS vazio
```

Recusa rodar num banco que já tem estrutura. Se a instalação parar no meio, recrie o banco vazio e rode de novo (os arquivos não foram feitos para repetição sobre uma instalação parcial).
Para provar sem risco, rode num contêiner descartável: `docker run -d --name dw-teste -e POSTGRES_PASSWORD=teste -e POSTGRES_DB=data_warehouse postgis/postgis:18-3.6`.

## Atualizar uma instalação que já existe

Quando o repositório muda a estrutura do banco, a instalação do zero já nasce com a versão nova, mas quem já tem o banco recebe a mudança por **migrações**: arquivos numerados em
[`db/migracoes/`](migracoes/LEIAME_migracoes.md), cada um aplicado uma única vez, em ordem, numa transação, e registrado em `catalogo.migracoes` (`db/esquema/migracoes.sql`, com o hash de cada
arquivo; o script avisa se um arquivo já aplicado foi editado). A pasta começa vazia: o esquema instalado hoje é a base.

```powershell
.\infra\scripts\atualizar_sistema.ps1 -Simular     # mostra o que mudaria, sem alterar nada
.\infra\scripts\atualizar_sistema.ps1              # código novo (git pull só de avanço), backup "antes-atualizar", migrações, reinício do painel e do executor
.\db\manutencao\migrar_esquema.ps1 -Status         # só as migrações: aplicadas e pendentes
```

Os dados das fontes não são tocados. Esses scripts rodam no computador, com o papel administrador do banco; o painel (tela **Sistema**) só mostra a versão do código, a do banco e as migrações
pendentes, porque dar ao painel o poder de alterar a estrutura do banco aumentaria muito o estrago de um login de administrador invadido.

## Voltar a um backup (restaurar)

Voltar a um backup **nunca é feito por cima do banco em uso**: o banco novo nasce ao lado, você confere, e só então troca. O banco antigo é guardado, não apagado.

1. **Prove que o backup serve** (sem criar nada no servidor em uso): `.\db\manutencao\testar_restauracao.ps1` restaura num servidor descartável e registra o resultado (tela Backups do painel).
2. **Restaure para um banco novo**: `.\db\manutencao\restaurar_backup.ps1` (`-Simular` mostra o plano; `-Backup <nome>` escolhe o backup; `-NomeBanco` o nome do banco novo, padrão
   `data_warehouse_restaurado_AAAAMMDD_HHMMSS`). Cria o banco novo no mesmo servidor, roda o `pg_restore`, o `ANALYZE` e confere (erros, tabelas do índice do dump, linhas das tabelas grandes).
   Não mexe no banco em uso, mas gasta espaço do disco do Docker do tamanho do banco e leva de 15 a 40 minutos.
3. **Olhe o banco novo** e confira que é o que você quer (data do backup, tabelas, contagens).
4. **Troque**: `.\db\manutencao\trocar_banco.ps1 -Restaurado <nome do banco novo>` (`-Simular` mostra o plano). Pede que você digite `TROCAR`, para os serviços que usam o banco (painel,
   executor, servidor de consulta por IA, GeoServer), renomeia o banco em uso para `<banco>_anterior_AAAAMMDD_HHMMSS` e o restaurado para o nome do banco em uso (numa transação só: se falhar, nada muda
   de nome), e sobe os serviços de novo. Se o backup foi feito com uma tarefa do painel rodando (o próprio backup, por exemplo), essa tarefa volta como "rodando" no banco restaurado; o executor a marca como falha ao subir. Para desfazer, rode o mesmo script apontando para o banco anterior.
5. **Só depois de dias de uso sem problema**, se quiser o espaço de volta, apague o banco anterior a mão (`DROP DATABASE`); nenhum script apaga banco.

Servidor novo (o computador estragou): suba a stack (`infra/LEIAME_infra.md`) e restaure com `-SemDonos` (os dados voltam, sem donos e permissões) ou, se o backup tem `globals.sql` (os do
`backup_banco.ps1`; os do painel não têm, por não guardarem hashes de senha), com `-AplicarGlobals`. Com `-SemDonos` as permissões precisam ser refeitas (os `GRANT` estão nos arquivos SQL de `db/esquema/` e de cada fonte) e as senhas dos papéis definidas de novo (veja "Depois da estrutura", abaixo).

Depois da estrutura, o que é de operação:

1. senhas dos papéis (`infra/scripts/criar_papel_etl.ps1` e `senha_papel_servico.ps1`; `leitura`, `geoserver` e `consulta_ia` nascem sem senha);
2. dimensões territoriais: `fontes/ibge/municipios/scripts/localidades.py --geometria` (as 27 UFs já vêm da instalação; o pipeline acrescenta os municípios e preenche a geometria) e `fontes/ibge/biomas/scripts/biomas.py` (domínios e regiões naturais e a geometria dos 7 biomas);
3. comentários das colunas: `aplicar_descricoes_colunas.py` e depois `descricoes_colunas.sql`;
4. permissões por coluna do servidor MCP (`servicos/consulta_ia/scripts/gerar_permissoes.py`, veja o LEIAME do servidor);
5. logins dos colegas e seus espaços (`db/manutencao/novo_colega.sql`, seção abaixo).

**Ponte PRODES × município.** A instalação cria a estrutura vazia (`resultados.prodes_municipio` e a view `vetorial.v_prodes_municipio`); o conteúdo é calculado depois de carregar a malha municipal e o PRODES, por `analises/ponte_prodes_municipio/scripts/atualizar_ponte_municipio.ps1` (ver o LEIAME dessa pasta).

## Fontes: registro, configuração e estado

Cada fonte tem um manifesto, `fontes/<órgão>/<fonte>/fonte.yaml`: nome, órgão, grupo, tabelas que alimenta, comando de carga e modo de carga (`completa`, `parametrizada` ou `bloqueada`). Campos opcionais: `verificar: true` (o pipeline tem `--verificar`), `aviso`, `parametros` e `fases: [coletar, carregar]` (o script aceita `--fase`; o Airflow usa as duas como tarefas separadas, com o bruto no meio) e `derivados` (lista de `{nome, script}` com resultados de `analises/` que rodam depois da fonte; hoje só o Airflow os lê, e a validação é de `gerar_registro_fontes.py`). Para a instalação guiada (`Instalar.cmd` e a tela **Instalar** do painel): `estimativa: {minutos: [mín, máx], tamanho_mb: N}` (obrigatória em fonte de carga completa; medida numa carga real, só como ordem de grandeza), `nucleo: true` (o instalador sempre a carrega: hoje municípios e biomas), `depende_de: [ids]` (outras fontes que precisam estar carregadas antes; hoje nenhuma fonte opcional depende de outra, todas se apoiam só no núcleo) e `comando_instalacao` (comando só da instalação, ex.: municípios com a malha). Esses campos ficam só no manifesto: o banco não os guarda, o painel os lê do repositório. O banco guarda o restante em três tabelas do schema `catalogo` e uma view (`db/esquema/fontes.sql`):

| Objeto | O que é |
|---|---|
| `catalogo.fontes_registro` e `catalogo.fontes_registro_tabelas` | espelho dos manifestos; carregado de `db/esquema/fontes_registro_gerado.sql` |
| `catalogo.fontes_config` | o que **quem administra este banco** decidiu por fonte: ativa, na atualização agendada, de quantos em quantos dias |
| `catalogo.v_estado_fontes` | uma linha por fonte: configuração, última carga, última tentativa, linhas vigentes e a situação (`em_dia`, `atrasada`, `falhou`, `sem_agenda`, `desativada`, `nao_instalada`, `bloqueada`...) |

Numa instalação nova todas as fontes nascem **desligadas** (`nao_instalada`): nada é carregado sem pedido. Num banco que já tem dado, a fonte com dado nasce ativa e entra na agenda se o repositório já a agenda.

Depois de criar ou alterar um manifesto:

```powershell
.\infra\scripts\dw.ps1 etl db/manutencao/gerar_registro_fontes.py          # valida os manifestos e gera o SQL
.\infra\scripts\dw.ps1 psql -Arquivo db/esquema/fontes_registro_gerado.sql  # carrega no banco (não altera a configuração existente)
```

O gerador confere se o script de cada fonte existe, se toda pasta de fonte tem manifesto, se as fontes marcadas `agendada: true` são exatamente as que `pipelines/atualizar_fontes.ps1` executa e se cada tabela declarada é criada em algum `.sql` do repositório. `--verificar` só valida e confere se o SQL gerado está em dia.

Consulta rápida do estado:

```sql
SELECT fonte, situacao, linhas_vigentes, ultima_carga_em, dias_desde_ultima_verificacao FROM catalogo.v_estado_fontes ORDER BY grupo, fonte;
```

## Administradores do banco e o painel

O grupo `administradores` (`db/esquema/administracao.sql`, criado na instalação) é quem entra no painel de administração (`servicos/painel`). O painel não tem senha própria: a pessoa entra com o login do banco dela. Crie o login e defina a senha de forma interativa:

```powershell
Get-Content db\manutencao\novo_administrador.sql | docker exec -i dw-postgis psql -U postgres -d data_warehouse -v ON_ERROR_STOP=1 -v nome=admin_dw
docker exec -it dw-postgis psql -U postgres -c "\password admin_dw"
```

Onde o `pg_hba.conf` é restritivo, libere o grupo na rede: `host data_warehouse +administradores samenet scram-sha-256` (e `SELECT pg_reload_conf();`). Depois, `.\infra\scripts\painel.ps1 up`.

O que o administrador pede pelo painel (atualizar fontes, fazer backup) passa pela fila `catalogo.tarefas` (`db/esquema/tarefas.sql`): o grupo só **lê** o catálogo e
só **escreve** chamando `catalogo.solicitar_tarefa()` (que confere o grupo, valida o pedido e grava quem pediu); o contêiner executor, com o papel `etl`, roda e grava o
log em `catalogo.tarefas_log`. O papel `backup` (só leitura de todos os dados, nasce sem senha) faz o `pg_dump` do botão de backup: defina a senha com
`.\infra\scripts\senha_papel_servico.ps1 -Papel backup -Variavel BACKUP_PASSWORD` e, onde o `pg_hba.conf` é restritivo, libere-o
(`host data_warehouse backup samenet scram-sha-256`). Os horários em que o executor pede rotinas sozinho (comparar com a origem, atualizar as fontes agendadas, retenção, backup) ficam em `catalogo.agenda` e os ajustes em
`catalogo.configuracao` (`db/esquema/agenda.sql`): tudo nasce desligado, só `administradores` editam (pelas funções `alterar_agenda` e `alterar_configuracao`) e só o papel `etl`
dispara (`disparar_agenda`). Detalhes em [`servicos/painel/LEIAME_painel.md`](../servicos/painel/LEIAME_painel.md).

**Teste de restauração** (`db/manutencao/testar_restauracao.ps1`, registro em `catalogo.testes_restauracao`, `db/esquema/restauracao.sql`): um backup só vale depois de restaurado. O script restaura o
backup completo mais recente (ou o que você indicar) num servidor PostgreSQL descartável, dentro de um contêiner que nasce e morre só para o teste, e **não toca no banco em uso**. Confere que o
`pg_restore` não deu erro, que todas as tabelas do índice do dump existem e que as tabelas grandes não vieram vazias, e grava o resultado, que o painel mostra na tela Backups. Precisa de
espaço no disco do Docker do tamanho do banco enquanto roda e leva de 15 a 40 minutos; não roda junto com uma atualização das fontes.

## Equipe, espaços de trabalho e resultados registrados

Colegas com login próprio são membros do grupo `equipe`. Cada um tem o seu schema `espaco_<login>`: só a pessoa cria, altera e apaga ali, e os outros membros da equipe leem. As fontes
(`vetorial`, `tabular`, `dim`, `catalogo`, `resultados`) são só de leitura para a equipe. O papel `leitura`, o `geoserver` e a consulta por IA não entram nos espaços (podem ter dado de projeto).
Tabelas criadas sem indicar o schema (QGIS, ArcGIS, psql) caem no espaço da própria pessoa.

```powershell
# administrador: login do colega + espaço dele (a senha provisória é definida depois, de forma interativa; ver o cabeçalho do arquivo)
Get-Content db\manutencao\novo_colega.sql | docker exec -i dw-postgis psql -U postgres -d data_warehouse -v ON_ERROR_STOP=1 -v nome=karine
```

Quem grava um resultado pode **registrá-lo**, guardando a versão do banco e de cada fonte usada:

```sql
-- no seu login; informe as fontes que o resultado usou (opcional, mas é o que faz o aviso de "desatualizado" ser preciso)
SELECT catalogo.registrar_resultado('espaco_karine.desmatamento_ma', ARRAY['vetorial.sicar_imoveis', 'vetorial.prodes_desmatamento'], 'desmatamento por imóvel no MA');

SELECT tabela, situacao, fontes_que_mudaram FROM catalogo.v_resultados;   -- em dia, desatualizado (e por qual fonte) ou tabela removida
```

Só o dono da tabela registra. O registro é um histórico (`catalogo.resultados_registrados`); `v_resultados` mostra o mais recente de cada tabela. Quando uma fonte usada ganha versão nova
depois do registro, o resultado passa a "desatualizado" até ser refeito e registrado de novo.

## Rotinas

```powershell
.\infra\scripts\dw.ps1 backup [etiqueta]                                          # backup conferido (db/manutencao/backup_banco.ps1)
.\infra\scripts\dw.ps1 etl db/manutencao/limpar_versoes_fechadas.py               # retenção em modo relatório (--apagar para valer)
.\infra\scripts\dw.ps1 etl db/manutencao/gerar_diagrama_banco.py                  # regenera o diagrama do esquema
.\infra\scripts\dw.ps1 etl db/manutencao/aplicar_descricoes_colunas.py            # YAML das descrições -> descricoes_colunas.sql
.\infra\scripts\dw.ps1 psql -Arquivo db\diagrama\descricoes_colunas.sql           # aplica os comentários no banco
```

Depois de criar, alterar ou remover tabela, view ou chave estrangeira: descreva toda coluna nova em `diagrama/descricoes_colunas.yaml`, aplique as descrições e regenere o diagrama.
Coluna com dado pessoal entra em `colunas_pessoais` (fica fora do servidor MCP e do GeoServer).
