import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name=='nt','Windows CLI wrapper')
class NativeWrapperTests(unittest.IsolatedAsyncioTestCase):
    async def test_small_interactive_frames_flush_before_stdin_closes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);exe=root/'wrapper.exe';entry=root/'echo.py'
            entry.write_text('import sys\nfor line in sys.stdin.buffer:\n sys.stdout.buffer.write(line);sys.stdout.buffer.flush()\n',encoding='utf-8')
            compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
            if not compiler.exists():self.skipTest('.NET Framework compiler absent')
            source=Path(__file__).resolve().parent.parent/'native'/'Bootstrap.cs'
            subprocess.run([str(compiler),'/nologo','/target:exe',f'/out:{exe}',str(source)],check=True,capture_output=True)
            process=await asyncio.create_subprocess_exec(str(exe),stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,
                env=dict(os.environ,DESKMATE_PYTHON=sys.executable,DESKMATE_ENTRY=str(entry)))
            try:
                process.stdin.write(b'{"id":1}\n');await process.stdin.drain()
                self.assertEqual(await asyncio.wait_for(process.stdout.readline(),3),b'{"id":1}\n')
            finally:
                process.stdin.close()
                try:await asyncio.wait_for(process.wait(),3)
                except asyncio.TimeoutError:process.kill();await process.wait()
