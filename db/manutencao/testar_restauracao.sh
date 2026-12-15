#!/bin/bash
# Roda DENTRO de um contêiner descartável (imagem do PostGIS), chamado por testar_restauracao.ps1.
# Sobe um PostgreSQL novo e vazio no sistema de arquivos do próprio contêiner, restaura o dump (somente leitura, em /backup/dump)
# e confere. Nada disso encosta no banco em uso. Escreve linhas "@@chave=valor" que o script do computador lê.
# O dump é lido como root (a pasta montada só é legível por ele); o servidor roda como postgres e o pg_restore entra nele pelo socket.
# Sem dono nem permissões (--no-owner --no-acl): o teste prova que os DADOS voltam; os papéis vêm do globals.sql, fora deste teste.
set -uo pipefail
PGDATA=/tmp/pgdata
mkdir -p "$PGDATA" && chown postgres "$PGDATA" && chmod 700 "$PGDATA"
PARALELO="${PARALELO:-4}"

gosu postgres initdb -D "$PGDATA" -E UTF8 >/dev/null || { echo "@@erro=initdb falhou"; exit 1; }
# fsync desligado e memória folgada: é um servidor de teste, que morre no fim; só acelera a restauração
gosu postgres pg_ctl -D "$PGDATA" -w -o "-c listen_addresses='' -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_wal_size=8GB -c maintenance_work_mem=1GB -c shared_buffers=1GB" start >/dev/null \
    || { echo "@@erro=servidor de teste nao subiu"; exit 1; }
gosu postgres createdb teste || { echo "@@erro=createdb falhou"; exit 1; }

# tabelas que o índice do dump promete (linhas "N; a b TABLE esquema nome dono"; sem as de dados "TABLE DATA" e sem as de partição "TABLE ATTACH")
pg_restore --list /backup/dump > /tmp/indice.txt || { echo "@@erro=indice do dump ilegivel"; exit 1; }
awk '$4=="TABLE" && $5!="DATA" && $5!="ATTACH" {print $5 "\t" $6}' /tmp/indice.txt > /tmp/tabelas.txt
echo "@@tabelas_no_dump=$(wc -l < /tmp/tabelas.txt | tr -d ' ')"

pg_restore -U postgres -d teste -j "$PARALELO" --no-owner --no-acl /backup/dump 2> /tmp/erros.txt
echo "@@codigo_restore=$?"
echo "@@erros_restauracao=$(grep -c '^pg_restore: error' /tmp/erros.txt)"
grep '^pg_restore: error' /tmp/erros.txt | head -5 | sed 's/^/@@amostra_erro=/'

gosu postgres psql -d teste -qc "ANALYZE" >/dev/null 2>&1

ausentes=0
while IFS=$'\t' read -r esq nome; do
    ok=$(gosu postgres psql -d teste -At -c "SELECT to_regclass(format('%I.%I', '$esq', '$nome')) IS NOT NULL")
    [ "$ok" = "t" ] || ausentes=$((ausentes + 1))
done < /tmp/tabelas.txt
echo "@@tabelas_ausentes=$ausentes"

# tabelas grandes: contagem exata, para ver que os dados voltaram
for t in prodes_desmatamento sicar_imoveis prodes_municipio; do
    esq=$(awk -v t="$t" '$4=="TABLE" && $5!="DATA" && $6==t {print $5; exit}' /tmp/indice.txt)
    [ -n "$esq" ] || continue
    n=$(gosu postgres psql -d teste -At -c "SELECT count(*) FROM \"$esq\".\"$t\"")
    echo "@@linhas=$esq.$t:$n"
done

gosu postgres pg_ctl -D "$PGDATA" -m immediate stop >/dev/null 2>&1
echo "@@fim=1"
