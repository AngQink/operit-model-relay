import hmac, json, os, re, socket, threading, time, uuid, sys, shutil
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from http.client import HTTPConnection, HTTPException
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from managed import Child,logger

KEY=os.environ.pop('OPERIT_KEY')
if not KEY.strip(): raise ValueError('empty key')
AUTH=('Bearer '+KEY).encode()
IDLE=int(os.environ.get('OPERIT_IDLE_SECONDS','600'))
CTX=256
MODEL='local-model'
SCRIPT=r'Start-Model.ps1'
PORT=18082
log=logger('relay')
lock=threading.RLock()
current=None

class Busy(Exception): pass
class Cancelled(Exception): pass

class Instance:
    def __init__(self):
        self.ctx=CTX
        self.active=0
        self.last=time.monotonic()
        self.ready=False
        self.gate=threading.Semaphore(1)
        self.conn=None
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            probe.bind(('127.0.0.1',PORT))
        self.child=Child([shutil.which('pwsh.exe'),'-NoProfile','-File',
            SCRIPT,'-ServerOnly','-ContextK',str(self.ctx)],'service',
            dict(os.environ,LLAMA_API_KEY=KEY))
        log.info('started ctx=%s pid=%s',self.ctx,self.child.pid)

    def check(self):
        if current is not self or not self.child.alive(): raise Cancelled()

    def wait_ready(self):
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            with lock:
                self.check()
                if self.ready: return
            c=HTTPConnection('127.0.0.1',PORT,timeout=2)
            try:
                c.request('GET','/health')
                r=c.getresponse()
                ok=r.status==200 and json.loads(r.read(65536)).get('status')=='ok'
                if ok:
                    c.close()
                    with lock:
                        self.check()
                        c.connect()
                    c.request('GET','/v1/models',headers={'Authorization':AUTH})
                    r=c.getresponse()
                    if r.status==200 and any(x.get('id')==MODEL for x in json.loads(r.read(262144))['data']):
                        with lock:
                            self.check()
                            self.ready=True
                        log.info('model ready')
                        return
            except (OSError,HTTPException,ValueError,KeyError,AttributeError):
                pass
            finally:
                c.close()
            time.sleep(.3)
        with lock:
            if current is self: stop()
        raise TimeoutError()

def stop():
    global current
    with lock:
        old,current=current,None
        if old:
            if old.conn and old.conn.sock:
                try: old.conn.sock.shutdown(socket.SHUT_RDWR)
                except OSError: pass
            old.child.close()
            log.info('model stopped')

def acquire():
    global current
    with lock:
        if current and not current.child.alive(): stop()
        if not current: current=Instance()
        obj=current
        if obj.active>=5: raise Busy()
        obj.active+=1
    entered=False
    try:
        deadline=time.monotonic()+300
        while not obj.gate.acquire(timeout=.5):
            with lock: obj.check()
            if time.monotonic()>deadline: raise Busy()
        entered=True
        obj.wait_ready()
        return obj
    except BaseException:
        release(obj,entered)
        raise

def release(obj,entered=True):
    with lock:
        obj.active-=1
        obj.last=time.monotonic()
        if entered:
            obj.conn=None
            obj.gate.release()

def reap():
    while True:
        time.sleep(1)
        with lock:
            if current and (not current.child.alive() or
                (not current.active and time.monotonic()-current.last>=IDLE)):
                stop()

def control(cmd):
    global CTX,IDLE
    with lock:
        if cmd=='/STOP': stop()
        if cmd.startswith('/CTX'):
            arg=cmd[4:].strip()
            if arg not in ('32','64','128','256'): return '用法 /ctx 32、64、128 或 256'
            if current and current.active: return '有请求处理中，请稍后切换上下文。'
            CTX=int(arg)
            if current and current.ctx!=CTX: stop()
            return f'上下文已设为 {CTX}K，下次加载生效。'
        if cmd.startswith('/IDLE'):
            arg=cmd[5:].strip()
            if not re.fullmatch('[0-9]{1,5}',arg) or not 30<=int(arg)<=86400:
                return '用法 /idle 秒数（30 至 86400）'
            IDLE=int(arg)
            return f'空闲卸载时间已设为 {IDLE} 秒。'
        if not current or not current.child.alive():
            state='已停止，普通消息会自动启动。'
        elif not current.ready: state='正在加载。'
        elif current.active: state='正在处理请求。'
        else: state=f'空闲，约 {max(0,int(IDLE-time.monotonic()+current.last))} 秒后卸载。'
        return f'{MODEL} {state} 上下文 {CTX}K，空闲上限 {IDLE} 秒。'

def command_of(data):
    messages=data.get('messages') or []
    if not messages or messages[-1].get('role')!='user': return ''
    text=messages[-1].get('content')
    if isinstance(text,list):
        if len(text)!=1 or text[0].get('type')!='text': return ''
        text=text[0].get('text')
    if not isinstance(text,str) or not text.lstrip().startswith('/'): return ''
    # Only discard complete trailing Operit workspace metadata.
    text=re.sub(r'\s*<workspace_attachment\b[^>]*>[^<]*(?:<(?!/workspace_attachment>)[^<]*)*</workspace_attachment>\s*\Z','',text.strip())
    if re.fullmatch(r'/(?:status|stop|start|(?:ctx|idle)(?:[ \t]+[0-9]{1,8})?)',text.strip(),re.I):
        return text.strip().upper()
    return ''

