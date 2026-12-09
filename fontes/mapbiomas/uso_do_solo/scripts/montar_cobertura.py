"""Monta o COG de um ano da cobertura do MapBiomas (Coleção 11) a partir dos arquivos exportados pelo Earth Engine (exportar_cobertura.py).

Passos:
  1. acha os arquivos `<prefixo>*.tif` na pasta do Google Drive sincronizada no computador (config.yaml, `pasta_drive`);
  2. copia para bruto/ (a fonte da verdade é este disco; o Drive é só o caminho de entrega);
  3. junta as partes (VRT), reprojeta para SIRGAS 2000 (EPSG:4674) pelo vizinho mais próximo e grava o COG em processado/,
     com o mesmo nome e as mesmas opções dos anos que já estão lá (LZW, PREDICTOR=2, blocos de 256, visões gerais).

Uso (no computador, com o GDAL do QGIS):
    python montar_cobertura.py --ano 2020 [--drive "G:/Meu Drive"] [--gdal "C:/Program Files/QGIS 3.44.14"] [--simular]
Não apaga nada do Drive: a pasta de entrega fica para o usuário limpar.
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys

import yaml

AQUI = os.path.dirname(os.path.abspath(__file__))
FONTE = os.path.normpath(os.path.join(AQUI, ".."))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ano", type=int, required=True)
    ap.add_argument("--drive", default=os.environ.get("DRIVE_DIR", "G:/Meu Drive"))
    ap.add_argument("--gdal", default=os.environ.get("QGIS_DIR", "C:/Program Files/QGIS 3.44.14"))
    ap.add_argument("--simular", action="store_true")
    a = ap.parse_args()

    cfg = yaml.safe_load(open(os.path.join(FONTE, "config.yaml"), encoding="utf-8"))
    prefixo = cfg["prefixo"].format(ano=a.ano)
    partes = sorted(glob.glob(os.path.join(a.drive, cfg["pasta_drive"], prefixo + "*.tif")))
    if not partes:
        sys.exit(f"Nenhum arquivo {prefixo}*.tif em {os.path.join(a.drive, cfg['pasta_drive'])} (a sincronização do Drive terminou?).")
    bruto = os.path.join(FONTE, "bruto", str(a.ano))
    vrt = os.path.join(bruto, prefixo + ".vrt")
    cog = os.path.join(FONTE, "processado", prefixo + "_cog.tif")
    print(f"{len(partes)} parte(s) no Drive -> {bruto}\nCOG -> {cog}")
    if os.path.exists(cog):
        sys.exit("O COG já existe; apague-o à mão se quiser refazer.")
    if a.simular:
        return

    os.makedirs(bruto, exist_ok=True)
    locais = []
    for p in partes:
        destino = os.path.join(bruto, os.path.basename(p))
        if not os.path.exists(destino) or os.path.getsize(destino) != os.path.getsize(p):
            shutil.copy2(p, destino)
        locais.append(destino)
    print("copiados para bruto/:", len(locais), flush=True)

    env = dict(os.environ, PROJ_LIB=os.path.join(a.gdal, "share", "proj"))
    binario = lambda nome: os.path.join(a.gdal, "bin", nome)
    subprocess.run([binario("gdalbuildvrt.exe"), vrt, *locais], check=True, env=env)
    subprocess.run([binario("gdalwarp.exe"), "-t_srs", f"EPSG:{cfg['srid_cog']}", "-r", "near", "-of", "COG",
                    "-co", "COMPRESS=LZW", "-co", "PREDICTOR=2", "-co", "RESAMPLING=NEAREST", "-co", "BLOCKSIZE=256",
                    "-co", "BIGTIFF=IF_SAFER", "-wo", "NUM_THREADS=ALL_CPUS", "-multi", vrt, cog], check=True, env=env)
    subprocess.run([binario("gdalinfo.exe"), "-noct", cog], check=True, env=env, stdout=subprocess.DEVNULL)
    print("ok:", cog, f"{os.path.getsize(cog) / 1e9:.2f} GB")


if __name__ == "__main__":
    main()
