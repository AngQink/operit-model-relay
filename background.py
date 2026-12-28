"""Monitor local relay and SSH separately. No console, no credential arguments."""
import os, sys, time, shutil, socket
from pathlib import Path
import win32file, win32con, win32crypt, pywintypes
from http.client import HTTPConnection, HTTPException
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from managed import Child, logger

def healthy():
    conn=HTTPConnection('127.0.0.1',18081,timeout=2)
    try:
        conn.request('GET','/health')
        return conn.getresponse().status==200
    except (HTTPException,OSError):
        return False
    finally:
        conn.close()

def run():
    os.chdir(ROOT)
    try:
        guard=win32file.CreateFile('running.lock',win32con.GENERIC_WRITE,0,None,
            win32con.OPEN_ALWAYS,0,None)
    except pywintypes.error as exc:
        if exc.winerror==32: return
        raise
    log=logger('launcher')
    import win32security, win32api
    token=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
    session=str(win32security.GetTokenInformation(token,win32security.TokenStatistics)['AuthenticationId'])
    pause=ROOT/'paused.session'
    if pause.exists():
        if '--manual' not in sys.argv and pause.read_text().strip()==session:
            return
        pause.unlink()
    stop=ROOT/'stop.flag'
    stop.unlink(missing_ok=True)
    key=win32crypt.CryptUnprotectData(bytes.fromhex(Path('key.dpapi').read_text()),
                                     None,None,None,0)[1].decode('utf-16le')
    if not key.strip(): raise ValueError('empty key')
    relay=tunnel=tls=None
    tls_retry=0
    delay=1
    retry=0
    try:
        while not stop.exists():
            if not relay or not relay.alive():
                if tunnel:
                    tunnel.close()
                    tunnel=None
                if relay:
                    relay.close()
                    log.warning('relay exited unexpectedly')
                with socket.socket() as probe:
                    probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
                    probe.bind(('127.0.0.1',18081))
                relay=Child([str(Path(sys.executable).with_name('python.exe')),
                    '-I',str(ROOT/'relay.py')],'relay',
                    dict(os.environ,OPERIT_KEY=key,OPERIT_IDLE_SECONDS='600'))
                for _ in range(40):
                    if not relay.alive() or stop.exists(): break
                    if healthy(): break
                    time.sleep(.25)
                if not relay.alive() or not healthy():
                    raise RuntimeError('relay startup failed')
                log.info('relay ready pid=%s',relay.pid)
                retry=0
            if tls and not tls.alive():
                tls.close()
                tls=None
                tls_retry=time.monotonic()+15
                log.warning('HTTPS exited')
            if not tls and time.monotonic()>=tls_retry:
                try:
                    from https_config import config
                    args,env=config()
                    tls=Child(args,'https',env)
                    del env
                    log.info('HTTPS started pid=%s',tls.pid)
                except Exception as exc:
                    log.error('HTTPS unavailable %s',type(exc).__name__)
                    tls_retry=time.monotonic()+30
            if tunnel and not tunnel.alive():
                tunnel.close()
                tunnel=None
                if time.monotonic()-started>60: delay=1
                retry=time.monotonic()+delay
                log.warning('SSH exited, retry in %s s',delay)
                delay=min(30,delay*2)
            if not tunnel and time.monotonic()>=retry:
                tunnel=Child([shutil.which('ssh.exe'),'-NT','-o','BatchMode=yes',
                    '-o','ConnectTimeout=10','-o','ExitOnForwardFailure=yes',
                    '-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3',

                    '-R','127.0.0.1:18443:127.0.0.1:18443','relay-host'],'tunnel')
                started=time.monotonic()
                log.info('SSH started pid=%s',tunnel.pid)
            time.sleep(1)
        pause.write_text(session)
    finally:
        if tunnel: tunnel.close()
        if tls: tls.close()
        if relay: relay.close()
        stop.unlink(missing_ok=True)
        guard.Close()
    log.info('manual stop')

if __name__=='__main__':
    try:
        run()
    except Exception as exc:
        logger('launcher').error('supervisor failure %s',type(exc).__name__)
        sys.exit(1)
