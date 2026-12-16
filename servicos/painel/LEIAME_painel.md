# Painel de administração do banco

Interface web para quem administra o banco **sem programar**: ver o estado de cada fonte de dados, os backups e o espaço usado, **atualizar fontes
e fazer backup** com um clique (cada ação pede confirmação e fica registrada com o nome de quem pediu) e **agendar** essas rotinas (dias, hora, de quantas em quantas semanas),
ajustando quantos backups guardar. Quais fontes ficam no banco muda na página de cada fonte.

## Quem entra

O painel **não tem senha própria**. A pessoa entra com o login do banco de dados dela, e só passa se esse login for membro do grupo `administradores`.
O que cada pessoa pode fazer é o que o banco permite a ela. Não existe usuário nem senha padrão.

- O grupo é criado na instalação (`db/esquema/administracao.sql`).
- O login de cada administrador é criado com `db/manutencao/novo_administrador.sql`; a senha é definida de forma interativa (comandos no cabeçalho do arquivo).
- A senha digitada fica só na memória do servidor, durante a sessão (60 minutos sem uso); nunca vai para o cookie. Reiniciar o painel encerra as sessões.
- 5 falhas de login seguidas travam novas tentativas por 5 minutos.

## Subir

```powershell
.\infra\scripts\painel.ps1 up        # na primeira vez constrói a imagem; depois abra http://127.0.0.1:8088
.\infra\scripts\painel.ps1 restart   # depois de mudar o código (o repositório é montado, não copiado)
.\infra\scripts\painel.ps1 logs
.\infra\scripts\painel.ps1 down
```

O comando sobe dois contêineres: o **painel** (a página) e o **executor** (quem roda as tarefas; veja "Ações").
O painel escuta **só em `127.0.0.1`** desta máquina. Abri-lo para outras máquinas (Tailscale, proxy reverso) é decisão de quem instala e não vem pronto;
nesse caso use HTTPS, porque o login trafega pelo formulário. A pasta de backups (só para listar) vem de `$DW_BackupLocal` em `infra\dw.local.ps1`
(modelo: `dw.local.ps1.exemplo`) ou da variável `DW_BACKUP_DIR`.

## Telas

| Tela | O que mostra |
|---|---|
| Instalar | a primeira tela depois de uma instalação nova: as fontes que dá para carregar, por tema, cada uma com o tempo e o espaço estimados; você marca (ou escolhe um tema inteiro), confere o plano e o total e o executor carrega uma por vez, mostrando o andamento. Quem já está instalada aparece marcada. Volta a servir sempre que quiser acrescentar uma fonte |
| Fontes | uma linha por fonte, agrupadas por tema: situação (em dia, atrasada, falhou, sem agenda, desativada, não instalada, bloqueada), agenda, linhas vigentes, última carga e última tentativa; filtro por situação |
| Detalhe da fonte | o que é, de onde vem, tabelas, comando, modo de carga, configuração desta instalação, últimas tentativas e últimas versões; se a última tentativa falhou, o erro aparece no topo |
| Backups | os backups da pasta (data, tipo, completo ou parcial, tamanho, duração, resultado do último teste de restauração) e o espaço livre do disco. Lê só o `MANIFESTO.txt`; nunca o `globals.sql` |
| Espaço | tamanho do banco, por schema e as maiores tabelas |
| Sistema | versão do código (ramo e commit), do PostgreSQL e do PostGIS, migrações do esquema aplicadas e pendentes e o último teste de restauração que deu certo. Só leitura: atualizar roda no computador (`infra/scripts/atualizar_sistema.ps1`) |
| Ações | atualizar as fontes agendadas (todas de uma vez, ou só simular), comparar as fontes com a origem, retenção das versões antigas (relatório ou apagar) e fazer backup agora (com etiqueta opcional); atualizar ou comparar **uma** fonte fica nos botões da página dela |
| Tarefas | tudo o que foi pedido pelo painel ou pela agenda: quem pediu, quando, situação e o log (atualiza sozinho enquanto roda) |
| Agenda | as rotinas que o executor pede sozinho: comparar com a origem, atualizar as fontes agendadas, retenção das versões antigas e backup. Cada uma tem dias da semana, hora, "a cada N semanas", janela de recuperação e liga/desliga; mostra a próxima execução e como foi a última |
| Configuração | fuso dos horários da agenda, quantos backups sem etiqueta guardar e quando pular um backup agendado por já haver um recente |

As situações vêm de `catalogo.v_estado_fontes` (ver `db/LEIAME_db.md`): o painel mostra o que o banco já registrou e não consulta as fontes na origem.

