-- Agenda interna e configuração do painel de administração (fase 4).
--
-- A agenda diz QUANDO o executor do painel pede cada rotina (atualizar as fontes agendadas, comparar com a origem, backup, retenção). O executor olha
-- a agenda a cada ~20 s (catalogo.disparar_agenda) e põe o pedido na MESMA fila dos botões do painel (catalogo.tarefas, solicitada_por = 'agenda (<id>)'):
-- mesma trava, mesmo log, mesma tela de Tarefas. As rotinas são fixas (uma linha cada); o administrador muda dias, hora, intervalo e liga/desliga.
-- Nenhum texto livre vira comando.
--
-- Recuperação: se o computador ou o executor estava parado na hora marcada, o pedido é feito assim que ele volta, desde que não tenha passado a janela
-- `recuperar_horas` da rotina. Passada a janela, a execução é dada como perdida (fica anotado em ultima_nota) e espera a próxima.
-- Uma rotina nova, ligada ou editada só vale a partir de agora: horários que já passaram não disparam.
--
-- Tudo nasce DESLIGADO (coleta só sob demanda). O administrador liga o que quiser em Agenda, no painel.
--
-- Objetos (catalogo):
--   configuracao                    chaves editáveis do painel (fuso da agenda, quantos backups guardar, pular backup recente)
--   agenda                          uma linha por rotina agendável
--   v_agenda                        a agenda com a próxima execução calculada
--   agenda_ocorrencias(a, de, ate)  os horários de uma rotina num intervalo
--   disparar_agenda()               pede ao executor o que venceu (só o papel etl executa)
--   alterar_agenda(...)             edita uma rotina (só `administradores`)
--   alterar_configuracao(...)       edita uma chave (só `administradores`, com validação por chave)
--
-- Idempotente. Rodar como postgres, depois de db/esquema/tarefas.sql (db/instalar.ps1 já faz isso).

CREATE TABLE IF NOT EXISTS catalogo.configuracao (
    chave        text PRIMARY KEY,
    valor        text NOT NULL,
    descricao    text NOT NULL,
    alterada_em  timestamptz NOT NULL DEFAULT now(),
    alterada_por text
);
INSERT INTO catalogo.configuracao (chave, valor, descricao) VALUES
    ('fuso', 'America/Sao_Paulo', 'Fuso horário em que os horários da agenda são lidos (nome IANA, ex.: America/Sao_Paulo).'),
    ('backups_manter', '4', 'Quantos backups SEM etiqueta guardar na pasta de backups; depois de cada backup bem-sucedido os mais antigos são apagados. 0 = não apagar nada. Backups com etiqueta nunca são apagados.'),
    ('backup_pular_se_recente_horas', '6', 'Um backup AGENDADO é pulado se já existir outro completo com menos de tantas horas (evita dois backups seguidos). 0 = nunca pula. Backup pedido por botão nunca é pulado.')
ON CONFLICT (chave) DO NOTHING;

CREATE OR REPLACE FUNCTION catalogo.configuracao_valor(p_chave text) RETURNS text LANGUAGE sql STABLE AS
$$ SELECT valor FROM catalogo.configuracao WHERE chave = p_chave $$;

CREATE TABLE IF NOT EXISTS catalogo.agenda (
    id               text PRIMARY KEY CHECK (id ~ '^[a-z_]{1,40}$'),
    nome             text NOT NULL,
    descricao        text NOT NULL,
    tipo             text NOT NULL CHECK (tipo IN ('atualizar_agendadas', 'verificar_fontes', 'backup', 'retencao')),
    simular          boolean NOT NULL DEFAULT false,
    ativo            boolean NOT NULL DEFAULT false,
    dias_semana      smallint[] NOT NULL DEFAULT '{7}' CHECK (cardinality(dias_semana) BETWEEN 1 AND 7 AND dias_semana <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[]),
    hora             time(0) NOT NULL DEFAULT '03:00',
    a_cada_semanas   smallint NOT NULL DEFAULT 1 CHECK (a_cada_semanas BETWEEN 1 AND 12),
    ancora           date NOT NULL DEFAULT '2026-10-25',
    recuperar_horas  smallint NOT NULL DEFAULT 24 CHECK (recuperar_horas BETWEEN 0 AND 168),
    ultima_disparada timestamptz,
    ultima_tarefa    bigint REFERENCES catalogo.tarefas (id) ON DELETE SET NULL,
    ultima_nota      text,
    alterada_em      timestamptz NOT NULL DEFAULT now(),
    alterada_por     text
);
COMMENT ON TABLE catalogo.agenda IS 'Rotinas que o executor do painel pede sozinho, nos horários daqui (fase 4). Dias: 1 = segunda ... 7 = domingo. A semana de referência é a de `ancora`.';

