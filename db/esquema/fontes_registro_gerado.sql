-- GERADO por db/manutencao/gerar_registro_fontes.py a partir de fontes/*/*/fonte.yaml. NÃO edite à mão: altere o manifesto e gere de novo.
-- Carrega o registro das fontes (substitui o que há) e cria a configuração das fontes que ainda não têm uma (nunca altera a existente).
BEGIN;

INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('deter_alertas', 'DETER (alertas de desmatamento)', 'INPE (TerraBrasilis)', 'Desmatamento e alertas', 'vetorial', 'https://terrabrasilis.dpi.inpe.br', 'Alertas de desmatamento do DETER (Amazônia e Cerrado), baixados fatiados por mês de publicação.', 'fontes/deter/alertas',
        ARRAY['fontes/deter/alertas/scripts/deter_alertas.py', '--paralelo', '2']::text[], 'completa', true, '{}'::text[], '{}'::text[], 'Primeira carga: cerca de 8 minutos; depois só as mudanças. O INPE recusa mais de 2 pedidos ao mesmo tempo, por isso o paralelismo fica em 2.', false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('mapbiomas_alerta', 'MapBiomas Alerta (alertas de desmatamento validados)', 'MapBiomas', 'Desmatamento e alertas', 'vetorial', 'https://alerta.mapbiomas.org', 'Alertas de desmatamento validados com imagens de alta resolução, da camada pública do servidor de mapas do MapBiomas Alerta.', 'fontes/mapbiomas/alerta',
        ARRAY['fontes/mapbiomas/alerta/scripts/mapbiomas_alerta.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('prodes_desmatamento', 'PRODES (desmatamento anual por bioma)', 'INPE (TerraBrasilis)', 'Desmatamento e alertas', 'vetorial', 'https://terrabrasilis.dpi.inpe.br', 'Polígonos de desmatamento por corte raso mapeados anualmente pelo INPE em cada bioma. A atualização lê a edição de cada bioma no catálogo do TerraBrasilis e só baixa e grava os biomas cuja edição mudou.', 'fontes/prodes/desmatamento',
        ARRAY['fontes/prodes/desmatamento/scripts/prodes_desmatamento.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], 'Os polígonos vigentes novos ganham pares com os municípios na ponte PRODES × município (analises/ponte_prodes_municipio).', true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('prodes_marco_ue', 'PRODES — marco de 31/12/2020 (regulamento europeu)', 'INPE (TerraBrasilis)', 'Desmatamento e alertas', 'vetorial', 'https://terrabrasilis.dpi.inpe.br', 'Mapa do INPE com a supressão da vegetação nativa até 31/12/2020, um arquivo por bioma, publicado para o regulamento europeu sobre desmatamento (EUDR). Lê a edição do INPE e só baixa se ela mudou.', 'fontes/prodes/marco_ue',
        ARRAY['fontes/prodes/marco_ue/scripts/marco_ue.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], 'Quando há edição nova, o download é de cerca de 7 GB.', true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibama_autos_infracao', 'IBAMA — autos de infração', 'IBAMA', 'Embargos, infrações e trabalho escravo', 'vetorial', 'https://dadosabertos.ibama.gov.br/dataset/fiscalizacao-auto-de-infracao', 'Autos de infração do IBAMA, do zip dos dados abertos (um CSV por ano do auto, regerado todo dia).', 'fontes/ibama/autos_infracao',
        ARRAY['fontes/ibama/autos_infracao/scripts/autos_infracao.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], 'O zip tem cerca de 125 MB e é baixado inteiro a cada leitura.', false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibama_embargos', 'IBAMA — termos de embargo', 'IBAMA', 'Embargos, infrações e trabalho escravo', 'vetorial', 'https://dadosabertos.ibama.gov.br/dataset/fiscalizacao-termo-de-embargo', 'Termos de embargo do IBAMA, do CSV dos dados abertos (regerado todo dia pelo IBAMA). CPF de pessoa física entra só como hash.', 'fontes/ibama/embargos',
        ARRAY['fontes/ibama/embargos/scripts/embargos.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], 'O CSV tem cerca de 210 MB e é baixado inteiro a cada leitura.', false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('icmbio_areas_embargadas', 'ICMBio — áreas embargadas', 'ICMBio', 'Embargos, infrações e trabalho escravo', 'vetorial', 'https://www.gov.br/icmbio/pt-br/assuntos/fiscalizacao-1/areas-embargadas', 'Polígonos de áreas embargadas pelo ICMBio, da camada pública do ArcGIS Online do instituto.', 'fontes/icmbio/areas_embargadas',
        ARRAY['fontes/icmbio/areas_embargadas/scripts/areas_embargadas.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('icmbio_autos_infracao', 'ICMBio — autos de infração', 'ICMBio', 'Embargos, infrações e trabalho escravo', 'vetorial', 'https://www.gov.br/icmbio/pt-br/assuntos/fiscalizacao-1/areas-embargadas', 'Autos de infração do ICMBio (um ponto por auto), da camada pública do ArcGIS Online. Lê o total e a data de edição da camada e só baixa se mudou.', 'fontes/icmbio/autos_infracao',
        ARRAY['fontes/icmbio/autos_infracao/scripts/autos_infracao.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('idaf_es_areas_embargadas', 'IDAF-ES — áreas com embargo', 'IDAF-ES', 'Embargos, infrações e trabalho escravo', 'vetorial', 'https://ide.geobases.es.gov.br', 'Áreas com embargo no Espírito Santo, recorte da camada de fiscalização do IDAF no WFS da IDE do estado. Lê a impressão da camada e só baixa se mudou.', 'fontes/idaf_es/areas_embargadas',
        ARRAY['fontes/idaf_es/areas_embargadas/scripts/areas_embargadas.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('mte_cadastro_empregadores', 'MTE — Cadastro de Empregadores (lista suja do trabalho escravo)', 'MTE', 'Embargos, infrações e trabalho escravo', 'tabular', 'https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/inspecao-do-trabalho/areas-de-atuacao/combate-ao-trabalho-escravo-e-analogo-ao-de-escravo', 'Cadastro de empregadores flagrados com trabalho análogo ao de escravo, do CSV oficial do portal gov.br (sem geometria).', 'fontes/mte/cadastro_empregadores',
        ARRAY['fontes/mte/cadastro_empregadores/scripts/cadastro_empregadores.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('sema_mt_areas_embargadas', 'SEMA-MT — áreas embargadas e desembargadas', 'SEMA-MT', 'Embargos, infrações e trabalho escravo', 'vetorial', 'https://geonetwork.sema.mt.gov.br/geonetwork/srv/por/catalog.search', 'Áreas embargadas e desembargadas pela Secretaria de Meio Ambiente de Mato Grosso, do catálogo GeoNetwork e do WFS do Geoportal (duas tabelas).', 'fontes/sema_mt/areas_embargadas',
        ARRAY['fontes/sema_mt/areas_embargadas/scripts/areas_embargadas.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('sisema_mg_areas_embargadas', 'Sisema-MG — áreas embargadas', 'SISEMA-MG', 'Embargos, infrações e trabalho escravo', 'vetorial', 'https://idesisema.meioambiente.mg.gov.br', 'Áreas embargadas em Minas Gerais, do WFS aberto da IDE-Sisema. Lê a impressão da camada e só baixa se mudou.', 'fontes/sisema_mg/areas_embargadas',
        ARRAY['fontes/sisema_mg/areas_embargadas/scripts/areas_embargadas.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_municipios', 'IBGE — municípios e estados (localidades)', 'IBGE', 'Estatísticas e cadastros de referência', 'tabular', 'https://apisidra.ibge.gov.br', 'Lista oficial de unidades da federação e municípios (tabela 6579 do SIDRA). É por ela que se descobre município novo. A geometria da malha é uma opção à parte (--geometria).', 'fontes/ibge/municipios',
        ARRAY['fontes/ibge/municipios/scripts/localidades.py']::text[], 'completa', false, '{}'::text[], ARRAY['ibge_localidades']::text[], NULL, false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_pam', 'IBGE — Produção Agrícola Municipal (PAM)', 'IBGE', 'Estatísticas e cadastros de referência', 'tabular', 'https://sidra.ibge.gov.br/tabela/5457', 'Produção agrícola por município e cultura (tabela 5457 do SIDRA). Só carrega as culturas pedidas; --atualizar renova as já carregadas.', 'fontes/ibge/PAM',
        ARRAY['fontes/ibge/PAM/scripts/pam.py']::text[], 'parametrizada', false, ARRAY['--culturas (ou --atualizar)']::text[], '{}'::text[], NULL, false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_sidra', 'IBGE — SIDRA (camada genérica)', 'IBGE', 'Estatísticas e cadastros de referência', 'tabular', 'https://sidra.ibge.gov.br', 'Qualquer tabela do SIDRA declarada em config.yaml, numa tabela única de valores. Só carrega o recorte pedido: tabela, categorias, períodos e locais.', 'fontes/ibge/sidra',
        ARRAY['fontes/ibge/sidra/scripts/sidra.py']::text[], 'parametrizada', false, ARRAY['--tabela (obrigatório)', '--cat, --periodos, --nivel, --locais (recorte)']::text[], '{}'::text[], NULL, false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ana_bho', 'ANA — Base Hidrográfica Ottocodificada (BHO 1:250.000)', 'ANA', 'Meio físico e referência espacial', 'vetorial', 'https://metadados.snirh.gov.br/geonetwork/srv/eng/catalog.search#/metadata/0f57c8a0-6a0f-4283-8ce3-114ba904b9fe', 'Bacias, cursos d''água, trechos de drenagem e linha de costa da BHO250 (quatro tabelas). A versão é descoberta no catálogo de metadados da ANA.', 'fontes/ana/bho',
        ARRAY['fontes/ana/bho/scripts/bho.py']::text[], 'completa', false, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('elevacao_topodata', 'TOPODATA — elevação (raster)', 'INPE', 'Meio físico e referência espacial', 'raster', 'https://data.inpe.br/bdc/stac/v1/collections/topodata-1', 'Folhas de elevação do TOPODATA, baixadas pela API STAC do Brazil Data Cube e guardadas como raster em disco (fora do banco).', 'fontes/elevacao/topodata',
        ARRAY['fontes/elevacao/topodata/scripts/baixar_topodata_stac.py']::text[], 'parametrizada', false, ARRAY['região ou folhas (ver LEIAME_topodata.md)']::text[], '{}'::text[], 'As folhas dependem da região pedida.', false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_biomas', 'IBGE — domínios e regiões naturais (biomas)', 'IBGE', 'Meio físico e referência espacial', 'vetorial', 'https://geoftp.ibge.gov.br/informacoes_ambientais/estudos_ambientais/biomas/dominios_regioes_naturais_do_brasil/', 'Domínios e regiões naturais do Brasil (1:250.000), do servidor de arquivos do IBGE. Descobre a edição mais recente pela listagem da pasta.', 'fontes/ibge/biomas',
        ARRAY['fontes/ibge/biomas/scripts/biomas.py']::text[], 'completa', false, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_geologia', 'IBGE — geologia (BDiA, 1:250.000)', 'IBGE', 'Meio físico e referência espacial', 'vetorial', 'https://geoftp.ibge.gov.br/informacoes_ambientais/geologia/levantamento_geologico/vetores/escala_250_mil/', 'Mapa geológico do Banco de Informações Ambientais do IBGE.', 'fontes/ibge/geologia',
        ARRAY['fontes/ibge/geologia/scripts/geologia.py']::text[], 'completa', false, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_geomorfologia', 'IBGE — geomorfologia (BDiA, 1:250.000)', 'IBGE', 'Meio físico e referência espacial', 'vetorial', 'https://geoftp.ibge.gov.br/informacoes_ambientais/geomorfologia/vetores/escala_250_mil/', 'Mapa de geomorfologia do Banco de Informações Ambientais do IBGE.', 'fontes/ibge/geomorfologia',
        ARRAY['fontes/ibge/geomorfologia/scripts/geomorfologia.py']::text[], 'completa', false, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_pedologia', 'IBGE — pedologia (BDiA, 1:250.000)', 'IBGE', 'Meio físico e referência espacial', 'vetorial', 'https://geoftp.ibge.gov.br/informacoes_ambientais/pedologia/vetores/escala_250_mil/', 'Mapa de solos do Banco de Informações Ambientais do IBGE.', 'fontes/ibge/pedologia',
        ARRAY['fontes/ibge/pedologia/scripts/pedologia.py']::text[], 'completa', false, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_vegetacao', 'IBGE — vegetação (BDiA, 1:250.000)', 'IBGE', 'Meio físico e referência espacial', 'vetorial', 'https://geoftp.ibge.gov.br/informacoes_ambientais/vegetacao/vetores/escala_250_mil/', 'Mapa de vegetação do Banco de Informações Ambientais do IBGE.', 'fontes/ibge/vegetacao',
        ARRAY['fontes/ibge/vegetacao/scripts/vegetacao.py']::text[], 'completa', false, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('mapbiomas_uso_do_solo', 'MapBiomas — cobertura e uso da terra (raster, 30 m)', 'MapBiomas', 'Meio físico e referência espacial', 'raster', 'https://brasil.mapbiomas.org', 'Cobertura e uso da terra do Brasil, um ano por vez, exportada do Google Earth Engine e guardada como GeoTIFF em processado/ (fora do banco).', 'fontes/mapbiomas/uso_do_solo',
        ARRAY['fontes/mapbiomas/uso_do_solo/scripts/exportar_cobertura.py']::text[], 'parametrizada', false, ARRAY['--ano (obrigatório)']::text[], '{}'::text[], 'Exige conta no Google Earth Engine, uma pasta do Google Drive sincronizada e o GDAL instalado. Dois passos: exportar_cobertura.py e montar_cobertura.py.', false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('funai_terras_indigenas', 'FUNAI — terras indígenas', 'FUNAI', 'Território e áreas protegidas', 'vetorial', 'https://www.gov.br/funai', 'Polígonos das terras indígenas, da camada pública do servidor de mapas da FUNAI.', 'fontes/funai/terras_indigenas',
        ARRAY['fontes/funai/terras_indigenas/scripts/terras_indigenas.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('ibge_territorios_quilombolas', 'IBGE — territórios quilombolas', 'IBGE', 'Território e áreas protegidas', 'vetorial', 'https://geoservicos.ibge.gov.br/geoserver/CGMAT/ows', 'Territórios quilombolas oficialmente delimitados. Escolhe a camada mais recente do servidor de mapas do IBGE e só baixa se a impressão mudou.', 'fontes/ibge/territorios_quilombolas',
        ARRAY['fontes/ibge/territorios_quilombolas/scripts/territorios_quilombolas.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('incra_assentamentos', 'INCRA — assentamentos rurais', 'INCRA', 'Território e áreas protegidas', 'vetorial', 'https://acervofundiario.incra.gov.br/', 'Polígonos de projetos de assentamento, do WFS do Acervo Fundiário do INCRA.', 'fontes/incra/assentamentos',
        ARRAY['fontes/incra/assentamentos/scripts/assentamentos.py']::text[], 'bloqueada', false, '{}'::text[], '{}'::text[], 'Bloqueada: o servidor do Acervo Fundiário deixou de responder. Os dados já carregados continuam no banco.', false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('mma_areas_prioritarias', 'MMA — áreas prioritárias para a conservação da biodiversidade', 'MMA', 'Território e áreas protegidas', 'vetorial', 'https://dados.mma.gov.br/dataset/f0dde837-8db0-4221-989f-45944c1f09ee', 'Áreas prioritárias do MMA, 7 shapefiles do pacote do portal de dados abertos. É uma edição estática (a de 2022): rodar de novo não muda nada, mas uma edição nova seria detectada.', 'fontes/mma/areas_prioritarias',
        ARRAY['fontes/mma/areas_prioritarias/scripts/areas_prioritarias.py']::text[], 'completa', false, '{}'::text[], '{}'::text[], NULL, false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('mma_unidades_conservacao', 'MMA — unidades de conservação (CNUC)', 'MMA', 'Território e áreas protegidas', 'vetorial', 'https://dados.mma.gov.br/dataset/44b6dc8a-dc82-4a84-8d95-1b0da7c85dac', 'Cadastro Nacional de Unidades de Conservação. A atualização automática lê os polígonos pelo WFS da INDE; as unidades que têm só ponto e o campo outro_ato dependem do zip do MMA, baixado à mão.', 'fontes/mma/unidades_conservacao',
        ARRAY['fontes/mma/unidades_conservacao/scripts/unidades_conservacao.py']::text[], 'completa', true, '{}'::text[], '{}'::text[], 'Pelo painel entram só os polígonos (WFS). Os pontos e o outro_ato exigem o zip em bruto/ e a opção --arquivo.', true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('sfb_florestas_publicas', 'SFB — Cadastro Nacional de Florestas Públicas', 'SFB', 'Território e áreas protegidas', 'vetorial', 'https://dados.florestal.gov.br/dataset/cadastro-nacional-de-florestas-publicas-cnfp', 'Cadastro Nacional de Florestas Públicas, edição mais recente do CKAN do Serviço Florestal Brasileiro (uma por ano).', 'fontes/sfb/florestas_publicas',
        ARRAY['fontes/sfb/florestas_publicas/scripts/florestas_publicas.py']::text[], 'completa', false, '{}'::text[], '{}'::text[], NULL, true)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();
INSERT INTO catalogo.fontes_registro (id, nome, orgao, grupo, tipo_dado, url, descricao, pasta, comando, modo_de_carga, agendada_no_codigo, parametros, pipelines, aviso, verificavel)
VALUES ('sicar_imoveis', 'SICAR — imóveis rurais (CAR)', 'SICAR', 'Território e áreas protegidas', 'vetorial', 'https://www.car.gov.br', 'Perímetros dos imóveis rurais do Cadastro Ambiental Rural, pelo WFS público do SICAR, uma UF por vez.', 'fontes/sicar/imoveis',
        ARRAY['fontes/sicar/imoveis/scripts/atualizar_imoveis_sicar.py', '--ufs', 'AC,AL,AM,AP,BA,CE,DF,ES,GO,MA,MG,MS,MT,PA,PB,PE,PI,PR,RJ,RN,RO,RR,RS,SC,SE,SP,TO']::text[], 'completa', true, '{}'::text[], '{}'::text[], 'Cerca de 25 minutos para as 27 UFs, com o computador ligado. É a fonte mais pesada.', false)
ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, orgao = EXCLUDED.orgao, grupo = EXCLUDED.grupo, tipo_dado = EXCLUDED.tipo_dado, url = EXCLUDED.url,
    descricao = EXCLUDED.descricao, pasta = EXCLUDED.pasta, comando = EXCLUDED.comando, modo_de_carga = EXCLUDED.modo_de_carga,
    agendada_no_codigo = EXCLUDED.agendada_no_codigo, parametros = EXCLUDED.parametros, pipelines = EXCLUDED.pipelines, aviso = EXCLUDED.aviso, verificavel = EXCLUDED.verificavel, registrado_em = now();

DELETE FROM catalogo.fontes_registro WHERE id NOT IN ('deter_alertas', 'mapbiomas_alerta', 'prodes_desmatamento', 'prodes_marco_ue', 'ibama_autos_infracao', 'ibama_embargos', 'icmbio_areas_embargadas', 'icmbio_autos_infracao', 'idaf_es_areas_embargadas', 'mte_cadastro_empregadores', 'sema_mt_areas_embargadas', 'sisema_mg_areas_embargadas', 'ibge_municipios', 'ibge_pam', 'ibge_sidra', 'ana_bho', 'elevacao_topodata', 'ibge_biomas', 'ibge_geologia', 'ibge_geomorfologia', 'ibge_pedologia', 'ibge_vegetacao', 'mapbiomas_uso_do_solo', 'funai_terras_indigenas', 'ibge_territorios_quilombolas', 'incra_assentamentos', 'mma_areas_prioritarias', 'mma_unidades_conservacao', 'sfb_florestas_publicas', 'sicar_imoveis');
DELETE FROM catalogo.fontes_registro_tabelas;
INSERT INTO catalogo.fontes_registro_tabelas (fonte, tabela) VALUES
    ('deter_alertas', 'vetorial.deter_alertas'),
    ('mapbiomas_alerta', 'vetorial.mapbiomas_alerta'),
    ('prodes_desmatamento', 'vetorial.prodes_desmatamento'),
    ('prodes_marco_ue', 'vetorial.prodes_marco_ue'),
    ('ibama_autos_infracao', 'vetorial.ibama_autos_infracao'),
    ('ibama_embargos', 'vetorial.ibama_embargos'),
    ('icmbio_areas_embargadas', 'vetorial.icmbio_areas_embargadas'),
    ('icmbio_autos_infracao', 'vetorial.icmbio_autos_infracao'),
    ('idaf_es_areas_embargadas', 'vetorial.idaf_es_areas_embargadas'),
    ('mte_cadastro_empregadores', 'tabular.mte_cadastro_empregadores'),
    ('sema_mt_areas_embargadas', 'vetorial.sema_mt_areas_embargadas'),
    ('sema_mt_areas_embargadas', 'vetorial.sema_mt_areas_desembargadas'),
    ('sisema_mg_areas_embargadas', 'vetorial.sisema_mg_areas_embargadas'),
    ('ibge_municipios', 'dim.estados'),
    ('ibge_municipios', 'dim.municipios'),
    ('ibge_pam', 'tabular.ibge_pam'),
    ('ibge_sidra', 'tabular.sidra_valor'),
    ('ana_bho', 'vetorial.ana_bho_bacias_otto'),
    ('ana_bho', 'vetorial.ana_bho_cursos_dagua'),
    ('ana_bho', 'vetorial.ana_bho_linha_costa'),
    ('ana_bho', 'vetorial.ana_bho_trechos_drenagem'),
    ('ibge_biomas', 'vetorial.ibge_dominios_naturais'),
    ('ibge_biomas', 'vetorial.ibge_regioes_naturais'),
    ('ibge_geologia', 'vetorial.ibge_geologia'),
    ('ibge_geomorfologia', 'vetorial.ibge_geomorfologia'),
    ('ibge_pedologia', 'vetorial.ibge_pedologia'),
    ('ibge_vegetacao', 'vetorial.ibge_vegetacao'),
    ('funai_terras_indigenas', 'vetorial.funai_terras_indigenas'),
    ('ibge_territorios_quilombolas', 'vetorial.ibge_territorios_quilombolas'),
    ('incra_assentamentos', 'vetorial.incra_assentamentos'),
    ('mma_areas_prioritarias', 'vetorial.mma_areas_prioritarias'),
    ('mma_unidades_conservacao', 'vetorial.mma_unidades_conservacao'),
    ('sfb_florestas_publicas', 'vetorial.sfb_florestas_publicas'),
    ('sicar_imoveis', 'vetorial.sicar_imoveis');

-- configuração inicial: só para fonte sem configuração. Com dado no banco = ativa; na agenda só se o repositório já a agenda. Sem dado = tudo desligado.
INSERT INTO catalogo.fontes_config (fonte, ativa, na_agenda)
SELECT r.id, d.tem_dado, d.tem_dado AND r.agendada_no_codigo
  FROM catalogo.fontes_registro r
  CROSS JOIN LATERAL (
        SELECT EXISTS (SELECT 1 FROM catalogo.fontes_registro_tabelas t
                        WHERE t.fonte = r.id
                          AND COALESCE((SELECT p.reltuples FROM pg_class p WHERE p.oid = to_regclass(t.tabela)), 0) > 0)
               OR EXISTS (SELECT 1 FROM catalogo.cargas k
                           WHERE k.status = 'ok'
                             AND (k.dataset IN (SELECT t.tabela FROM catalogo.fontes_registro_tabelas t WHERE t.fonte = r.id)
                                  OR k.pipeline = ANY (r.pipelines))) AS tem_dado) d
ON CONFLICT (fonte) DO NOTHING;

COMMIT;
