# fontes/sisema_mg/areas_embargadas — áreas embargadas pelo Sisema (Minas Gerais)

Espelho versionado, em `vetorial.sisema_mg_areas_embargadas`, da camada **"Áreas embargadas pelo Sisema"** (`IDE:ide_2304_mg_areas_embargadas_sisema_pol`) da IDE-Sisema, a infraestrutura de dados
espaciais do Sistema Estadual de Meio Ambiente de Minas Gerais (SEMAD, IEF, IGAM, FEAM). **11.470 polígonos**, 7.723 autos de infração, fiscalizações de 1993 a 2026.
Mesma mecânica das outras fontes vivas (regras em `pipelines/dwlib/espelho.py`): polígono novo entra; alterado fecha a versão antiga e insere a nova; o que a camada deixa de publicar tem a versão
**fechada** (nada é apagado); o que sumiu e voltou **idêntico** tem a versão **reaberta**. Vigente = `vigente_ate IS NULL`.

```
fontes/sisema_mg/areas_embargadas/
├── LEIAME_areas_embargadas.md
├── config.yaml                          endereço do WFS, camada, caixa de MG, limites de sanidade
├── sql/01_tabela.sql                    a tabela, índices, mapa de colunas e permissões (rodar como postgres)
├── scripts/areas_embargadas.py          baixa a camada em páginas e reconcilia (usa dwlib/espelho.py)
└── bruto/wfs/                           GeoJSON da última coleta (fora do git)
```

```powershell
.\infra\scripts\dw.ps1 etl fontes/sisema_mg/areas_embargadas/scripts/areas_embargadas.py --verificar   # total da camada x o do banco
.\infra\scripts\dw.ps1 etl fontes/sisema_mg/areas_embargadas/scripts/areas_embargadas.py --simular     # ensaio, nada gravado
.\infra\scripts\dw.ps1 etl fontes/sisema_mg/areas_embargadas/scripts/areas_embargadas.py               # carga (~10 s)
```

100% automático (WFS aberto, sem login). Confere o total anunciado, o mínimo de 5.000 polígonos, os campos esperados e a caixa de Minas Gerais, e **aborta sem gravar** se algo não bater.

## O que esta fonte NÃO diz (leia antes de usar na legalidade)

- **Camada estadual: só vale para imóveis de Minas Gerais.** A coluna `uf` fica `MG` em toda linha para a análise filtrar.
- **Sem situação nem desembargo.** A camada não tem campo de situação do embargo, de desembargo ou de cancelamento. O que o banco consegue dizer é só: *vigente* (o Sisema ainda publica) ou
  *versão fechada* (o Sisema deixou de publicar), e a segunda é a única pista de desembargo; a camada não confirma que o embargo foi levantado. Para a regra "só embargo vigente", este é o melhor
  proxy disponível, e a limitação deve constar no relatório. Dar certeza depende de pedir ao Sisema a lista de desembargos.
- **A grande maioria dos autuados é pessoa física com CPF mascarado** (`XXX.539.026-XX`, 10.659 dos 11.470 polígonos, 93%) e nome só com iniciais (`F.F.R`). **Não há CPF completo para cruzar**: a coluna `cpf_miolo`
  guarda os 6 dígitos visíveis (posições 4 a 9), que **sozinhos não identificam a pessoa** (coincidem entre milhares de CPFs). Só os 811 polígonos de CNPJ (7%) permitem a busca por documento.
  Para pessoa física em MG, a análise por documento é **parcial**; o cruzamento por polígono e por ponto vale para todos.
- **Um auto de infração tem vários polígonos** (7.723 autos para 11.470 polígonos) e o campo `id` da camada não é estável, por isso a chave é `chave_linha` (auto + enquadramento + documento + impressão da
  geometria, com `#2`, `#3` nas repetidas, 14 hoje).

## Outras particularidades

- **A data da fiscalização mistura dois formatos** (`27/03/2025` e `2026-03-25`); o pipeline lê os dois.
- **341 polígonos são inválidos pelo PostGIS** e ficam gravados como vieram (use `ST_MakeValid` na análise).
- **Dado pessoal:** o Sisema já publica o CPF mascarado e as iniciais; nada é completado nem revertido. Nome do autuado, documento e derivados ficam fora da camada do GeoServer (`v_sisema_mg_areas_embargadas`)
  e entram em `colunas_pessoais` do servidor de consulta da IA, como nas outras fontes de embargo.
- Soma das áreas: cerca de 60 mil hectares (podem se sobrepor).

## Atualização

**Na agenda** (desde 01/12/2026): lê o estado da fonte (impressão dos atributos, sem geometria, `dwlib/impressao.py`) e o do banco; se forem iguais, **não baixa nada**. A coleta completa é refeita se a última tem
mais de 30 dias (pega mudança só de geometria). `--forcar` baixa de qualquer jeito.

## Licença

Dados abertos do Sisema (Minas Gerais); confirmar os termos de uso e a citação exigida antes de redistribuir.
