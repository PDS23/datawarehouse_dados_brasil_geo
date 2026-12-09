"""Exporta do Google Earth Engine um ano da cobertura e uso da terra do MapBiomas Brasil (Coleção 11, 30 m), Brasil inteiro.

O MapBiomas suspendeu o download direto e o bucket público passou a recusar o acesso; o asset público no Earth Engine é o caminho que resta.
A exportação vai para uma pasta do Google Drive (config.yaml, `pasta_drive`), na grade nativa do asset (EPSG:4326, ~30 m), em GeoTIFF
otimizado para nuvem. O Earth Engine divide o Brasil em alguns arquivos; o passo seguinte (montar_cobertura.py) junta, reprojeta para
SIRGAS 2000 e grava o COG em processado/.

Uso (roda no computador, fora do contêiner, porque precisa da credencial do Earth Engine do usuário):
    EE_PROJECT=<projeto do Google Cloud> python exportar_cobertura.py --ano 2020            # dispara e acompanha
    EE_PROJECT=<projeto> python exportar_cobertura.py --ano 2020 --simular                   # só mostra o que faria
Requisitos: earthengine-api e PyYAML; credencial criada antes com `earthengine authenticate`.
"""
import argparse
import os
import sys
import time

import ee
import yaml

AQUI = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ano", type=int, required=True)
    ap.add_argument("--simular", action="store_true", help="mostra o que seria exportado, sem disparar")
    ap.add_argument("--sem-acompanhar", action="store_true", help="dispara e sai, sem esperar o fim")
    a = ap.parse_args()

    cfg = yaml.safe_load(open(os.path.join(AQUI, "..", "config.yaml"), encoding="utf-8"))
    projeto = os.environ.get("EE_PROJECT")
    if not projeto:
        sys.exit("Defina EE_PROJECT com o projeto do Google Cloud usado no Earth Engine.")
    ee.Initialize(project=projeto)

    banda = cfg["banda"].format(ano=a.ano)
    img = ee.Image(cfg["asset"])
    if banda not in img.bandNames().getInfo():
        sys.exit(f"O asset não tem a banda {banda}.")
    img = img.select(banda).toUint8()
    proj = img.projection().getInfo()
    regiao = ee.Image(cfg["asset"]).geometry()
    prefixo = cfg["prefixo"].format(ano=a.ano)
    print(f"asset: {cfg['asset']}\nbanda: {banda}\ngrade: {proj['crs']} {proj['transform']}\ndestino: Drive/{cfg['pasta_drive']}/{prefixo}*.tif")
    if a.simular:
        return

    tarefa = ee.batch.Export.image.toDrive(
        image=img, description=prefixo.replace("-", "_"), folder=cfg["pasta_drive"], fileNamePrefix=prefixo,
        region=regiao, crs=proj["crs"], crsTransform=proj["transform"], maxPixels=int(cfg["max_pixels"]),
        fileFormat="GeoTIFF", formatOptions={"cloudOptimized": True})
    tarefa.start()
    print(f"tarefa {tarefa.id} disparada em {time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)
    if a.sem_acompanhar:
        return
    while True:
        st = tarefa.status()
        estado = st.get("state")
        print(f"{time.strftime('%H:%M:%S')} {estado}", flush=True)
        if estado in ("COMPLETED", "FAILED", "CANCELLED"):
            if estado != "COMPLETED":
                sys.exit(f"a exportação terminou como {estado}: {st.get('error_message', '')}")
            print("arquivos:", st.get("destination_uris"))
            return
        time.sleep(120)


if __name__ == "__main__":
    main()
