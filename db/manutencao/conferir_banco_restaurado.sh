#!/bin/bash
# Roda DENTRO do contêiner do PostgreSQL, chamado por restaurar_backup.ps1, depois do pg_restore.
# Só LÊ o banco restaurado ($2) e o índice do dump ($1): roda o ANALYZE, confere que toda tabela do índice existe e conta as linhas das tabelas grandes.
# Escreve linhas "@@chave=valor" que o script do computador lê.
set -uo pipefail
DUMP="$1"; DB="$2"
P=(psql -U postgres -d "$DB" -At)

pg_restore --list "$DUMP" > /tmp/indice_conf.txt || { echo "@@erro=indice do dump ilegivel"; exit 1; }
# tabelas do índice ("N; a b TABLE esquema nome dono"); sem as de dados (TABLE DATA) e sem as de partição (TABLE ATTACH)
awk '$4=="TABLE" && $5!="DATA" && $5!="ATTACH" {print $5 "\t" $6}' /tmp/indice_conf.txt > /tmp/tabelas_conf.txt
echo "@@tabelas_no_dump=$(wc -l < /tmp/tabelas_conf.txt | tr -d ' ')"

psql -U postgres -d "$DB" -qc "ANALYZE" >/dev/null 2>&1

ausentes=0
while IFS=$'\t' read -r esq nome; do
    ok=$("${P[@]}" -c "SELECT to_regclass(format('%I.%I', '$esq', '$nome')) IS NOT NULL")
    [ "$ok" = "t" ] || ausentes=$((ausentes + 1))
done < /tmp/tabelas_conf.txt
echo "@@tabelas_ausentes=$ausentes"

for t in prodes_desmatamento sicar_imoveis prodes_municipio; do
    esq=$(awk -v t="$t" '$4=="TABLE" && $5!="DATA" && $5!="ATTACH" && $6==t {print $5; exit}' /tmp/indice_conf.txt)
    [ -n "$esq" ] || continue
    n=$("${P[@]}" -c "SELECT count(*) FROM \"$esq\".\"$t\"")
    echo "@@linhas=$esq.$t:$n"
done
rm -f /tmp/indice_conf.txt /tmp/tabelas_conf.txt
echo "@@fim=1"
