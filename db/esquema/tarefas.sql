-- Fila de tarefas do painel de administração: o que o administrador pediu (atualizar fontes, fazer backup), quem pediu, como terminou e o log.
--
-- O painel (contêiner exposto, servicos/painel) NÃO executa nada e não guarda senha de serviço: ele só pede, pela função
-- catalogo.solicitar_tarefa(). Quem executa é o contêiner "executor" (sem porta publicada), que pega o pedido na fila, roda o comando que está no
-- manifesto da fonte (catalogo.fontes_registro, carregado só pelo administrador do banco) e grava o log. Nenhum texto livre vira comando.
--
-- Objetos (todos em catalogo):
--   tarefas, tarefas_log     a fila e o log de cada tarefa
--   executor_estado          batimento do executor: o painel avisa quando ele está parado
--   tipos: atualizar_fonte, atualizar_agendadas, backup, verificar_fonte e verificar_fontes (comparar com a origem, só leitura) e retencao (apagar as versões
--          fechadas além do prazo de db/retencao.yaml; com simular, só relata)
--   solicitar_tarefa(...)    única porta de entrada para quem é de `administradores` (valida o pedido e registra quem pediu)
--   cancelar_tarefa(id)      cancela um pedido que ainda não começou
-- (As fontes que o painel pode comparar são as de catalogo.fontes_registro.verificavel, que vem de `verificar: true` no fonte.yaml.)
-- Papel de serviço `backup` (só leitura de tudo, sem superusuário): o executor faz o backup por ele. Nasce SEM SENHA; defina com
--   .\infra\scripts\senha_papel_servico.ps1 -Papel backup -Variavel BACKUP_PASSWORD
--
-- Idempotente. Rodar como postgres (db/instalar.ps1 já faz isso), depois de db/esquema/fontes.sql e db/esquema/administracao.sql.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'backup') THEN
        CREATE ROLE backup LOGIN INHERIT NOCREATEDB NOCREATEROLE CONNECTION LIMIT 6 IN ROLE pg_read_all_data;
    END IF;
END $$;
ALTER ROLE backup SET default_transaction_read_only = on;
ALTER ROLE backup SET statement_timeout = 0;                -- um dump grande pode levar muito tempo
COMMENT ON ROLE backup IS 'Backup feito pelo executor do painel (pg_dump): lê todos os dados, não escreve nada. Sem senha até senha_papel_servico.ps1.';
GRANT CONNECT ON DATABASE data_warehouse TO backup;

CREATE TABLE IF NOT EXISTS catalogo.tarefas (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo           text NOT NULL CHECK (tipo IN ('atualizar_fonte', 'atualizar_agendadas', 'backup', 'verificar_fonte', 'verificar_fontes', 'retencao')),
    fonte          text REFERENCES catalogo.fontes_registro (id) ON DELETE SET NULL,
    simular        boolean NOT NULL DEFAULT false,
    etiqueta       text CHECK (etiqueta ~ '^[A-Za-z0-9-]{1,30}$'),
    solicitada_por text NOT NULL,
    solicitada_em  timestamptz NOT NULL DEFAULT now(),
    iniciada_em    timestamptz,
    finalizada_em  timestamptz,
    status         text NOT NULL DEFAULT 'pendente' CHECK (status IN ('pendente', 'rodando', 'ok', 'falhou', 'cancelada')),
    codigo_saida   integer,
    resumo         text,
    CONSTRAINT tarefas_fonte_ck CHECK ((tipo IN ('atualizar_fonte', 'verificar_fonte')) = (fonte IS NOT NULL))
);
-- tipos de tarefa acrescentados depois (instalações que já têm a tabela): troca as restrições
ALTER TABLE catalogo.tarefas DROP CONSTRAINT IF EXISTS tarefas_tipo_check, DROP CONSTRAINT IF EXISTS tarefas_check, DROP CONSTRAINT IF EXISTS tarefas_fonte_ck;
ALTER TABLE catalogo.tarefas ADD CONSTRAINT tarefas_tipo_check CHECK (tipo IN ('atualizar_fonte', 'atualizar_agendadas', 'backup', 'verificar_fonte', 'verificar_fontes', 'retencao')),
    ADD CONSTRAINT tarefas_fonte_ck CHECK ((tipo IN ('atualizar_fonte', 'verificar_fonte')) = (fonte IS NOT NULL));
CREATE INDEX IF NOT EXISTS idx_tarefas_status ON catalogo.tarefas (status, id);

CREATE TABLE IF NOT EXISTS catalogo.tarefas_log (
    tarefa  bigint NOT NULL REFERENCES catalogo.tarefas (id) ON DELETE CASCADE,
    seq     integer NOT NULL,
    em      timestamptz NOT NULL DEFAULT now(),
    linha   text NOT NULL,
    PRIMARY KEY (tarefa, seq)
);

CREATE TABLE IF NOT EXISTS catalogo.executor_estado (
    id        integer PRIMARY KEY CHECK (id = 1),
    visto_em  timestamptz NOT NULL,
    iniciado_em timestamptz NOT NULL
);

-- Pedido do administrador. SECURITY DEFINER: o painel só tem permissão de executar esta função, não de escrever nas tabelas.
CREATE OR REPLACE FUNCTION catalogo.solicitar_tarefa(p_tipo text, p_fonte text DEFAULT NULL, p_simular boolean DEFAULT false,
                                                    p_etiqueta text DEFAULT NULL, p_ativar boolean DEFAULT false)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = catalogo, pg_catalog AS $$
