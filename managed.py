"""Windows process ownership and bounded, redacted diagnostics."""
import os, sys, time, logging, subprocess, threading, uuid, msvcrt
from pathlib import Path
from logging.handlers import RotatingFileHandler
import win32job, win32process, win32event, win32con, win32api

ROOT = Path(__file__).resolve().parent

def logger(name):
    log = logging.getLogger(name)
    if not log.handlers:
        h = RotatingFileHandler(ROOT / (name+'.log'), maxBytes=5*1024*1024,
                                backupCount=3, encoding='utf-8')
        h.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
        log.addHandler(h)
        log.setLevel(logging.INFO)
    return log

def capture(fd, name):
    # Never persist arbitrary lines: model stderr can include request data.
    import re
    log=logger(name)
    signals=('model loaded','address already in use','out of memory',
             'failed to load model','permission denied','connection refused',
             'remote port forwarding failed','connection timed out',
             'connection reset','connection closed','host key verification failed',
             'could not resolve hostname','broken pipe','error','fatal')
    with os.fdopen(fd,'rb') as f:
        while raw:=f.readline(8192):
            text=raw.decode('utf8','replace').lower()
            event=next((s for s in signals if s in text),None)
            if event:
                log.info(event)
            elif name=='service':
                m=re.search(r'(prompt eval time|eval time|total time)\s*=\s*([0-9.]+) ms /\s*(\d+) tokens',text)
                if m: log.info('%s %s ms / %s tokens',*m.groups())

class Child:
    """Create suspended, assign to a kill-on-close job, then resume."""
    def __init__(self,args,name,env=None):
        self.job=win32job.CreateJobObject(None,str(uuid.uuid4()))
        kind=win32job.JobObjectExtendedLimitInformation
        info=win32job.QueryInformationJobObject(self.job,kind)
        info['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(self.job,kind,info)
        read,write=os.pipe()
        self.handle=None
        try:
            with open(os.devnull,'rb') as null:
                os.set_inheritable(null.fileno(),True)
                os.set_inheritable(write,True)
                si=win32process.STARTUPINFO()
                si.dwFlags=win32con.STARTF_USESTDHANDLES
                si.hStdInput=msvcrt.get_osfhandle(null.fileno())
                si.hStdOutput=si.hStdError=msvcrt.get_osfhandle(write)
                flags=win32con.CREATE_SUSPENDED|subprocess.CREATE_NO_WINDOW|win32con.CREATE_UNICODE_ENVIRONMENT
                self.handle,thread,self.pid,_=win32process.CreateProcess(
                    str(args[0]),subprocess.list2cmdline(args),None,None,True,
                    flags,env,str(ROOT),si)
            win32job.AssignProcessToJobObject(self.job,self.handle)
            win32process.ResumeThread(thread)
            thread.Close()
            threading.Thread(target=capture,args=(read,name),daemon=True).start()
        except BaseException:
            os.close(read)
            if self.handle and self.alive():
                win32api.TerminateProcess(self.handle,1)
            self.job.Close()
            raise
        finally:
            os.close(write)

    def alive(self):
        return win32event.WaitForSingleObject(self.handle,0)==win32event.WAIT_TIMEOUT

    def close(self):
        if self.job is not None:
            self.job.Close()
            self.job=None
            win32event.WaitForSingleObject(self.handle,8000)
