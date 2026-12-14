"""Optional real integration check. Only a hash-pinned binary, freshly installed
in a temporary working directory on loopback. No installer, existing site or agent."""
import contextlib, hashlib, http.client, json, os, pathlib, secrets, socket, subprocess, sys, tempfile, time

SHA = "dab1a00dd273fc741795e18a2fdf4fe1b3b057478110911084abbe6929829bb2"
def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]

class Local:
    cookie = ""
    def __init__(self, port):
        self.port = port
    def call(self, path, obj=None, admin=False):
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=3)
        headers={"Content-Type":"application/json","Origin":f"http://127.0.0.1:{self.port}"}
        if admin: headers["Cookie"]=self.cookie
        try:
            c.request("GET" if obj is None else "POST",path,json.dumps(obj).encode() if obj is not None else None,headers)
            r=c.getresponse()
            if path=="/api/login":self.cookie=r.getheader("Set-Cookie","").split(";")[0]
            data=r.read()
            if r.status!=200:raise RuntimeError(f"HTTP {r.status} at {path}")
            return json.loads(data)
        finally:c.close()
    def wait(self, path, process):
        for _ in range(80):
            if process.poll() is not None:raise RuntimeError("isolated server stopped")
            try:return self.call(path)
            except (OSError,RuntimeError,ValueError):time.sleep(.1)
        raise RuntimeError("startup timeout")
    def report(self,token,cpu):
        r=self.call("/api/clients/v2/rpc",{"jsonrpc":"2.0","method":"agent.report","token":token,"id":1,
          "params":{"report":{"cpu":{"usage":cpu},"ram":{"used":2<<30,"total":8<<30},
            "disk":{"used":16<<30,"total":32<<30},"network":{"up":12345,"down":56789},"uptime":43210}}})
        assert r["result"]["status"]=="success"

@contextlib.contextmanager
def isolated(exe,count=2,setup=None):
    exe=pathlib.Path(exe).resolve()
    if hashlib.sha256(exe.read_bytes()).hexdigest()!=SHA:raise ValueError("Komari digest mismatch")
    with tempfile.TemporaryDirectory() as d:
        h=Local(port())
        env={"HOME":d,"TMPDIR":d,"GIN_MODE":"release","HTTP_PROXY":"http://127.0.0.1:0","HTTPS_PROXY":"http://127.0.0.1:0"}
        p=subprocess.Popen([str(exe),"server","--listen",f"127.0.0.1:{h.port}"],cwd=d,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            assert h.wait("/api/install/status",p)["data"]["required"]
            login={"username":"fixture","password":"X9z"+secrets.token_hex(32)}
            h.call("/api/install/complete",{**login,"sitename":"Demo","metric_dsn":"file:synthetic.db"})
            version=h.wait("/api/version",p)
            h.call("/api/login", login)
            tokens=[]
            for i in range(count):
                r=h.call("/api/admin/client/add",{"name":f"Demo {i+1}"},True)
                token=r["token"]
                h.call("/api/clients/v2/rpc",{"jsonrpc":"2.0","id":1,"method":"agent.basicInfo","token":token,
                   "params":{"info":{"cpu_name":"AMD EPYC 7502","cpu_cores":4,"os":"Debian 12","region":"🇫🇷",
                    "mem_total":8<<30,"disk_total":32<<30}}})
                tokens.append(token)
                h.report(token,13+i)
            time.sleep(.1)
            for i,token in enumerate(tokens):h.report(token,20+i)
            if setup is not None:setup(pathlib.Path(d), h)
            h.cookie=""
            yield h, tokens, version
        finally:
            p.terminate()
            try:p.wait(5)
            except subprocess.TimeoutExpired:p.kill();p.wait()

