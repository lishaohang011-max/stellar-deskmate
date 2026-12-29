param(
    [Parameter(Mandatory=$true)][string]$Dependencies,
    [Parameter(Mandatory=$true)][string]$Compiler,
    [Parameter(Mandatory=$true)][string]$OutputDirectory
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$Dependencies = (Resolve-Path -LiteralPath $Dependencies).Path
$Compiler = (Resolve-Path -LiteralPath $Compiler).Path
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
$payload = Join-Path $OutputDirectory ('payload-' + [Guid]::NewGuid().ToString('N'))
$pythonDir = Join-Path $payload 'runtime\python'
$nodeDir = Join-Path $payload 'runtime\node'
$managerDir = Join-Path $payload 'runtime\manager'
foreach ($folder in @($OutputDirectory, $pythonDir, $nodeDir, $managerDir)) {
    [void][IO.Directory]::CreateDirectory($folder)
}

foreach ($name in @('LICENSE', 'README.md')) {
    Copy-Item -LiteralPath (Join-Path $root $name) -Destination $payload
}
foreach ($folder in @('deskmate', 'native', 'scripts')) {
    $from = Join-Path $root $folder
    Get-ChildItem -LiteralPath $from -File -Recurse | ForEach-Object {
        $relative = $_.FullName.Substring($root.Length + 1)
        if ($relative -notmatch '(?:^|[\\/])__pycache__(?:[\\/]|$)' -and
            $_.Extension -in @('.py', '.ps1', '.cs', '.js', '.cjs', '.html', '.css', '.svg', '.png', '.ico', '.woff2')) {
            $target = Join-Path $payload $relative
            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
            Copy-Item -LiteralPath $_.FullName -Destination $target
        }
    }
}
[void][IO.Directory]::CreateDirectory((Join-Path $payload 'installer'))
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Launch-Stellar.ps1') -Destination (Join-Path $payload 'installer')
Copy-Item -LiteralPath (Join-Path $root 'native\lunar\licenses') -Destination (Join-Path $payload 'native\lunar') -Recurse

Expand-Archive -LiteralPath (Join-Path $Dependencies 'python.zip') -DestinationPath $pythonDir
$pathFile = @(Get-ChildItem -LiteralPath $pythonDir -Filter 'python*._pth')
if ($pathFile.Count -ne 1) { throw 'Expected one embedded Python path file.' }
$searchPaths = [IO.File]::ReadAllText($pathFile[0].FullName).TrimEnd()
[IO.File]::WriteAllText($pathFile[0].FullName, "$searchPaths`r`n..\..`r`n", [Text.Encoding]::ASCII)
$nodeChecksum = Get-Content -LiteralPath (Join-Path $Dependencies 'node-sha.txt') |
    Where-Object { $_ -match '^[a-f0-9]{64}\s+win-x64/node\.exe$' } | Select-Object -First 1
if (!$nodeChecksum -or (Get-FileHash -LiteralPath (Join-Path $Dependencies 'node.exe')).Hash -ne ($nodeChecksum -split '\s+')[0]) {
    throw 'Node.js checksum verification failed.'
}
Copy-Item -LiteralPath (Join-Path $Dependencies 'node.exe') -Destination $nodeDir
Copy-Item -LiteralPath (Join-Path $Dependencies 'node-license.txt') -Destination (Join-Path $nodeDir 'LICENSE.txt')
& (Join-Path $root 'scripts\Install-WebView.ps1') -Destination $managerDir -Package (Join-Path $Dependencies 'webview.nupkg')

$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$icon = Join-Path $root 'native\Stellar.ico'
$manager = Join-Path $managerDir 'Stellar-Manager.exe'
$core = Join-Path $managerDir 'Microsoft.Web.WebView2.Core.dll'
$forms = Join-Path $managerDir 'Microsoft.Web.WebView2.WinForms.dll'
& $csc /nologo /codepage:65001 /target:winexe /platform:x64 "/out:$manager" "/win32icon:$icon" "/r:$core" "/r:$forms" /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll /r:System.Management.dll (Join-Path $root 'native\Manager.cs') (Join-Path $root 'native\Lunar.cs') (Join-Path $root 'native\Accounts.cs')
if ($LASTEXITCODE -ne 0) { throw 'Manager compilation failed.' }
$launcher = Join-Path $payload 'Stellar.exe'
& $csc /nologo /codepage:65001 /target:winexe /platform:x64 "/out:$launcher" "/win32icon:$icon" /r:System.Windows.Forms.dll (Join-Path $PSScriptRoot 'StellarLauncher.cs')
if ($LASTEXITCODE -ne 0) { throw 'Launcher compilation failed.' }

# Verify the bundled modules can be imported from an unrelated working directory.
& (Join-Path $pythonDir 'python.exe') -B -X utf8 -c 'import deskmate.manager, deskmate.shim, ssl, sqlite3'
if ($LASTEXITCODE -ne 0) { throw 'Bundled Python could not import the application.' }
& $Compiler "/DPayloadDir=$payload" "/O$OutputDirectory" (Join-Path $PSScriptRoot 'Stellar.iss')
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
