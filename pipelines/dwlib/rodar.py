"""Lançador dos pipelines no contêiner etl: roda o script e, se ele falhar, registra a falha em catalogo.tentativas_fonte.

É o ENTRYPOINT da imagem do ETL (pipelines/docker/Dockerfile): `dw.ps1 etl fontes/deter/alertas/scripts/deter_alertas.py --paralelo 2` vira
`python -m dwlib.rodar fontes/deter/alertas/scripts/deter_alertas.py --paralelo 2`. O script roda exatamente como rodaria com `python script.py`
(mesmo sys.argv, sys.path[0] na pasta do script, __name__ == "__main__"); o lançador só observa como ele termina.

Por que existe: uma falha DENTRO da carga já é registrada (dwlib.catalogo.Carga grava 'falhou' em catalogo.cargas e o gatilho
catalogo.trg_carga_versao copia para catalogo.tentativas_fonte). Mas a falha ANTES de abrir a carga (o servidor da fonte devolveu 400 na
primeira consulta, por exemplo) não deixava rastro no banco: em 23/11/2026 o DETER caiu assim e o catálogo seguiu mostrando a coleta de 13/11
como se nada tivesse sido tentado. A atualização agendada (atualizar_fontes.ps1) já cobria o caso desde 01/12; este lançador cobre também
as rodadas manuais e qualquer pipeline novo, sem mudar nenhum deles.

Regras:
  - só registra falha (saída diferente de 0 ou exceção). Sucesso sem carga ('sem_mudanca') continua com atualizar_fontes.ps1;
  - --simular e --verificar não registram nada (prometem não gravar; uma falha de leitura na comparação não é falha da carga);
  - a tabela vem de --destino ou do config.yaml da fonte (<grupo>/<fonte>/config.yaml: destino_padrao e as chaves destino);
    script sem config ou sem destino (utilitários de infra/, por exemplo) não registra;
  - catalogo.registrar_tentativa não duplica: se a carga já registrou a tentativa, ela não grava de novo;
  - falha ao registrar só vira aviso: nunca troca o erro original do pipeline nem o código de saída.
"""
import os
import runpy
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import yaml


def destinos(script, argv):
    """Tabelas que o pipeline alimenta: --destino X (se veio) ou o que o config.yaml da fonte declara."""
    for i, a in enumerate(argv):
        if a == "--destino" and i + 1 < len(argv):
            return [argv[i + 1]]
        if a.startswith("--destino="):
            return [a.split("=", 1)[1]]
    pasta = Path(script).resolve().parent
    config = pasta.parent / "config.yaml" if pasta.name == "scripts" else None
    if not config or not config.is_file():
        return []
    try:
        cfg = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
    except Exception:
        return []
    achados = []

    def andar(no):
        if isinstance(no, dict):
            for k, v in no.items():
                if k in ("destino_padrao", "destino") and isinstance(v, str) and "." in v:
                    achados.append(v)
                else:
                    andar(v)
        elif isinstance(no, list):
            for v in no:
                andar(v)

    andar(cfg)
    return list(dict.fromkeys(achados))


def registrar_falha(script, argv, motivo, inicio):
    if "--simular" in argv or "--verificar" in argv:
        return
    tabelas = destinos(script, argv)
    if not tabelas:
        return
    pipeline = Path(script).stem
    try:
        from dwlib.db import conectar
        with conectar() as conn, conn.cursor() as cur:
            for t in tabelas:
                cur.execute("SELECT catalogo.registrar_tentativa(%s, %s, 'falhou', %s, %s)", (t, pipeline, motivo[:600], inicio))
        print(f"[dwlib.rodar] falha enviada a catalogo.tentativas_fonte (a carga, se abriu, ja a registrou): {', '.join(tabelas)}", file=sys.stderr, flush=True)
    except Exception as e:  # o banco também pode estar fora; o erro que importa é o do pipeline
        print(f"[dwlib.rodar] AVISO: nao consegui registrar a falha ({str(e).splitlines()[0] if str(e) else type(e).__name__})",
              file=sys.stderr, flush=True)


def main():
    if len(sys.argv) < 2:
        print("uso: python -m dwlib.rodar <script.py> [argumentos]", file=sys.stderr)
        return 2
    script, argv = sys.argv[1], sys.argv[2:]
    if not script.endswith(".py"):  # ex.: `etl -c "..."` ou `etl -m modulo`: comportamento do python puro
        os.execvp(sys.executable, [sys.executable] + sys.argv[1:])
    if not os.path.isfile(script):
        print(f"script nao encontrado: {script}", file=sys.stderr)
        return 2
    inicio = datetime.now(timezone.utc)
    sys.argv = [script] + argv
    sys.path.insert(0, str(Path(script).resolve().parent))
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as e:
        codigo = e.code
        if codigo not in (None, 0):
            motivo = f"saiu com codigo {codigo}" if isinstance(codigo, int) else str(codigo)
            registrar_falha(script, argv, motivo, inicio)
        raise
    except KeyboardInterrupt:
        raise
    except BaseException as e:
        traceback.print_exc()
        sys.stderr.flush()
        registrar_falha(script, argv, f"{type(e).__module__}.{type(e).__name__}: {e}".removeprefix("builtins."), inicio)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
