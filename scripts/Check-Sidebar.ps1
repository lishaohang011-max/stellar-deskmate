param(
    [Parameter(Mandatory=$true)][string]$Config,
    [Parameter(Mandatory=$true)][string]$Python
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
. (Join-Path $PSScriptRoot 'Window-Records.ps1')
$settings=[IO.File]::ReadAllText($Config)|ConvertFrom-Json
$catalog=(& $Python -X utf8 -m deskmate.sidebar --config $Config --window-labels | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0){throw 'Cannot read desktop project names.'}
$desk=[Windows.Automation.AutomationElement]::RootElement
$walker=[Windows.Automation.TreeWalker]::ControlViewWalker
$button=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Button)
foreach($proc in Get-CimInstance Win32_Process -Filter "Name='ChatGPT.exe'"){
    if(!$proc.CommandLine -or $proc.CommandLine -match '--type='){continue}
    $name=$null
    foreach($entry in $settings.profiles.PSObject.Properties){
        if($entry.Value.app -ne $proc.ExecutablePath){continue}
        if(($entry.Value.electronData -and (Test-DeskmateDataDirectory $proc.CommandLine $entry.Value.electronData)) -or
           ($proc.CommandLine -notmatch '--user-data-dir' -and $entry.Value.home -eq (Join-Path $HOME '.codex'))){
            $name=$entry.Name
            break
        }
    }
    if(!$name -or !$catalog.$name){continue}
    $expected=@($catalog.$name)
    $pc=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ProcessIdProperty,([int]$proc.ProcessId))
    foreach($win in $desk.FindAll([Windows.Automation.TreeScope]::Children,$pc)){
        if(!$win.Current.NativeWindowHandle){continue}
        $found=0
        $missing=@()
        foreach($group in ($expected|Group-Object -CaseSensitive)){
            $label=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::NameProperty,([string]$group.Name))
            $match=New-Object Windows.Automation.AndCondition($button,$label)
            $count=0
            foreach($item in $win.FindAll([Windows.Automation.TreeScope]::Descendants,$match)){
                $parent=$walker.GetParent($item)
                if($parent -and $parent.Current.ControlType -eq [Windows.Automation.ControlType]::Group){
                    $row=$walker.GetParent($parent)
                    if($row -and $row.Current.ControlType -eq [Windows.Automation.ControlType]::ListItem){$count++}
                }
            }
            $found+=[Math]::Min($count,$group.Count)
            if($count -lt $group.Count){
                $desc=$group.Name
                if($group.Count -gt 1){$desc+="（少 $($group.Count-$count) 项）"}
                $missing+=$desc
            }
        }
        $summary="$name  $found / $($expected.Count)"
        if(!$found){$summary+='  无法核对，请展开项目栏'}
        elseif($missing.Count){$summary+='  未见 '+(($missing|Select-Object -First 5) -join '、')}
        else{$summary+='  已找到所有项目名称'}
        Write-Output $summary
    }
}