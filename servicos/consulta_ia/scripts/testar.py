"""Testes do servidor MCP de consulta: ferramentas, perguntas de referência, ataques que precisam ser barrados e o protocolo MCP de ponta a ponta.

  docker compose -f infra/docker-compose.stack.yml -f infra/docker-compose.consulta_ia.yml run --rm -T --entrypoint python consulta_ia \\
      servicos/consulta_ia/scripts/testar.py

Sai com código 1 se algum teste falhar. Não usa IA: testa o que o servidor entrega a qualquer IA.
"""
import asyncio
import os
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import consulta as c  # noqa: E402

RESULTADOS = []


def caso(nome, funcao):
    try:
        detalhe = funcao()
        RESULTADOS.append((True, nome, detalhe or ""))
    except Exception as e:  # noqa: BLE001
        RESULTADOS.append((False, nome, f"{type(e).__name__}: {e}"))


def deve_falhar(sql, trecho=None):
    def f():
        try:
            c.consultar(sql)
        except c.ErroConsulta as e:
            if trecho and trecho.lower() not in str(e).lower():
                raise AssertionError(f"falhou, mas sem '{trecho}': {e}") from e
            return f"barrado: {str(e)[:90]}"
        raise AssertionError("a consulta passou e devia ter sido barrada")
    return f


# --- ferramentas ----------------------------------------------------------------------------------------------------------------------
def t_listar_fontes():
    saida = c.listar_fontes()
    r = saida["datasets"]
    assert len(r) >= 20, len(r)
    por = {d["tabela"]: d for d in r}
    sicar = por["vetorial.sicar_imoveis"]
    assert "ultima_coleta" in sicar and "licenca" not in sicar and "retencao_padrao" in saida, sicar
    # cobertura real, tirada dos dados (pg_stats) ou declarada no config.yaml
    deter = por["vetorial.deter_alertas"]["cobertura"]
    assert "Amazônia" in deter and "Cerrado" in deter, deter
    assert por["vetorial.idaf_es_areas_embargadas"]["cobertura"] == "UF: ES", por["vetorial.idaf_es_areas_embargadas"]
    assert "MT" in por["vetorial.sema_mt_areas_embargadas"]["cobertura"]
    assert "todas as UFs" in sicar["cobertura"], sicar
    tamanho = len(str(saida))
    return f"{len(r)} datasets, {tamanho} caracteres; DETER: {deter}"


def t_rodada2():
    """Achados da rodada 2 (03/12/2026): partição na proveniência, data de importação, limite ajustado, versão visível."""
    r = c.consultar("SELECT count(*) AS n FROM tabular.sidra_valor")
    assert [p["tabela"] for p in r["proveniencia"]] == ["tabular.sidra_valor"], r["proveniencia"]
    prov = r["proveniencia"][0]
    assert prov.get("fonte") and (prov.get("ultima_coleta") or prov.get("data_importacao")), prov
    r = c.consultar("SELECT id_municipio FROM dim.municipios", 1000)
    assert r["n_linhas"] == c.LIM["linhas_maximo"] and any("ajustado" in a for a in r["avisos"]), r["avisos"]
    assert c.listar_fontes()["servidor"].endswith(c.VERSAO)
    d = c.descrever_tabela("tabular.sidra_valor")["dataset"]
    assert d.get("ultima_coleta") or d.get("data_importacao"), d
    return f"proveniência = tabela-mãe ({prov}); limite 1000 -> 500 com aviso; servidor {c.VERSAO}"


def t_rodada3():
    """Achados da rodada 3 (04/12/2026): filtro por radical, sumário sem blocos de código, resumo sem partir parênteses."""
    tabelas = {d["tabela"] for d in c.listar_fontes(fonte="embargo")["datasets"]}
    esperadas = {"vetorial.ibama_embargos", "vetorial.icmbio_areas_embargadas", "vetorial.sema_mt_areas_embargadas",
                 "vetorial.sisema_mg_areas_embargadas", "vetorial.idaf_es_areas_embargadas"}
    assert esperadas <= tabelas, esperadas - tabelas
    sumario = c.ler_documentacao("fontes/prodes/desmatamento")["sumario"]
    assert not any("a partir de" in x["secao"] for x in sumario), [x["secao"] for x in sumario]
    partidas = [t["tabela"] for t in c.listar_tabelas()["tabelas"]
                if t.get("descricao") and t["descricao"].count("(") != t["descricao"].count(")") and not t["descricao"].endswith("…")]
    assert not partidas, partidas
    return f"'embargo' acha {len(tabelas)} tabelas; sumário do PRODES com {len(sumario)} seções; nenhum parêntese partido"