DECLARE
    quem text := session_user;
    r catalogo.fontes_registro%ROWTYPE;
    nova bigint;
BEGIN
    IF NOT pg_has_role(quem, 'administradores', 'MEMBER') THEN
        RAISE EXCEPTION 'só administradores do banco podem pedir tarefas';
    END IF;
    IF p_tipo NOT IN ('atualizar_fonte', 'atualizar_agendadas', 'backup', 'verificar_fonte', 'verificar_fontes', 'retencao') THEN
        RAISE EXCEPTION 'tipo de tarefa desconhecido: %', p_tipo;
    END IF;
    IF p_tipo = 'atualizar_fonte' THEN
        SELECT * INTO r FROM catalogo.fontes_registro WHERE id = p_fonte;
        IF NOT FOUND THEN RAISE EXCEPTION 'fonte inexistente: %', p_fonte; END IF;
        IF r.modo_de_carga <> 'completa' THEN
            RAISE EXCEPTION 'a fonte % tem modo de carga "%": o painel só roda fontes de carga completa', p_fonte, r.modo_de_carga;
        END IF;
        IF NOT p_ativar AND NOT COALESCE((SELECT ativa FROM catalogo.fontes_config WHERE fonte = p_fonte), false) THEN
            RAISE EXCEPTION 'a fonte % não está ativa neste banco: peça com p_ativar para carregá-la pela primeira vez', p_fonte;
        END IF;
    ELSIF p_tipo = 'verificar_fonte' THEN
        SELECT * INTO r FROM catalogo.fontes_registro WHERE id = p_fonte;
        IF NOT FOUND THEN RAISE EXCEPTION 'fonte inexistente: %', p_fonte; END IF;
        IF NOT r.verificavel THEN
            RAISE EXCEPTION 'a fonte % não tem comparação leve com a origem (o pipeline não tem --verificar); use "só simular"', p_fonte;
        END IF;
        IF NOT COALESCE((SELECT ativa FROM catalogo.fontes_config WHERE fonte = p_fonte), false) THEN
            RAISE EXCEPTION 'a fonte % não está ativa neste banco: não há o que comparar', p_fonte;
        END IF;
        p_simular := false;
    ELSE
        p_fonte := NULL;
    END IF;
    IF p_tipo = 'backup' AND p_simular THEN RAISE EXCEPTION 'backup não tem simulação'; END IF;
    IF p_tipo = 'verificar_fontes' THEN p_simular := false; END IF;
    IF p_tipo <> 'backup' THEN p_etiqueta := NULL; END IF;
    IF EXISTS (SELECT 1 FROM catalogo.tarefas WHERE status IN ('pendente', 'rodando') AND tipo = p_tipo
                AND fonte IS NOT DISTINCT FROM p_fonte AND simular = p_simular) THEN
        RAISE EXCEPTION 'já existe um pedido igual na fila ou em andamento';
    END IF;
    INSERT INTO catalogo.tarefas (tipo, fonte, simular, etiqueta, solicitada_por) VALUES (p_tipo, p_fonte, p_simular, p_etiqueta, quem)
    RETURNING id INTO nova;
    IF p_tipo = 'atualizar_fonte' AND p_ativar AND NOT p_simular THEN
        INSERT INTO catalogo.fontes_config (fonte, ativa, alterada_por) VALUES (p_fonte, true, quem)
        ON CONFLICT (fonte) DO UPDATE SET ativa = true, alterada_em = now(), alterada_por = quem WHERE NOT catalogo.fontes_config.ativa;
    END IF;
    RETURN nova;
END $$;

CREATE OR REPLACE FUNCTION catalogo.cancelar_tarefa(p_id bigint) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = catalogo, pg_catalog AS $$
DECLARE n integer;
BEGIN
    IF NOT pg_has_role(session_user, 'administradores', 'MEMBER') THEN
        RAISE EXCEPTION 'só administradores do banco podem cancelar tarefas';
    END IF;
    UPDATE catalogo.tarefas SET status = 'cancelada', finalizada_em = now(), resumo = 'cancelada por ' || session_user
     WHERE id = p_id AND status = 'pendente';
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n = 1;
END $$;

REVOKE ALL ON FUNCTION catalogo.solicitar_tarefa(text, text, boolean, text, boolean), catalogo.cancelar_tarefa(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalogo.solicitar_tarefa(text, text, boolean, text, boolean), catalogo.cancelar_tarefa(bigint) TO administradores;

-- administradores: leem a fila, o log e o batimento do executor
GRANT SELECT ON catalogo.tarefas, catalogo.tarefas_log, catalogo.executor_estado TO administradores;

-- executor (conecta como etl): pega pedidos, atualiza o andamento, grava o log e o batimento. Não cria nem apaga tarefas.
GRANT SELECT ON catalogo.tarefas, catalogo.tarefas_log, catalogo.executor_estado, catalogo.fontes_registro, catalogo.fontes_registro_tabelas, catalogo.fontes_config TO etl;
GRANT UPDATE (status, iniciada_em, finalizada_em, codigo_saida, resumo) ON catalogo.tarefas TO etl;
GRANT INSERT ON catalogo.tarefas_log TO etl;
GRANT INSERT, UPDATE ON catalogo.executor_estado TO etl;
