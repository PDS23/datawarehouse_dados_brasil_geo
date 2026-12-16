"""Valida os manifestos das fontes (fontes/<órgão>/<fonte>/fonte.yaml) e gera o SQL que os carrega em catalogo.fontes_registro.

O manifesto diz o que a fonte é (nome, órgão, grupo, tabelas que ela alimenta) e como executá-la (comando, modo de carga). O painel de administração e o
agendador leem o banco, não os arquivos: este script é a ponte. O SQL gerado (db/esquema/fontes_registro_gerado.sql) é versionado e roda na instalação
(db/instalar.ps1) e a cada mudança de manifesto.

Validações (todas devem passar):
  - campos obrigatórios e valores permitidos; ids únicos; tabelas no formato schema.tabela;
  - o script do comando existe e fica na pasta do manifesto;
  - toda pasta de fonte com scripts/*.py tem manifesto;
  - as fontes marcadas `agendada: true` são exatamente as que pipelines/atualizar_fontes.ps1 executa (compara pelo caminho do script);
  - cada tabela declarada aparece em algum arquivo .sql do repositório (a tabela é criada em algum lugar);
  - instalação: fonte de carga completa tem `estimativa` (minutos: [min, max] e tamanho_mb); `nucleo: true` (carregada sempre pelo instalador),
    `depende_de` (ids de outras fontes, sem ciclo) e `comando_instalacao` (comando só da instalação, ex.: a malha dos municípios) são opcionais.

O SQL carrega o registro (substitui o que há) e cria a configuração só das fontes que ainda não têm: uma fonte com dado no banco nasce ativa (e na agenda,
se o manifesto diz que o repositório já a agenda); numa instalação nova tudo nasce desligado, porque nada é carregado sem pedido. A configuração existente nunca é alterada.

Uso (a partir da raiz do repositório):
  .\\infra\\scripts\\dw.ps1 etl db/manutencao/gerar_registro_fontes.py              # valida e grava db/esquema/fontes_registro_gerado.sql
  .\\infra\\scripts\\dw.ps1 etl db/manutencao/gerar_registro_fontes.py --verificar  # só valida e confere se o SQL gerado está em dia (exit 1 se não)
Depois: .\\infra\\scripts\\dw.ps1 psql -Arquivo db/esquema/fontes_registro_gerado.sql
"""
import argparse
import re
import sys
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]
SAIDA = RAIZ / "db" / "esquema" / "fontes_registro_gerado.sql"
AGENDADOR = RAIZ / "pipelines" / "atualizar_fontes.ps1"

TIPOS = {"vetorial", "tabular", "raster"}
MODOS = {"completa", "parametrizada", "bloqueada"}
OBRIGATORIOS = ["id", "nome", "orgao", "grupo", "tipo_dado", "descricao", "tabelas", "comando", "modo_de_carga", "agendada"]
PERMITIDOS = set(OBRIGATORIOS) | {"url", "parametros", "pipelines", "aviso", "verificar", "derivados", "fases", "nucleo", "depende_de", "estimativa", "comando_instalacao"}


