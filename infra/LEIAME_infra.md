# infra/ — implantação: Docker, rede e rotinas de operação

Só o que **sobe e opera** o projeto: a stack em Docker (PostgreSQL 18 + PostGIS 3.6 e GeoServer), o contêiner que roda os pipelines (`etl`), o contêiner do servidor
de consulta por IA e os atalhos de operação. O que é do banco (SQL, esquema, retenção, backup) está em [`db/`](../db/); os pipelines, em [`pipelines/`](../pipelines/LEIAME_pipelines.md);
o GeoServer (estilos e publicação), em [`servicos/geoserver/`](../servicos/geoserver/LEIAME_geoserver.md). Visão geral do projeto: [README](../README.md).

```
infra/
├── LEIAME_infra.md
├── docker-compose.stack.yml         PostGIS (dw-postgis) e GeoServer 2.28.2 (dw-geoserver), versões fixas
├── docker-compose.etl.yml           contêiner `etl` (Python 3.13) que roda os pipelines de coleta (Dockerfile em pipelines/docker/)
├── docker-compose.consulta_ia.yml   servidor MCP de consulta por IA (Dockerfile em servicos/consulta_ia/docker/)
├── docker-compose.painel.yml        painel de administração do banco, só em 127.0.0.1, e o executor das tarefas pedidas nele (Dockerfiles em servicos/painel/docker/; sobe com scripts/painel.ps1)
├── .env.example                     modelo (copiar para .env; o .env nunca é versionado)
├── dw.local.ps1.exemplo             modelo da configuração local (pastas do Drive); copiar para dw.local.ps1, que não é versionado
└── scripts/
    ├── dw.ps1                           comandos do dia a dia: consulta (somente leitura), psql, etl, backup, status, sync-drive
    ├── registrar_tarefa_atualizacao.ps1 registra a atualização periódica no Agendador de Tarefas do Windows (domingos alternados, 00:10)
    ├── criar_papel_etl.ps1              cria o papel de serviço `etl` com senha aleatória, sem exibi-la
    └── senha_papel_servico.ps1          troca a senha de um papel de serviço sem exibi-la
```

## Subir a stack

```powershell
cd infra
Copy-Item .env.example .env      # depois editar as senhas no .env
docker compose -f docker-compose.stack.yml up -d
docker compose -f docker-compose.stack.yml logs -f    # esperar "Server startup" e sair com Ctrl+C
```

Os pipelines rodam no contêiner `etl` (`docker-compose.etl.yml`), de preferência pelo atalho `scripts/dw.ps1 etl <script> [opções]`; o guia está em
[`pipelines/LEIAME_pipelines.md`](../pipelines/LEIAME_pipelines.md). Painel do GeoServer (usuário e senha do `.env`):
`http://localhost:8080/geoserver` (as portas ficam presas em `127.0.0.1` por padrão).

## Configuração local (Drive)

`dw.ps1 sync-drive` (espelho do repositório) e `db/manutencao/backup_banco.ps1 -CopiarDrive` (cópia externa dos backups) precisam saber onde fica o Drive neste computador. Nada disso
vai para o git: copie `dw.local.ps1.exemplo` para `dw.local.ps1` e ajuste as duas pastas (`$DW_DriveEspelho`, `$DW_DriveBackup`), ou defina as variáveis de ambiente `DW_DRIVE_ESPELHO` e
`DW_DRIVE_BACKUP`. Sem isso, os dois comandos param com uma mensagem dizendo o que falta.

## Decisões

- **Portas presas em `127.0.0.1` por padrão.** Expor numa rede privada é opt-in
  (`GEOSERVER_BIND_IP` e `POSTGRES_BIND_IP` no `.env`), junto com uma regra de firewall
  restrita a essa rede.
- **Configuração do GeoServer em volume nomeado** (`geoserver_data`), não em
  pasta do projeto: pastas sincronizadas na nuvem travam arquivos pequenos
  escritos o tempo todo. Backup/migração: exportar o volume (`tar`) em vez
  de copiar pasta.
- **Rasters montados somente leitura** direto de `fontes/mapbiomas/` e `fontes/elevacao/`.
  Os arquivos precisam estar de fato no disco: arquivo só-online (placeholder
  de pasta sincronizada) quebra o bind mount.
- **Sem extensões por enquanto.** WMS/WFS/WCS, GeoTIFF e o datastore PostGIS
  já vêm no GeoServer. Extensões só quando houver necessidade medida.
