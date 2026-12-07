# db/ — o banco de dados (núcleo do projeto)

PostgreSQL 18 com PostGIS 3.6. O banco é o produto; tudo o mais (pipelines, servidor MCP, GeoServer) lê ou grava nele. Esta pasta guarda o que define e mantém o banco:
o SQL de administração, o diagrama do esquema com a descrição de cada coluna, o prazo de retenção e as rotinas de manutenção. As tabelas de cada fonte ficam no `sql/` da própria
fonte, em [`fontes/`](../fontes/); as convenções (schemas, nomes, versionamento) estão em [`docs/ARQUITETURA.md`](../docs/ARQUITETURA.md).

```
db/
├── LEIAME_db.md
├── esquema/                       SQL de administração (rodar como administrador do banco)
│   ├── etl_base.sql                 papel de serviço `etl`, registro de cargas (`catalogo.cargas`) e permissões base
│   ├── versoes_banco.sql            versão por fonte e versão do banco (`catalogo.versoes_*`)
│   ├── versao_na_fonte.sql          versão publicada pelo próprio órgão (edição, data de publicação), distinta da data da coleta
│   ├── retencao.sql · manutencao.sql  permissões da retenção e da manutenção (ANALYZE)
│   ├── views_geoserver.sql          views `vetorial.v_*` publicadas no GeoServer (só versão vigente, sem dado pessoal)
│   ├── prodes_tipar_geometria.sql · ajustes_2026-10-15.sql   ajustes pontuais já aplicados
├── diagrama/
│   ├── descricoes_colunas.yaml      o que é cada coluna e de onde vem (vira comentário no banco e balão do diagrama); lista `colunas_pessoais`
│   ├── modelo_banco.json · .svg · _pagina.html   diagrama do esquema, GERADO do catálogo do PostgreSQL
├── retencao.yaml                  prazo da retenção das versões fechadas dos espelhos (hoje 30 dias)
└── manutencao/
    ├── backup_banco.ps1             pg_dump em formato de diretório, conferido, com retenção e cópia externa opcional
    ├── limpar_versoes_fechadas.py   retenção: apaga, depois do prazo, o que a fonte retirou e não voltou; sem --apagar só relata
    ├── gerar_diagrama_banco.py      lê o catálogo do PostgreSQL e gera o diagrama
    └── aplicar_descricoes_colunas.py  grava as descrições de `descricoes_colunas.yaml` como comentários no banco
```

## Rotinas

```powershell
.\infra\scripts\dw.ps1 backup [etiqueta]                                          # backup conferido (db/manutencao/backup_banco.ps1)
.\infra\scripts\dw.ps1 etl db/manutencao/limpar_versoes_fechadas.py               # retenção em modo relatório (--apagar para valer)
.\infra\scripts\dw.ps1 etl db/manutencao/gerar_diagrama_banco.py                  # regenera o diagrama do esquema
.\infra\scripts\dw.ps1 etl db/manutencao/aplicar_descricoes_colunas.py            # YAML das descrições -> descricoes_colunas.sql
.\infra\scripts\dw.ps1 psql -Arquivo db\diagrama\descricoes_colunas.sql           # aplica os comentários no banco
```

Depois de criar, alterar ou remover tabela, view ou chave estrangeira: descreva toda coluna nova em `diagrama/descricoes_colunas.yaml`, aplique as descrições e regenere o diagrama.
Coluna com dado pessoal entra em `colunas_pessoais` (fica fora do servidor MCP e do GeoServer).
