-- Cria o login de UM administrador do banco (entra no painel de administração, servicos/painel). Rodar como postgres:
--   Get-Content db\manutencao\novo_administrador.sql | docker exec -i dw-postgis psql -U postgres -d data_warehouse -v ON_ERROR_STOP=1 -v nome=admin_dw
-- Pré-requisito: db/esquema/administracao.sql já aplicado (o instalador faz isso).
--
-- O papel nasce SEM SENHA e por isso não consegue entrar. Defina a senha de forma interativa, sem passar por arquivo nem por chat:
--   docker exec -it dw-postgis psql -U postgres -c "\password admin_dw"
-- Troque a senha quando quiser com o mesmo comando. Para o painel aceitar o login, o banco precisa liberar o papel na rede (pg_hba.conf):
--   host  data_warehouse  +administradores  samenet  scram-sha-256     (depois: SELECT pg_reload_conf();)
-- A instalação nova do contêiner padrão já aceita conexões da rede do compose; essa linha só é necessária onde existe um pg_hba restritivo.

CREATE ROLE :"nome" LOGIN IN ROLE administradores CONNECTION LIMIT 5;
ALTER ROLE :"nome" SET statement_timeout = '60s';
ALTER ROLE :"nome" SET idle_in_transaction_session_timeout = '60s';
-- Não há `default_transaction_read_only` aqui: o painel pede tarefas pela função catalogo.solicitar_tarefa(), que grava na fila.
-- A proteção é de privilégio: o grupo só tem SELECT no catálogo e EXECUTE nessa função (db/esquema/tarefas.sql); não escreve em nenhuma outra tabela.

SELECT r.rolname, r.rolcanlogin, r.rolconnlimit, r.rolconfig, pg_has_role(r.rolname, 'administradores', 'MEMBER') AS administrador,
       a.rolpassword IS NOT NULL AS tem_senha
FROM pg_roles r JOIN pg_authid a USING (oid) WHERE r.rolname = :'nome';
