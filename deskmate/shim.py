"""Transparent native stdio adapter; non-server commands keep using real Codex."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading

from .config import Settings
from .wire import proof


def serves_app_server(args):
    if '--print-startup-config' in args:
        return False
    i=0
    while i<len(args):
        value=args[i]
        if value in ('-c','--config','--enable','--disable'):
            i+=2;continue
        if value.startswith('--config=') or value.startswith('--enable=') or value.startswith('--disable='):
            i+=1;continue
        if value=='app-server':
            tail=args[i+1:]
            return not tail or tail[0] not in ('daemon','proxy','generate-ts','generate-json-schema','help','--help','-h')
        if value.startswith('-'):
            i+=1;continue
        return False
    return False


def run(args):
    config=os.environ.get('DESKMATE_CONFIG')
    real=os.environ.get('DESKMATE_REAL_CODEX')
    if not config or not real:
        sys.stderr.write('Codex Deskmate must be started by its configured native launcher.\n');return 2
    folder=Path(config).parent
    receive=(folder/'receive-B-in-A.flag').exists()
    allowed=receive and os.environ.get('DESKMATE_PROFILE')=='A' and os.environ.get('DESKMATE_HISTORY')=='projects'
    if not serves_app_server(args) or ((receive or (folder/'independent.flag').exists()) and not allowed):
        return subprocess.call([real,*args])
    settings=Settings.load(config)
    profile=os.environ.get('DESKMATE_PROFILE')
    if profile not in settings.profiles:
        sys.stderr.write('Unknown native Deskmate profile.\n');return 2
    if os.environ.get('DESKMATE_HISTORY') == 'projects':
        import asyncio
        from .project_history import relay
        return asyncio.run(relay(settings, profile, args, Path(config)))
    try:
        runtime=json.loads((settings.state_dir/'runtime.json').read_text(encoding='utf-8'))
        token=(settings.state_dir/'token').read_text(encoding='utf-8')
        connection=socket.create_connection(('127.0.0.1',int(runtime['port'])),timeout=10)
        stream=connection.makefile('rb')
        challenge=secrets.token_hex(24)
        connection.sendall((json.dumps({'profile':profile,'challenge':challenge,
            'proof':proof(token,profile,challenge,'client')})+'\n').encode())
        ack=json.loads(stream.readline())
        if not ack.get('ready') or not hmac.compare_digest(ack.get('proof',''),proof(token,profile,challenge,'server')):
            raise OSError('The local service could not authenticate')
        # Only now may this profile's desktop tool environment enter its own worker.
        connection.sendall((json.dumps({'argv':args,'env':dict(os.environ)})+'\n').encode())
        connection.settimeout(None)
        def upload():
            try:
                for line in sys.stdin.buffer:
                    connection.sendall(line)
                connection.shutdown(socket.SHUT_WR)
            except OSError:pass
        threading.Thread(target=upload,daemon=True).start()
        try:
            while True:
                line=stream.readline()
                if not line:break
                sys.stdout.buffer.write(line);sys.stdout.buffer.flush()
        finally:
            connection.close()
        return 0
    except (OSError,ValueError,KeyError):
        sys.stderr.write('The local Deskmate broker is unavailable or incompatible. Start the native mirror launcher.\n')
        return 2