## Ações: como funcionam

O painel **não executa nada**. Ele chama a função `catalogo.solicitar_tarefa()` do banco, que confere se quem pede é administrador, valida o pedido e o coloca na fila
(`catalogo.tarefas`). O **executor** (contêiner sem porta publicada, `scripts/executor.py`) pega o pedido, roda e grava o log (`catalogo.tarefas_log`):

- **atualizar fonte / fontes agendadas**: o comando que está no manifesto da fonte (`fonte.yaml`), pelo mesmo lançador dos pipelines; só fontes de carga completa
  (as que pedem parâmetros ou estão bloqueadas ficam no terminal). Fonte ainda não instalada: a página dela oferece "Carregar esta fonte", que a **ativa** e carrega.
  Uma tentativa que falha fica em `catalogo.tentativas_fonte` com a origem `painel`; ao fim de uma atualização que gravou algo, fecha uma versão do banco.
  A trava é a mesma da atualização agendada do Windows (`infra/logs/atualizar_fontes.lock`): as duas nunca rodam juntas.
- **backup**: `pg_dump` completo (formato diretório, paralelo) pela rede, com o papel `backup` (só leitura), na mesma estrutura de pastas do
  `db/manutencao/backup_banco.ps1`. O `globals.sql` sai **sem as senhas dos papéis** (esse papel não é superusuário): numa restauração os logins voltam sem senha.
  Para ter as senhas no backup, use o `backup_banco.ps1`. Depois de um backup bem-sucedido, o executor apaga os backups **sem etiqueta** além dos `backups_manter` mais novos
  (Configuração); backup com etiqueta, pasta `.parcial` e pasta que não é de backup completo nunca são tocados. Um backup **agendado** é pulado se já houver outro completo com menos
  de `backup_pular_se_recente_horas` (o do botão nunca é pulado). A cópia externa do backup (outro disco, rede ou nuvem, a escolha de quem cuida do banco) continua sendo do `backup_banco.ps1 -CopiarExterno`, que roda no computador e enxerga as pastas dele; o contêiner do executor não.
- **retenção das versões antigas**: roda `db/manutencao/limpar_versoes_fechadas.py` (prazos em `db/retencao.yaml`). Pedida com "só relatar", não apaga nada; sem isso, **apaga de vez**
  as versões fechadas além do prazo (com a trava de volume por tabela do próprio script). Usa a mesma trava das atualizações.
- **comparar com a origem** (só leitura): roda o `--verificar` do pipeline, que consulta a origem (edição, data ou contagem de registros) e mostra ao lado do que o banco
  tem, **sem baixar a carga nem gravar**. Vale para as fontes com `verificar: true` no `fonte.yaml` (as que têm `--verificar`); para as demais, a página da fonte
  indica "Só simular". O resultado é o log do próprio pipeline (cada fonte diz o que compara: edição, ano, impressão dos atributos ou total de registros); se a origem
  estiver fora do ar, só aquela fonte falha. Não registra falha em `catalogo.tentativas_fonte` (uma comparação não é uma carga).
- **simulação**: roda o pipeline com `--simular` (lê a fonte, mostra o que mudaria, não grava nada).
- **fila**: um pedido por vez; um pedido igual ao que já está na fila ou rodando é recusado. Pedido ainda não iniciado pode ser cancelado.
- **sem texto livre**: nada digitado vira comando. A etiqueta do backup aceita só letras, números e hífen.
- o executor avisa que está vivo (`catalogo.executor_estado`); se parar, o painel mostra o aviso e os pedidos esperam.

O papel `backup` precisa de senha antes do primeiro backup: `.\infra\scripts\senha_papel_servico.ps1 -Papel backup -Variavel BACKUP_PASSWORD`
(grava no `infra\.env`, sem mostrar), e uma linha no `pg_hba.conf` se ele for restritivo (`host data_warehouse backup samenet scram-sha-256`).
Sem isso, só o backup falha; a atualização de fontes funciona (usa o papel `etl` dos pipelines).

## Agenda: como funciona

A agenda é a tabela `catalogo.agenda`: uma linha por rotina (comparar com a origem, atualizar as fontes agendadas, retenção, backup), com dias da semana, hora, "a cada N semanas"
(contadas desde a semana de referência da própria rotina), janela de recuperação e liga/desliga. As rotinas são fixas: o painel não cria rotina nova nem escreve comando.

- o executor olha a agenda a cada ~20 s (`catalogo.disparar_agenda()`) e **põe o pedido na mesma fila** dos botões (`solicitada_por = 'agenda (<rotina>)'`): mesma trava, mesmo log,
  mesma tela de Tarefas. A agenda não executa nada por conta própria;
