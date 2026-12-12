# Painel de administração do banco

Interface web para quem administra o banco **sem programar**: ver o estado de cada fonte de dados, os backups e o espaço usado. Hoje (fase 2) o painel
**só lê**. Mudar a configuração das fontes, atualizar e fazer backup pelo painel chegam nas próximas fases.

## Quem entra

O painel **não tem senha própria**. A pessoa entra com o login do banco de dados dela, e só passa se esse login for membro do grupo `administradores`.
O que cada pessoa pode fazer é o que o banco permite a ela. Não existe usuário nem senha padrão.

- O grupo é criado na instalação (`db/esquema/administracao.sql`).
- O login de cada administrador é criado com `db/manutencao/novo_administrador.sql`; a senha é definida de forma interativa (comandos no cabeçalho do arquivo).
- A senha digitada fica só na memória do servidor, durante a sessão (60 minutos sem uso); nunca vai para o cookie. Reiniciar o painel encerra as sessões.
- 5 falhas de login seguidas travam novas tentativas por 5 minutos.

## Subir

```powershell
.\infra\scripts\painel.ps1 up        # na primeira vez constrói a imagem; depois abra http://127.0.0.1:8088
.\infra\scripts\painel.ps1 restart   # depois de mudar o código (o repositório é montado, não copiado)
.\infra\scripts\painel.ps1 logs
.\infra\scripts\painel.ps1 down
```

O painel escuta **só em `127.0.0.1`** desta máquina. Abri-lo para outras máquinas (Tailscale, proxy reverso) é decisão de quem instala e não vem pronto;
nesse caso use HTTPS, porque o login trafega pelo formulário. A pasta de backups (só para listar) vem de `$DW_BackupLocal` em `infra\dw.local.ps1`
(modelo: `dw.local.ps1.exemplo`) ou da variável `DW_BACKUP_DIR`.

## Telas

| Tela | O que mostra |
|---|---|
| Fontes | uma linha por fonte, agrupadas por tema: situação (em dia, atrasada, falhou, sem agenda, desativada, não instalada, bloqueada), agenda, linhas vigentes, última carga e última tentativa; filtro por situação |
| Detalhe da fonte | o que é, de onde vem, tabelas, comando, modo de carga, configuração desta instalação, últimas tentativas e últimas versões; se a última tentativa falhou, o erro aparece no topo |
| Backups | os backups da pasta (data, tipo, completo ou parcial, tamanho, duração) e o espaço livre do disco. Lê só o `MANIFESTO.txt`; nunca o `globals.sql` |
| Espaço | tamanho do banco, por schema e as maiores tabelas |

As situações vêm de `catalogo.v_estado_fontes` (ver `db/LEIAME_db.md`): o painel mostra o que o banco já registrou e não consulta as fontes na origem.

## Segurança em camadas

- contêiner sem privilégios: usuário não root, sistema de arquivos só de leitura, sem capacidades Linux, `no-new-privileges`;
- o repositório e a pasta de backups são montados **somente leitura**;
- o login do banco usado no painel é de leitura (`default_transaction_read_only` no papel) e só enxerga o catálogo;
- cabeçalhos: política de conteúdo restrita (sem script nem estilo de fora), sem cache, sem `Referer`, sem moldura;
- erros de login não dizem se a conta existe ou se falta o papel (o motivo vai só para o log do contêiner).

## Arquivos

| Caminho | O que é |
|---|---|
| `scripts/servidor.py` | rotas, sessões e login |
| `scripts/dados.py` | leituras do banco e do disco |
| `templates/`, `static/` | páginas e estilo |
| `config.yaml` | porta, tempo de sessão, limite de tentativas, pasta de backups |
| `docker/` | imagem (Python, FastAPI, psycopg) |
| `../../infra/docker-compose.painel.yml`, `../../infra/scripts/painel.ps1` | serviço e atalho para subir |