INSERT INTO catalogo.agenda (id, nome, descricao, tipo, simular, dias_semana, hora, a_cada_semanas, ancora, recuperar_horas) VALUES
    ('comparar_fontes', 'Comparar as fontes com a origem',
     'Só leitura: pergunta a cada fonte qual é a versão que ela publica hoje e mostra ao lado da do banco. Nada é baixado nem gravado. Vale rodar um pouco antes da atualização.',
     'verificar_fontes', false, '{7}', '00:00', 2, '2026-10-25', 24),
    ('atualizar_fontes', 'Atualizar as fontes agendadas',
     'Roda, uma por vez, as fontes ativas e marcadas para a agenda. Só baixa o que mudou na origem; nada é apagado (as versões antigas ficam fechadas).',
     'atualizar_agendadas', false, '{7}', '00:10', 2, '2026-10-25', 24),
    ('retencao', 'Apagar versões antigas (retenção)',
     'Apaga definitivamente as versões fechadas além do prazo de db/retencao.yaml (com a trava de volume por tabela). Rode depois da atualização.',
     'retencao', false, '{7}', '02:00', 2, '2026-10-25', 24),
    ('backup', 'Backup do banco',
     'Dump completo na pasta de backups. Pulado se já houver backup recente (ver configuração). Guarda só os últimos backups sem etiqueta (ver configuração).',
     'backup', false, '{7}', '03:00', 1, '2026-10-25', 24)
ON CONFLICT (id) DO NOTHING;

-- Os horários de uma rotina entre p_de e p_ate: dias da semana escolhidos, só nas semanas "de turno" (a cada N semanas contadas desde a semana da âncora).
CREATE OR REPLACE FUNCTION catalogo.agenda_ocorrencias(a catalogo.agenda, p_de timestamptz, p_ate timestamptz) RETURNS SETOF timestamptz
LANGUAGE sql STABLE AS $$
    SELECT s FROM (
        SELECT ((d::date + a.hora) AT TIME ZONE catalogo.configuracao_valor('fuso')) AS s
          FROM generate_series(((p_de AT TIME ZONE catalogo.configuracao_valor('fuso'))::date - 1)::timestamp,
                               ((p_ate AT TIME ZONE catalogo.configuracao_valor('fuso'))::date + 1)::timestamp, interval '1 day') AS d
         WHERE extract(isodow FROM d)::smallint = ANY (a.dias_semana)
           AND mod(floor((d::date - date_trunc('week', a.ancora)::date) / 7.0)::integer, a.a_cada_semanas::integer) = 0
    ) x WHERE s BETWEEN p_de AND p_ate ORDER BY s
$$;

CREATE OR REPLACE VIEW catalogo.v_agenda AS
SELECT a.*,
       (SELECT min(o) FROM catalogo.agenda_ocorrencias(a, now(), now() + interval '100 days') o) AS proxima,
       t.status AS ultima_tarefa_status
  FROM catalogo.agenda a LEFT JOIN catalogo.tarefas t ON t.id = a.ultima_tarefa;

-- Pede ao executor o que venceu. Chamada pelo executor (papel etl, que não escreve em tarefas): SECURITY DEFINER, só executa a rotina da tabela.
CREATE OR REPLACE FUNCTION catalogo.disparar_agenda() RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = catalogo, pg_catalog AS $$
DECLARE
    a catalogo.agenda;
    slot timestamptz;
    nova bigint;
    n integer := 0;
BEGIN
    FOR a IN SELECT * FROM catalogo.agenda WHERE ativo ORDER BY id FOR UPDATE LOOP
        SELECT max(o) INTO slot FROM catalogo.agenda_ocorrencias(a, now() - make_interval(days => a.a_cada_semanas * 7 + 8), now()) o;
        IF slot IS NULL OR slot <= COALESCE(a.ultima_disparada, '-infinity') THEN CONTINUE; END IF;
        IF now() - slot > make_interval(hours => a.recuperar_horas) THEN
            UPDATE catalogo.agenda SET ultima_disparada = slot, ultima_tarefa = NULL,
                   ultima_nota = format('perdida: o horário de %s passou e a janela de recuperação (%s h) também',
                                        to_char(slot AT TIME ZONE catalogo.configuracao_valor('fuso'), 'DD/MM HH24:MI'), a.recuperar_horas)
             WHERE id = a.id;
            CONTINUE;
        END IF;
        IF EXISTS (SELECT 1 FROM catalogo.tarefas WHERE status IN ('pendente', 'rodando') AND tipo = a.tipo AND simular = a.simular AND fonte IS NULL) THEN
            UPDATE catalogo.agenda SET ultima_disparada = slot, ultima_tarefa = NULL,
                   ultima_nota = format('pulada: já havia pedido igual na fila no horário de %s', to_char(slot AT TIME ZONE catalogo.configuracao_valor('fuso'), 'DD/MM HH24:MI'))
             WHERE id = a.id;
            CONTINUE;
        END IF;
        INSERT INTO catalogo.tarefas (tipo, simular, solicitada_por) VALUES (a.tipo, a.simular, 'agenda (' || a.id || ')') RETURNING id INTO nova;
        UPDATE catalogo.agenda SET ultima_disparada = slot, ultima_tarefa = nova,
               ultima_nota = CASE WHEN now() - slot > interval '10 minutes'
                                  THEN format('recuperada: era para %s', to_char(slot AT TIME ZONE catalogo.configuracao_valor('fuso'), 'DD/MM HH24:MI'))
                                  ELSE 'pedida no horário' END
         WHERE id = a.id;
        n := n + 1;
    END LOOP;
    RETURN n;
