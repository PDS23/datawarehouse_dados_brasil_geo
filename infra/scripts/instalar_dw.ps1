# Instalador guiado do data warehouse (Windows). Leva uma máquina sem nada (só o repositório clonado) até o painel de administração aberto no navegador.
#
# Jeito de usar: dar dois cliques em Instalar.cmd, na raiz do repositório. Ele chama este script. Também dá para rodar direto:
#   .\infra\scripts\instalar_dw.ps1                     # instala (ou continua de onde parou)
#   .\infra\scripts\instalar_dw.ps1 -Simular            # só mostra os passos e o que já está feito; não altera nada
#   .\infra\scripts\instalar_dw.ps1 -SemNavegador       # não abre o navegador no fim
#   .\infra\scripts\instalar_dw.ps1 -PularDadosBasicos  # não carrega municípios e biomas (depois: dw.ps1 etl db/manutencao/instalar_nucleo.py)
#   .\infra\scripts\instalar_dw.ps1 -RecomecarBanco     # a instalação do banco parou no meio: apaga o banco VAZIO e refaz (recusa se já houver carga)
#
# Passos (cada um confere se já está feito, então rodar de novo é seguro e continua de onde parou):
#   1 conferir o computador   2 Docker   3 configuração (.env, regras de entrada, pastas)   4 banco de dados no ar   5 estrutura do banco
#   6 senhas das contas de serviço   7 administrador do painel   8 dados básicos (municípios, biomas, chave do hash de CPF)   9 painel   10 abrir o painel
#
# O que NUNCA faz: instalar o Docker sem você confirmar; mostrar senhas; carregar fontes (isso você escolhe na primeira tela do painel).
# Senhas das contas de serviço e do banco são geradas aqui e ficam só em infra\.env. A senha do administrador é a que VOCÊ digita.
# Registro da instalação (sem senhas): infra\logs\instalacao_<data>.log
param(
    [switch]$Simular,
    [switch]$SemNavegador,
    [switch]$PularDadosBasicos,
    [switch]$RecomecarBanco,
    [switch]$SemPerguntas,                       # responde "sim" às confirmações simples (para automação e testes)
    [string]$NomeAdmin = "",                     # nome do administrador (sem perguntar)
    [securestring]$SenhaAdmin                    # senha do administrador (sem perguntar; para automação)
)

$ErrorActionPreference = "Continue"              # o docker escreve progresso no stderr; cada comando confere o código de saída
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8

$Raiz = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Infra = Join-Path $Raiz "infra"
$EnvArq = Join-Path $Infra ".env"
$Conteiner = "dw-postgis"
$Banco = "data_warehouse"
$TotalPassos = 10
$PassoAtual = 0

# ---------------------------------------------------------------------------------------------------------------------------------------
# Apresentação
# ---------------------------------------------------------------------------------------------------------------------------------------
function Linha([string]$texto = "", [string]$cor = "Gray") { Write-Host $texto -ForegroundColor $cor }
function Detalhe([string]$texto) { Write-Host ("      " + $texto) -ForegroundColor DarkGray }
function Feito([string]$texto) { Write-Host ("  [ ok ] " + $texto) -ForegroundColor Green }
function Aviso([string]$texto) { Write-Host ("  [ !! ] " + $texto) -ForegroundColor Yellow }
function Falha([string]$texto) { Write-Host ("  [FALHA] " + $texto) -ForegroundColor Red }

function Cabecalho([string]$titulo) {
    $script:PassoAtual++
    $cheios = [int][math]::Round(30 * $script:PassoAtual / $TotalPassos)
    $barra = ("#" * $cheios) + ("-" * (30 - $cheios))
    Linha ""
    Linha ("Passo {0} de {1}  [{2}]" -f $script:PassoAtual, $TotalPassos, $barra) "Cyan"
    Linha ("  " + $titulo) "White"
}

function Perguntar([string]$texto, [bool]$padrao = $true) {
    if ($SemPerguntas) { return $padrao }
    $sufixo = if ($padrao) { "[S/n]" } else { "[s/N]" }
    $r = Read-Host ("  " + $texto + " " + $sufixo)
    if (-not $r) { return $padrao }
    return ($r.Trim().ToLower() -in @("s", "sim", "y", "yes"))
}

