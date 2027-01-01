"""Monitor local relay and SSH separately. No console, no credential arguments."""
import os, sys, time, shutil, socket, ipaddress, subprocess
from pathlib import Path
import win32file, win32con, win32crypt, pywintypes
from http.client import HTTPConnection, HTTPException
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from managed import Child, logger

# See docs/routes.md. Plain HTTP requires an explicit profile selection.
PROFILE = "vps-https"
PREFER_PHYSICAL = False

def forwarding(profile):
    return {
        "private": None,
        "vps-http": "127.0.0.1:18080:127.0.0.1:18081",
        "vps-https": "127.0.0.1:18443:127.0.0.1:18443",
    }[profile]

def direct_bind():
    # Resolve the current LAN address after DHCP changes, excluding virtual NICs.
    cmd = """$ids=(Get-NetAdapter -Physical | Where-Object Status -eq Up).ifIndex
    $r=Get-NetRoute -DestinationPrefix '0.0.0.0/0' -AddressFamily IPv4 |
        Where-Object { $_.ifIndex -in $ids } |
        Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
    if($r){Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $r.ifIndex -AddressState Preferred |
        Where-Object { !$_.SkipAsSource } | Select-Object -First 1 -ExpandProperty IPAddress}"""
    try:
        shell=os.path.join(os.environ['SystemRoot'],'System32','WindowsPowerShell','v1.0','powershell.exe')
        raw=subprocess.check_output([shell,'-NoProfile','-NonInteractive','-Command',cmd],
            timeout=8,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        ip=ipaddress.IPv4Address(raw.strip().decode('ascii'))
        if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
            return ['-b',str(ip)]
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return []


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
    forward=forwarding(PROFILE)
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
    failures=0
    fallback_until=0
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
            if PROFILE=='vps-https' and not tls and time.monotonic()>=tls_retry:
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
                if time.monotonic()-started>60:
                    delay=1
                    failures=0
                elif bind:
                    failures+=1
                    if failures>=2:
                        fallback_until=time.monotonic()+600
                        failures=0
                        log.warning('direct SSH unstable, use default route on retries for 10 min')
                retry=time.monotonic()+delay
                log.warning('SSH exited, retry in %s s',delay)
                delay=min(30,delay*2)
            if forward and not tunnel and time.monotonic()>=retry:
                bind=direct_bind() if PREFER_PHYSICAL and time.monotonic()>=fallback_until else []
                tunnel=Child([shutil.which('ssh.exe'),*bind,'-NT','-o','BatchMode=yes',
                    '-o','ConnectTimeout=10','-o','ExitOnForwardFailure=yes',
                    '-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3',
                    '-R',forward,'relay-host'],'tunnel')
                started=time.monotonic()
                log.info('SSH started pid=%s route=%s',tunnel.pid,'physical' if bind else 'default')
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
