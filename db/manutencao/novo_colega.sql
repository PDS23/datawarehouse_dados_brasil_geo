-- Cria o login de UM colega e o espaço de trabalho dele (espaco_<login>). Rodar como administrador do banco:
--   Get-Content db\manutencao\novo_colega.sql | docker exec -i dw-postgis psql -U postgres -d data_warehouse -v ON_ERROR_STOP=1 -v nome=karine
-- Pré-requisito: db/esquema/00_base.sql e db/esquema/espacos.sql já aplicados (o instalador faz isso).
--
-- O papel nasce SEM SENHA e por isso não consegue entrar. O administrador define a senha provisória de forma interativa, sem passar por arquivo nem por chat:
--   docker exec -it dw-postgis psql -U postgres -c "\password karine"
-- A pessoa troca a própria senha depois do primeiro acesso (\password no psql, ou ALTER ROLE <nome> PASSWORD '...' no gerenciador do QGIS).
--
-- Limites por papel (ajustáveis): evitam que uma consulta esquecida segure o banco e que transações abertas travem a manutenção.

CREATE ROLE :"nome" LOGIN IN ROLE equipe CONNECTION LIMIT 10;
ALTER ROLE :"nome" SET statement_timeout = '30min';
ALTER ROLE :"nome" SET idle_in_transaction_session_timeout = '15min';
-- Teto de arquivos temporários por SESSÃO (cruzamentos enormes, ST_Intersection/ST_Union sobre milhões de polígonos): estourou, a consulta falha com erro claro
-- em vez de encher o disco de todos. Não limita o tamanho das tabelas que a pessoa grava no próprio espaço.
ALTER ROLE :"nome" SET temp_file_limit = '50GB';

-- Cria o schema espaco_<login> (a pessoa é dona; a equipe lê) e o coloca no search_path dela.
SELECT catalogo.criar_espaco(:'nome') AS espaco;

-- pg_authid (não pg_roles: lá a senha aparece sempre mascarada); só o superusuário lê.
SELECT r.rolname, r.rolcanlogin, r.rolconnlimit, r.rolconfig, a.rolpassword IS NOT NULL AS tem_senha
FROM pg_roles r JOIN pg_authid a USING (oid) WHERE r.rolname = :'nome';