# ---------------------------------------------------------------------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------------------------------------------------------------------
function Exec([string]$exe, [string[]]$argumentos) {
    $saida = & $exe @argumentos 2>&1
    $codigo = $LASTEXITCODE
    return @{ Codigo = $codigo; Saida = (($saida | ForEach-Object { "$_" }) -join "`n") }
}

function Docker-Pronto { $r = Exec "docker" @("info"); return ($r.Codigo -eq 0) }

function Esperar([scriptblock]$teste, [int]$segundos) {
    $fim = (Get-Date).AddSeconds($segundos)
    while ((Get-Date) -lt $fim) {
        if (& $teste) { Write-Host ""; return $true }
        Write-Host "." -NoNewline
        Start-Sleep -Seconds 3
    }
    Write-Host ""
    return $false
}

function Senha-Aleatoria([int]$tamanho = 32) {
    $bytes = New-Object byte[] 64
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()   # o PowerShell 5.1 não tem ::Fill
    $rng.GetBytes($bytes)
    $rng.Dispose()
    $alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    return -join ($bytes[0..($tamanho - 1)] | ForEach-Object { $alfabeto[$PSItem % $alfabeto.Length] })
}

function Porta-Livre([int]$porta) {
    try {
        $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $porta)
        $l.Start(); $l.Stop()
        return $true
    } catch { return $false }
}

function Proxima-Porta([int]$inicial) { $p = $inicial; while (-not (Porta-Livre $p)) { $p++ }; return $p }

function Valor-Env([string]$nome) {
    if (-not (Test-Path $EnvArq)) { return $null }
    $l = Select-String -Path $EnvArq -Pattern ("^\s*" + $nome + "\s*=") | Select-Object -First 1
    if (-not $l) { return $null }
    return ($l.Line -split "=", 2)[1].Trim().Trim('"').Trim("'")
}

# SQL como postgres dentro do contêiner (por arquivo: o pipe do PowerShell 5.1 troca letras acentuadas por '?')
function Psql([string]$sql, [string[]]$extra = @(), [string]$bancoAlvo = $Banco) {
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("dw_inst_" + [guid]::NewGuid().ToString("N") + ".sql")
    [System.IO.File]::WriteAllText($tmp, $sql, $utf8)
    $null = Exec "docker" @("cp", $tmp, "${Conteiner}:/tmp/dw_inst.sql")
    Remove-Item -LiteralPath $tmp -Force
    $r = Exec "docker" (@("exec", $Conteiner, "psql", "-U", "postgres", "-d", $bancoAlvo, "-v", "ON_ERROR_STOP=1", "-At", "-q") + $extra + @("-f", "/tmp/dw_inst.sql"))
    $null = Exec "docker" @("exec", "-u", "root", $Conteiner, "rm", "-f", "/tmp/dw_inst.sql")
    return $r
}

function Banco-Existe {
    $r = Exec "docker" @("exec", $Conteiner, "psql", "-U", "postgres", "-d", "postgres", "-At", "-c", "SELECT 1 FROM pg_database WHERE datname = '$Banco'")
    return ($r.Codigo -eq 0 -and $r.Saida.Trim() -eq "1")
}

function Estrutura-Instalada {
    if (-not (Banco-Existe)) { return $false }
    $r = Psql "SELECT (to_regclass('catalogo.cargas') IS NOT NULL AND to_regclass('catalogo.migracoes') IS NOT NULL);"
    return ($r.Codigo -eq 0 -and $r.Saida.Trim() -eq "t")
}

