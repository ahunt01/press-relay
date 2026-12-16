"""Run the pinned local Meko binary with a disposable home. No installer, linked account or API key."""
from __future__ import annotations
import argparse
import hashlib
import os
from pathlib import Path
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time

BASE=Path(__file__).resolve().parent
VERSION='1.20261215.0'
SHA256='fbc0fabc6de2c15aef7924df9595a8d022907346328f4a7d838c8152f9c02a84'

def run_one(archive:Path,output:Path,options:list[str]):
    if output.exists():
        raise SystemExit('Choose a fresh output directory to preserve prior evidence.')
    if platform.system()!='Linux' or platform.machine()!='x86_64' or os.getuid()==0:
        raise SystemExit('Run this helper as a regular Linux x86-64 user.')
    with archive.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=SHA256:
            raise SystemExit('Wrong release or checksum. No files extracted.')
    with tempfile.TemporaryDirectory(prefix='press-relay-',dir='/var/tmp') as tmp:
        home=Path(tmp)
        env={'PATH':'/usr/local/bin:/usr/bin:/bin','HOME':tmp,'LANG':'C.UTF-8','TMPDIR':tmp,
             'MEKO_HOME':str(home/'engine'),'MEKO_MODELS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1'}
        subprocess.run(['tar','-xzf',str(archive),'--no-same-owner','--no-same-permissions'],
                       env=env,cwd=home,check=True)
        binary=home/('meko-'+VERSION)/'bin'/'meko'
        with socket.socket() as check:
            check.bind(('127.0.0.1',0))
            port=check.getsockname()[1]
        with (home/'local.log').open('w') as log:
            server=subprocess.Popen([binary,'serve','--port',str(port)],cwd=home,env=env,
                        stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
            try:
                for attempt in range(180):
                    if server.poll() is not None:raise SystemExit('The local engine stopped before the test.')
                    try:
                        with socket.create_connection(('127.0.0.1',port),timeout=.2):break
                    except OSError:time.sleep(.25)
                else:raise SystemExit('The local engine did not start within 45 seconds.')
                # Only the process for this run sees the new local instance's ephemeral token.
                auth=subprocess.run([binary,'token'],cwd=home,env=env,timeout=15,text=True,
                                    stdin=subprocess.DEVNULL,capture_output=True,check=True)
                token=auth.stdout.strip()
                if not token or '\n' in token or server.poll() is not None:
                    raise SystemExit('Local engine authentication unavailable.')
                child=dict(env,MEKO_LOCAL_URL=f'http://127.0.0.1:{port}',MEKO_LOCAL_TOKEN=token)
                subprocess.run([sys.executable,'-B',str(BASE/'run.py'),'--out',str(output),*options],
                               env=child,cwd=BASE,check=True)
            finally:
                if server.poll() is None:
                    os.killpg(server.pid,signal.SIGTERM)
                    try:server.wait(15)
                    except subprocess.TimeoutExpired:
                        os.killpg(server.pid,signal.SIGKILL)
                        server.wait()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path,help='Pinned Meko Linux x64 release archive')
    parser.add_argument('output',type=Path,help='New folder for the report and synthetic proof files')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--review',action='store_true',help='Ask for each new repair to be approved at the terminal')
    group.add_argument('--both',action='store_true',help='Also run the no-sharing control, verify and render both')
    group.add_argument('--paired',action='store_true',help='Matched interleaved run with two packs on one engine')
    args=parser.parse_args()
    output=args.output.resolve()
    archive=args.archive.resolve(strict=True)
    if output.exists():raise SystemExit('Choose an output folder that does not yet exist.')
    if args.paired:
        run_one(archive,output,['--paired'])
    elif args.both:
        run_one(archive,output/'share',[])
        run_one(archive,output/'control',['--control'])
        from audit import compare
        from run import render
        import json
        compare(output/'share',output/'control')
        render(json.loads((output/'share'/'run.json').read_text('utf8')),output/'share',output/'control')
    else:
        run_one(archive,output,['--review'] if args.review else [])

if __name__=='__main__':main()
