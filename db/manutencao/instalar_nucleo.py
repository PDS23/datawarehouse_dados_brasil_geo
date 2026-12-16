"""Carrega o núcleo de uma instalação nova: o que as demais fontes pressupõem (municípios com a malha, estados e biomas) e a chave do hash de CPF.

É o passo "dados básicos" do instalador (Instalar.cmd). Roda no contêiner dos pipelines (papel `etl`), depois da estrutura do banco e da senha do `etl`:

    .\\infra\\scripts\\dw.ps1 etl db/manutencao/instalar_nucleo.py             # carrega o que falta
    .\\infra\\scripts\\dw.ps1 etl db/manutencao/instalar_nucleo.py --simular   # mostra o plano e roda os pipelines em --simular (nada é gravado)

O que faz, na ordem:
  1. chave do HMAC do CPF (documento.py): se não existe (nem a variável DW_CHAVE_HASH_CPF nem o arquivo em fontes/ibama/embargos/segredo/), cria uma chave aleatória.
     Sem ela, as fontes que trazem CPF (ICMBio, SEMA-MT, MTE) recusam a carga. A chave nunca é impressa. GUARDE uma cópia dela: se a perder, o mesmo CPF passa a
     gerar outro hash e os cruzamentos com o que já foi carregado deixam de casar (o arquivo está no .gitignore, fora do repositório e dos backups do banco).
  2. cada fonte com `nucleo: true` no fonte.yaml, usando `comando_instalacao` se houver (senão `comando`). Uma fonte do núcleo que já tem dado é pulada,
     então rodar de novo não baixa nada à toa. Se uma falha, as seguintes ainda rodam e o código de saída é 1.
  3. no fim imprime `NUCLEO_CARREGADO=<ids>`: o instalador usa essa linha para marcar as fontes como ativas (este papel não escreve em catalogo.fontes_config).
"""
import argparse
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gerar_registro_fontes as manifestos  # noqa: E402  (a mesma leitura e validação dos manifestos)

RAIZ = manifestos.RAIZ
sys.path.insert(0, str(RAIZ / "pipelines"))
from dwlib import documento  # noqa: E402

MIN_MUNICIPIOS_COM_MALHA = 5000      # o Brasil tem ~5.570 municípios; abaixo disso a malha não foi carregada


def garantir_chave_cpf(simular):
    if documento.chave() is not None:
        print("chave do hash de CPF: já existe (não foi alterada)")
        return
    if simular:
        print(f"chave do hash de CPF: seria criada em {documento.ARQUIVO_CHAVE.relative_to(RAIZ).as_posix()} (simulação)")
        return
    documento.ARQUIVO_CHAVE.parent.mkdir(parents=True, exist_ok=True)
    documento.ARQUIVO_CHAVE.write_text(secrets.token_hex(32), encoding="utf-8")
    print(f"chave do hash de CPF: criada em {documento.ARQUIVO_CHAVE.relative_to(RAIZ).as_posix()} (valor não exibido). Guarde uma cópia dela.")


def ja_carregada(conn, m):
    """True se todas as tabelas da fonte já têm dado (estados vêm prontos da estrutura; municípios só contam com a malha)."""
    with conn.cursor() as cur:
        for t in m["tabelas"]:                       # os nomes passaram pela validação do manifesto (schema.tabela, só a-z 0-9 _)
            if t == "dim.estados":
                continue
            if t == "dim.municipios":
                cur.execute("SELECT count(*) FROM dim.municipios WHERE geom IS NOT NULL")
                minimo = MIN_MUNICIPIOS_COM_MALHA
            else:
                cur.execute(f"SELECT count(*) FROM {t}")
                minimo = 1
            if cur.fetchone()[0] < minimo:
                return False
    return True


def ordem(nucleo):
    """Municípios primeiro (os demais a pressupõem), depois pelas dependências declaradas e pelo id."""
    por_id = {m["id"]: m for m in nucleo}
    saida, vistos = [], set()

    def visitar(m):
        if m["id"] in vistos:
            return
        vistos.add(m["id"])
        for d in m.get("depende_de") or []:
            if d in por_id:
                visitar(por_id[d])
        saida.append(m)

    for m in sorted(nucleo, key=lambda m: (m["id"] != "ibge_municipios", m["id"])):
        visitar(m)
    return saida


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--simular", action="store_true", help="mostra o plano e roda os pipelines com --simular (nada é gravado)")
    args = ap.parse_args()

    todos, erros = manifestos.ler_manifestos()
    if erros:
        print("manifestos com problemas:", *erros, sep="\n  - ")
        return 1
    nucleo = ordem([m for m in todos if m.get("nucleo")])
    print(f"núcleo: {', '.join(m['id'] for m in nucleo)}")
    garantir_chave_cpf(args.simular)

    falhas, prontas = [], []
    with psycopg.connect("") as conn:                # PGHOST, PGUSER (etl), PGPASSWORD e PGDATABASE vêm do ambiente do contêiner
        for i, m in enumerate(nucleo, start=1):
            print(f"\n[{i}/{len(nucleo)}] {m['nome']}", flush=True)
            if not args.simular and ja_carregada(conn, m):
                print("  já carregada: nada a fazer", flush=True)
                prontas.append(m["id"])
                continue
            cmd = m.get("comando_instalacao") or m["comando"]
            est = m["estimativa"]["minutos"]
            print(f"  carregando (de {est[0]} a {est[1]} min)...", flush=True)
            inicio = time.time()
            r = subprocess.run([sys.executable, "-m", "dwlib.rodar", *cmd] + (["--simular"] if args.simular else []), cwd=RAIZ, env=os.environ.copy())
            minutos = (time.time() - inicio) / 60
            if r.returncode != 0:
                print(f"  FALHOU (código {r.returncode}, {minutos:.1f} min)", flush=True)
                falhas.append(m["nome"])
            else:
                print(f"  ok ({minutos:.1f} min)", flush=True)
                prontas.append(m["id"])
    if prontas and not args.simular:
        print("NUCLEO_CARREGADO=" + ",".join(prontas))     # o instalador (PowerShell) marca estas fontes como ativas em catalogo.fontes_config
    if falhas:
        print("\nnúcleo incompleto, falharam: " + "; ".join(falhas))
        return 1
    print("\nnúcleo pronto")
    return 0


if __name__ == "__main__":
    sys.exit(main())
