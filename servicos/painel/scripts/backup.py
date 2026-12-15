"""Backup do banco feito pelo executor do painel: pg_dump (formato diretório, paralelo) pela rede, como o papel `backup` (só leitura).

Grava na pasta de backups o mesmo formato de db/manutencao/backup_banco.ps1: <AAAAMMDD-HHMMSS>[-etiqueta]/{dump/, globals.sql, MANIFESTO.txt}.
O dump nasce em <nome>.parcial e só vira <nome> depois de conferido; quem lista (o painel, o backup_banco.ps1) distingue o parcial.

Diferenças em relação ao backup_banco.ps1 (que roda no computador e usa o socket local do dw-postgis):
  - globals.sql sai com --no-role-passwords: o papel `backup` não é superusuário e não lê os hashes de senha. Numa restauração, os logins voltam sem senha
    e as senhas precisam ser definidas de novo (\\password). O dump dos dados é completo e igual.
  - não faz a cópia externa nem aplica retenção nela (isso fica com o backup_banco.ps1 no computador, e com as configurações do painel em fase futura).
"""
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path


class BackupFalhou(Exception):
    pass


def _tamanho(pasta: Path) -> int:
    total = 0
    for raiz, _, arquivos in os.walk(pasta):
        for a in arquivos:
            try:
                total += os.path.getsize(os.path.join(raiz, a))
            except OSError:
                pass
    return total


def _ultimo_tamanho_gb(pasta: Path):
    melhor = None
    for d in sorted(pasta.iterdir(), reverse=True):
        m = d / "MANIFESTO.txt"
        if d.is_dir() and not d.name.endswith(".parcial") and m.is_file():
            for linha in m.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                if linha.startswith("tamanho_gb:"):
                    try:
                        melhor = float(linha.split(":", 1)[1].strip().replace(",", "."))
                    except ValueError:
                        pass
                    return melhor
    return melhor


def _rodar(log, cmd, env, rotulo, acompanhar: Path | None = None):
    """Roda um comando mandando a saída para o log. Se `acompanhar` vier, registra o tamanho da pasta a cada 30 s."""
    log(f"$ {rotulo}")
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    ultimo = time.time()
    saida = []
    t = threading.Thread(target=lambda: [saida.append(l.rstrip()) for l in p.stdout], daemon=True)
    t.start()
    while p.poll() is None:
        time.sleep(1)
        if acompanhar is not None and time.time() - ultimo >= 30:
            ultimo = time.time()
            log(f"  em andamento: {_tamanho(acompanhar) / 1024 ** 3:.2f} GB gravados")
    t.join(timeout=5)
    for l in saida[-40:]:
        log("  " + l)
    if p.returncode != 0:
        raise BackupFalhou(f"{cmd[0]} terminou com código {p.returncode}")


def fazer_backup(log, pasta: str, etiqueta, host, porta, banco, senha, paralelo=4):
    if not senha:
        raise BackupFalhou("BACKUP_PASSWORD não está definida no executor: rode infra/scripts/senha_papel_servico.ps1 -Papel backup -Variavel BACKUP_PASSWORD e suba o painel de novo")
    destino = Path(pasta)
    if not destino.is_dir():
        raise BackupFalhou(f"a pasta de backups {pasta} não existe no executor (DW_BACKUP_DIR)")
    if etiqueta and not re.fullmatch(r"[A-Za-z0-9-]{1,30}", etiqueta):
        raise BackupFalhou("etiqueta inválida")
    # espaço: o último backup completo (+15%), ou 5 GB se não há nenhum
    ultimo = _ultimo_tamanho_gb(destino)
    precisa = (ultimo * 1.15 if ultimo else 5.0) * 1024 ** 3
    livre = shutil.disk_usage(destino).free
    log(f"espaço livre: {livre / 1024 ** 3:.1f} GB; necessário: {precisa / 1024 ** 3:.1f} GB (último backup: {ultimo if ultimo else 'nenhum'} GB)")
    if livre < precisa:
        raise BackupFalhou("espaço insuficiente na pasta de backups")

    inicio = datetime.now()
    carimbo = inicio.strftime("%Y%m%d-%H%M%S")
    nome = f"{carimbo}-{etiqueta}" if etiqueta else carimbo
    parcial = destino / f"{nome}.parcial"
    final = destino / nome
    parcial.mkdir()
    env = {**os.environ, "PGPASSWORD": senha}
    for k in ("ETL_PASSWORD",):
        env.pop(k, None)
    conexao = ["-h", host, "-p", str(porta), "-U", "backup", "-w"]
    try:
        _rodar(log, ["pg_dump", *conexao, "-d", banco, "-Fd", "-j", str(paralelo), "-f", str(parcial / "dump")], env,
               f"pg_dump -Fd -j {paralelo} -d {banco}", acompanhar=parcial / "dump")
        _rodar(log, ["pg_dumpall", *conexao, "-l", banco, "--globals-only", "--no-role-passwords", "-f", str(parcial / "globals.sql")], env,
               "pg_dumpall --globals-only --no-role-passwords")
        # confere: o índice do dump lista as tabelas com dados
        r = subprocess.run(["pg_restore", "-l", str(parcial / "dump")], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise BackupFalhou("pg_restore -l não conseguiu ler o dump: " + r.stderr.strip()[:300])
        com_dados = sum(1 for l in r.stdout.splitlines() if " TABLE DATA " in l)
        if com_dados == 0:
            raise BackupFalhou("o dump não lista nenhuma tabela com dados")
        fim = datetime.now()
        gb = _tamanho(parcial) / 1024 ** 3
        minutos = (fim - inicio).total_seconds() / 60
        vir = lambda x: str(x).replace(".", ",")
        manifesto = "\n".join([
            f"backup:      {nome}", f"etiqueta:    {etiqueta or ''}", f"inicio:      {inicio:%d/%m/%Y %H:%M:%S}", f"fim:         {fim:%d/%m/%Y %H:%M:%S}",
            f"duracao_min: {vir(round(minutos, 1))}", f"tamanho_gb:  {vir(round(gb, 2))}", f"tabelas_com_dados: {com_dados}",
            "modo:        painel (rede, papel backup)", "globals:     sem senhas de papéis (--no-role-passwords)"]) + "\n"
        (parcial / "MANIFESTO.txt").write_text(manifesto, encoding="utf-8")
        parcial.rename(final)
    except BaseException:
        log(f"o backup falhou; a pasta {parcial.name} foi mantida para inspeção (apague à mão se não precisar)")
        raise
    return f"backup {nome}: {gb:.2f} GB, {com_dados} tabelas com dados, {minutos:.1f} min"
