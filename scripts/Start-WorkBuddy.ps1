param(
    [ValidateRange(1, 99)][int]$Instance = 2,
    [string]$Executable = '',
    [string]$DataRoot = (Join-Path $env:LOCALAPPDATA 'WorkBuddy-Multi'),
    [string]$WindowsUser,
    [string]$IsolatedProfile,
    [switch]$NativeDefault
)
$ErrorActionPreference = 'Stop'
if (-not $Executable) {
    $shortcutReader = New-Object -ComObject WScript.Shell
    foreach ($folder in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('CommonPrograms'), [Environment]::GetFolderPath('Desktop'))) {
        $shortcut = Join-Path $folder 'WorkBuddy.lnk'
        if (-not (Test-Path -LiteralPath $shortcut)) { continue }
        $target = $shortcutReader.CreateShortcut($shortcut).TargetPath
        if ([IO.Path]::GetFileName($target) -ieq 'WorkBuddy.exe' -and (Test-Path -LiteralPath $target -PathType Leaf)) {
            $Executable = $target
            break
        }
    }
    if (-not $Executable) { throw 'WorkBuddy shortcut not found. Install the official desktop app or supply -Executable.' }
}
$exe = (Resolve-Path -LiteralPath $Executable).Path
. (Join-Path $PSScriptRoot 'Window-Records.ps1')
function Test-WorkBuddyRunning([string]$DataDirectory) {
    # Match the full profile path, never just the executable or the instance number.
    if ([IO.Path]::GetFileName($exe) -notin 'WorkBuddy.exe','WorkBuddy-app.exe') {return $false}
    $items = @(Get-CimInstance Win32_Process -Filter "Name='WorkBuddy-app.exe' OR Name='WorkBuddy.exe'")
    $roots = @($items | Where-Object {$_.CommandLine -and $_.CommandLine -notmatch '--type=|daemon-app-server'} | Select-Object -ExpandProperty ProcessId)
    foreach ($item in $items) {
        if ($item.ParentProcessId -in $roots -and $item.CommandLine -match '--type=' -and
            (Test-DeskmateDataDirectory $item.CommandLine $DataDirectory)) {return $true}
    }
    return $false
}
if ($NativeDefault) {
    if (Test-WorkBuddyRunning (Join-Path $env:USERPROFILE '.workbuddy\app')) {return}
    Start-Process -FilePath $exe -WorkingDirectory (Split-Path -Parent $exe)
    return
}
if ($WindowsUser) {
    if ($WindowsUser -notmatch '^[^\s"\/]+\\[^\s"\/]+$' -and $WindowsUser -notmatch '^[^\s"\/\\]+@[^\s"\/\\]+$') {
        throw 'Enter a Windows user such as .\WorkBuddy2 or DOMAIN\User.'
    }
    $identity = New-Object System.Security.Principal.NTAccount($WindowsUser.Replace('.\', "$env:COMPUTERNAME\"))
    $sid = $identity.Translate([System.Security.Principal.SecurityIdentifier])
    if ($sid -eq [System.Security.Principal.WindowsIdentity]::GetCurrent().User) {
        throw 'Choose a different Windows user. This Windows user shares the existing WorkBuddy login.'
    }
    # RunAs loads the other user's normal profile. The OS prompts for the
    # password in its own console. No password is passed to this script.
    & (Join-Path $env:SystemRoot 'System32\runas.exe') '/profile' "/user:$WindowsUser" ('"' + $exe + '"')
    if ($LASTEXITCODE -ne 0) { throw 'WorkBuddy could not start under the other Windows user.' }
    return
}
$profileDirectory = Join-Path ([IO.Path]::GetFullPath($DataRoot)) "Instance-$Instance"
$launch = New-Object System.Diagnostics.ProcessStartInfo
$launch.FileName = $exe
$launch.WorkingDirectory = Split-Path -Parent $exe
$launch.UseShellExecute = $false
$launch.EnvironmentVariables.Remove('WORKBUDDY_FORCE_NO_INSTANCE_NUMBER')
$launch.EnvironmentVariables.Remove('WORKBUDDY_DATA_FOLDER_NAME')
if ($IsolatedProfile) {
    $privateProfile = (Resolve-Path -LiteralPath $IsolatedProfile).Path
    if ($privateProfile.TrimEnd('\') -eq $env:USERPROFILE.TrimEnd('\')) { throw 'Select a separate WorkBuddy profile.' }
    $profileDirectory = Join-Path $privateProfile '.workbuddy'
    foreach ($folder in 'AppData\Local','AppData\Roaming','.workbuddy') {
        if (-not (Test-Path -LiteralPath (Join-Path $privateProfile $folder) -PathType Container)) {
            throw 'The existing isolated WorkBuddy profile is incomplete.'
        }
    }
    $launch.EnvironmentVariables.Remove('WORKBUDDY_ORIGINAL_USERPROFILE')
    $launch.EnvironmentVariables['USERPROFILE'] = $privateProfile
    $launch.EnvironmentVariables['LOCALAPPDATA'] = Join-Path $privateProfile 'AppData\Local'
    $launch.EnvironmentVariables['APPDATA'] = Join-Path $privateProfile 'AppData\Roaming'
}
if (Test-WorkBuddyRunning (Join-Path $profileDirectory 'app')) {return}
$launch.EnvironmentVariables['WORKBUDDY_INSTANCE_NUMBER'] = [string]$Instance
$launch.EnvironmentVariables['WORKBUDDY_CONFIG_DIR'] = $profileDirectory
$launch.EnvironmentVariables['CODEBUDDY_CONFIG_DIR'] = $profileDirectory
$launch.EnvironmentVariables['WORKBUDDY_DATA_DIR'] = $profileDirectory
$launch.EnvironmentVariables['WORKBUDDY_USER_DATA_DIR'] = Join-Path $profileDirectory 'app'
New-Item -ItemType Directory -Path $profileDirectory -Force | Out-Null
$process = [Diagnostics.Process]::Start($launch)
[pscustomobject]@{ Instance = $Instance; LaunchPid = $process.Id; Profile = $profileDirectory }