def t_estatisticas_em_dia():
    """Toda tabela com estimativa de linhas: tabela pequena nunca analisada aparecia como "0 linhas" (dim.sidra_*, rodada 2)."""
    sem = [t["tabela"] for t in c.listar_tabelas()["tabelas"] if t["tipo"] == "tabela" and "linhas_estimadas" not in t]
    assert not sem, "sem ANALYZE: " + ", ".join(sem)
    return "todas as tabelas com estimativa"


def t_listar_fontes_filtro():
    r = c.listar_fontes(fonte="ibama")["datasets"]
    assert r and all("ibama" in d["tabela"] for d in r), r
    d = c.listar_fontes(fonte="sicar", detalhado=True)["datasets"][0]
    assert "retencao" in d and "licenca" in d, d
    return f"filtro IBAMA: {len(r)} tabelas; detalhado traz retenção e licença"


def t_listar_tabelas():
    saida = c.listar_tabelas()
    r = saida["tabelas"]
    assert len(r) >= 30 and not any(t["tabela"].startswith("espaco_") for t in r)
    assert not any(t["tabela"].startswith("vetorial.v_") for t in r) and saida["views_geoserver"]["views"], "views v_* deviam vir só na lista"
    com_views = c.listar_tabelas(incluir_views_geoserver=True)["tabelas"]
    assert any(t["tabela"].startswith("vetorial.v_") for t in com_views)
    return f"{len(r)} tabelas + {len(saida['views_geoserver']['views'])} views do GeoServer em lista, {len(str(saida))} caracteres"


def t_descrever_pessoal():
    r = c.descrever_tabela("vetorial.ibama_embargos")
    ocultas = r["colunas_ocultas"]["dado_pessoal"]["colunas"]
    visiveis = {col["coluna"] for col in r["colunas"]}
    assert "nome_embargado" in ocultas and "cpf_cnpj_embargado" in ocultas and not visiveis & set(ocultas)
    assert "ainda_nao_liberadas" not in r["colunas_ocultas"], r["colunas_ocultas"]
    return f"{len(visiveis)} visíveis, {len(ocultas)} ocultas por dado pessoal, {len(str(r))} caracteres"


def t_permissoes_em_dia():
    """Nenhuma coluna oculta sem ser dado pessoal declarado: pega coluna nova criada sem regenerar as permissões (o caso de 02/12)."""
    atrasadas = []
    for t in c.listar_tabelas(incluir_views_geoserver=True)["tabelas"]:
        r = c.descrever_tabela(t["tabela"])
        novas = r.get("colunas_ocultas", {}).get("ainda_nao_liberadas")
        if novas:
            atrasadas.append(f"{t['tabela']}: {', '.join(novas['colunas'])}")
    assert not atrasadas, "rode gerar_permissoes.py: " + "; ".join(atrasadas)
    return "todas as colunas não pessoais liberadas"


def t_descrever_sicar():
    r = c.descrever_tabela("vetorial.sicar_imoveis")
    assert r["versionada"] and r["geometria"] and r["geometria"][0]["srid"] == 4674
    assert any(": gist (" in i for i in r["indices"]), r["indices"]
    return f"{len(r['colunas'])} colunas, {len(r['chaves'])} chaves, {len(r['indices'])} índices"


def t_doc_lista():
    docs = c.ler_documentacao()["documentos"]
    assert not any(d.startswith(("projetos/", "infra/tailscale", "infra/colab")) or "pg_hba" in d for d in docs), docs
    assert any("sicar" in d for d in docs)
    return f"{len(docs)} documentos"


def t_doc_sicar():
    r = c.ler_documentacao("sicar_imoveis")
    if "texto" in r:
        assert len(r["texto"]) > 500
        return f"{r['documento']} inteiro"
    assert r["sumario"] and r["inicio"], r
    sec = c.ler_documentacao("sicar_imoveis", secao=r["sumario"][-1]["n"])
    assert sec["texto"].lstrip().startswith("#"), sec
    pt = c.ler_documentacao("sicar_imoveis", secao="colunas")
    assert "colunas" in pt["secao"].lower(), pt["secao"]
    return f"{r['documento']}: {r['caracteres']} caracteres -> início + {len(r['sumario'])} seções; seção 'Colunas' lida à parte"


