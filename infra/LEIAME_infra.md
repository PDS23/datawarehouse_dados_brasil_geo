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
├── docker-compose.airflow.yml       módulo opcional Apache Airflow (servicos/airflow), em 127.0.0.1:8089, com banco de metadados próprio; sobe com scripts/airflow.ps1
├── docker-compose.painel.yml        painel de administração do banco, só em 127.0.0.1, e o executor das tarefas pedidas nele (Dockerfiles em servicos/painel/docker/; sobe com scripts/painel.ps1)
├── .env.example                     modelo (copiar para .env; o .env nunca é versionado; o instalador guiado o gera sozinho)
├── postgres/pg_hba.padrao.conf      regras de entrada do banco (modelo; o instalador o copia para postgres/pg_hba.conf, que é local e não é versionado)
├── dw.local.ps1.exemplo             modelo da configuração local (pastas opcionais: cópia externa dos backups e espelho do repositório); copiar para dw.local.ps1, que não é versionado
└── scripts/
    ├── dw.ps1                           comandos do dia a dia: consulta (somente leitura), psql, etl, backup, status, sync-drive
    ├── airflow.ps1                      sobe, para e acompanha o módulo opcional Airflow (veja servicos/airflow/LEIAME_airflow.md)
    ├── atualizar_sistema.ps1            atualiza esta instalação: código novo (git), backup, migrações do esquema e reinício dos serviços (veja db/LEIAME_db.md)
    ├── registrar_tarefa_atualizacao.ps1 registra a atualização periódica no Agendador de Tarefas do Windows (domingos alternados, 00:10)
    ├── instalar_dw.ps1                  o instalador guiado (chamado por Instalar.cmd, na raiz): Docker, configuração, banco, estrutura, administrador, dados básicos e painel
    ├── criar_papel_etl.ps1              cria o papel de serviço `etl` com senha aleatória, sem exibi-la
    └── senha_papel_servico.ps1          troca a senha de um papel de serviço sem exibi-la
```

## Subir a stack

O caminho recomendado é o **instalador guiado**: dois cliques em `Instalar.cmd` (raiz do repositório), que faz tudo abaixo e mais (veja o README, seção Instalação). Os comandos a seguir são o jeito manual.

```powershell
cd infra
Copy-Item .env.example .env      # depois editar as senhas no .env
docker compose -f docker-compose.stack.yml up -d
docker compose -f docker-compose.stack.yml logs -f    # esperar "Server startup" e sair com Ctrl+C
```

Os pipelines rodam no contêiner `etl` (`docker-compose.etl.yml`), de preferência pelo atalho `scripts/dw.ps1 etl <script> [opções]`; o guia está em
[`pipelines/LEIAME_pipelines.md`](../pipelines/LEIAME_pipelines.md). Painel do GeoServer (usuário e senha do `.env`):
`http://localhost:8080/geoserver` (as portas ficam presas em `127.0.0.1` por padrão).

## Configuração local (opcional)

Duas coisas dependem de pastas que só quem cuida do banco conhece, e nenhuma é obrigatória:

- **Cópia externa dos backups** (`db/manutencao/backup_banco.ps1 -CopiarExterno`): uma segunda cópia de cada backup num lugar fora do disco principal, para o caso de ele estragar. O lugar é
  **escolha de quem cuida do banco**: outro disco, pendrive, pasta de rede ou pasta de um serviço de nuvem. Sem destino configurado, nenhuma cópia externa é feita e o banco funciona igual.
- **Espelho do repositório** (`dw.ps1 sync-drive`): copia só código e documentação para uma pasta de nuvem, se você quiser.

Nada disso vai para o git: copie `dw.local.ps1.exemplo` para `dw.local.ps1` e ajuste `$DW_BackupExterno` e/ou `$DW_DriveEspelho`, ou defina as variáveis de ambiente `DW_BACKUP_EXTERNO` e
`DW_DRIVE_ESPELHO`. Os nomes antigos (`-CopiarDrive`, `$DW_DriveBackup`, `DW_DRIVE_BACKUP`) continuam valendo. Se você pedir a cópia externa sem destino, o comando para com uma mensagem dizendo o que falta.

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
