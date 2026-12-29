using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;

// Original launcher glue. No OpenAI code or credentials are embedded.
class Bootstrap {
    // Child tools can run without the launcher's private environment.
    // Only delegate to the installed, packaged CLI, with inherited stdio.
    static int NativeTool(string[] args) {
        try {
            string cfg = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "..", "config.local.json"));
            string json = File.ReadAllText(cfg);
            var m = System.Text.RegularExpressions.Regex.Match(json, "\"codex\"\\s*:\\s*\"([^\"]+)\"");
            if (!m.Success) return 2;
            string exe = Path.GetFullPath(m.Groups[1].Value.Replace("\\\\", "\\"));
            string store = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "WindowsApps") + "\\";
            if (!exe.StartsWith(store, StringComparison.OrdinalIgnoreCase) ||
                !System.Text.RegularExpressions.Regex.IsMatch(exe.Substring(store.Length),
                    @"^OpenAI\.Codex_[0-9.]+_(x64|arm64)__2p2nqsd0c76g0\\app\\resources\\codex\.exe$") ||
                !File.Exists(exe)) return 2;
            var command = new StringBuilder();
            foreach (string arg in args) command.Append(Quote(arg)).Append(' ');
            var info = new ProcessStartInfo(exe, command.ToString());
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.EnvironmentVariables["CODEX_APP_RUNTIME_CLI_PATH"] = exe;
            return Forward(info);
        } catch (Exception) { return 2; }
    }
    static string Quote(string value) {
        var result = new StringBuilder("\""); int slashes = 0;
        foreach (char c in value) {
            if (c == '\\') { slashes++; continue; }
            if (c == '"') { result.Append('\\', slashes * 2 + 1); result.Append(c); slashes = 0; continue; }
            result.Append('\\', slashes); slashes = 0; result.Append(c);
        }
        result.Append('\\', slashes * 2); result.Append('"'); return result.ToString();
    }
    static void Pump(Stream input, Stream output) {
        try {
            byte[] buffer = new byte[65536]; int count;
            while ((count = input.Read(buffer, 0, buffer.Length)) > 0) {
                output.Write(buffer, 0, count); output.Flush();
            }
        } catch (IOException) { }
    }
    static int Main(string[] args) {
        string python = Environment.GetEnvironmentVariable("DESKMATE_PYTHON");
        string entry = Environment.GetEnvironmentVariable("DESKMATE_ENTRY");
        if (String.IsNullOrEmpty(python) || String.IsNullOrEmpty(entry)) {
            return NativeTool(args);
        }
        var command = new StringBuilder("-X utf8 -u "); command.Append(Quote(entry));
        foreach (string arg in args) { command.Append(' '); command.Append(Quote(arg)); }
        var info = new ProcessStartInfo(python, command.ToString());
        info.UseShellExecute = false; info.CreateNoWindow = true;
        return Forward(info);
    }
    static int Forward(ProcessStartInfo info) {
        info.RedirectStandardInput = true; info.RedirectStandardOutput = true; info.RedirectStandardError = true;
        try {
            using (var child = Process.Start(info)) {
                var input = new Thread(() => { Pump(Console.OpenStandardInput(), child.StandardInput.BaseStream); try { child.StandardInput.Close(); } catch (IOException) { } });
                var output = new Thread(() => Pump(child.StandardOutput.BaseStream, Console.OpenStandardOutput()));
                var error = new Thread(() => Pump(child.StandardError.BaseStream, Console.OpenStandardError()));
                input.IsBackground = true; output.IsBackground = true; error.IsBackground = true;
                input.Start(); output.Start(); error.Start(); child.WaitForExit(); output.Join(); error.Join();
                return child.ExitCode;
            }
        } catch (Exception) { Console.Error.WriteLine("Could not start the local Codex Deskmate adapter."); return 2; }
    }
}
