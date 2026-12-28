"""Offline regression tests. Use an isolated key and fake model."""
import os, sys, unittest, threading, time
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
os.environ['OPERIT_KEY']='unit-test'
import relay as r

class Test(unittest.TestCase):
    def test_commands(self):
        def parse(msg):
            return r.command_of({'messages':[dict(role='user',content=msg)]})
        for msg in ('/stop <这里填什么>','请解释 /stop','/stop 是什么意思','/stop <unknown>','/stop <workspace_attachment>bad'):
            self.assertEqual(parse(msg),'')
        for msg in ('/stop','/STOP','/stop\n<workspace_attachment><data>abc</data></workspace_attachment>'):
            self.assertEqual(parse(msg),'/STOP')
        for cmd in ('status','start','stop','ctx 64','idle 600'):
            self.assertTrue(r.control_title(dict(messages=[dict(role='system',content='生成标题'),dict(role='user',content='标题 /'+cmd)])))
        self.assertIn('用法',r.control('/CTX 8'))
        self.assertIn('用法',r.control('/IDLE 0'))
    @patch.object(r,'Child')
    @patch.object(r.Instance,'wait_ready')
    def test_late_release(self,*_):
        with patch.object(r,'PORT',0):
            a=r.acquire()
            r.control('/STOP')
            b=r.acquire()
            b.ready=True
            r.release(b)
            t=b.last
            self.assertIn('空闲，',r.control('/STATUS'))
            r.release(a)
            self.assertEqual((a.active,b.active,b.last),(0,0,t))
            self.assertIs(r.current,b)
            r.stop()
    @patch.object(r,'Child')
    def test_queue(self,*_):
        with patch.object(r,'PORT',0):
            obj=r.current=r.Instance()
            obj.ready=True
            a=r.acquire()
            def call():
                try:r.acquire()
                except r.Cancelled:return
            threads=[threading.Thread(target=call) for i in range(4)]
            for t in threads:t.start()
            for i in range(50):
                if obj.active==5: break
                time.sleep(.01)
            self.assertEqual(obj.active,5)
            with self.assertRaises(r.Busy):r.acquire()
            self.assertIn('处理中',r.control('/CTX 64'))
            r.stop()
            r.release(a)
            for t in threads:t.join(2)
            self.assertEqual(obj.active,0)
    def test_server_cap(self):
        for i in range(16):self.assertTrue(r.Server.slots.acquire(False))
        self.assertFalse(r.Server.slots.acquire(False))
        for i in range(16):r.Server.slots.release()
    def test_overload_response(self):
        import socket,http.client
        srv=r.Server(('127.0.0.1',0),r.Relay)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        def check(expected):
            c=http.client.HTTPConnection(*srv.server_address,timeout=2)
            try:
                c.request('GET','/health')
                self.assertEqual(c.getresponse().status,expected)
            finally:c.close()
        clients=[]
        try:
            for _ in range(16):
                s=socket.create_connection(srv.server_address,timeout=2)
                clients.append(s)
                s.sendall(b'GET /health HTTP/1.1\r\n')
            time.sleep(.2)
            check(503)
        finally:
            for s in clients:s.close()
            time.sleep(.3)
            try:check(200)
            finally:
                srv.shutdown()
                srv.server_close()
if __name__=='__main__':unittest.main()
