import os,win32crypt
from pathlib import Path
ROOT=Path(__file__).resolve().parent
EXE=str(ROOT/'runtime'/'caddy.exe')
def config():
    state=ROOT/'tls'
    secret=win32crypt.CryptUnprotectData(bytes.fromhex((state/'cloudflare.dpapi').read_text()),None,None,None,0)[1].decode('utf-16le')
    env=dict(os.environ,APPDATA=str(state),XDG_DATA_HOME=str(state),XDG_CONFIG_HOME=str(state),CF_API_TOKEN=secret)
    return [EXE,'run','--config',str(ROOT/'Caddyfile')],env