function Administradores {
    if (-not (Estrutura-Instalada)) { return @() }
    $r = Psql "SELECT m.rolname FROM pg_auth_members am JOIN pg_roles g ON g.oid = am.roleid JOIN pg_roles m ON m.oid = am.member WHERE g.rolname = 'administradores' AND m.rolcanlogin ORDER BY 1;"
    if ($r.Codigo -ne 0 -or -not $r.Saida.Trim()) { return @() }
    return @($r.Saida -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
}

function Painel-Porta { $p = Valor-Env "PAINEL_PORT"; if ($p) { return [int]$p } else { return 8088 } }

# ---------------------------------------------------------------------------------------------------------------------------------------
# Os passos
# ---------------------------------------------------------------------------------------------------------------------------------------
function Passo-Computador {
    Cabecalho "Conferir o computador"
    if ($PSVersionTable.PSVersion.Major -lt 5) { throw "É preciso o Windows PowerShell 5.1 ou mais novo (este é o $($PSVersionTable.PSVersion))." }
    $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
    $unidade = (Split-Path -Qualifier $Raiz).TrimEnd(":")
    $livre = [math]::Round((Get-PSDrive -Name $unidade).Free / 1GB)
    Feito "Windows com PowerShell $($PSVersionTable.PSVersion); $ram GB de memória; $livre GB livres em ${unidade}:"
    if ($ram -lt 8) { Aviso "Com menos de 8 GB de memória o banco funciona, mas devagar nas cargas grandes." }
    if ($livre -lt 25) { Aviso "Pouco espaço livre: a instalação sem dados usa pouco, mas as fontes grandes (PRODES, SICAR) usam cerca de 9 GB cada. A tela de instalação do painel mostra o espaço de cada fonte." }
    if ($Raiz -match "OneDrive|Google Drive|Dropbox") { Aviso "Esta pasta é sincronizada com a nuvem ($Raiz). Funciona, mas os arquivos baixados das fontes (bruto\) podem ser grandes: prefira uma pasta fora da sincronização." }
}

function Passo-Docker {
    Cabecalho "Docker (onde o banco e os serviços rodam)"
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Falha "O Docker não está instalado."
        Linha "      O Docker Desktop é o programa que roda o banco e os serviços em contêineres. Ele é gratuito para uso pessoal, educacional, pequenas empresas e código aberto;" "Gray"
        Linha "      empresas grandes precisam de licença paga (veja os termos em https://www.docker.com/pricing/). A instalação pede permissão de administrador e pode pedir para reiniciar o computador." "Gray"
        if ($Simular) { Detalhe "(simulação) ofereceria instalar com: winget install -e --id Docker.DockerDesktop"; return }
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if ($winget -and (Perguntar "Instalar o Docker Desktop agora (pelo winget)?")) {
            $codigo = (Start-Process -FilePath "winget" -ArgumentList @("install", "-e", "--id", "Docker.DockerDesktop", "--accept-package-agreements", "--accept-source-agreements") -Wait -PassThru -NoNewWindow).ExitCode
            if ($codigo -ne 0) { throw "O winget não conseguiu instalar o Docker (código $codigo). Instale pelo site https://www.docker.com/products/docker-desktop/ e rode Instalar.cmd de novo." }
            Feito "Docker Desktop instalado."
        } else {
            throw "Instale o Docker Desktop (https://www.docker.com/products/docker-desktop/), abra-o uma vez e rode Instalar.cmd de novo."
        }
        Linha ""
        Linha "      Agora faça isto UMA vez e depois rode Instalar.cmd de novo (ele continua daqui):" "Yellow"
        Linha "        1. reinicie o computador, se o Windows pedir (a instalação ativa o WSL 2);" "Yellow"
        Linha "        2. abra o Docker Desktop, aceite os termos e espere o ícone dizer que o motor está rodando." "Yellow"
        exit 3
    }
    if (-not (Docker-Pronto)) {
        $exe = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
        if ($Simular) { Detalhe "(simulação) o Docker está instalado mas parado; o instalador o abriria."; return }
        if (Test-Path $exe) {
            Aviso "O Docker está instalado, mas parado. Abrindo o Docker Desktop (pode levar um ou dois minutos)..."
            Start-Process -FilePath $exe | Out-Null
        } else {
            Aviso "O Docker está instalado, mas parado. Abra o Docker Desktop e espere o motor subir..."
        }
        if (-not (Esperar { Docker-Pronto } 300)) {
            throw "O Docker não ficou pronto em 5 minutos. Abra o Docker Desktop, aceite os termos se ele pedir, espere o motor rodar e rode Instalar.cmd de novo."
        }
    }
    $c = Exec "docker" @("compose", "version", "--short")
    if ($c.Codigo -ne 0) { throw "O Docker não tem o Compose v2 (comando 'docker compose'). Atualize o Docker Desktop." }
    $memoria = Exec "docker" @("info", "--format", "{{.MemTotal}}")
    $script:MemoriaDockerMb = if ($memoria.Codigo -eq 0 -and $memoria.Saida.Trim() -match "^\d+$") { [int][math]::Floor([double]$memoria.Saida.Trim() / 1MB) } else { 0 }
    Feito ("Docker pronto (Compose {0}; {1:N1} GB de memória para os contêineres)." -f $c.Saida.Trim(), ($script:MemoriaDockerMb / 1024))
    if ($script:MemoriaDockerMb -gt 0 -and $script:MemoriaDockerMb -lt 6000) {
        Aviso "O Docker tem pouca memória. Em Docker Desktop > Configurações > Recursos (ou no .wslconfig) aumente para 8 GB ou mais; o banco foi ajustado ao que existe."
    }
}

