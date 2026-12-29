param([string]$DataDirectory = (Join-Path $env:LOCALAPPDATA 'Stellar'), [switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'runtime\python\python.exe'
$manager = Join-Path $root 'runtime\manager\Stellar-Manager.exe'
$configPath = Join-Path $DataDirectory 'config.local.json'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PATH = (Join-Path $root 'runtime\node') + [IO.Path]::PathSeparator + $env:PATH

try {
    if (!(Test-Path -LiteralPath $configPath)) {
        $package = Get-AppxPackage -Name OpenAI.Codex | Sort-Object Version -Descending | Select-Object -First 1
        $app = if ($package) { Join-Path $package.InstallLocation 'app\ChatGPT.exe' }
        $cli = if ($package) { Join-Path $package.InstallLocation 'app\resources\codex.exe' }
        if (!$app -or !(Test-Path -LiteralPath $app -PathType Leaf) -or !(Test-Path -LiteralPath $cli -PathType Leaf)) {
            if ($CheckOnly) { throw 'The official Codex Windows app is required.' }
            Add-Type -AssemblyName System.Windows.Forms
            $choice = [Windows.Forms.MessageBox]::Show('请先安装官方 Codex 桌面版，再从开始菜单打开恒星。现在打开官方下载页面？', '恒星', 'YesNo', 'Information')
            if ($choice -eq 'Yes') { Start-Process 'https://openai.com/codex/' }
            return
        }

        $primary = Join-Path $env:USERPROFILE '.codex'
        $secondary = Join-Path $DataDirectory 'profiles\B\.codex'
        foreach ($profileHome in @($DataDirectory, $primary, $secondary)) {
            [void][IO.Directory]::CreateDirectory($profileHome)
        }
        $secondaryPreferences = Join-Path $secondary 'config.toml'
        if (!(Test-Path -LiteralPath $secondaryPreferences)) {
            [IO.File]::WriteAllText($secondaryPreferences, "cli_auth_credentials_store = `"file`"`n", [Text.UTF8Encoding]::new($false))
        }
        $config = @{
            version = 1
            codex = $cli
            stateDir = (Join-Path $DataDirectory 'runtime')
            profiles = @{
                A = @{home = $primary; app = $app; electronData = (Join-Path $DataDirectory 'windows\A')}
                B = @{home = $secondary; app = $app; electronData = (Join-Path $DataDirectory 'windows\B')}
            }
        }
        $staging = "$configPath.$([Guid]::NewGuid().ToString('N')).tmp"
        try {
            [IO.File]::WriteAllText($staging, ($config | ConvertTo-Json -Depth 6), [Text.UTF8Encoding]::new($false))
            [IO.File]::Move($staging, $configPath)
        } catch [IO.IOException] {
            if (!(Test-Path -LiteralPath $configPath -PathType Leaf)) { throw }
        } finally {
            if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging }
        }
    }

    & (Join-Path $root 'scripts\Repair-CodexInstallation.ps1') -Config $configPath
    if ($CheckOnly) {
        & $python -X utf8 -m deskmate.manager list --config $configPath | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Installed Python or configuration check failed.' }
        return
    }
    $arguments = @($configPath, $root, $python) | ForEach-Object { '"' + $_ + '"' }
    Start-Process -FilePath $manager -WorkingDirectory $root -ArgumentList ($arguments -join ' ')
} catch {
    if ($CheckOnly) { throw }
    Add-Type -AssemblyName System.Windows.Forms
    [void][Windows.Forms.MessageBox]::Show($_.Exception.Message, '恒星启动失败', 'OK', 'Error')
}
