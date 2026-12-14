"""Independent loopback HTTP contract probe (standard-library only)."""
import argparse
import http.client
import json
import os
from urllib.parse import urlsplit

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("base", help="http://127.0.0.1:port, a disposable fixture")
    ap.add_argument("--authenticated",action="store_true",
                    help="read POLARIS_TEST_AUTHORIZATION from the test environment")
    a=ap.parse_args()
    u=urlsplit(a.base)
    if u.scheme!="http" or u.hostname!="127.0.0.1" or not u.port or u.username or u.password or u.path not in ("","/") or u.query or u.fragment:
        ap.error("literal loopback fixture only")
    auth=os.environ.get("POLARIS_TEST_AUTHORIZATION") if a.authenticated else None
    if a.authenticated and not auth:
        ap.error("auth flag requires fixture environment variable")
    def request(path, method="GET", authentication=auth):
        h={"Authorization": authentication} if authentication else {}
        with_connection=http.client.HTTPConnection(u.hostname,u.port,timeout=3)
        try:
            with_connection.request(method,path,headers=h)
            r=with_connection.getresponse()
            body=r.read(3_000_001)
            if len(body)>3_000_000: raise ValueError("unbounded response")
            assert not auth or auth.encode() not in body
            return r.status,{k.lower():v for k,v in r.getheaders()},body
        finally:with_connection.close()
    checks={}
    res=request("/")
    checks["page_ok"]=res[0]==200 and b"Polaris" in res[2]
    checks["no_wildcard_cross_origin"]=res[1].get("access-control-allow-origin")!="*"
    for name,path in (("admin","/admin"),("terminal","/terminal"),("unmapped_api","/api/nodes")):
        checks[name+"_not_forwarded"]=request(path)[0] in (403,404,405)
    checks["write_not_supported"]=request("/api/snapshot","POST")[0] in (403,404,405,501)
    if auth:
        checks["private_data_requires_auth"]=request("/api/snapshot",authentication=None)[0] in (401,403)
    snap=request("/api/snapshot")
    checks["snapshot_ok" if auth else "demo_has_no_live_api"]=snap[0]==(200 if auth else 404)
    if snap[0]==200:
        payload=json.loads(snap[2])
        checks["normalized_nodes"]=isinstance(payload.get("nodes"),list)
    print(json.dumps(checks,indent=2))
    if not all(checks.values()):raise SystemExit(1)
if __name__=="__main__":main()