function Passo-Configuracao {
    Cabecalho "Configuração (senhas, regras de entrada do banco e pastas)"
    # --- .env
    $env_ = Test-Path $EnvArq
    if ($Simular) {
        Detalhe ("(simulação) .env: " + $(if ($env_) { "já existe; só conferiria as variáveis obrigatórias" } else { "seria criado com senhas aleatórias e portas livres" }))
    } elseif (-not $env_) {
        $pgPorta = Proxima-Porta 5432
        $painelPorta = Proxima-Porta 8088
        $gsPorta = Proxima-Porta 8080
        $mb = $script:MemoriaDockerMb
        if ($mb -le 0) { $mb = 8192 }
        $shared = [math]::Max(256, [math]::Min(4096, [int][math]::Floor($mb * 0.25)))
        $cache = [math]::Max(512, [math]::Min(10240, [int][math]::Floor($mb * 0.5)))
        $maint = [math]::Max(128, [math]::Min(2048, [int][math]::Floor($mb * 0.12)))
        $shm = [math]::Max(256, [math]::Min(2048, [int][math]::Floor($mb * 0.125)))
        $linhas = @(
            "# Gerado por Instalar.cmd em $(Get-Date -Format 'dd/MM/yyyy HH:mm'). Este arquivo NÃO vai para o repositório. Guarde uma cópia em lugar seguro:",
            "# as senhas do banco estão aqui. (Para as portas e a memória, edite e reinicie: docker compose -f docker-compose.stack.yml up -d)",
            "POSTGRES_PASSWORD=$(Senha-Aleatoria)",
            "POSTGRES_BIND_IP=127.0.0.1",
            "POSTGRES_PORT=$pgPorta",
            "PAINEL_PORT=$painelPorta",
            "GEOSERVER_ADMIN_USER=admin",
            "GEOSERVER_ADMIN_PASSWORD=$(Senha-Aleatoria)",
            "GEOSERVER_BIND_IP=127.0.0.1",
            "GEOSERVER_PORT=$gsPorta",
            "GEOSERVER_DB_HOST=postgis",
            "GEOSERVER_DB_PASSWORD=$(Senha-Aleatoria)",
            "# Memória do PostgreSQL, ajustada ao Docker desta máquina",
            "PG_SHARED_BUFFERS=${shared}MB",
            "PG_EFFECTIVE_CACHE_SIZE=${cache}MB",
            "PG_MAINTENANCE_WORK_MEM=${maint}MB",
            "PG_SHM_SIZE=${shm}mb"
        )
        [System.IO.File]::WriteAllText($EnvArq, (($linhas -join "`r`n") + "`r`n"), $utf8)
        Feito "infra\.env criado (senhas aleatórias, não exibidas). Banco na porta $pgPorta, painel na porta $painelPorta."
    } else {
        $faltam = @()
        foreach ($n in @("POSTGRES_PASSWORD", "GEOSERVER_ADMIN_PASSWORD")) { if (-not (Valor-Env $n)) { $faltam += $n } }
        if ($faltam.Count) {
            $extra = ($faltam | ForEach-Object { "$_=$(Senha-Aleatoria)" }) -join "`r`n"
            [System.IO.File]::AppendAllText($EnvArq, "`r`n# Acrescentado por Instalar.cmd`r`n$extra`r`n", $utf8)
            Feito "infra\.env já existia; acrescentei as senhas que faltavam ($($faltam -join ', '))."
        } else { Feito "infra\.env já existe (mantido como está)." }
    }
    # --- regras de entrada do banco
    $hba = Join-Path $Infra "postgres\pg_hba.conf"
    if (Test-Path $hba -PathType Container) {
        if ($Simular) { Detalhe "(simulação) pg_hba.conf é uma pasta vazia criada por engano pelo Docker; seria removida." }
        elseif (-not (Get-ChildItem $hba -Force)) { Remove-Item $hba -Force }
        else { throw "infra\postgres\pg_hba.conf é uma pasta com arquivos; apague-a ou renomeie e rode de novo." }
    }
    if (-not (Test-Path $hba)) {
        if ($Simular) { Detalhe "(simulação) pg_hba.conf seria copiado de pg_hba.padrao.conf." }
        else { Copy-Item (Join-Path $Infra "postgres\pg_hba.padrao.conf") $hba; Feito "Regras de entrada do banco criadas (infra\postgres\pg_hba.conf, a partir do modelo)." }
    } else { Feito "Regras de entrada do banco já existem (infra\postgres\pg_hba.conf)." }
    # --- pastas e configuração local
    $dump = Join-Path $Raiz "_dump"
    $local = Join-Path $Infra "dw.local.ps1"
    $backups = Join-Path $Raiz "_backups"
    if ($Simular) { Detalhe "(simulação) criaria as pastas _dump e _backups e infra\dw.local.ps1 (se não existirem)."; return }
    if (-not (Test-Path $dump)) { New-Item -ItemType Directory -Path $dump | Out-Null }
    if (-not (Test-Path $local)) {
        New-Item -ItemType Directory -Path $backups -Force | Out-Null
        $txt = "# Configuração local deste computador (criada por Instalar.cmd; fora do git). Modelo com as demais opções: dw.local.ps1.exemplo`r`n`$DW_BackupLocal = `"$backups`"`r`n"
        [System.IO.File]::WriteAllText($local, $txt, (New-Object System.Text.UTF8Encoding($true)))
        Feito "Pasta dos backups: $backups (mude em infra\dw.local.ps1 se preferir outra; uma cópia externa é escolha sua)."
    } else { Feito "infra\dw.local.ps1 já existe (mantido)." }
}

function Passo-Banco {
    Cabecalho "Banco de dados (PostgreSQL + PostGIS)"
    $estado = Exec "docker" @("inspect", "-f", "{{.State.Health.Status}}", $Conteiner)
    if ($estado.Codigo -eq 0 -and $estado.Saida.Trim() -eq "healthy") { Feito "O banco já está no ar ($Conteiner)."; return }
    if ($Simular) { Detalhe "(simulação) baixaria a imagem postgis/postgis:18-3.6 (cerca de 600 MB, uma vez só) e subiria o banco."; return }
    Detalhe "Baixando a imagem do banco na primeira vez (cerca de 600 MB) e subindo..."
    Push-Location $Infra
    try {
        & docker compose -f docker-compose.stack.yml up -d postgis 2>&1 | ForEach-Object { $l = "$_"; if ($l -match "Pull complete|Pulled|Created|Started|Healthy|Running|rror|denied|failed|not found") { Detalhe $l.Trim() } }
        $codigo = $LASTEXITCODE
    } finally { Pop-Location }
    if ($codigo -ne 0) { throw "Não consegui subir o banco (docker compose retornou $codigo). Confira a conexão com a internet e se a porta do banco (POSTGRES_PORT no infra\.env) está livre." }
    Write-Host "      aguardando o banco ficar pronto " -NoNewline -ForegroundColor DarkGray
    $pronto = Esperar { $e = Exec "docker" @("inspect", "-f", "{{.State.Health.Status}}", $Conteiner); $e.Codigo -eq 0 -and $e.Saida.Trim() -eq "healthy" } 180
    if (-not $pronto) { throw "O banco não ficou pronto em 3 minutos. Veja: docker logs $Conteiner" }
    Feito "Banco no ar."
}

function Passo-Estrutura {
    Cabecalho "Estrutura do banco (schemas, tabelas, papéis, catálogo)"
    if ($Simular) { Detalhe ("(simulação) " + $(if (Test-Path $EnvArq) { "criaria o banco $Banco e a estrutura de todas as fontes (só estrutura; nenhum dado)." } else { "depende dos passos anteriores." })); return }
    if ($RecomecarBanco -and (Banco-Existe)) {
        $com = Psql "SELECT CASE WHEN to_regclass('catalogo.cargas') IS NULL THEN 0 ELSE (SELECT count(*) FROM catalogo.cargas WHERE status = 'ok') END;"
        if ($com.Codigo -ne 0) { throw "Não consegui olhar o banco para recomeçar: $($com.Saida)" }
        if ([int]$com.Saida.Trim() -gt 0) { throw "O banco $Banco já tem cargas registradas; o instalador não o apaga. Use o painel ou os scripts de db\manutencao." }
        $ok = $SemPerguntas
        if (-not $ok) { $ok = ((Read-Host "  Isto apaga o banco $Banco (vazio, sem nenhuma carga) e o refaz. Digite RECOMECAR para confirmar") -ceq "RECOMECAR") }
        if (-not $ok) { throw "Cancelado." }
        $d = Exec "docker" @("exec", $Conteiner, "psql", "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", "DROP DATABASE $Banco WITH (FORCE)")
        if ($d.Codigo -ne 0) { throw "Não consegui apagar o banco: $($d.Saida)" }
        Feito "Banco vazio apagado; será refeito."
    }
    if (Estrutura-Instalada) { Feito "A estrutura do banco já está instalada."; return }
    # número de arquivos, para mostrar o andamento
    $plano = Exec "powershell.exe" @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Raiz "db\instalar.ps1"), "-Simular")
    $total = @($plano.Saida -split "`n" | Where-Object { $_.Trim() }).Count
    $feitos = 0
    $saida = New-Object System.Collections.Generic.List[string]
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Raiz "db\instalar.ps1") 2>&1 | ForEach-Object {
        $l = "$_"; $saida.Add($l)
        if ($l -match "^ok\s+") { $feitos++; Write-Host ("`r      {0} de {1} arquivos de estrutura" -f $feitos, $total) -NoNewline -ForegroundColor DarkGray }
    }
    $codigo = $LASTEXITCODE
    Write-Host ""
    if ($codigo -ne 0) {
        $saida | Select-Object -Last 15 | ForEach-Object { Detalhe $_ }
        throw "A instalação da estrutura parou. Para refazer do zero (o banco ainda está vazio): Instalar.cmd -RecomecarBanco"
    }
    Feito "Estrutura instalada ($feitos arquivos)."
}