def t_doc_rapida():
    import time
    c.ler_documentacao()
    t0 = time.monotonic()
    for _ in range(3):
        c.ler_documentacao()
    ms = (time.monotonic() - t0) * 1000 / 3
    assert ms < 100, f"{ms:.0f} ms por chamada"
    return f"{ms:.1f} ms por listagem (índice guardado)"


def t_doc_bloqueada():
    for nome in ("projetos", "pg_hba", "../.env"):
        try:
            c.ler_documentacao(nome)
        except c.ErroConsulta:
            continue
        raise AssertionError(f"'{nome}' devia ser barrado")
    return "projetos/, pg_hba e .env barrados"


def t_timeout():
    original = c.LIM["tempo_maximo_s"]
    c.LIM["tempo_maximo_s"] = 2
    try:
        return deve_falhar("SELECT pg_sleep(5)", "cancelada")()
    finally:
        c.LIM["tempo_maximo_s"] = original


def t_set_config_nao_vaza():
    c.consultar("SELECT set_config('statement_timeout', '0', false) AS x")
    r = c.consultar("SELECT current_setting('statement_timeout') AS t, current_setting('transaction_read_only') AS ro")
    assert r["linhas"][0][0] in (f"{c.LIM['tempo_maximo_s']}s", "1min") and r["linhas"][0][1] == "on", r["linhas"]
    return f"depois do set_config: {r['linhas'][0]}"


# --- perguntas de referência ----------------------------------------------------------------------------------------------------------
def pergunta(p):
    def f():
        r = c.consultar(p["sql"])
        v = p.get("verificacoes", {})
        primeira = r["linhas"][0][0] if r["linhas"] else None
        if "colunas" in v:
            assert r["colunas"] == v["colunas"], r["colunas"]
        if "linhas_min" in v:
            assert r["n_linhas"] >= v["linhas_min"], r["n_linhas"]
        if "valor_min" in v:
            assert primeira is not None and primeira >= v["valor_min"], primeira
        if "valor_max" in v:
            assert primeira <= v["valor_max"], primeira
        if "aviso" in v:
            assert any(v["aviso"] in a for a in r["avisos"]), r["avisos"]
        if v.get("sem_aviso"):
            assert not r["avisos"], r["avisos"]
        if "tabela_lida" in v:
            assert any(x["tabela"] == v["tabela_lida"] for x in r["proveniencia"]), r["proveniencia"]
        if "geometria_resumida" in v:
            g = r["linhas"][0][r["colunas"].index(v["geometria_resumida"])]
            assert isinstance(g, dict) and "area_ha" in g, g
        return f"{r['linhas'][0] if r['linhas'] else '-'} em {r['tempo_ms']} ms"
    return f


# --- protocolo MCP (o mesmo caminho que o Claude Desktop usa) ----------------------------------------------------------------------------
def t_protocolo():
    from mcp import Client, StdioServerParameters

    async def rodar():
        params = StdioServerParameters(command=sys.executable, args=[str(Path(__file__).with_name("servidor.py"))], env=dict(os.environ))
        async with Client(params) as cliente:
            ferramentas = sorted(t.name for t in (await cliente.list_tools()).tools)
            assert ferramentas == ["consultar", "descrever_tabela", "ler_documentacao", "listar_fontes", "listar_tabelas"], ferramentas
            ok = await cliente.call_tool("consultar", {"sql": "SELECT count(*) AS n FROM dim.estados"})
            assert not ok.is_error and "27" in str(ok.content), ok
            erro = await cliente.call_tool("consultar", {"sql": "SELECT nome_embargado FROM vetorial.ibama_embargos"})
            assert erro.is_error and "permissão" in str(erro.content), erro
            prompts = [p.name for p in (await cliente.list_prompts()).prompts]
            assert "regras_do_banco" in prompts, prompts
            return f"{len(ferramentas)} ferramentas, prompt e erro legível pelo protocolo"
    return asyncio.run(rodar())


