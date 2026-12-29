$ErrorActionPreference='Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
$catalog = [ordered]@{
    Codex='^(Codex|com\.openai\.codex|OpenAI\.Codex_[\w]+!App)$'
    WorkBuddy='^WorkBuddy(\.WorkBuddy|-app)?$'
    Gemini='^(Google )?Gemini$'
    Grok='^Grok( Bot)?$'
    Claude='^Claude(_[\w]+!Claude)?$'
    '豆包'='^(豆包|Doubao(\.ChatApp)?)$'
    '腾讯元宝'='^(腾讯元宝|Yuanbao|com\.tencent\.yuanbao\.app)$'
    DeepSeek='^(DeepSeek( Harness)?|com\.deepseek\.dsh)$'
    ChatGPT='^(ChatGPT|OpenAI\.ChatGPT_[\w]+!App)$'
    Copilot='^(Microsoft )?Copilot$'
    Kimi='^Kimi$'
    '通义千问'='^(千问|通义千问|Qwen)$'
}
$names = @(Get-Process | ForEach-Object {
    if ($_.ProcessName -eq 'ChatGPT' -and $_.Path -match 'OpenAI\.Codex_') { 'Codex' }
    else { $_.ProcessName }
})
try {
    foreach ($item in Get-StartApps) {
        $names += $item.AppID
        if ($item.AppID -notmatch '^(OpenAI\.Codex_|com\.openai\.codex$)') { $names += $item.Name }
    }
} catch { Write-Verbose 'Start menu unavailable' }
foreach ($location in 'DesktopDirectory','CommonDesktopDirectory') {
    $desktop = [Environment]::GetFolderPath($location)
    if (!$desktop) { continue }
    foreach ($item in Get-ChildItem -LiteralPath $desktop -File -ErrorAction SilentlyContinue) {
        if ($item.Extension -in '.lnk','.exe','.url','.appref-ms') {
            $names += ($item.BaseName -replace '\s*[-–]\s*(快捷方式|Shortcut)$','')
        }
    }
}
$found = @(foreach ($key in $catalog.Keys) {
    if ($names -match $catalog[$key]) { $key }
})
ConvertTo-Json -InputObject $found -Compress