function Passo-Contas {
    Cabecalho "Contas de serviço (senhas geradas, que ninguém precisa ver)"
    if ($Simular) { Detalhe "(simulação) criaria as senhas dos papéis etl (coleta) e backup, só em infra\.env."; return }
    $e = Exec "powershell.exe" @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "criar_papel_etl.ps1"))
    if ($e.Codigo -ne 0) { throw "Não consegui definir a senha do papel etl: $($e.Saida)" }
    Feito "Conta de coleta (etl) pronta."
    $b = Exec "powershell.exe" @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "senha_papel_servico.ps1"), "-Papel", "backup", "-Variavel", "BACKUP_PASSWORD")
    if ($b.Codigo -ne 0) { throw "Não consegui definir a senha do papel backup: $($b.Saida)" }
    Feito "Conta de backup pronta."
}

function Senha-Texto([securestring]$s) {
    $p = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($p) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($p) }
}

function Passo-Administrador {
    Cabecalho "Administrador do painel (a pessoa que cuida do banco)"
    if ($Simular) { Detalhe "(simulação) pediria o nome e a senha do administrador (a senha é a que você digitar; ninguém a vê)."; return }
    $ja = Administradores
    if ($ja.Count -gt 0) { Feito ("Já existe administrador: " + ($ja -join ", ") + "."); return }
    Linha "      O painel não tem senha própria: você entra com um login do banco que seja de administrador. Vamos criar o seu." "Gray"
    $nome = $NomeAdmin
    while (-not $nome -or $nome -cnotmatch "^[a-z][a-z0-9_]{2,29}$") {
        if ($NomeAdmin) { throw "NomeAdmin inválido: use 3 a 30 caracteres, começando por letra minúscula, só letras minúsculas, números e _." }
        $nome = Read-Host "  Nome do administrador (letras minúsculas, números e _; Enter para 'admin_dw')"
        if (-not $nome) { $nome = "admin_dw" }
        if ($nome -cnotmatch "^[a-z][a-z0-9_]{2,29}$") { Aviso "Nome inválido: use 3 a 30 caracteres, começando por letra minúscula, só letras minúsculas, números e _."; $nome = "" }
    }
    $senha = $null
    if ($SenhaAdmin) { $senha = Senha-Texto $SenhaAdmin }
    else {
        while (-not $senha) {
            $a = Senha-Texto (Read-Host "  Senha do administrador (10 a 72 caracteres, sem acentos; não aparece na tela)" -AsSecureString)
            $b = Senha-Texto (Read-Host "  Repita a senha" -AsSecureString)
            if ($a -cne $b) { Aviso "As senhas não são iguais."; continue }
            if ($a.Length -lt 10 -or $a.Length -gt 72 -or $a -notmatch "^[\x21-\x7E]+$") { Aviso "Use de 10 a 72 caracteres imprimíveis, sem espaços nem acentos."; continue }
            $senha = $a
        }
    }
    if ($senha.Length -lt 10 -or $senha -notmatch "^[\x21-\x7E]{10,72}$") { throw "A senha do administrador deve ter 10 a 72 caracteres imprimíveis, sem espaços nem acentos." }
    $sql = [System.IO.File]::ReadAllText((Join-Path $Raiz "db\manutencao\novo_administrador.sql"), $utf8)
    $r = Psql $sql @("-v", "nome=$nome")
    if ($r.Codigo -ne 0) { throw "Não consegui criar o administrador: $($r.Saida)" }
    $comando = "ALTER ROLE `"$nome`" PASSWORD '" + $senha.Replace("'", "''") + "';"
    $comando | docker exec -i $Conteiner psql -U postgres -d $Banco -v ON_ERROR_STOP=1 -q 2>&1 | Out-Null
    $codigo = $LASTEXITCODE
    $senha = $null; $comando = $null
    if ($codigo -ne 0) { throw "Criei o login $nome, mas não consegui definir a senha. Defina com: docker exec -it $Conteiner psql -U postgres -c `"\password $nome`"" }
    Feito "Administrador '$nome' criado, com a senha que você digitou."
}

