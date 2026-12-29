import json,os,subprocess,tempfile,unittest,shutil
from pathlib import Path

@unittest.skipUnless(os.name=='nt','Windows native launcher')
class ManagerNativeTests(unittest.TestCase):
    def test_windows_powershell_launch_does_not_inherit_foreign_ps7_modules(self):
        host=shutil.which('pwsh.exe') or shutil.which('pwsh')
        if not host or not (Path(host).parent/'Modules').is_dir():self.skipTest('PowerShell 7 modules unavailable')
        compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        if not compiler.exists():self.skipTest('C# compiler unavailable')
        source=Path(__file__).resolve().parents[1]/'native/Manager.cs'
        with tempfile.TemporaryDirectory() as directory:
            dll=Path(directory)/'manager-test.dll'
            subprocess.run([str(compiler),'/nologo','/codepage:65001','/target:library','/r:System.Windows.Forms.dll',
                '/r:System.Drawing.dll','/r:System.Web.Extensions.dll','/r:System.Management.dll','/out:'+str(dll),str(source)],check=True,capture_output=True)
            ps=Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
            quote=lambda value:"'"+str(value).replace("'","''")+"'"
            code="\n".join([
                "$ErrorActionPreference='Stop'",
                '[void][Reflection.Assembly]::LoadFile('+quote(dll)+')',
                '$form=New-Object CodexDeskmate.ManagerForm -ArgumentList @('+','.join(quote(x) for x in (Path(directory)/'config.json',source.parents[1],shutil.which('python') or 'python'))+')',
                "try {",
                '$env:PSModulePath='+quote(Path(host).parent/'Modules'),
                "$method=$form.GetType().GetMethod('Run',[Reflection.BindingFlags]'NonPublic,Instance')",
                "$arguments='-NoProfile -NonInteractive -Command \"if (Get-Command Get-FileHash -ErrorAction SilentlyContinue) { exit 0 } else { exit 7 }\"'",
                '[void]$method.Invoke($form,@('+quote(ps)+',$arguments,$false))',
                "} finally {$form.Dispose()}",
            ])
            result=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',code],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_user_data_directory_comparison_is_exact_not_prefix_based(self):
        compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        if not compiler.exists():self.skipTest('C# compiler unavailable')
        source=Path(__file__).resolve().parents[1]/'native/Manager.cs'
        with tempfile.TemporaryDirectory() as directory:
            dll=Path(directory)/'manager-test.dll'
            subprocess.run([str(compiler),'/nologo','/codepage:65001','/target:library','/r:System.Windows.Forms.dll',
                '/r:System.Drawing.dll','/r:System.Web.Extensions.dll','/r:System.Management.dll','/out:'+str(dll),str(source)],
                check=True,capture_output=True)
            ps=Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
            code="$ErrorActionPreference='Stop'\n[void][Reflection.Assembly]::LoadFile('"+str(dll).replace("'","''")+"')\n"
            code+='''@(
[CodexDeskmate.Native]::DataDirectoryMatches('"C:\\App\\ChatGPT.exe" --user-data-dir="C:\\profiles\\A"','C:\\profiles\\A')
[CodexDeskmate.Native]::DataDirectoryMatches('"C:\\App\\ChatGPT.exe" --user-data-dir="C:\\profiles\\Account27"','C:\\profiles\\A')
[CodexDeskmate.Native]::DataDirectoryMatches('"C:\\App\\ChatGPT.exe" --user-data-dir "C:\\profiles\\B"','C:\\profiles\\B')
[CodexDeskmate.Native]::DataDirectoryMatches('"C:\\App\\ChatGPT.exe" --user-data-dir="C:\\Team Profiles\\A"','c:/team profiles/a')
) | ConvertTo-Json -Compress
'''
            completed=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',code],capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(completed.stdout),[True,False,True,True])

    def test_workbuddy_ready_requires_current_start_and_visible_window(self):
        compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        if not compiler.exists():self.skipTest('C# compiler unavailable')
        source=Path(__file__).resolve().parents[1]/'native/Manager.cs'
        with tempfile.TemporaryDirectory() as directory:
            dll=Path(directory)/'manager-test.dll'
            subprocess.run([str(compiler),'/nologo','/codepage:65001','/target:library','/r:System.Windows.Forms.dll',
                '/r:System.Drawing.dll','/r:System.Web.Extensions.dll','/r:System.Management.dll','/out:'+str(dll),str(source)],
                check=True,capture_output=True)
            ps=Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
            code="$ErrorActionPreference='Stop'\n[void][Reflection.Assembly]::LoadFile('"+str(dll).replace("'","''")+"')\n"
            code+="$folder='"+str(directory).replace("'","''")+"'\n"
            code+=r"""
$r=[CodexDeskmate.Profile]::new()
$r.home=$folder
$r.Window=[IntPtr]1
$r.Started=[DateTime]::UtcNow.AddMinutes(-1).Ticks
$logs=New-Item -ItemType Directory (Join-Path $folder 'logs')
$log=Join-Path $logs.FullName 'AppStartup.log'
$test=[CodexDeskmate.ManagerForm].GetMethod('BuddyInteractive',[Reflection.BindingFlags]'Static,NonPublic')
function Test-Interactive {$test.Invoke($null,@($r))}
$results=@(Test-Interactive)
[IO.File]::WriteAllText($log, [DateTimeOffset]::Now.AddHours(-1).ToString('o')+' [Perf] first_interactive_ms=5000')
$results+=Test-Interactive
[IO.File]::WriteAllText($log, [DateTimeOffset]::Now.ToString('o')+' [Perf] first_interactive_ms=5000')
$results+=Test-Interactive
$r.Window=[IntPtr]::Zero
$results+=Test-Interactive
ConvertTo-Json -InputObject $results -Compress
"""
            result=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',code],capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(result.stdout),[False,False,True,False])
