param([Parameter(Mandatory=$true)][string]$Config)
$ErrorActionPreference='Stop'
$path=(Resolve-Path -LiteralPath $Config).Path
$original=[IO.File]::ReadAllText($path)
$settings=$original | ConvertFrom-Json
$missingApps=@($settings.profiles.PSObject.Properties | Where-Object {
    $_.Value.app -and !(Test-Path -LiteralPath $_.Value.app -PathType Leaf)
})
$missingCli=!(Test-Path -LiteralPath $settings.codex -PathType Leaf)
if(!$missingCli -and !$missingApps.Count){return}

# Replace only paths from a previously installed official Windows package.
$package=Get-AppxPackage -Name OpenAI.Codex | Sort-Object Version -Descending | Select-Object -First 1
if(!$package){throw '找不到官方 Codex，请先安装或更新 Codex。'}
$app=Join-Path $package.InstallLocation 'app\ChatGPT.exe'
$cli=Join-Path $package.InstallLocation 'app\resources\codex.exe'
if(!(Test-Path -LiteralPath $app -PathType Leaf) -or !(Test-Path -LiteralPath $cli -PathType Leaf)){
    throw '当前 Codex 安装不完整。'
}
foreach($profile in $missingApps){
    if($profile.Value.app -notmatch '[\\/]OpenAI\.Codex_[^\\/]+[\\/]app[\\/]ChatGPT\.exe$'){
        throw '配置中的自定义 Codex 桌面程序找不到。'
    }
    $profile.Value.app=$app
}
if($missingCli){
    if($settings.codex -notmatch '[\\/](?:OpenAI[\\/]Codex[\\/]bin[\\/][^\\/]+|OpenAI\.Codex_[^\\/]+[\\/]app[\\/]resources)[\\/]codex\.exe$'){
        throw '配置中的自定义 Codex 命令行程序找不到。'
    }
    $settings.codex=$cli
}
$stamp=[Guid]::NewGuid().ToString('N')
$temp="$path.$stamp.tmp"
$backupDir=Join-Path (Split-Path -Parent $path) 'manager-backups'
[void][IO.Directory]::CreateDirectory($backupDir)
try{
    [IO.File]::WriteAllText($temp,($settings | ConvertTo-Json -Depth 16),[Text.UTF8Encoding]::new($false))
    if([IO.File]::ReadAllText($path) -ne $original){throw '账号配置刚被修改，请刷新后重试。'}
    [IO.File]::Replace($temp,$path,(Join-Path $backupDir "install-$stamp.json"))
}finally{
    if(Test-Path -LiteralPath $temp){Remove-Item -LiteralPath $temp}
}
