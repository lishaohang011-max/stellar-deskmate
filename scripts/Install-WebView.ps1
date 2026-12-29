param([Parameter(Mandatory=$true)][string]$Destination,[string]$Package)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$removeTemp=$false
if(!$Package){$Package=[IO.Path]::GetTempFileName();$removeTemp=$true}
try {
    if($removeTemp){
        Invoke-WebRequest -UseBasicParsing -Uri 'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.2903.40/microsoft.web.webview2.1.0.2903.40.nupkg' -OutFile $Package
    }
    if((Get-FileHash -Algorithm SHA256 -LiteralPath $Package).Hash -ne 'EF128016DD1E51C59178C827ED5B8AA3322C57AFA8675D930F8109505542AD74'){throw 'Unexpected WebView2 package hash'}
    $zip=[IO.Compression.ZipFile]::OpenRead($Package)
    try {
        foreach($name in 'lib/net462/Microsoft.Web.WebView2.Core.dll','lib/net462/Microsoft.Web.WebView2.WinForms.dll','runtimes/win-x64/native/WebView2Loader.dll','LICENSE.txt','NOTICE.txt'){
            $file=[IO.Path]::GetFileName($name)
            if($file -like '*.txt'){$file='WebView2-'+$file}
            [IO.Compression.ZipFileExtensions]::ExtractToFile($zip.GetEntry($name),(Join-Path $Destination $file),$true)
        }
    }finally{$zip.Dispose()}
}finally{if($removeTemp){Remove-Item -LiteralPath $Package -ErrorAction SilentlyContinue}}
