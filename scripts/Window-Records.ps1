function ConvertTo-DeskmateWindowRecords {
    param($Value,[int]$Depth=0)
    if($Depth -gt 8){throw 'Window record nesting exceeds the supported limit.'}
    foreach($record in $Value){
        if($null -eq $record){continue}
        $number=0
        if($record.profile -is [string] -and [int]::TryParse([string]$record.pid,[ref]$number) -and $number -gt 0){
            [pscustomobject]@{profile=[string]$record.profile;pid=$number}
        } elseif($record.PSObject.Properties['value']) {
            ConvertTo-DeskmateWindowRecords -Value $record.value -Depth ($Depth+1)
        }
    }
}

function Test-DeskmateDataDirectory {
    param([string]$CommandLine,[string]$Expected)
    $match=[regex]::Match($CommandLine,'--user-data-dir(?:=|\s+)(?:"([^"]+)"|(\S+))')
    if(-not $match.Success){return $false}
    $actual=if($match.Groups[1].Success){$match.Groups[1].Value}else{$match.Groups[2].Value}
    return [IO.Path]::GetFullPath($actual).TrimEnd('\') -eq [IO.Path]::GetFullPath($Expected).TrimEnd('\')
}
function Get-DeskmateSourceVersion([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($Path)
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').Substring(0, 12).ToLowerInvariant() }
    finally { $stream.Dispose(); $sha.Dispose() }
}

