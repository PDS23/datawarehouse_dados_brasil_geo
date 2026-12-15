"""Painel de administração do banco (fase 4: lê, pede tarefas e edita a agenda e a configuração).

Páginas: estado das fontes, detalhe de cada fonte, ações (atualizar fontes, fazer backup), tarefas, agenda, configuração, backups e espaço. A pessoa entra com o login do banco dela e só passa se for membro do grupo
`administradores`. Não há senha própria do painel nem senha padrão; a senha digitada fica só na memória do servidor, durante a sessão, e nunca vai
para o cookie. Escuta só dentro do contêiner; o compose a publica em 127.0.0.1 (ver infra/docker-compose.painel.yml).

Rodar (já é o comando do contêiner):  python servicos/painel/scripts/servidor.py
"""
import os
import re
import secrets
import sys
import time
from datetime import datetime
from pathlib import Path

import psycopg
import uvicorn
import yaml
from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dados  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((RAIZ / "config.yaml").read_text(encoding="utf-8"))
PG = {"host": os.environ.get("PGHOST", "postgis"), "port": int(os.environ.get("PGPORT", "5432")), "dbname": os.environ.get("PGDATABASE", "data_warehouse")}
COOKIE = "dw_painel"
SESSOES = {}          # token -> {"usuario", "senha", "csrf", "expira"}: só na memória do processo (reiniciar o painel encerra as sessões)
FALHAS = {}           # ip -> [instantes das falhas de login]

app = FastAPI(title="Painel do banco", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=RAIZ / "static"), name="static")
modelos = Jinja2Templates(directory=RAIZ / "templates")


def _numero(v):
    return "—" if v is None else f"{int(v):,}".replace(",", ".")


def _tamanho(b):
    if b is None:
        return "—"
    b = float(b)
    for un in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or un == "TB":
            return (f"{b:.0f} {un}" if un == "B" else f"{b:.1f} {un}".replace(".", ","))
        b /= 1024


def _data(v):
    return "—" if v is None else v.astimezone().strftime("%d/%m/%Y %H:%M") if v.tzinfo else v.strftime("%d/%m/%Y %H:%M")


def _dias(v):
    if v is None:
        return "—"
    return "hoje" if v == 0 else "ontem" if v == 1 else f"há {v} dias"


modelos.env.filters.update(numero=_numero, tamanho=_tamanho, data=_data, dias=_dias)
modelos.env.globals["SITUACOES"] = dados.SITUACOES
modelos.env.globals["tipos"] = dados.TIPOS_TAREFA


@app.middleware("http")
async def cabecalhos(request: Request, call_next):
    resposta = await call_next(request)
    resposta.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'"
    resposta.headers["X-Frame-Options"] = "DENY"
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    resposta.headers["Referrer-Policy"] = "no-referrer"
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


def _sessao(request: Request):
    token = request.cookies.get(COOKIE)
    s = SESSOES.get(token) if token else None
    if s and s["expira"] < time.time():
        SESSOES.pop(token, None)
        return None
    if s:
        s["expira"] = time.time() + CFG["sessao_minutos"] * 60       # a sessão renova a cada uso
    return s


def _conectar(s):
    return psycopg.connect(**PG, user=s["usuario"], password=s["senha"], connect_timeout=5)


def _pagina(request, s, nome, **contexto):
    contexto.update(usuario=s["usuario"], csrf=s["csrf"], atual=request.url.path)
    return modelos.TemplateResponse(request, nome, contexto)


class SemSessao(Exception):
    pass


def exigir(request: Request):
    s = _sessao(request)
    if not s:
        raise SemSessao()
    return s


@app.exception_handler(SemSessao)
async def _sem_sessao(request: Request, exc: SemSessao):
    return RedirectResponse("/entrar", status_code=303)


@app.exception_handler(psycopg.OperationalError)
async def _banco_fora(request: Request, exc: psycopg.OperationalError):
    msg = "Não consegui falar com o banco agora. Confira se o contêiner dw-postgis está no ar e tente de novo."
    return modelos.TemplateResponse(request, "erro.html", {"mensagem": msg, "usuario": None, "atual": ""}, status_code=503)


