param(
    [Parameter(Mandatory=$true)][string]$Config,
    [Parameter(Mandatory=$true)][string]$ProfileId,
    [Parameter(Mandatory=$true)][int]$ProcessId,
    [Parameter(Mandatory=$true)][long]$Started,
    [Parameter(Mandatory=$true)][long]$WindowHandle
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding($false)
. (Join-Path $PSScriptRoot 'Window-Records.ps1')
$profile=([IO.File]::ReadAllText($Config)|ConvertFrom-Json).profiles.$ProfileId
$proc=Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId"
if(!$profile.electronData -or !$proc -or $proc.ExecutablePath -ne $profile.app -or
   $proc.Name -ne 'ChatGPT.exe' -or $proc.CommandLine -match '--type=' -or
   !(Test-DeskmateDataDirectory $proc.CommandLine $profile.electronData)){throw 'Instance mismatch'}
if((Get-Process -Id $ProcessId).StartTime.ToUniversalTime().Ticks -ne $Started){throw 'Process changed'}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root=[Windows.Automation.AutomationElement]::FromHandle([IntPtr]$WindowHandle)
if($root.Current.ProcessId -ne $ProcessId){throw 'Window changed'}
$mc=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::MenuItem)
$file=$root.FindAll([Windows.Automation.TreeScope]::Descendants,$mc)|Where-Object {$_.Current.Name -in '文件','File'}|Select-Object -First 1
if(!$file){throw 'File menu unavailable'}
$act=$file.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern)
if($act.Current.ExpandCollapseState -eq 'Collapsed'){$act.Expand()}
$pc=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ProcessIdProperty,$ProcessId)
$desk=[Windows.Automation.AutomationElement]::RootElement
for($i=0;$i -lt 8;$i++){
    Start-Sleep -Milliseconds 150
    $quit=@(foreach($win in $desk.FindAll([Windows.Automation.TreeScope]::Children,$pc)){
        $win.FindAll([Windows.Automation.TreeScope]::Descendants,$mc)|Where-Object {
            $_.Current.ProcessId -eq $ProcessId -and $_.Current.Name.Trim() -match '^(退出|Quit)\s+(ChatGPT|Codex)(\s+Ctrl\+Q)?$'
        }
    })
    if($quit.Count -eq 1){
        $quit[0].GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
        return
    }
}
try{$act.Collapse()}catch{}
throw 'Quit command unavailable'
