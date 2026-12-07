"""Servidor MCP de consulta do data warehouse: a IA do analista (Claude, ChatGPT, modelo local...) consulta o banco por aqui.

MCP (Model Context Protocol) é um protocolo aberto: o servidor declara FERRAMENTAS (funções com nome, descrição e parâmetros), PROMPTS e
RECURSOS; o cliente de IA lê essas declarações e decide sozinho quando chamar cada ferramenta. Por isso a docstring de cada função abaixo
não é comentário para humanos: é exatamente o texto que a IA lê para decidir. Escreva-a como instrução.

Dois transportes, o mesmo código e as mesmas ferramentas:
  - stdio (fase 1, só nesta máquina): o cliente inicia o processo e conversa pela entrada/saída padrão. Regra de ouro: NADA pode ser
    escrito em stdout além do protocolo; avisos vão para stderr.
      docker compose -f infra/docker-compose.stack.yml -f infra/docker-compose.consulta_ia.yml run --rm -T consulta_ia
  - HTTP (fase 2, `--http`, para as colegas pela tailnet): Streamable HTTP em 127.0.0.1, dentro do contêiner do Tailscale. Só o proxy do
    Tailscale Serve o alcança, e ele acrescenta quem chamou (Tailscale-User-Login), apagando esse cabeçalho se vier forjado. O PORTEIRO
    abaixo recusa requisição sem identidade (falha fechada), vinda de navegador (Origin) ou com Host fora da tailnet.
A lógica fica em consulta.py (testável sem MCP); aqui só a vitrine.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.mcpserver import Context, MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

import consulta  # noqa: E402

REGRAS = (consulta.PASTA / "regras_do_banco.md").read_text(encoding="utf-8")
SO_LEITURA = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

servidor = MCPServer(
    name="consulta-dw",
    title="Data warehouse GIS: dados públicos do Brasil",
    description="Consulta somente leitura, sem dado pessoal, a um PostGIS com fontes públicas versionadas (CAR, PRODES, DETER, IBGE...).",
    instructions=REGRAS,   # enviado na conexão: os clientes que suportam passam isto à IA antes de tudo
    version=consulta.VERSAO,
)


def _usuario(ctx):
    """Login do Tailscale de quem chamou (só no HTTP; o porteiro já garantiu que existe). No stdio não há cabeçalho: None."""
    cabecalhos = ctx.headers if ctx is not None else None
    return (cabecalhos or {}).get("tailscale-user-login") or None


def _chamar(ctx, funcao, *args):
    try:
        with consulta.vez(_usuario(ctx)):
            return funcao(*args)
    except consulta.ErroConsulta as e:
        raise ToolError(str(e)) from e     # vira resultado de erro legível para a IA, que pode corrigir e tentar de novo


@servidor.tool(annotations=SO_LEITURA)
def listar_fontes(ctx: Context, fonte: str | None = None, detalhado: bool = False) -> dict:
    """Lista os datasets do banco: tabela, órgão de origem, última coleta, cobertura territorial (UFs/biomas que a tabela realmente tem)
    e tamanho. Comece por aqui para saber o que existe e quão atual está.
    fonte (opcional): filtra por órgão, tabela ou nome, pelo radical e sem acento (ex.: 'IBAMA', 'deter', 'embargo' acha também 'embargadas').
    detalhado (opcional): true acrescenta licença, URL da fonte, observações, primeira coleta e retenção de cada tabela."""
    return _chamar(ctx, consulta.listar_fontes, fonte, detalhado)


@servidor.tool(annotations=SO_LEITURA)
def listar_tabelas(ctx: Context, schema: str | None = None, incluir_views_geoserver: bool = False) -> dict:
    """Lista as tabelas e views que este acesso pode ler, com descrição, tamanho estimado e se são versionadas ou espaciais.
    schema (opcional): vetorial, tabular, dim, resultados ou catalogo.
    incluir_views_geoserver (opcional): true descreve também as views vetorial.v_* (retrato vigente publicado no GeoServer); por padrão
    elas vêm só como lista de nomes."""
    return _chamar(ctx, consulta.listar_tabelas, schema, incluir_views_geoserver)


@servidor.tool(annotations=SO_LEITURA)
def descrever_tabela(ctx: Context, tabela: str) -> dict:
    """Descreve uma tabela antes de consultá-la: colunas com tipo e descrição (o que é e de onde vem), chaves e chaves estrangeiras
    (como juntar com dim.municipios, dim.estados...), índices (o GIST é o espacial), geometria e SRID, versionamento e colunas ocultas.
    tabela: no formato schema.nome, ex.: vetorial.sicar_imoveis."""
    return _chamar(ctx, consulta.descrever_tabela, tabela)


@servidor.tool(annotations=SO_LEITURA)
def ler_documentacao(ctx: Context, nome: str | None = None, secao: str | None = None) -> dict:
    """Lê a documentação do projeto. Use para metodologia, cobertura, limitações e decisões de cada fonte.
    Sem nome: lista os documentos. Com nome (caminho ou parte dele, ex.: 'sicar', 'fontes/ibge/sidra', 'ARQUITETURA'): documento curto vem
    inteiro; documento longo vem só o início e o sumário das seções.
    secao (opcional): lê uma seção do documento, pelo título (ou parte dele) ou pelo número n do sumário."""
    return _chamar(ctx, consulta.ler_documentacao, nome, secao)


@servidor.tool(annotations=SO_LEITURA)
def consultar(ctx: Context, sql: str, limite: int | None = None) -> dict:
    """Executa UM comando SELECT (ou WITH ... SELECT) somente leitura no PostGIS e devolve colunas, linhas, as fontes lidas com a data
    da última coleta (proveniencia) e avisos. Leia descrever_tabela antes. Regras: retrato atual = vigente_ate IS NULL; área em ha =
    ST_Area(geom::geography)/10000; junte território pelos códigos IBGE (id_municipio, id_estado); agregue no banco.
    Geometrias voltam resumidas (tipo, área, centroide). Consultas caras são recusadas com a explicação de como reescrever.
    limite: linhas devolvidas (padrão 50, máximo 500)."""
    return _chamar(ctx, consulta.consultar, sql, limite)


@servidor.prompt(title="Regras do banco")
def regras_do_banco() -> str:
    """Regras para consultar este banco: versões, geometria, códigos territoriais, cobertura e dado pessoal."""
    return REGRAS


@servidor.resource("dw://regras", name="regras_do_banco", title="Regras do banco", mime_type="text/markdown")
def recurso_regras() -> str:
    """As mesmas regras do prompt, como recurso legível."""
    return REGRAS


class Porteiro:
    """Middleware ASGI do modo HTTP: só passa requisição que veio pelo proxy do Tailscale Serve, com identidade, sem Origin de navegador e
    com Host da tailnet. O resto recebe 403/421 com o motivo, e a recusa vai para o registro."""

    def __init__(self, app):
        self.app = app
        self.sufixo = consulta.CFG["http"]["sufixo_host"]

    def _motivo(self, cab):
        host = (cab.get("host") or "").rsplit(":", 1)[0].lower()
        if not cab.get("tailscale-user-login"):
            return 403, ("sem identidade do Tailscale: este servidor só atende pela tailnet, pelo Tailscale Serve, e só a usuários "
                         "(dispositivo com etiqueta, como o do Colab, não tem identidade)")
        if cab.get("origin"):
            return 403, "requisição de navegador (cabeçalho Origin) recusada: use um cliente MCP"
        if not (host.endswith(self.sufixo) or host in ("127.0.0.1", "localhost")):
            return 421, f"Host fora da tailnet: {host}"
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            from starlette.datastructures import Headers
            from starlette.responses import PlainTextResponse
            cab = Headers(scope=scope)
            recusa = self._motivo(cab)
            if recusa:
                codigo, texto = recusa
                consulta.registrar("http_recusado", {"host": cab.get("host"), "caminho": scope.get("path")}, time.monotonic(), False,
                                   erro=f"{codigo}: {texto}", extra={"usuario": cab.get("tailscale-user-login")})
                await PlainTextResponse(texto + "\n", status_code=codigo)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def app_http():
    """App ASGI do modo HTTP (separada do main para os testes subirem o mesmo app)."""
    from mcp.server.transport_security import TransportSecuritySettings
    cfg = consulta.CFG["http"]
    app = servidor.streamable_http_app(
        streamable_http_path=cfg["caminho"],
        # a checagem de Host/Origin do SDK só aceita nomes exatos; a do Porteiro aceita o sufixo da tailnet sem gravar o nome dela aqui
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        host="127.0.0.1",
    )
    return Porteiro(app)


if __name__ == "__main__":
    if "--http" in sys.argv:
        import uvicorn
        uvicorn.run(app_http(), host="127.0.0.1", port=consulta.CFG["http"]["porta_interna"], log_level="warning",
                    proxy_headers=False, server_header=False)
    else:
        servidor.run("stdio")