@app.get("/saude", response_class=PlainTextResponse)
def saude():
    return "ok"


@app.get("/entrar", response_class=HTMLResponse)
def entrar_pagina(request: Request):
    if _sessao(request):
        return RedirectResponse("/", status_code=303)
    return modelos.TemplateResponse(request, "entrar.html", {"erro": None})


@app.post("/entrar", response_class=HTMLResponse)
def entrar(request: Request, usuario: str = Form(...), senha: str = Form(...)):
    ip = request.client.host if request.client else "?"
    agora = time.time()
    recentes = [t for t in FALHAS.get(ip, []) if agora - t < CFG["login"]["janela_segundos"]]
    FALHAS[ip] = recentes
    if len(recentes) >= CFG["login"]["max_falhas"]:
        return modelos.TemplateResponse(request, "entrar.html", {"erro": "Muitas tentativas seguidas. Espere alguns minutos e tente de novo."}, status_code=429)
    ok, motivo = dados.autenticar(PG["host"], PG["port"], PG["dbname"], usuario.strip(), senha)
    if not ok:
        FALHAS[ip].append(agora)
        print(f"login recusado: usuario={usuario.strip()!r} motivo={motivo}", flush=True)       # a página não diz qual foi o motivo
        if motivo == "grupo_ausente":
            msg = "O banco ainda não tem o grupo de administradores. Rode db/esquema/administracao.sql."
        else:
            msg = "Login ou senha inválidos, ou a conta não é de administrador do banco."
        time.sleep(1)
        return modelos.TemplateResponse(request, "entrar.html", {"erro": msg}, status_code=401)
    for t in [t for t, s in SESSOES.items() if s["expira"] < agora]:
        SESSOES.pop(t, None)
    token = secrets.token_urlsafe(32)
    SESSOES[token] = {"usuario": usuario.strip(), "senha": senha, "csrf": secrets.token_urlsafe(16), "expira": agora + CFG["sessao_minutos"] * 60}
    resposta = RedirectResponse("/", status_code=303)
    resposta.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=CFG["sessao_minutos"] * 60, path="/")
    return resposta


@app.post("/sair")
def sair(request: Request, csrf: str = Form("")):
    token = request.cookies.get(COOKIE)
    s = SESSOES.get(token) if token else None
    if s and secrets.compare_digest(csrf, s["csrf"]):
        SESSOES.pop(token, None)
    resposta = RedirectResponse("/entrar", status_code=303)
    resposta.delete_cookie(COOKIE, path="/")
    return resposta