def ler_manifestos():
    manifestos, erros = [], []
    for arq in sorted(RAIZ.glob("fontes/*/*/fonte.yaml")):
        pasta = arq.parent
        rel = pasta.relative_to(RAIZ).as_posix()
        try:
            m = yaml.safe_load(arq.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            erros.append(f"{rel}/fonte.yaml: YAML inválido ({e})")
            continue
        if not isinstance(m, dict):
            erros.append(f"{rel}/fonte.yaml: o arquivo deveria ser um dicionário")
            continue
        for c in OBRIGATORIOS:
            if c not in m:
                erros.append(f"{rel}: falta o campo '{c}'")
        for c in m:
            if c not in PERMITIDOS:
                erros.append(f"{rel}: campo desconhecido '{c}'")
        if erros and any(e.startswith(rel) for e in erros):
            continue
        if not re.fullmatch(r"[a-z0-9_]+", str(m["id"])):
            erros.append(f"{rel}: id '{m['id']}' deve ter só a-z, 0-9 e _")
        if m["tipo_dado"] not in TIPOS:
            erros.append(f"{rel}: tipo_dado '{m['tipo_dado']}' fora de {sorted(TIPOS)}")
        if m["modo_de_carga"] not in MODOS:
            erros.append(f"{rel}: modo_de_carga '{m['modo_de_carga']}' fora de {sorted(MODOS)}")
        if not isinstance(m["agendada"], bool):
            erros.append(f"{rel}: agendada deve ser true ou false")
        if "verificar" in m and not isinstance(m["verificar"], bool):
            erros.append(f"{rel}: verificar deve ser true ou false")
        if m.get("verificar") is True:
            fonte_py = (RAIZ / m["comando"][0]) if m.get("comando") else None
            texto = fonte_py.read_text(encoding="utf-8", errors="replace") if fonte_py and fonte_py.is_file() else ""
            if "bdia" in texto:      # as fontes do IBGE (BDiA) herdam o --verificar de pipelines/dwlib/bdia.py
                texto += (RAIZ / "pipelines/dwlib/bdia.py").read_text(encoding="utf-8", errors="replace")
            if "--verificar" not in texto:
                erros.append(f"{rel}: verificar: true, mas nem o script nem pipelines/dwlib/bdia.py aceitam --verificar")
        if m["agendada"] and m["modo_de_carga"] != "completa":
            erros.append(f"{rel}: só fonte com modo_de_carga 'completa' pode estar agendada")
        for c in ("tabelas", "comando"):
            if not isinstance(m[c], list) or not all(isinstance(x, str) for x in m[c]):
                erros.append(f"{rel}: '{c}' deve ser uma lista de textos")
        if m["tipo_dado"] == "raster":
            if m["tabelas"]:
                erros.append(f"{rel}: fonte raster não alimenta tabelas (o raster fica em disco)")
        elif not m["tabelas"]:
            erros.append(f"{rel}: declare ao menos uma tabela")
        for t in m["tabelas"] if isinstance(m["tabelas"], list) else []:
            if not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", t):
                erros.append(f"{rel}: tabela '{t}' fora do formato schema.tabela")
        if isinstance(m["comando"], list) and m["comando"]:
            script = RAIZ / m["comando"][0]
            if not script.is_file():
                erros.append(f"{rel}: o script '{m['comando'][0]}' não existe")
            elif pasta not in script.parents:
                erros.append(f"{rel}: o script '{m['comando'][0]}' deveria estar dentro da pasta da fonte")
        elif not m["comando"]:
            erros.append(f"{rel}: comando vazio")
        # fases: o script aceita --fase coletar|carregar (bruto no meio); hoje só o Airflow as usa como tarefas separadas
        if m.get("fases") is not None:
            if sorted(m["fases"] or []) != ["carregar", "coletar"]:
                erros.append(f"{rel}: fases deve ser exatamente [coletar, carregar]")
            elif isinstance(m["comando"], list) and m["comando"] and (RAIZ / m["comando"][0]).is_file() and '"--fase"' not in (RAIZ / m["comando"][0]).read_text(encoding="utf-8-sig"):
                erros.append(f"{rel}: declara fases, mas o script '{m['comando'][0]}' nao tem a opcao --fase")
        # derivados: resultados que acompanham a fonte (rodam depois dela; hoje só o Airflow os lê), lista de {nome, script} em analises/
        for d in m.get("derivados") or []:
            if not isinstance(d, dict) or not d.get("nome") or not d.get("script"):
                erros.append(f"{rel}: cada item de derivados precisa de nome e script")
            elif not (str(d["script"]).startswith("analises/") and str(d["script"]).endswith(".py") and ".." not in str(d["script"]) and (RAIZ / d["script"]).is_file()):
                erros.append(f"{rel}: derivado '{d['script']}' deve ser um .py existente em analises/")
        # instalação (tela de primeira configuração do painel e Instalar.cmd): estimativa de tempo e espaço, núcleo e dependências entre fontes
        est = m.get("estimativa")
        if m["modo_de_carga"] == "completa" and est is None:
            erros.append(f"{rel}: fonte de carga completa precisa de 'estimativa' (minutos: [min, max] e tamanho_mb), que o painel mostra ao escolher o que instalar")
        if est is not None:
            ok_min = isinstance(est, dict) and isinstance(est.get("minutos"), list) and len(est["minutos"]) == 2 \
                and all(isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 for x in est["minutos"]) and est["minutos"][0] <= est["minutos"][1]
            if not ok_min or not isinstance(est.get("tamanho_mb"), (int, float)) or isinstance(est.get("tamanho_mb"), bool) or est["tamanho_mb"] < 0 or set(est) - {"minutos", "tamanho_mb"}:
                erros.append(f"{rel}: estimativa deve ser {{minutos: [min, max], tamanho_mb: N}} com números não negativos e min <= max")
        if "nucleo" in m:
            if not isinstance(m["nucleo"], bool):
                erros.append(f"{rel}: nucleo deve ser true ou false")
            elif m["nucleo"] and m["modo_de_carga"] != "completa":
                erros.append(f"{rel}: fonte do núcleo precisa ter modo_de_carga 'completa' (o instalador a carrega sem perguntar)")
        if "depende_de" in m and (not isinstance(m["depende_de"], list) or not all(isinstance(x, str) for x in m["depende_de"])):
            erros.append(f"{rel}: depende_de deve ser uma lista de ids de fontes")
        if m.get("comando_instalacao") is not None:
            ci = m["comando_instalacao"]
            if not isinstance(ci, list) or not ci or not all(isinstance(x, str) for x in ci) or not isinstance(m["comando"], list) or not m["comando"] or ci[0] != m["comando"][0]:
                erros.append(f"{rel}: comando_instalacao deve ser uma lista de textos que começa pelo mesmo script do comando")
        m["_pasta"] = rel
        manifestos.append(m)
    ids = [m["id"] for m in manifestos]
    for i in sorted({i for i in ids if ids.count(i) > 1}):
        erros.append(f"id '{i}' repetido em mais de um manifesto")
    erros += conferir_dependencias(manifestos)
    return manifestos, erros


def conferir_dependencias(manifestos):
    """depende_de: ids que existem, de carga completa, e sem ciclo. (Hoje todas as fontes só se apoiam no núcleo, que o instalador sempre carrega.)"""
    erros = []
    por_id = {m["id"]: m for m in manifestos}
    for m in manifestos:
        for d in m.get("depende_de") or []:
            if d == m["id"]:
                erros.append(f"{m['_pasta']}: a fonte não pode depender de si mesma")
            elif d not in por_id:
                erros.append(f"{m['_pasta']}: depende_de cita '{d}', que não é uma fonte")
            elif por_id[d]["modo_de_carga"] != "completa":
                erros.append(f"{m['_pasta']}: depende_de cita '{d}', que não tem carga completa (o instalador não a carregaria)")
    if erros:
        return erros
    visitando, pronto = set(), set()

    def visitar(i, caminho):
        if i in pronto:
            return
        if i in visitando:
            erros.append("dependências em ciclo: " + " -> ".join(caminho + [i]))
            return
        visitando.add(i)
        for d in por_id[i].get("depende_de") or []:
            visitar(d, caminho + [i])
        visitando.discard(i)
        pronto.add(i)

    for i in por_id:
        visitar(i, [])
    return erros


def conferir_cobertura(manifestos):
    erros = []
    com_manifesto = {m["_pasta"] for m in manifestos}
    for scripts in sorted(RAIZ.glob("fontes/*/*/scripts")):
        pasta = scripts.parent.relative_to(RAIZ).as_posix()
        if pasta not in com_manifesto and any(scripts.glob("*.py")):
            erros.append(f"{pasta}: tem scripts/ mas não tem fonte.yaml")
    return erros


def conferir_agendador(manifestos):
    erros = []
    texto = AGENDADOR.read_text(encoding="utf-8-sig")
    no_agendador = set(re.findall(r'"(fontes/[^"]+\.py)"', texto))
    no_manifesto = {m["comando"][0] for m in manifestos if m["agendada"]}
    for c in sorted(no_agendador - no_manifesto):
        erros.append(f"pipelines/atualizar_fontes.ps1 executa '{c}', mas nenhum manifesto o marca com agendada: true")
    for c in sorted(no_manifesto - no_agendador):
        erros.append(f"o manifesto marca '{c}' como agendada: true, mas pipelines/atualizar_fontes.ps1 não o executa")
    return erros


def conferir_tabelas(manifestos):
    sql = "\n".join(p.read_text(encoding="utf-8", errors="replace").lower()
                    for p in list(RAIZ.glob("db/**/*.sql")) + list(RAIZ.glob("fontes/**/sql/*.sql")))
    erros = []
    for m in manifestos:
        for t in m["tabelas"]:
            nome = t.split(".", 1)[1]
            if nome not in sql:
                erros.append(f"{m['_pasta']}: a tabela '{t}' não aparece em nenhum arquivo .sql do repositório")
    return erros


def q(valor):
    return "NULL" if valor is None else "'" + str(valor).replace("'", "''") + "'"


def lista(itens):
    return "ARRAY[" + ", ".join(q(i) for i in itens) + "]::text[]" if itens else "'{}'::text[]"


def gerar(manifestos):
    ms = sorted(manifestos, key=lambda m: (m["grupo"], m["id"]))
    s = ["-- GERADO por db/manutencao/gerar_registro_fontes.py a partir de fontes/*/*/fonte.yaml. NÃO edite à mão: altere o manifesto e gere de novo.",
         "-- Carrega o registro das fontes (substitui o que há) e cria a configuração das fontes que ainda não têm uma (nunca altera a existente).",
         "BEGIN;",
         ""]
    for m in ms:
        s.append(
            "INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)\n"
            f"VALUES ({q(m['id'])}, {q(m['nome'])}, {q(m['orgao'])}, {q(m['grupo'])}, {q(m['tipo_dado'])}, {q(m.get('url'))}, {q(m['descricao'])}, {q(m['_pasta'])},\n"
            f"        {lista(m['comando'])}, {q(m['modo_de_carga'])}, {'true' if m['agendada'] else 'false'}, {lista(m.get('parametros', []))}, {lista(m.get('pipelines', []))}, {q(m.get('aviso') or None)}, {'true' if m.get('verificar') else 'false'})\n"
            "ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,\n"
            "    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,\n"
            "    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();")
    s.append("")
    ids = ", ".join(q(m["id"]) for m in ms)
    s.append(f"DELETE FROM catalogo.fontes_registro WHERE id NOT IN ({ids});")
    s.append("DELETE FROM catalogo.fontes_registro_tabelas;")
    pares = [(m["id"], t) for m in ms for t in m["tabelas"]]
    if pares:
        s.append("INSERT INTO catalogo.fontes_registro_tabelas (fonte, tabela) VALUES")
        s.append(",\n".join(f"    ({q(f)}, {q(t)})" for f, t in pares) + ";")
    s.append("")
    s.append("-- configuração inicial: só para fonte sem configuração. Com dado no banco = ativa; na agenda só se o repositório já a agenda. Sem dado = tudo desligado.")
    s.append("""INSERT INTO catalogo.fontes_config (fonte, ativa, na_agenda)
SELECT r.id, d.tem_dado, d.tem_dado AND r.agendada_no_codigo
  FROM catalogo.fontes_registro r
  CROSS JOIN LATERAL (
        SELECT EXISTS (SELECT 1 FROM catalogo.fontes_registro_tabelas t
                        WHERE t.fonte = r.id
                          AND COALESCE((SELECT p.reltuples FROM pg_class p WHERE p.oid = to_regclass(t.tabela)), 0) > 0)
               OR EXISTS (SELECT 1 FROM catalogo.cargas k
                           WHERE k.status = 'ok'
                             AND (k.dataset IN (SELECT t.tabela FROM catalogo.fontes_registro_tabelas t WHERE t.fonte = r.id)
                                  OR k.pipeline = ANY (r.pipelines))) AS tem_dado) d
ON CONFLICT (fonte) DO NOTHING;
""")
    s.append("COMMIT;")
    return "\n".join(s) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--verificar", action="store_true", help="só valida e confere se o SQL gerado está em dia")
    args = ap.parse_args()

    manifestos, erros = ler_manifestos()
    if not erros:
        erros += conferir_cobertura(manifestos) + conferir_agendador(manifestos) + conferir_tabelas(manifestos)
    if erros:
        print("MANIFESTOS COM PROBLEMAS:")
        for e in erros:
            print("  -", e)
        sys.exit(1)
    novo = gerar(manifestos)
    n_agend = sum(1 for m in manifestos if m["agendada"])
    print(f"{len(manifestos)} manifestos válidos ({n_agend} agendadas, {sum(1 for m in manifestos if m['modo_de_carga'] == 'completa')} com carga completa).")
    if args.verificar:
        atual = SAIDA.read_text(encoding="utf-8") if SAIDA.is_file() else ""
        if atual != novo:
            print(f"{SAIDA.relative_to(RAIZ).as_posix()} está desatualizado: rode o script sem --verificar.")
            sys.exit(1)
        print("SQL gerado em dia.")
        return
    SAIDA.write_text(novo, encoding="utf-8", newline="\n")
    print(f"gravado {SAIDA.relative_to(RAIZ).as_posix()}")


if __name__ == "__main__":
    main()