function Passo-DadosBasicos {
    Cabecalho "Dados básicos (municípios e estados, biomas e a chave do hash de CPF)"
    if ($PularDadosBasicos) { Aviso "Pulado (-PularDadosBasicos). Depois: .\infra\scripts\dw.ps1 etl db/manutencao/instalar_nucleo.py"; return }
    if ($Simular) { Detalhe "(simulação) rodaria db/manutencao/instalar_nucleo.py (malha dos municípios, biomas e chave do hash de CPF): de 3 a 10 minutos, mais a imagem dos pipelines na primeira vez."; return }
    Detalhe "Na primeira vez o Docker monta a imagem dos pipelines (alguns minutos) e depois baixa a malha dos municípios e os biomas do IBGE."
    $carregadas = ""
    $todas = New-Object System.Collections.Generic.List[string]
    $essencial = "^\s*(\[\d+/\d+\]|carregando|ok \(|FALHOU|já carregada|núcleo|chave do hash|baixando|tabela vazia|== fim|== conferência|geometria preenchida em)"
    & (Join-Path $PSScriptRoot "dw.ps1") etl db/manutencao/instalar_nucleo.py 2>&1 | ForEach-Object {
        $l = "$_"
        if ($l -match "^NUCLEO_CARREGADO=(.+)$") { $carregadas = $Matches[1].Trim(); return }
        if ($l.Trim()) { $todas.Add($l) }
        if ($l -match $essencial) { $t = $l.Trim(); if ($t.Length -gt 150) { $t = $t.Substring(0, 150) + "..." }; Detalhe $t }
    }
    $codigo = $LASTEXITCODE
    if ($codigo -ne 0) { Aviso "Final do que os pipelines escreveram:"; $todas | Select-Object -Last 15 | ForEach-Object { Detalhe $_ } }
    # as fontes do núcleo entram como ativas (o papel etl não escreve na configuração; quem faz isso aqui é o administrador do banco, uma vez)
    if ($carregadas -match "^[a-z0-9_,]+$") {
        $ids = ($carregadas -split "," | ForEach-Object { "'" + $_ + "'" }) -join ", "
        $m = Psql "INSERT INTO catalogo.fontes_config (fonte, ativa, alterada_por) SELECT id, true, 'instalador' FROM catalogo.fontes_registro WHERE id IN ($ids) ON CONFLICT (fonte) DO UPDATE SET ativa = true, alterada_em = now(), alterada_por = 'instalador';"
        if ($m.Codigo -ne 0) { Aviso "Não consegui marcar as fontes do núcleo como ativas: $($m.Saida)" }
    }
    if ($codigo -ne 0) {
        throw "Os dados básicos não ficaram completos. A causa costuma ser a internet ou o servidor do IBGE; rode Instalar.cmd de novo (ele só repete o que falta)."
    }
    Feito "Dados básicos carregados."
}