END $$;

CREATE OR REPLACE FUNCTION catalogo.alterar_agenda(p_id text, p_ativo boolean, p_dias smallint[], p_hora time, p_a_cada_semanas integer, p_recuperar_horas integer)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = catalogo, pg_catalog AS $$
DECLARE
    a catalogo.agenda;
    mudou_horario boolean;
BEGIN
    IF NOT pg_has_role(session_user, 'administradores', 'MEMBER') THEN
        RAISE EXCEPTION 'só administradores do banco podem alterar a agenda';
    END IF;
    SELECT * INTO a FROM catalogo.agenda WHERE id = p_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'rotina inexistente: %', p_id; END IF;
    IF p_dias IS NULL OR cardinality(p_dias) NOT BETWEEN 1 AND 7 OR NOT (p_dias <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[]) THEN
        RAISE EXCEPTION 'escolha de um a sete dias da semana (1 = segunda ... 7 = domingo)';
    END IF;
    IF p_a_cada_semanas NOT BETWEEN 1 AND 12 THEN RAISE EXCEPTION 'o intervalo vai de 1 a 12 semanas'; END IF;
    IF p_recuperar_horas NOT BETWEEN 0 AND 168 THEN RAISE EXCEPTION 'a janela de recuperação vai de 0 a 168 horas'; END IF;
    SELECT ARRAY(SELECT DISTINCT x FROM unnest(p_dias) x ORDER BY x) INTO p_dias;
    mudou_horario := (p_ativo AND NOT a.ativo) OR p_dias IS DISTINCT FROM a.dias_semana OR p_hora::time(0) <> a.hora OR p_a_cada_semanas <> a.a_cada_semanas;
    UPDATE catalogo.agenda
       SET ativo = p_ativo, dias_semana = p_dias, hora = p_hora::time(0), a_cada_semanas = p_a_cada_semanas, recuperar_horas = p_recuperar_horas,
           ultima_disparada = CASE WHEN mudou_horario THEN now() ELSE ultima_disparada END,   -- horários que já passaram não disparam
           ultima_nota = CASE WHEN mudou_horario THEN NULL ELSE ultima_nota END,
           alterada_em = now(), alterada_por = session_user
     WHERE id = p_id;
END $$;

CREATE OR REPLACE FUNCTION catalogo.alterar_configuracao(p_chave text, p_valor text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = catalogo, pg_catalog AS $$
BEGIN
    IF NOT pg_has_role(session_user, 'administradores', 'MEMBER') THEN
        RAISE EXCEPTION 'só administradores do banco podem alterar a configuração';
    END IF;
    p_valor := btrim(p_valor);
    IF NOT EXISTS (SELECT 1 FROM catalogo.configuracao WHERE chave = p_chave) THEN RAISE EXCEPTION 'configuração inexistente: %', p_chave; END IF;
    IF p_chave = 'fuso' THEN
        IF NOT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = p_valor) THEN RAISE EXCEPTION 'fuso horário desconhecido: % (use o nome IANA, ex.: America/Sao_Paulo)', p_valor; END IF;
    ELSIF p_chave = 'backups_manter' THEN
        IF p_valor !~ '^\d{1,2}$' OR p_valor::integer > 60 THEN RAISE EXCEPTION 'backups a guardar: um número de 0 a 60 (0 = não apagar nada)'; END IF;
    ELSIF p_chave = 'backup_pular_se_recente_horas' THEN
        IF p_valor !~ '^\d{1,3}$' OR p_valor::integer > 168 THEN RAISE EXCEPTION 'horas: um número de 0 a 168 (0 = nunca pular)'; END IF;
    END IF;
    UPDATE catalogo.configuracao SET valor = p_valor, alterada_em = now(), alterada_por = session_user WHERE chave = p_chave;
END $$;

REVOKE ALL ON FUNCTION catalogo.disparar_agenda() FROM PUBLIC;
REVOKE ALL ON FUNCTION catalogo.alterar_agenda(text, boolean, smallint[], time, integer, integer), catalogo.alterar_configuracao(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalogo.disparar_agenda() TO etl;
GRANT EXECUTE ON FUNCTION catalogo.alterar_agenda(text, boolean, smallint[], time, integer, integer), catalogo.alterar_configuracao(text, text) TO administradores;
GRANT EXECUTE ON FUNCTION catalogo.agenda_ocorrencias(catalogo.agenda, timestamptz, timestamptz), catalogo.configuracao_valor(text) TO administradores, etl;

-- leitura: o painel (administradores) e o executor (etl, que lê a configuração); quem escreve é só a função acima
GRANT SELECT ON catalogo.agenda, catalogo.v_agenda, catalogo.configuracao TO administradores, etl;
