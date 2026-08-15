<#
.SYNOPSIS
    Valida o modelo semantico TMDL sem abrir o Power BI Desktop.

.DESCRIPTION
    Usa o MESMO parser que o Desktop usa (TmdlSerializer, do pacote oficial
    AMO/TOM da Microsoft) para desserializar ReliabilityPM.SemanticModel.
    Pega erro de sintaxe TMDL e erro de configuracao do modelo -- que sao
    exatamente os que fazem o Desktop abrir uma caixa de "Frown" em vez do
    relatorio.

    O pacote e baixado do nuget.org na primeira execucao e fica em cache no
    TEMP. Nada disso e commitado.

.NOTES
    O que este script NAO cobre: sintaxe DAX das medidas (precisa de um
    servidor Analysis Services) e o relatorio PBIR (JSON, fora do escopo do
    TOM). Ver "Validacao" no README.md.
#>
[CmdletBinding()]
param(
    [string]$Definition
)

$ErrorActionPreference = "Stop"

if (-not $Definition) {
    # $PSScriptRoot nao e confiavel dentro do bloco param(); resolver aqui.
    $raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
    $Definition = Join-Path $raiz "ReliabilityPM.SemanticModel\definition"
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$cache = Join-Path $env:TEMP "tom-amo"
$lib = Join-Path $cache "amo\lib\net45"

if (-not (Test-Path (Join-Path $lib "Microsoft.AnalysisServices.Tabular.dll"))) {
    Write-Host "Baixando AMO/TOM do nuget.org (primeira execucao)..."
    New-Item -ItemType Directory -Force $cache | Out-Null
    $pkg = "microsoft.analysisservices.retail.amd64"
    $idx = Invoke-RestMethod "https://api.nuget.org/v3-flatcontainer/$pkg/index.json"
    $ver = $idx.versions | Select-Object -Last 1
    Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/$pkg/$ver/$pkg.$ver.nupkg" -OutFile "$cache\amo.zip"
    Expand-Archive "$cache\amo.zip" -DestinationPath "$cache\amo" -Force
}

Get-ChildItem $lib -Filter "*.dll" | ForEach-Object { try { Unblock-File $_.FullName } catch {} }
Add-Type -Path (Join-Path $lib "Microsoft.AnalysisServices.Core.dll")
Add-Type -Path (Join-Path $lib "Microsoft.AnalysisServices.Tabular.dll")

try {
    $db = [Microsoft.AnalysisServices.Tabular.TmdlSerializer]::DeserializeDatabaseFromFolder($Definition)
} catch {
    Write-Host "FALHOU: $Definition" -ForegroundColor Red
    $e = $_.Exception
    while ($e) { Write-Host "  $($e.Message)" -ForegroundColor Red; $e = $e.InnerException }
    exit 1
}

$medidas = ($db.Model.Tables | ForEach-Object { $_.Measures.Count } | Measure-Object -Sum).Sum
Write-Host "OK: modelo semantico valido" -ForegroundColor Green
Write-Host "  compatibilityLevel : $($db.CompatibilityLevel)"
Write-Host "  tabelas            : $($db.Model.Tables.Count)"
Write-Host "  relacionamentos    : $($db.Model.Relationships.Count)"
Write-Host "  expressoes (params): $($db.Model.Expressions.Count)"
Write-Host "  papeis             : $($db.Model.Roles.Count)"
Write-Host "  medidas            : $medidas"
