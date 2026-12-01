# prodes/marco_ue — histórico

- **2026-12-01** — pedido da conversa da pré-análise de legalidade (ROADMAP 16.6): carregar o PRODES marco UE. O catálogo do TerraBrasilis tem um GeoPackage `marco_biome_<bioma>_vAAAAMMDD` por bioma (26 MB a 2 GB) mais
  o da Amazônia Legal. Pipeline criado a partir do PRODES (`scripts/marco_ue.py`), com a chave `(bioma, camada_origem, uuid)` e o campo opcional `def_prodes`.
- **2026-12-01** — carga dos 6 biomas: **6.988.589 polígonos** (Amazônia 1.873.471; Cerrado 2.011.446; Mata Atlântica 1.621.277; Caatinga 1.229.607; Pampa 237.029; Pantanal 15.759), 2 geometrias vazias na Amazônia.
  Tabela de 8,6 GB; o banco foi de 24 para 35 GB com esta e as outras fontes do dia. A primeira tentativa carregou 4 biomas e avisou que Amazônia e Cerrado não tinham as camadas esperadas: **os nomes das camadas variam por
  bioma** (Amazônia `_biome` e `_nf_biome`; Cerrado sem `_marco`); o `config.yaml` passou a listar as camadas de cada um e a segunda carga completou os dois. Nada foi gravado pela metade.
- **2026-12-01** — entra na atualização agendada: lê a edição do INPE e a do banco e só baixa se forem diferentes (teste: os 6 biomas "já carregados", nada baixado).