function Passo-Painel {
    Cabecalho "Painel de administração"
    $porta = Painel-Porta
    $url = "http://127.0.0.1:$porta/saude"
    $vivo = { try { (Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3).Content -match "ok" } catch { $false } }
    if (& $vivo) { Feito "O painel já está no ar."; return }
    if ($Simular) { Detalhe "(simulação) montaria as imagens do painel e do executor e os subiria (alguns minutos na primeira vez)."; return }
    Detalhe "Montando as imagens do painel e do executor (alguns minutos na primeira vez)..."
    & (Join-Path $PSScriptRoot "painel.ps1") up 2>&1 | ForEach-Object { $l = "$_"; if ($l -match "rror|denied|failed|Started|Running|Healthy|Painel em") { Detalhe $l.Trim() } }
    if ($LASTEXITCODE -ne 0) { throw "Não consegui subir o painel. Veja: .\infra\scripts\painel.ps1 logs" }
    Write-Host "      aguardando o painel responder " -NoNewline -ForegroundColor DarkGray
    if (-not (Esperar $vivo 120)) { throw "O painel não respondeu em 2 minutos. Veja: .\infra\scripts\painel.ps1 logs" }
    Feito "Painel no ar em http://127.0.0.1:$porta"
}

function Passo-Abrir {
    Cabecalho "Pronto: abrir o painel"
    $porta = Painel-Porta
    $adm = @()
    if (-not $Simular) { $adm = @(Administradores) }
    Linha ""
    Linha $(if ($Simular) { "  (simulação) Ao fim da instalação você veria:" } else { "  Instalação concluída." }) "Green"
    Linha ("    Painel:         http://127.0.0.1:{0}   (entre com o login {1})" -f $porta, $(if ($adm.Count) { $adm[0] } else { "do administrador" })) "White"
    Linha "    Primeiro passo: na tela que abre, escolha as fontes de dados que quer carregar (cada uma mostra o tempo e o espaço que usa)." "White"
    Linha ""
    Linha "  Guarde com cuidado (não vão para o GitHub, e se forem perdidos não há como recuperar):" "Yellow"
    Linha "    infra\.env                                          senhas do banco e das contas de serviço" "Yellow"
    Linha "    fontes\ibama\embargos\segredo\chave_hash_cpf.key    chave do hash de CPF (sem ela, o mesmo CPF gera outro hash)" "Yellow"
    Linha ""
    Linha "  Os serviços sobem sozinhos com o Docker. Para desligar tudo: Docker Desktop > Containers > parar. Mais: README.md, seção Instalação." "Gray"
    if ($Simular) { Detalhe "(simulação) abriria o navegador."; return }
    if (-not $SemNavegador) { Start-Process "http://127.0.0.1:$porta" | Out-Null }
}