- **recuperação**: se o computador ou o executor estava parado no horário, o pedido é feito assim que ele volta, desde que dentro da janela da rotina (padrão 24 h). Passada a janela,
  fica anotado "perdida" e espera a próxima. Se já havia um pedido igual na fila, anota "pulada". A tela mostra a anotação da última execução;
- **ligar ou editar vale a partir de agora**: horários que já passaram não disparam;
- tudo nasce **desligado** (coleta só sob demanda); o administrador liga o que quiser;
- os horários são lidos no fuso de `catalogo.configuracao` (`fuso`, padrão `America/Sao_Paulo`);
- só `administradores` alteram a agenda e a configuração, pelas funções `catalogo.alterar_agenda()` e `catalogo.alterar_configuracao()` (o banco valida cada valor);
  quem dispara é só o papel `etl`, pela função `catalogo.disparar_agenda()`;
- o painel avisa quando o executor está parado: **com ele parado a agenda não dispara**.

A **ponte PRODES × município** acompanha o PRODES: depois de uma atualização do PRODES que terminou bem (pelo botão ou pela agenda), o executor roda
`analises/ponte_prodes_municipio/scripts/atualizar_ponte_municipio.py` (só acrescenta os pares dos polígonos novos e registra o resultado). Ainda **não** está na agenda a cópia externa do backup,
que depende de pastas do computador. Enquanto isso, as tarefas agendadas do Windows seguem fazendo a atualização completa, e a agenda interna pode rodar em
paralelo (veja "Convivência com o Windows").

## Convivência com o Windows

As tarefas agendadas do Windows (`pipelines/atualizar_fontes.ps1`, `db/manutencao/backup_banco.ps1`) continuam valendo e não foram alteradas. A atualização do painel e a do Windows usam a mesma
trava, então nunca rodam juntas (a que chegar depois avisa e não roda). Para testar a agenda interna sem duplicar trabalho, ligue só as rotinas que não duplicam: comparar com a origem (só
leitura) e backup (que pula se o do Windows acabou de rodar). Deixe a atualização e a retenção reais no Windows até a agenda interna provar um ciclo e a cópia externa (se você usa uma) ter como rodar.

## Segurança em camadas

- contêiner sem privilégios: usuário não root, sistema de arquivos só de leitura, sem capacidades Linux, `no-new-privileges`;
- o repositório e a pasta de backups são montados **somente leitura**;
- o painel (exposto) não guarda senha de serviço: quem tem a senha do `etl` e a do `backup` é o executor, que não tem porta publicada;
- o login do administrador só lê o catálogo e só escreve pedindo tarefa pela função do banco (sem escrita direta em tabela nenhuma);
- pedidos (POST) exigem um token de sessão (CSRF);
- cabeçalhos: política de conteúdo restrita (sem script nem estilo de fora), sem cache, sem `Referer`, sem moldura;
- erros de login não dizem se a conta existe ou se falta o papel (o motivo vai só para o log do contêiner).

## Arquivos

| Caminho | O que é |
|---|---|
| `scripts/servidor.py` | rotas, sessões e login |
| `scripts/dados.py` | leituras do banco e do disco; pedido e cancelamento de tarefas |
| `scripts/instalacao.py` | tela Instalar: lê os `fonte.yaml` (estimativa, núcleo, dependências) e monta o plano na ordem de pedir |
| `scripts/executor.py`, `scripts/backup.py` | o executor (fila de tarefas) e o backup |
| `templates/`, `static/` | páginas e estilo |
| `config.yaml` | porta, tempo de sessão, limite de tentativas, pasta de backups |
| `docker/` | imagens: `Dockerfile` (painel) e `Dockerfile.executor` (Python dos pipelines + cliente PostgreSQL 18) |
| `../../db/esquema/tarefas.sql` | fila, log, funções de pedido e o papel `backup` |
| `../../db/esquema/agenda.sql` | agenda, configuração e as funções que as alteram e disparam |
| `../../db/esquema/migracoes.sql`, `../../db/migracoes/`, `../../db/manutencao/migrar_esquema.ps1`, `../../infra/scripts/atualizar_sistema.ps1` | controle e script das migrações do esquema e a atualização do sistema |
| `../../db/esquema/restauracao.sql`, `../../db/manutencao/testar_restauracao.ps1` | registro e script do teste de restauração (a tela Backups mostra o último teste de cada backup) |
| `../../infra/docker-compose.painel.yml`, `../../infra/scripts/painel.ps1` | serviço e atalho para subir |