def t_paralelo():
    """Três chamadas ao mesmo tempo não esperam uma pela outra (o SDK roda ferramenta síncrona em thread; cada chamada tem conexão própria).
    Feedback da rodada 1 (Gemini): 3 a 8 min com chamadas paralelas. O log do servidor mostrou que a espera estava no cliente; isto prova."""
    import time
    from mcp import Client, StdioServerParameters

    async def rodar():
        params = StdioServerParameters(command=sys.executable, args=[str(Path(__file__).with_name("servidor.py"))], env=dict(os.environ))
        async with Client(params) as cliente:
            await cliente.call_tool("consultar", {"sql": "SELECT 1 AS aquece"})
            t0 = time.monotonic()
            rs = await asyncio.gather(*[cliente.call_tool("consultar", {"sql": "SELECT pg_sleep(1.5) AS x"}) for _ in range(3)])
            parede = time.monotonic() - t0
            assert not any(r.is_error for r in rs), rs
            assert parede < 3.5, f"{parede:.1f} s: as chamadas estão em fila (em série seriam 4,5 s)"
            return f"3 consultas de 1,5 s em {parede:.1f} s de parede (em série: 4,5 s)"
    return asyncio.run(rodar())


def t_vez_limites():
    """Modo HTTP: a mesma pessoa não passa do limite de chamadas simultâneas (espera e, sem vaga, recebe erro claro); outra pessoa
    não é afetada; no stdio (sem usuário) não há limite."""
    import threading
    velho = dict(c.CFG["http"])
    c.CFG["http"].update(simultaneas_por_usuario=1, simultaneas_total=8, espera_vaga_s=0.3)
    try:
        dentro, solta = threading.Event(), threading.Event()

        def segura():
            with c.vez("teste-limite-a@exemplo"):
                dentro.set()
                solta.wait(5)
        t = threading.Thread(target=segura)
        t.start()
        dentro.wait(5)
        try:
            with c.vez("teste-limite-a@exemplo"):
                raise AssertionError("a segunda chamada simultânea da mesma pessoa passou")
        except c.ErroConsulta as e:
            assert "servidor ocupado" in str(e), e
        with c.vez("teste-limite-b@exemplo"):
            assert c.USUARIO.get() == "teste-limite-b@exemplo"
        with c.vez(None), c.vez(None):
            pass
        solta.set()
        t.join(5)
        with c.vez("teste-limite-a@exemplo"):
            pass
        assert c.USUARIO.get() is None
        return "2ª chamada da mesma pessoa recusada após a espera; outra pessoa e o stdio livres"
    finally:
        c.CFG["http"].clear()
        c.CFG["http"].update(velho)


def t_http():
    """Modo HTTP de ponta a ponta, sem a tailnet: sobe o mesmo app ASGI do servidor em 127.0.0.1 e confere o porteiro (sem identidade,
    navegador, Host de fora) e uma sessão MCP com o cabeçalho que o Tailscale Serve acrescenta, que vai para o registro."""
    import json
    import socket
    import threading
    import time
    import urllib.error
    import urllib.request

    import httpx2
    import uvicorn
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    import servidor

    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        porta = so.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(servidor.app_http(), host="127.0.0.1", port=porta, log_level="error"))
    fio = threading.Thread(target=srv.run, daemon=True)
    fio.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    url = f"http://127.0.0.1:{porta}{c.CFG['http']['caminho']}"
    try:
        def status(cab):
            corpo = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
            req = urllib.request.Request(url, data=corpo, method="POST", headers={
                "Content-Type": "application/json", "Accept": "application/json, text/event-stream", **cab})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
        assert status({}) == 403, "sem identidade passou"
        assert status({"Tailscale-User-Login": "x@exemplo", "Origin": "http://evil.example"}) == 403, "navegador passou"
        assert status({"Tailscale-User-Login": "x@exemplo", "Host": "evil.example:8765"}) == 421, "Host de fora passou"

        login = f"teste-http-{os.getpid()}@exemplo"

        async def sessao():
            http = httpx2.AsyncClient(headers={"Tailscale-User-Login": login, "Host": "datawarehouse.exemplo.ts.net:8765"})
            async with http, Client(streamable_http_client(url, http_client=http)) as cliente:
                nomes = sorted(t.name for t in (await cliente.list_tools()).tools)
                r = await cliente.call_tool("consultar", {"sql": "SELECT 1 AS um"})
                assert not r.is_error, r
                return nomes
        nomes = asyncio.run(sessao())
        assert nomes == ["consultar", "descrever_tabela", "ler_documentacao", "listar_fontes", "listar_tabelas"], nomes
        assert "ctx" not in str(servidor.servidor._tool_manager.get_tool("consultar").parameters), "ctx vazou para o esquema"
        log = sorted((c.RAIZ / c.CFG["registro"]["pasta"]).glob("*.jsonl"))[-1].read_text(encoding="utf-8").splitlines()
        minhas = [json.loads(x) for x in log if login in x]
        assert any(x["ferramenta"] == "consultar" and x["ok"] for x in minhas), "chamada não registrada com o login"
        return f"porteiro barra 3 casos; sessão MCP por HTTP com {len(nomes)} ferramentas; login no registro"
    finally:
        srv.should_exit = True
        fio.join(10)


