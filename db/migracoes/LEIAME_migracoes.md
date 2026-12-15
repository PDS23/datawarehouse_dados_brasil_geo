# Migrações do esquema

Cada arquivo desta pasta é **uma mudança na estrutura do banco** (tabela, coluna, índice, view, função, permissão) que quem já tem o banco instalado precisa receber.
`db/manutencao/migrar_esquema.ps1` aplica, em ordem, as que ainda não foram aplicadas naquele banco e registra cada uma em `catalogo.migracoes`.

A pasta começa vazia: o esquema de hoje é a base. Uma instalação nova (`db/instalar.ps1`) já nasce com a estrutura mais recente e marca todas as migrações da pasta como aplicadas.

## Como escrever uma migração

- **Nome**: `NNNN_descricao_curta.sql` (quatro dígitos, letras minúsculas, números e `_`). O número manda na ordem: `0001_...`, `0002_...`.
- **Uma migração, uma mudança**, escrita para rodar **uma única vez** (o script a executa numa transação só: se algo falhar, nada fica pela metade).
- **Sem `BEGIN` nem `COMMIT`** no arquivo (o script já abre e fecha a transação). Comandos que não rodam em transação (`CREATE INDEX CONCURRENTLY`, `VACUUM`) não cabem aqui.
- **Nunca edite uma migração já publicada**: quem a aplicou ficaria diferente de quem a aplica agora. O script avisa se o conteúdo mudou depois de aplicada. Para corrigir, escreva uma migração nova.
- **Mantenha também o esquema novo em `db/esquema/` (ou no SQL da fonte)**, para a instalação do zero nascer igual a quem migrou.
- Coluna ou tabela nova segue as regras de sempre: descrição em `db/diagrama/descricoes_colunas.yaml`, diagrama regenerado e permissões do servidor MCP.

## Como aplicar

```powershell
.\db\manutencao\migrar_esquema.ps1 -Status     # lista aplicadas e pendentes, sem mudar nada
.\db\manutencao\migrar_esquema.ps1 -Simular    # mostra o que rodaria
.\db\manutencao\migrar_esquema.ps1             # aplica as pendentes (faça um backup antes)
```

O caminho completo de uma atualização (código novo, backup, migrações, reinício dos serviços) é `.\infra\scripts\atualizar_sistema.ps1`.
