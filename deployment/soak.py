"""Bounded, synthetic loopback service probe. Does not exercise a browser or live upstream."""
from pathlib import Path
import argparse, datetime, hashlib, http.client, json, os, queue, signal
import socket, subprocess, sys, threading, time

ROOT=Path(__file__).resolve().parents[1]
HOST='127.0.0.1'
FILES=('index.html','app.js','polaris.css','demo.js')
def require(ok, message):
    if not ok: raise RuntimeError(message)

def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')

def port_free(port):
    with socket.socket() as s:
        s.settimeout(.4)
        try: s.connect((HOST,port))
        except ConnectionRefusedError: return True
        except OSError: return None
        return False

def rss(pid):
    try:
        for line in Path(f'/proc/{pid}/status').read_text().splitlines():
            if line.startswith('VmRSS:'): return int(line.split()[1])
    except (OSError, ValueError): pass
    return None

def run(root, seconds, interval, write):
    """Own just one Demo process. No upstream, browser or credentials involved."""
    hashes={k:hashlib.sha256((root/'web'/k).read_bytes()).digest() for k in FILES}
    with socket.socket() as s:
        s.bind((HOST,0))
        port=s.getsockname()[1]
    env={k:os.environ[k] for k in ('SystemRoot','SYSTEMROOT','WINDIR','LANG','LC_ALL') if k in os.environ}
    child=subprocess.Popen([sys.executable,'-I','-B',str(root/'runtime'/'serve.py'),'--port',str(port)],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,cwd=root)
    started=False
    t0=time.monotonic()
    reason='failed'
    n=0
    last=None
    longest=0.
    try:
        q=queue.Queue()
        threading.Thread(target=lambda:q.put(child.stdout.readline(128)),daemon=True).start()
        require(q.get(timeout=8).strip()==f'http://{HOST}:{port} Demo'.encode(), 'startup')
        started=True
        t0=time.monotonic()
        t1=time.time()
        write(dict(event='start',scope='isolated-demo-service-only',target_s=seconds,
                   interval_s=interval,utc=utc(),deadline_utc=datetime.datetime.fromtimestamp(
                   t1+seconds,datetime.timezone.utc).isoformat(),mode='demo'))
        def left(): return min(t0+seconds-time.monotonic(),t1+seconds-time.time())
        while left()>0:
            require(child.poll() is None,'child_exited')
            t=time.monotonic()
            gap=0 if last is None else t-last
            longest=max(longest,gap)
            last=t
            # Check immutable bytes. This is not a claim of live sampling.
            name=FILES[n%len(FILES)]
            conn=http.client.HTTPConnection(HOST,port,timeout=max(.01,min(2.,left())))
            try:
                conn.request('GET','/' if name=='index.html' else '/'+name)
                res=conn.getresponse()
                require(res.status==200 and res.getheader('Cache-Control')=='no-store' and
                        hashlib.sha256(res.read(4*1024*1024)).digest()==hashes[name], 'asset_mismatch')
            finally: conn.close()
            n+=1
            write(dict(event='sample',utc=utc(),elapsed_s=round(t-t0,4),file=name,
                  request_ms=round((time.monotonic()-t)*1000,3),rss_kib=rss(child.pid),gap_s=round(gap,4)))
            next_sample=t+interval
            while left()>0 and time.monotonic()<next_sample:
                time.sleep(max(0,min(1.,left(),next_sample-time.monotonic())))
        require(child.poll() is None,'child_exited')
        require(n>0 and longest<=interval*1.5+2 and time.monotonic()-last<=interval*1.5+2,'sampling_gap')
        require(abs(time.monotonic()-t0-seconds)<=2 and abs(time.time()-t1-seconds)<=2,'clock_jump')
        reason='duration_elapsed'
    except KeyboardInterrupt:
        reason='interrupt'
    except Exception as exc:
        reason=str(exc) if type(exc) is RuntimeError else type(exc).__name__
    finally:
        elapsed=time.monotonic()-t0 if started else 0
        if child.poll() is None:
            child.terminate()
            try: child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)
        child.stdout.close()
        closed=port_free(port) if started else None
        write(dict(event='stop',reason=reason,utc=utc(),elapsed_s=round(elapsed,3),
                   samples=n,max_gap_s=round(longest,4),stopped=child.poll() is not None,port_closed=closed))
    return reason=='duration_elapsed' and closed is True

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seconds',type=int,default=30)
    p.add_argument('--interval',type=int,default=5)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--approved-sandbox',action='store_true',help='Only for permitted long windows; not an authorization grant')
    a=p.parse_args()
    if not (1<=a.interval<=min(a.seconds,300) and a.seconds<=259200):p.error('invalid interval or duration')
    if a.seconds>600 and (not a.approved_sandbox or a.interval<15):p.error('long run needs approved sandbox and interval >=15 s')
    def stop(*args): raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM,stop)
    with a.output.open('x',encoding='utf-8') as f:
        ok=run(ROOT,a.seconds,a.interval,lambda obj:print(json.dumps(obj),file=f,flush=True))
    sys.exit(0 if ok else 1)
