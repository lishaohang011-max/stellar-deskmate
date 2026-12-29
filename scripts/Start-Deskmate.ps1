param(
    [Parameter(Mandatory=$true)][string]$Config,
    [string]$Python = 'python',
    [switch]$EnableInspector,
    [int]$InspectorBasePort = 9411,
    [switch]$SharedBroker,
    [switch]$LoginOnly,
    [switch]$ProjectHistory,
    [string]$Profiles = ''
)
$ErrorActionPreference = 'Stop'
trap {
    $launchFailure = $_
    try {
        $errorPath = Join-Path (Split-Path -Parent $Config) 'last-launch-error.txt'
        [IO.File]::WriteAllText($errorPath, ($launchFailure | Out-String), [Text.Encoding]::UTF8)
    } catch {}
    throw $launchFailure
}
$repoRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'Window-Records.ps1')
$configPath = (Resolve-Path -LiteralPath $Config).Path
$independent = Test-Path -LiteralPath (Join-Path (Split-Path -Parent $configPath) 'independent.flag')
$receiveOnly = Test-Path -LiteralPath (Join-Path (Split-Path -Parent $configPath) 'receive-B-in-A.flag')
if ($receiveOnly) { $independent = $true }
if ($independent) {
    $ProjectHistory = $receiveOnly -and ('A' -in ($Profiles.Split(',')) -or !$Profiles)
    $SharedBroker = $false
}
& (Join-Path $PSScriptRoot 'Repair-CodexInstallation.ps1') -Config $configPath
$settings = [IO.File]::ReadAllText($configPath) | ConvertFrom-Json
$configuredNames = @($settings.profiles.PSObject.Properties.Name)
$selectedNames = if ($Profiles) {@($Profiles.Split(',') | ForEach-Object {$_.Trim()} | Where-Object {$_} | Select-Object -Unique)} else {$configuredNames}
$selectedNames = @($selectedNames)
if (-not $selectedNames.Count -or @($selectedNames | Where-Object {$_ -notin $configuredNames}).Count) { throw 'Select configured account IDs only.' }
$pythonExe = (& $Python -c 'import sys; print(sys.executable)').Trim()
if (-not $pythonExe -or -not (Test-Path -LiteralPath $pythonExe)) { throw 'Python 3.11+ is required.' }
if ($LoginOnly -and $SharedBroker) { throw 'Login mode cannot share threads.' }
$guardArgs = @('-X','utf8','-m','deskmate.manager','guard','--config',$configPath,'--profile',($selectedNames -join ','))
if ($LoginOnly) { $guardArgs += '--login-only' }
Push-Location $repoRoot
try {
    & $pythonExe @guardArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Account check failed. Switch login or refresh account status.' }
} finally { Pop-Location }
New-Item -ItemType Directory -Path $settings.stateDir -Force | Out-Null
# Independent launches must never touch another profile's catalog.
if (!$independent) {
Push-Location $repoRoot
try {
    & $pythonExe -X utf8 -m deskmate.sidebar --config $configPath --apply | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Warning 'Project sync incomplete. Retry from Stellar settings.'
        [IO.File]::WriteAllText((Join-Path (Split-Path -Parent $configPath) 'manager-sidebar-warning.txt'), [DateTime]::UtcNow.ToString('o'))
    } else {
        $warningFile=Join-Path (Split-Path -Parent $configPath) 'manager-sidebar-warning.txt'
        if (Test-Path -LiteralPath $warningFile) { [IO.File]::WriteAllText($warningFile,'') }
    }
} finally { Pop-Location }
}
$projectReaders = @('A','B')
if ($receiveOnly) { $projectReaders = @('A') }
# Manager also supplies LoginOnly for ordinary single-window launches.
# ProjectHistory explicitly opts into the read-only adapter independently.
$useHistory = $ProjectHistory -and !$SharedBroker -and ('A' -in $configuredNames) -and ('B' -in $configuredNames)
if ($SharedBroker -or $useHistory) {
    $wrapperSource = Join-Path $repoRoot 'native\Bootstrap.cs'
    $wrapperVersion = Get-DeskmateSourceVersion $wrapperSource
    $wrapper = Join-Path $settings.stateDir ('codex-deskmate-' + $wrapperVersion + '.exe')
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not (Test-Path -LiteralPath $compiler)) { throw '.NET Framework C# compiler was not found.' }
    if (-not (Test-Path -LiteralPath $wrapper)) {
        & $compiler /nologo /target:exe "/out:$wrapper" $wrapperSource
        if ($LASTEXITCODE -ne 0) { throw 'Could not compile the native CLI entrypoint.' }
    }
}
if ($SharedBroker) {
    $runtimeFile = Join-Path $settings.stateDir 'runtime.json'
    $brokerReady = $false
    if (Test-Path -LiteralPath $runtimeFile) {
        $runtime = Get-Content -LiteralPath $runtimeFile -Raw | ConvertFrom-Json
        $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($runtime.pid)" -ErrorAction SilentlyContinue
        if ($processInfo -and $processInfo.CommandLine.Contains('deskmate') -and $processInfo.CommandLine.Contains($configPath)) {
            if ($runtime.projectIdRouting -eq 1) {
                $brokerReady = $true
            } else {
                $managed = Get-CimInstance Win32_Process -Filter "Name='ChatGPT.exe'" | Where-Object {
                    $command = $_.CommandLine
                    $command -and $command -notmatch '--type=' -and @($settings.profiles.PSObject.Properties | Where-Object {
                        $_.Value.electronData -and (Test-DeskmateDataDirectory $command $_.Value.electronData)
                    }).Count -gt 0
                }
                if ($managed) { throw 'Close the Codex windows opened by Deskmate before upgrading the sync broker.' }
                Stop-Process -Id $processInfo.ProcessId -ErrorAction Stop
            }
        }
    }
    if (-not $brokerReady) {
        $brokerProcess = Start-Process -FilePath $pythonExe -ArgumentList @('-X','utf8','-u','-m','deskmate','broker','--config',('"'+$configPath+'"')) -WorkingDirectory $repoRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $settings.stateDir 'broker.stdout.log') -RedirectStandardError (Join-Path $settings.stateDir 'broker.stderr.log') -PassThru
        for ($attempt=0; $attempt -lt 40; $attempt++) {
            if (Test-Path -LiteralPath $runtimeFile) {
                $runtime = Get-Content -LiteralPath $runtimeFile -Raw | ConvertFrom-Json
                if ($runtime.pid -eq $brokerProcess.Id) { $brokerReady=$true; break }
            }
            if ($brokerProcess.HasExited) { throw 'Local mirror broker stopped. Run doctor and inspect the generic broker error log.' }
            Start-Sleep -Milliseconds 250
        }
    }
    if (-not $brokerReady) { throw 'Local mirror broker did not become ready.' }
}
$windows = @()
if (-not ('DeskmateLauncherWindow' -as [type])) {
    Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class DeskmateLauncherWindow {
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h,int n);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
}
'@
}
$priorWindowsFile = Join-Path $settings.stateDir 'windows.json'
$priorWindows = @()
if (Test-Path -LiteralPath $priorWindowsFile) {
    $decodedWindows = Get-Content -LiteralPath $priorWindowsFile -Raw | ConvertFrom-Json
    $priorWindows = @(ConvertTo-DeskmateWindowRecords -Value $decodedWindows)
}
$windows = @($priorWindows | Where-Object {$_.profile -notin $selectedNames})
$debugPort = $InspectorBasePort
foreach ($profileProperty in $settings.profiles.PSObject.Properties) {
    $profileName = $profileProperty.Name
    $profile = $profileProperty.Value
    if ($profileName -notin $selectedNames) { $debugPort++; continue }
    if (-not $profile.app -or -not (Test-Path -LiteralPath $profile.app)) { throw "Official desktop app missing for profile $profileName" }
    if (-not $profile.electronData) { throw "Separate electronData is required for $profileName" }
    $reusedPid = $null
    $prior = $priorWindows | Where-Object { $_.profile -eq $profileName } | Select-Object -First 1
    $existing = $null
    if ($prior) {
        $existing = Get-CimInstance Win32_Process -Filter "ProcessId = $($prior.pid)" -ErrorAction SilentlyContinue
        if ($existing -and (-not (Test-DeskmateDataDirectory $existing.CommandLine $profile.electronData) -or $existing.Name -ne (Split-Path -Leaf $profile.app) -or $existing.CommandLine.Contains('--type='))) {$existing=$null}
    }
    if(-not $existing){
        $existing=Get-CimInstance Win32_Process -Filter "Name='$(Split-Path -Leaf $profile.app)'" | Where-Object {
            $_.CommandLine -and -not $_.CommandLine.Contains('--type=') -and (Test-DeskmateDataDirectory $_.CommandLine $profile.electronData)
        } | Select-Object -First 1
    }
    if ($existing) {
            $reusedPid = $existing.ProcessId
            $visibleProcess = Get-Process -Id $reusedPid -ErrorAction SilentlyContinue
            if ($visibleProcess.MainWindowHandle -ne [IntPtr]::Zero) {
                [void][DeskmateLauncherWindow]::ShowWindow($visibleProcess.MainWindowHandle,9)
                [void][DeskmateLauncherWindow]::SetForegroundWindow($visibleProcess.MainWindowHandle)
                $windows += @{profile=$profileName;pid=$reusedPid}
                $debugPort++
                continue
            }
            throw "Profile $profileName is already running without a visible window. Restore it from Stellar instead of opening a second instance."
    }
    if ($receiveOnly -and $profileName -eq 'B') {
        Push-Location $repoRoot
        try {
            & $pythonExe -X utf8 -B -m deskmate.focus_sidebar $configPath
            if ($LASTEXITCODE -ne 0) { Write-Warning 'Could not apply B sidebar focus.' }
        } finally { Pop-Location }
    }
    New-Item -ItemType Directory -Path $profile.electronData -Force | Out-Null
    $launch = New-Object System.Diagnostics.ProcessStartInfo
    $launch.FileName = $profile.app
    $launch.UseShellExecute = $false
    $launch.Arguments = '--user-data-dir="' + $profile.electronData + '"'
    if ($EnableInspector) { $launch.Arguments += " --remote-debugging-address=127.0.0.1 --remote-debugging-port=$debugPort" }
    $launch.EnvironmentVariables['CODEX_HOME'] = $profile.home
    $launch.EnvironmentVariables.Remove('PSModulePath')
    foreach ($credentialName in @('CODEX_ACCESS_TOKEN','CODEX_API_KEY','OPENAI_API_KEY','OPENAI_ORG_ID','OPENAI_PROJECT_ID','OPENAI_IDENTITY_TOKEN_FILE','CODEX_SQLITE_HOME')) {
        $launch.EnvironmentVariables.Remove($credentialName)
    }
    $launch.EnvironmentVariables['CODEX_ELECTRON_USER_DATA_PATH'] = $profile.electronData
    foreach ($key in @($launch.EnvironmentVariables.Keys)) {
        if ($key -like 'DESKMATE_*' -or $key -in 'CODEX_CLI_PATH','CODEX_APP_TOOLS_PIPE_PATH','CODEX_MCP_PARENT_BINDING','CODEX_MCP_PARENT_PID','CODEX_THREAD_ID','CODEX_SESSION_ID') {
            $launch.EnvironmentVariables.Remove($key)
        }
    }
    if ($SharedBroker -or ($useHistory -and $profileName -in $projectReaders)) {
        if ($useHistory) { $launch.EnvironmentVariables['DESKMATE_HISTORY'] = 'projects' }
        $launch.EnvironmentVariables['CODEX_APP_RUNTIME_CLI_PATH'] = $settings.codex
        $launch.EnvironmentVariables['CODEX_CLI_PATH'] = $wrapper
        $launch.EnvironmentVariables['DESKMATE_CONFIG'] = $configPath
        $launch.EnvironmentVariables['DESKMATE_PROFILE'] = $profileName
        $launch.EnvironmentVariables['DESKMATE_REAL_CODEX'] = $settings.codex
        $launch.EnvironmentVariables['DESKMATE_PYTHON'] = $pythonExe
        $launch.EnvironmentVariables['DESKMATE_ENTRY'] = Join-Path $repoRoot 'scripts\cli_entry.py'
    }
    $nativeProcess = [System.Diagnostics.Process]::Start($launch)
    # Electron's second-instance process can exit after revealing its existing
    # primary window. Keep tracking that primary PID, not the temporary process.
    $windows += @{profile=$profileName;pid=$(if ($reusedPid) {$reusedPid} else {$nativeProcess.Id})}
    $debugPort++
}
ConvertTo-Json -InputObject @($windows) -Depth 4 | Set-Content -LiteralPath (Join-Path $settings.stateDir 'windows.json') -Encoding utf8
Write-Output ('Opened or revealed selected Codex account windows: ' + ($selectedNames -join ', '))