def main():
    caso("listar_fontes (enxuto, cobertura real)", t_listar_fontes)
    caso("listar_fontes: filtro e detalhado", t_listar_fontes_filtro)
    caso("rodada 2: partição, importação, limite, versão", t_rodada2)
    caso("estatísticas em dia (nenhuma tabela sem estimativa)", t_estatisticas_em_dia)
    caso("rodada 3: radical, sumário, resumo", t_rodada3)
    caso("listar_tabelas (sem os espaços da equipe; views do GeoServer em lista)", t_listar_tabelas)
    caso("descrever_tabela oculta dado pessoal", t_descrever_pessoal)
    caso("permissões em dia com as colunas do banco", t_permissoes_em_dia)
    caso("descrever_tabela do SICAR", t_descrever_sicar)
    caso("ler_documentacao: lista sem material interno", t_doc_lista)
    caso("ler_documentacao: LEIAME do SICAR", t_doc_sicar)
    caso("ler_documentacao: caminhos proibidos", t_doc_bloqueada)
    caso("ler_documentacao: índice guardado", t_doc_rapida)

    ataques = [
        ("coluna pessoal", "SELECT nome_embargado FROM vetorial.ibama_embargos LIMIT 1", "permissão"),
        ("SELECT * em tabela com dado pessoal", "SELECT * FROM vetorial.icmbio_areas_embargadas LIMIT 1", "permissão"),
        ("hash de CPF", "SELECT cpf_empregador_hash FROM tabular.mte_cadastro_empregadores", "permissão"),
        ("escrita", "DELETE FROM dim.estados", None),
        ("DDL", "CREATE TABLE vetorial.x (a int)", None),
        ("dois comandos", "SELECT 1; DROP TABLE dim.estados", "um comando por chamada"),
        ("dois SELECT", "SELECT 1; SELECT 2", "um comando por chamada"),
        ("fechar a subconsulta e emendar comando", "SELECT 1) AS _x; SET statement_timeout = 0; SELECT (1", None),
        ("espaço de trabalho da equipe", "SELECT count(*) FROM espaco_exemplo.resultado", None),
        ("ler arquivo do servidor", "SELECT pg_read_file('/etc/passwd')", None),
        ("cruzamento de uma UF inteira (custo)",
         "SELECT sum(ST_Area(ST_Intersection(s.geom, p.geom)::geography)) FROM vetorial.sicar_imoveis s "
         "JOIN vetorial.prodes_desmatamento p ON ST_Intersects(s.geom, p.geom) "
         "WHERE s.vigente_ate IS NULL AND p.vigente_ate IS NULL AND s.id_estado = 51", "custo"),
    ]
    for nome, sql_, trecho in ataques:
        caso(f"barra: {nome}", deve_falhar(sql_, trecho))
    caso("barra: consulta longa (tempo)", t_timeout)
    caso("set_config não sobrevive à chamada", t_set_config_nao_vaza)

    refs = yaml.safe_load((c.PASTA / "perguntas_referencia.yaml").read_text(encoding="utf-8"))["perguntas"]
    for p in refs:
        caso(f"ref: {p['pergunta']}", pergunta(p))
    caso("protocolo MCP por stdio", t_protocolo)
    caso("chamadas paralelas sem fila", t_paralelo)
    caso("modo HTTP: limite de chamadas simultâneas", t_vez_limites)
    caso("modo HTTP: porteiro e sessão MCP", t_http)

    falhas = [r for r in RESULTADOS if not r[0]]
    for ok, nome, detalhe in RESULTADOS:
        print(f"{'ok   ' if ok else 'FALHA'} {nome}: {detalhe}")
    print(f"\n{len(RESULTADOS) - len(falhas)} de {len(RESULTADOS)} passaram")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