@app.get("/", response_class=HTMLResponse)
def estado(request: Request, situacao: str = "", s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        fontes = dados.estado_fontes(conn)
    todas = len(fontes)
    resumo = dados.resumo(fontes)
    if situacao in dados.SITUACOES:
        fontes = [f for f in fontes if f["situacao"] == situacao]
    grupos = {}
    for f in fontes:
        grupos.setdefault(f["grupo"], []).append(f)
    return _pagina(request, s, "estado.html", grupos=grupos, resumo=resumo, filtro=situacao, total=todas, mostradas=len(fontes))


@app.get("/fontes/{id_}", response_class=HTMLResponse)
def fonte(request: Request, id_: str, s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        d = dados.fonte(conn, id_)
        comparacao = dados.ultima_comparacao(conn, id_) if d else None
    if d is None:
        return _pagina(request, s, "erro.html", mensagem="Essa fonte não existe no registro.")
    return _pagina(request, s, "fonte.html", comparacao=comparacao, **d)


@app.get("/sistema", response_class=HTMLResponse)
def sistema(request: Request, s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        info = dados.sistema(conn, RAIZ.parents[1])
    return _pagina(request, s, "sistema.html", **info)


@app.get("/backups", response_class=HTMLResponse)
def backups(request: Request, s: dict = Depends(exigir)):
    pasta = CFG["pasta_backups"]
    with _conectar(s) as conn:
        testes = dados.testes_restauracao(conn)
    return _pagina(request, s, "backups.html", lista=dados.backups(pasta), disco=dados.disco(pasta), pasta=pasta, testes=testes)


@app.get("/espaco", response_class=HTMLResponse)
def espaco(request: Request, s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        b = dados.banco(conn)
    return _pagina(request, s, "espaco.html", banco=b, disco=dados.disco(CFG["pasta_backups"]))


def _erro(request, s, mensagem, status=400):
    resposta = _pagina(request, s, "erro.html", mensagem=mensagem)
    resposta.status_code = status
    return resposta


def _csrf_ok(s, valor):
    return bool(valor) and secrets.compare_digest(valor, s["csrf"])


@app.get("/acoes", response_class=HTMLResponse)
def acoes(request: Request, s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        vivo, visto = dados.executor(conn)
        agendadas = dados.agendadas(conn)
        verificaveis = dados.verificaveis(conn)
    return _pagina(request, s, "acoes.html", vivo=vivo, visto=visto, agendadas=agendadas, verificaveis=verificaveis)


@app.get("/acoes/confirmar", response_class=HTMLResponse)
def confirmar(request: Request, tipo: str, fonte: str = "", simular: str = "", etiqueta: str = "", s: dict = Depends(exigir)):
    if tipo not in dados.TIPOS_TAREFA:
        return _erro(request, s, "Tipo de ação desconhecido.")
    ctx = {"tipo": tipo, "fonte": fonte, "simular": simular == "1", "etiqueta": etiqueta.strip(), "ativar": False, "media": None, "agendadas": [], "reg": None,
           "verificaveis": []}
    with _conectar(s) as conn:
        if tipo == "atualizar_fonte":
            d = dados.fonte(conn, fonte)
            if d is None:
                return _erro(request, s, "Essa fonte não existe no registro.")
            if d["registro"]["modo_de_carga"] != "completa":
                return _erro(request, s, "O painel só roda fontes de carga completa. Essa precisa de parâmetros ou está bloqueada na origem.")
            ctx.update(reg=d["registro"], estado=d["estado"], ativar=not d["estado"]["ativa"], media=dados.duracao_media_min(conn, d["estado"]["tabelas"]))
        elif tipo == "verificar_fonte":
            d = dados.fonte(conn, fonte)
            if d is None:
                return _erro(request, s, "Essa fonte não existe no registro.")
            if not d["registro"]["verificavel"]:
                return _erro(request, s, "Essa fonte não tem comparação leve com a origem. Use \"Só simular\" na página dela (baixa a fonte, mas não grava).")
            if not d["estado"]["ativa"]:
                return _erro(request, s, "Essa fonte não está ativa neste banco: não há o que comparar.")
            ctx.update(reg=d["registro"], estado=d["estado"], simular=False)
        elif tipo == "verificar_fontes":
            ctx["verificaveis"] = dados.verificaveis(conn)
            ctx["simular"] = False
            if not ctx["verificaveis"]:
                return _erro(request, s, "Nenhuma fonte ativa tem comparação com a origem.")
        elif tipo == "retencao":
            pass
        elif tipo == "atualizar_agendadas":
            ctx["agendadas"] = dados.agendadas(conn)
            if not ctx["agendadas"]:
                return _erro(request, s, "Nenhuma fonte está ativa e na atualização agendada neste banco.")
        else:
            if ctx["etiqueta"] and not re.fullmatch(r"[A-Za-z0-9-]{1,30}", ctx["etiqueta"]):
                return _erro(request, s, "A etiqueta aceita só letras, números e hífen (até 30 caracteres).")
            ctx["simular"] = False
    return _pagina(request, s, "confirmar.html", **ctx)


@app.post("/acoes/executar")
def executar(request: Request, tipo: str = Form(...), fonte: str = Form(""), simular: str = Form(""), etiqueta: str = Form(""), ativar: str = Form(""),
             csrf: str = Form(""), s: dict = Depends(exigir)):
    if not _csrf_ok(s, csrf):
        return _erro(request, s, "Pedido recusado (sessão inválida). Volte e tente de novo.", 403)
    with _conectar(s) as conn:
        novo, erro = dados.solicitar(conn, tipo, fonte or None, simular == "1", etiqueta.strip() or None, ativar == "1")
    if erro:
        return _erro(request, s, "O banco recusou o pedido: " + erro)
    return RedirectResponse(f"/tarefas/{novo}", status_code=303)


@app.get("/agenda", response_class=HTMLResponse)
def ver_agenda(request: Request, salvo: str = "", s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        itens = dados.agenda(conn)
        vivo, visto = dados.executor(conn)
        fuso = next((c["valor"] for c in dados.configuracao(conn) if c["chave"] == "fuso"), "")
    return _pagina(request, s, "agenda.html", itens=itens, vivo=vivo, visto=visto, fuso=fuso, dias=dados.DIAS_SEMANA, salvo=salvo)


@app.post("/agenda/{id_}")
async def salvar_agenda(request: Request, id_: str, s: dict = Depends(exigir)):
    form = await request.form()
    if not _csrf_ok(s, str(form.get("csrf", ""))):
        return _erro(request, s, "Pedido recusado (sessão inválida). Volte e tente de novo.", 403)
    try:
        dias = sorted({int(x) for x in form.getlist("dias")})
        a_cada = int(form.get("a_cada_semanas", "1"))
        recuperar = int(form.get("recuperar_horas", "24"))
    except ValueError:
        return _erro(request, s, "Valores inválidos: dias, intervalo e janela são números.")
    hora = str(form.get("hora", "")).strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hora):
        return _erro(request, s, "A hora precisa estar no formato HH:MM (por exemplo 03:00).")
    with _conectar(s) as conn:
        erro = dados.alterar_agenda(conn, id_, form.get("ativo") == "1", dias, hora, a_cada, recuperar)
    if erro:
        return _erro(request, s, "O banco recusou a alteração: " + erro)
    return RedirectResponse(f"/agenda?salvo={id_}", status_code=303)


@app.get("/configuracao", response_class=HTMLResponse)
def ver_configuracao(request: Request, salvo: str = "", s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        itens = dados.configuracao(conn)
    return _pagina(request, s, "configuracao.html", itens=itens, salvo=salvo, pasta=CFG["pasta_backups"], disco=dados.disco(CFG["pasta_backups"]))


@app.post("/configuracao")
async def salvar_configuracao(request: Request, s: dict = Depends(exigir)):
    form = await request.form()
    if not _csrf_ok(s, str(form.get("csrf", ""))):
        return _erro(request, s, "Pedido recusado (sessão inválida). Volte e tente de novo.", 403)
    with _conectar(s) as conn:
        for c in dados.configuracao(conn):
            novo = str(form.get(c["chave"], c["valor"])).strip()
            if novo != c["valor"]:
                erro = dados.alterar_configuracao(conn, c["chave"], novo)
                if erro:
                    return _erro(request, s, f"O banco recusou \"{c['chave']}\": " + erro)
    return RedirectResponse("/configuracao?salvo=1", status_code=303)


@app.get("/tarefas", response_class=HTMLResponse)
def lista_tarefas(request: Request, s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        lista = dados.tarefas(conn)
        vivo, visto = dados.executor(conn)
    ativa = any(t["status"] in ("pendente", "rodando") for t in lista)
    return _pagina(request, s, "tarefas.html", lista=lista, vivo=vivo, atualizar=ativa)


@app.get("/tarefas/{id_}", response_class=HTMLResponse)
def ver_tarefa(request: Request, id_: int, completo: str = "", s: dict = Depends(exigir)):
    with _conectar(s) as conn:
        t, linhas, total = dados.tarefa(conn, id_, 100000 if completo == "1" else 400)
        vivo, visto = dados.executor(conn)
    if t is None:
        return _erro(request, s, "Essa tarefa não existe.", 404)
    return _pagina(request, s, "tarefa.html", t=t, linhas=linhas, total=total, vivo=vivo, atualizar=t["status"] in ("pendente", "rodando"), completo=completo == "1")


@app.post("/tarefas/{id_}/cancelar")
def cancelar_tarefa(request: Request, id_: int, csrf: str = Form(""), s: dict = Depends(exigir)):
    if not _csrf_ok(s, csrf):
        return _erro(request, s, "Pedido recusado (sessão inválida). Volte e tente de novo.", 403)
    with _conectar(s) as conn:
        dados.cancelar(conn, id_)
    return RedirectResponse(f"/tarefas/{id_}", status_code=303)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=CFG["porta"], log_level="warning", proxy_headers=False)