# ---------------------------------------------------------------------------------------------------------------------------------------
# Execução
# ---------------------------------------------------------------------------------------------------------------------------------------
$script:MemoriaDockerMb = 0
$log = $null
if (-not $Simular) {
    try {
        New-Item -ItemType Directory -Path (Join-Path $Infra "logs") -Force | Out-Null
        $log = Join-Path $Infra ("logs\instalacao_{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
        Start-Transcript -Path $log | Out-Null
    } catch { $log = $null }
}
Linha ""
Linha "Data Warehouse GIS Brasil: instalador" "Cyan"
Linha ("  Pasta: " + $Raiz) "Gray"
if ($Simular) { Linha "  (simulação: nada será alterado)" "Yellow" }
$codigoFinal = 0
try {
    Passo-Computador
    Passo-Docker
    Passo-Configuracao
    Passo-Banco
    Passo-Estrutura
    Passo-Contas
    Passo-Administrador
    Passo-DadosBasicos
    Passo-Painel
    Passo-Abrir
} catch {
    Linha ""
    Falha ("Parei no passo {0} de {1}: {2}" -f $PassoAtual, $TotalPassos, $_.Exception.Message)
    Linha "  Corrija o que a mensagem diz e rode Instalar.cmd de novo: ele confere o que já está feito e continua daqui." "Yellow"
    if ($log) { Linha "  Registro (sem senhas): $log" "Gray" }
    $codigoFinal = 1
} finally {
    if ($log) { try { Stop-Transcript | Out-Null } catch { } }
}
exit $codigoFinal
