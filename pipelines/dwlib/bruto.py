"""Guarda o dado bruto coletado, para auditoria e para reprocessar sem baixar de novo.

Formato: <pasta>/<nome>.jsonl.gz (um registro JSON por linha) e <nome>.manifesto.json com a data
da coleta, a fonte, a descrição do que foi filtrado, o nº de linhas e o SHA-256 do arquivo.
Escrita atômica (arquivo temporário e renomeação): nunca fica meio arquivo com nome definitivo.
"""
import gzip
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def salvar_jsonl_gz(pasta, nome, registros, fonte, filtro=None, extra=None):
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{nome}.jsonl.gz"
    temporario = pasta / f"{nome}.jsonl.gz.tmp"
    n = 0
    with gzip.open(temporario, "wt", encoding="utf-8", compresslevel=6) as f:
        for r in registros:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
            n += 1
    sha = hashlib.sha256(temporario.read_bytes()).hexdigest()
    os.replace(temporario, destino)
    manifesto = {
        "arquivo": destino.name,
        "coletado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fonte": fonte,
        "filtro_aplicado": filtro,
        "linhas": n,
        "sha256": sha,
    }
    if extra:
        manifesto.update(extra)
    (pasta / f"{nome}.manifesto.json").write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino, n


def tentar_salvar(carga, salvar, *args, **kwargs):
    """Guarda o bruto DEPOIS de o banco já ter sido gravado e confirmado, sem deixar o bruto invalidar a carga.

    O arquivo bruto é uma cópia auxiliar (auditoria e reprocessamento). Se a gravação falhar (permissão, disco cheio), o dado já
    está no banco: a carga continua 'ok' e o problema vira aviso em catalogo.cargas.mensagem e no log. Devolve o resultado de
    `salvar` (ex.: (destino, n)) ou None se falhou.

        res = bruto.tentar_salvar(carga, bruto.salvar_jsonl_gz, pasta, nome, registros, fonte=...)
    """
    try:
        return salvar(*args, **kwargs)
    except Exception as e:
        texto = f"bruto NAO gravado (o banco ja foi gravado): {type(e).__name__}: {e}"
        carga.avisos.append(texto[:500])
        print(f"AVISO: {texto}", flush=True)
        return None


def salvar_bytes_gz(pasta, nome, dados, fonte, filtro=None, extra=None, extensao="gml"):
    """Como salvar_jsonl_gz, mas para a resposta inteira da fonte (bytes, ex.: um GML): <nome>.<extensao>.gz."""
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{nome}.{extensao}.gz"
    temporario = pasta / f"{nome}.{extensao}.gz.tmp"
    with gzip.open(temporario, "wb", compresslevel=6) as f:
        f.write(dados)
    sha = hashlib.sha256(temporario.read_bytes()).hexdigest()
    os.replace(temporario, destino)
    manifesto = {
        "arquivo": destino.name,
        "coletado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fonte": fonte,
        "filtro_aplicado": filtro,
        "bytes_originais": len(dados),
        "sha256": sha,
    }
    if extra:
        manifesto.update(extra)
    (pasta / f"{nome}.manifesto.json").write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino, len(dados)


def sha256_arquivo(caminho, bloco=1 << 20):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        while True:
            b = f.read(bloco)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def ler_jsonl_gz(pasta, nome):
    """Lê o que salvar_jsonl_gz guardou. Devolve (lista de registros, manifesto). Confere o SHA-256 do arquivo contra o manifesto."""
    pasta = Path(pasta)
    arquivo, manifesto_arquivo = pasta / f"{nome}.jsonl.gz", pasta / f"{nome}.manifesto.json"
    if not arquivo.is_file() or not manifesto_arquivo.is_file():
        raise FileNotFoundError(f"sem bruto em {pasta} ({nome}): rode antes a fase 'coletar'")
    manifesto = json.loads(manifesto_arquivo.read_text(encoding="utf-8"))
    if hashlib.sha256(arquivo.read_bytes()).hexdigest() != manifesto.get("sha256"):
        raise RuntimeError(f"o bruto {arquivo.name} nao confere com o manifesto (SHA-256): arquivo alterado ou incompleto")
    with gzip.open(arquivo, "rt", encoding="utf-8") as f:
        registros = [json.loads(linha) for linha in f if linha.strip()]
    if len(registros) != manifesto.get("linhas"):
        raise RuntimeError(f"o bruto {arquivo.name} tem {len(registros)} linhas e o manifesto diz {manifesto.get('linhas')}")
    return registros, manifesto


def campos(manifesto, *chaves):
    """Pega do manifesto os campos que a fase carregar precisa. Bruto de antes da divisao em fases nao os tem: manda rodar a fase coletar."""
    faltam = [c for c in chaves if c not in manifesto]
    if faltam:
        raise RuntimeError(f"o bruto nao tem {faltam} no manifesto (foi guardado antes da divisao em fases): rode antes a fase 'coletar'")
    return tuple(manifesto[c] for c in chaves)


def ja_carregado(conn, pipeline, manifesto):
    """Decide se o bruto ainda vale a pena carregar. Devolve (ja_carregado, motivo).

    O bruto só vale se foi coletado DEPOIS da última carga 'ok' do pipeline. Um bruto mais velho que o banco (carga já feita, ou o banco foi
    atualizado por outro caminho) NÃO é carregado: reconciliá-lo reverteria o espelho para um estado antigo.
    """
    from datetime import datetime
    coletado = datetime.fromisoformat(manifesto["coletado_em"])
    with conn.cursor() as cur:
        cur.execute("SELECT max(finalizada_em) FROM catalogo.cargas WHERE pipeline = %s AND status = 'ok'", (pipeline,))
        ultima = cur.fetchone()[0]
    if ultima is None:
        return False, "nenhuma carga anterior: carregando o bruto"
    if coletado <= ultima:
        return True, f"o bruto ({coletado:%d/%m/%Y %H:%M} UTC) e mais velho que a ultima carga ok ({ultima:%d/%m/%Y %H:%M} UTC): nada a carregar"
    return False, f"bruto de {coletado:%d/%m/%Y %H:%M} UTC e mais novo que a ultima carga ok: carregando"
