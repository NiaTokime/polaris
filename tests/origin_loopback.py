"""One disposable, digest-pinned Komari with synthetic reports. No credentials emitted."""
import argparse, base64, contextlib, hashlib, http.client, json, pathlib
import secrets, subprocess, sys, threading, time
from origin_fixture import isolated, SHA

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'runtime'))
import serve

def view(body):
    out = subprocess.run(['node', str(ROOT / 'tests' / 'origin_contract.mjs'), '--stdin'],
                         timeout=10, input=body, capture_output=True, check=True)
    return sorted(json.loads(out.stdout)['nodes'], key=lambda x: x['cpu']['usage_percent'] or 0)

def run(exe):
    if not __debug__:
        raise RuntimeError('Assertions required')
    pw = secrets.token_hex(24)
    headers = {'Authorization':'Basic ' + base64.b64encode(('polaris:'+pw).encode()).decode()}
    checks = {}
    def check(name, valid):
        if not valid:
            raise AssertionError(name)
        checks[name] = True
    with contextlib.ExitStack() as cleanup:
        with isolated(exe) as (fixture, tokens, version):
            check('komari_1_6_2',version['data']['version']=='1.6.2')
            fixture.call('/api/clients/v2/rpc',dict(jsonrpc='2.0',method='agent.report',token=tokens[0],id=1,
                params=dict(report=dict(cpu=dict(usage=42),ram=dict(used=2<<30,total=8<<30),
                  disk=dict(used=16<<30,total=32<<30),network=dict(up=23,down=45,totalUp=1234567890,totalDown=2147483648),uptime=1234))))
            upstream=serve.request(fixture.port)['data']
            private=tokens+[pw,headers['Authorization'],'Demo 1','Demo 2']+[r['uuid'] for r in upstream]
            dashboard=cleanup.enter_context(serve.Dashboard(0,fixture.port,pw))
            th=threading.Thread(target=dashboard.serve_forever,args=(0.05,),daemon=True)
            th.start()
            cleanup.callback(th.join,3)
            cleanup.callback(dashboard.shutdown)
            def get(path='/api/snapshot',method='GET',h=headers):
                with contextlib.closing(http.client.HTTPConnection(serve.HOST,dashboard.server_port,timeout=5)) as c:
                    c.request(method,path,headers=h)
                    r=c.getresponse()
                    data=r.read()
                    assert r.getheader('Cache-Control')=='no-store' and not r.getheader('Access-Control-Allow-Origin')
                    assert all(s.encode() not in data for s in private)
                    return r.status,data
            check('unauthenticated_denied',get(h={})==(401,b''))
            check('cross_origin_denied',get(h={**headers,'Origin':'https://example.invalid'})==(403,b''))
            check('no_demo_in_live',get('/demo.js')==(404,b'') and json.loads(get('/config.json')[1])['mode']=='live')
            check('no_management_routes',all(get(path)[0]==404 for path in ['/api/admin','/api/login','/api/rpc2','/api/nodes']))
            check('mutating_methods_rejected',all(get(method=m)[0]==405 for m in ['DELETE','PUT','POST','PATCH']))
            code,body=get()
            check('live_two_nodes',code==200 and len(json.loads(body)['nodes'])==2)
            a,b=view(body)
            check('no_identity_leak',all(s not in json.dumps([a,b]) for s in private)
                  and all(n['region']==n['flag']=='' for n in [a,b]))
            check('cpu_exact',[a['cpu']['usage_percent'],b['cpu']['usage_percent']]==[21,42])
            check('capacity_exact',b['memory']['ram']==dict(total_bytes=8<<30,used_bytes=2<<30,used_percent=25)
                  and b['disk']==[dict(total_bytes=32<<30,used_bytes=16<<30,used_percent=50)])
            check('direction_exact',
                  {k: b['network'][k] for k in ('tx_bytes_per_second', 'rx_bytes_per_second',
                                                'tx_bytes_total', 'rx_bytes_total')}
                  == dict(tx_bytes_per_second=23, rx_bytes_per_second=45,
                          tx_bytes_total=1234567890, rx_bytes_total=2147483648))
            check('absent_total_unknown',a['network']['rx_bytes_total'] is None and a['network']['tx_bytes_total'] is None)
            check('uptime_exact',b['uptime_seconds']==1234)
            check('history_last',b['history']['points'][-1]['cpu_percent']==42 and b['history']['points'][-1]['ram_percent']==25)
        # Let the real 3s cache elapse after shutdown; do not mock the outage.
        time.sleep(max(0, dashboard.next_sample-time.monotonic())+.1)
        check('backend_stop_503_no_demo',get()==(503,b''))
    check('local_dashboard_stopped',not th.is_alive() and dashboard.fileno()==-1)
    print(json.dumps(dict(result='ISOLATED PASS',backend='Komari 1.6.2',input='synthetic',
          backend_sha256=SHA, hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest()
          for p in ('runtime/serve.py','web/app.js')},checks=checks, passed=len(checks)),indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--komari',required=True)
    run(parser.parse_args().komari)
