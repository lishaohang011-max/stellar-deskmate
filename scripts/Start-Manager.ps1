param(
    [Parameter(Mandatory=$true)][string]$Config,
    [string]$Python='python',
    [string]$ShortcutPath,
    [switch]$Classic,
    [switch]$BuildOnly
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Window-Records.ps1')
$repoRoot=Split-Path -Parent $PSScriptRoot
$configPath=(Resolve-Path -LiteralPath $Config).Path
$settings=[IO.File]::ReadAllText($configPath) | ConvertFrom-Json
$pythonExe=(& $Python -c 'import sys;print(sys.executable)').Trim()
if(-not $pythonExe -or -not (Test-Path -LiteralPath $pythonExe)){throw 'Python 3.11+ is required.'}
New-Item -ItemType Directory -Path $settings.stateDir -Force | Out-Null
$source=Join-Path $repoRoot 'native\Manager.cs'
$icon=Join-Path $repoRoot 'native\Stellar.ico'
$hash=(Get-DeskmateSourceVersion $source)+(Get-DeskmateSourceVersion $icon)
$extra=@()
if(-not $Classic){
    $lunar=Join-Path $repoRoot 'native\Lunar.cs'
    $accounts=Join-Path $repoRoot 'native\Accounts.cs'
    $hash+=(Get-DeskmateSourceVersion $lunar)+(Get-DeskmateSourceVersion $accounts)
    $core=Join-Path $settings.stateDir 'Microsoft.Web.WebView2.Core.dll'
    $forms=Join-Path $settings.stateDir 'Microsoft.Web.WebView2.WinForms.dll'
    $loader=Join-Path $settings.stateDir 'WebView2Loader.dll'
    if(!(Test-Path $core) -or !(Test-Path $forms) -or !(Test-Path $loader)){
        & (Join-Path $PSScriptRoot 'Install-WebView.ps1') -Destination $settings.stateDir
    }
    $extra=@('/platform:x64',"/r:$core","/r:$forms",$lunar,$accounts)
}
$exe=Join-Path $settings.stateDir ('codex-deskmate-manager-'+$hash+'.exe')
if(-not (Test-Path -LiteralPath $exe)){
    $compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $compiler /nologo /codepage:65001 /target:winexe "/win32icon:$icon" /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll /r:System.Management.dll "/out:$exe" $source @extra
    if($LASTEXITCODE -ne 0){throw 'Could not build the Windows account manager.'}
}
$managerArgs=@(('"'+$configPath+'"'),('"'+$repoRoot+'"'),('"'+$pythonExe+'"')) -join ' '
if($ShortcutPath){
    $link=(New-Object -ComObject WScript.Shell).CreateShortcut([IO.Path]::GetFullPath($ShortcutPath))
    $link.Description="恒星 · 账号工作台"
    $link.TargetPath=$exe
    $link.Arguments=$managerArgs
    $link.WorkingDirectory=$repoRoot
    $link.IconLocation="$exe,0"
    $link.Save()
}
if(-not $BuildOnly){
    Start-Process -FilePath $exe -ArgumentList $managerArgs -WorkingDirectory $repoRoot
}
