using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class StellarLauncher
{
    [STAThread]
    private static void Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string shell = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
        string script = Path.Combine(root, @"installer\Launch-Stellar.ps1");
        try
        {
            using (Process process = Process.Start(new ProcessStartInfo(shell,
                "-NoLogo -NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"")
            {
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true
            }))
            {
                if (process == null)
                    throw new InvalidOperationException("无法启动恒星。");
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "恒星启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
