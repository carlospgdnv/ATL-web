$ErrorActionPreference = 'Stop'
$dependencies = (Get-Content (Join-Path $PSScriptRoot 'package.json') -Raw | ConvertFrom-Json).dependencies
$vendor = Join-Path $PSScriptRoot 'app\static\vendor'

function Install-WebPackage($name, $folder, $entries, $required) {
    $destination = Join-Path $vendor $folder
    $missing = @($required | Where-Object { -not (Test-Path (Join-Path $destination $_) -PathType Leaf) })
    if (($missing.Count -eq 0) -and (Test-Path (Join-Path $destination 'LICENSE'))) {
        Write-Host "$name ya instalado"
        return
    }
    $version = $dependencies.PSObject.Properties[$name].Value
    if (-not $version) { throw "Falta la dependencia $name en package.json" }
    $work = Join-Path ([IO.Path]::GetTempPath()) ('atl-assets-' + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $work | Out-Null
    try {
        $packageName = [Uri]::EscapeDataString($name)
        $metadata = Invoke-RestMethod "https://registry.npmjs.org/$packageName/$version"
        $archive = Join-Path $work 'package.tgz'
        Invoke-WebRequest $metadata.dist.tarball -OutFile $archive -UseBasicParsing
        $hash = [Security.Cryptography.SHA512]::Create()
        try { $actual = [Convert]::ToBase64String($hash.ComputeHash([IO.File]::ReadAllBytes($archive))) }
        finally { $hash.Dispose() }
        if (('sha512-' + $actual) -ne $metadata.dist.integrity) { throw "Integridad de $name no coincide" }
        & tar -xzf $archive -C $work
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo extraer el paquete; se requiere tar de Windows' }
        New-Item -ItemType Directory -Path $destination -Force | Out-Null
        foreach ($entry in $entries) {
            $source = Join-Path (Join-Path $work 'package') $entry.source
            $target = Join-Path $destination $entry.target
            New-Item -ItemType Directory -Path $target -Force | Out-Null
            Copy-Item (Join-Path $source '*') $target -Recurse -Force
        }
        Copy-Item (Join-Path $work 'package\LICENSE') $destination -Force
        Get-ChildItem -LiteralPath (Join-Path $work 'package') -Filter '*Notices*' -File | Copy-Item -Destination $destination -Force
        Write-Host "$name $version instalado localmente"
    } finally {
        Remove-Item -LiteralPath $work -Recurse -Force
    }
}

Install-WebPackage 'monaco-editor' 'monaco' @(@{source='min\vs';target='vs'},@{source='min-maps\vs';target='..\min-maps\vs'}) @('vs\loader.js','..\min-maps\vs\base\worker\workerMain.js.map')
Install-WebPackage '@xterm/xterm' 'xterm' @(@{source='lib';target='lib'},@{source='css';target='css'}) 'lib\xterm.js'
Install-WebPackage '@xterm/addon-fit' 'xterm-fit' @(@{source='lib';target='lib'}) 'lib\addon-fit.js'