def control_title(data):
    messages=data.get('messages') or []
    if data.get('stream') or data.get('tools') or len(messages)!=2: return None
    system,user=messages
    if system.get('role')!='system' or user.get('role')!='user': return None
    request=str(user.get('content',''))
    if '标题' not in str(system.get('content')) or '标题' not in request: return None
    match=re.search(r'(?<![\w/])/(status|stop|start|ctx|idle)\b',request,re.I)
    if match: return '模型控制 '+match[1].lower()

class Server(ThreadingHTTPServer):
    slots=threading.BoundedSemaphore(16)
    def process_request(self,request,address):
        request.settimeout(30)
        if not self.slots.acquire(False):
            try:
                request.settimeout(1)
                request.sendall(b'HTTP/1.0 503 Busy\r\nContent-Length: 0\r\n\r\n')
                request.shutdown(socket.SHUT_WR)
                request.settimeout(.03)
                request.recv(8192)
            except OSError:
                pass
            finally: self.shutdown_request(request)
            return
        try: super().process_request(request,address)
        except BaseException:
            self.slots.release()
            raise
    def process_request_thread(self,request,address):
        try: super().process_request_thread(request,address)
        finally: self.slots.release()
    def handle_error(self,request,address):
        log.warning('client exception %s',sys.exc_info()[0].__name__)

class Relay(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,obj):
        payload=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def answer(self,data,text):
        base=dict(id="chatcmpl-"+uuid.uuid4().hex,model=MODEL,created=int(time.time()))
        message=dict(role="assistant",content=text)
        if not data.get("stream"):
            return self.reply(dict(base,object="chat.completion",choices=[dict(index=0,message=message,finish_reason="stop")]))
        self.send_response(200)
        self.send_header("Content-Type","text/event-stream")
        self.send_header("Connection","close")
        self.end_headers()
        for delta,finish in [(message,None),({},"stop")]:
            event=dict(base,object="chat.completion.chunk",choices=[dict(index=0,delta=delta,finish_reason=finish)])
            self.wfile.write(("data: "+json.dumps(event,ensure_ascii=False)+"\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def authorized(self):
        return hmac.compare_digest(self.headers.get("Authorization","").encode(),AUTH)

    def do_GET(self):
        if self.path=="/health":
            return self.reply({"status":"ok"})
        if not self.authorized():
            return self.send_error(401)
        if self.path=="/v1/models":
            return self.reply(dict(object="list",data=[dict(id=MODEL,object="model",owned_by="local",created=0)]))
        self.send_error(404)

    def do_POST(self):
        if not self.authorized():
            return self.send_error(401)
        if self.path!="/v1/chat/completions":
            return self.send_error(404)
        size=self.headers.get("Content-Length","0")
        if "Transfer-Encoding" in self.headers or not size.isdecimal() or len(size)>9 or int(size)>33554432:
            return self.send_error(413)

        if len(self.headers.get_all('Content-Length',[]))!=1: return self.send_error(400)
        body=self.rfile.read(int(size))
        if len(body)!=int(size): return self.send_error(400)
        try:
            data=json.loads(body)
            if not isinstance(data.get('messages'),list) or not data['messages']: raise ValueError()
            cmd=command_of(data)
            title=control_title(data)
        except (ValueError,TypeError,AttributeError,KeyError,RecursionError):
            return self.send_error(400)
        if title: return self.answer(data,title)
        if cmd and cmd!='/START': return self.answer(data,control(cmd))
        try:
            obj=acquire()
        except Busy: return self.send_error(429,'Queue full')
        except Exception as exc:
            log.warning('acquire failed %s',type(exc).__name__)
            return self.send_error(503,'Model unavailable')
        conn=HTTPConnection('127.0.0.1',PORT,timeout=3600)
        started=False
        try:
            if cmd=='/START':
                started=True
                return self.answer(data,f'模型已就绪，上下文 {obj.ctx}K。')
            with lock:
                obj.check()
                conn.timeout=3
                conn.connect()
                conn.sock.settimeout(3600)
                obj.conn=conn
            conn.request('POST',self.path,body,{'Authorization':AUTH,'Content-Type':'application/json','Connection':'close'})
            response=conn.getresponse()
            self.send_response(response.status)
            self.send_header('Content-Type',response.getheader('Content-Type','application/json'))
            self.send_header('Connection','close')
            self.end_headers()
            started=True
            while chunk:=response.read1(65536):
                self.wfile.write(chunk)
        except (OSError,HTTPException,Cancelled):
            if not started: self.send_error(502)
        finally:
            conn.close()
            release(obj)

if __name__=='__main__':
    threading.Thread(target=reap,daemon=True).start()
    Server(('127.0.0.1',18081),Relay).serve_forever()
