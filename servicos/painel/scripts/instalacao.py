"""Tela "Instalar fontes" do painel: o que dá para carregar, quanto tempo e espaço cada fonte usa e em que ordem pedir.

Lê os manifestos (fontes/*/*/fonte.yaml, o repositório está montado em /app), não o banco: a estimativa (`estimativa`), as dependências (`depende_de`) e o núcleo
(`nucleo`) moram no manifesto. O banco só diz o que já está instalado (catalogo.v_estado_fontes). Quem executa o pedido é o executor, pela mesma fila
das demais ações (catalogo.solicitar_tarefa com ativar), uma tarefa por fonte, na ordem devolvida por `ordenar`.
"""
from pathlib import Path

import yaml


def manifestos(raiz: Path) -> dict:
    """id -> manifesto de todas as fontes que o repositório traz."""
    por_id = {}
    for arq in sorted(raiz.glob("fontes/*/*/fonte.yaml")):
        try:
            m = yaml.safe_load(arq.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(m, dict) and isinstance(m.get("id"), str):
            por_id[m["id"]] = m
    return por_id


def instalaveis(por_id: dict) -> dict:
    """Só as de carga completa e fora do núcleo (o núcleo o instalador já carrega; as parametrizadas e as bloqueadas não rodam sem escolhas)."""
    return {i: m for i, m in por_id.items() if m.get("modo_de_carga") == "completa" and not m.get("nucleo")}


def estimativa(m: dict):
    """(min_minutos, max_minutos, tamanho_mb) ou (None, None, None) se o manifesto não declara."""
    e = m.get("estimativa") or {}
    minutos = e.get("minutos") or [None, None]
    return minutos[0], minutos[1], e.get("tamanho_mb")


def ordenar(escolhidas, por_id: dict, ja_instaladas=()):
    """Fecha as dependências e devolve [(id, motivo)] na ordem de pedir: as que são exigidas vêm antes de quem exige; entre independentes, a mais rápida primeiro
    (o resultado aparece logo e as demoradas ficam para o fim). `motivo` é None para o que a pessoa marcou, ou o nome da fonte que exige a acrescentada.
    Fontes que já estão instaladas (`ja_instaladas`) e as desconhecidas não entram."""
    escolhidas = [i for i in escolhidas if i in por_id and i not in ja_instaladas]
    saida, vistos = [], set()

    def visitar(i, exigida_por):
        if i in vistos or i in ja_instaladas:
            return
        vistos.add(i)
        for d in por_id[i].get("depende_de") or []:
            if d in por_id and not por_id[d].get("nucleo"):
                visitar(d, por_id[i]["nome"])
        saida.append((i, exigida_por))

    def peso(i):
        mx = estimativa(por_id[i])[1]
        return (mx if mx is not None else 10**6, i)

    for i in sorted(set(escolhidas), key=peso):
        visitar(i, None)
    # uma fonte marcada e também exigida por outra mantém o motivo None (a pessoa a pediu)
    pedidas = set(escolhidas)
    return [(i, None if i in pedidas else motivo) for i, motivo in saida]


def total(ids, por_id: dict):
    """(min_minutos, max_minutos, tamanho_mb) somados; as fontes sem estimativa não contam."""
    a = b = mb = 0
    for i in ids:
        mn, mx, t = estimativa(por_id[i])
        a += mn or 0
        b += mx or 0
        mb += t or 0
    return a, b, mb


def tempo(minutos) -> str:
    """Texto curto para um tempo em minutos: '45 min', '1 h 30 min'."""
    if minutos is None:
        return "—"
    m = int(round(minutos))
    if m < 60:
        return f"{m} min"
    h, r = divmod(m, 60)
    return f"{h} h" + (f" {r:02d} min" if r else "")


def espaco(mb) -> str:
    if mb is None:
        return "—"
    return f"{mb / 1024:.1f} GB".replace(".", ",") if mb >= 1024 else f"{int(mb)} MB"
