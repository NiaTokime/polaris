"""Bounded live browser check, real loopback outage + new disposable upstream on the same port.
No fixtures outside loopback. No real site, agent, persistent browser, or saved credentials.
"""
import argparse, contextlib, hashlib, json, pathlib, secrets, sys, threading, time
from unittest.mock import patch
from playwright.sync_api import sync_playwright
import origin_fixture as fx

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'runtime'))
import serve

def run(exe,binary):
    if not __debug__:
        raise RuntimeError('Assertions required')
    pw=secrets.token_hex(24)
    started=time.monotonic()
    observations=[]
    def mark(name):
        observations.append(dict(phase=name,seconds=round(time.monotonic()-started,3)))
    requests=[]
    unexpected=[]
    errors=[]
    def forbid(_):
        errors.append(True)
    with sync_playwright() as p, contextlib.ExitStack() as cleanup:
        browser=p.chromium.launch(executable_path=binary,chromium_sandbox=True,headless=True)
        cleanup.callback(browser.close)
        ver=browser.version
        with fx.isolated(exe) as (up,tokens,version):
            assert version['data']['version']=='1.6.2'
            dashboard=cleanup.enter_context(serve.Dashboard(0,up.port,pw))
            th=threading.Thread(target=dashboard.serve_forever,args=(0.05,),daemon=True)
            th.start()
            cleanup.callback(th.join,2)
            cleanup.callback(dashboard.shutdown)
            context=browser.new_context(viewport={'width':390,'height':850},service_workers='block',
                http_credentials=dict(origin=dashboard.origin,username='polaris',password=pw))
            cleanup.callback(context.close)
            def gate(route):
                url=route.request.url
                if not url.startswith(dashboard.origin + '/') or route.request.method != 'GET':
                    unexpected.append(True)
                    return route.abort()
                route.continue_()
            context.route('**/*',gate)
            page=context.new_page()
            page.on('pageerror',forbid)
            page.on('response',lambda response:requests.append(response.status) if response.url==dashboard.origin+'/api/snapshot' else None)
            page.set_default_timeout(23000)
            page.goto(dashboard.origin)
            page.locator('.node').first.wait_for(timeout=6500)
            assert page.locator('.node').count()==2
            def cpu():
                return sorted(page.locator('.node [data-resource="cpu"] .signal-number').all_text_contents())
            assert cpu()==['20.0%', '21.0%']
            assert 'Demo' not in page.locator('body').inner_text()
            page.locator('.history-toggle').first.click()
            page.locator('.history-plot svg').first.wait_for(timeout=2500)
            mark('two_live_nodes_and_history')
        mark('first_komari_stopped')
        page.locator('#notice').wait_for()
        assert page.locator('.node').count()==0 and requests[-1]==503
        assert 'Demo' not in page.locator('body').inner_text()
        mark('503_no_cards_or_demo')
        # Only fix the free loopback port selection. No responses, clocks, or timers mocked.
        with patch.object(fx,'port',return_value=up.port), fx.isolated(exe,count=1) as (new,keys,_):
            new.report(keys[0],49)
            mark('fresh_komari_ready')
            page.locator('.node').first.wait_for()
            assert page.locator('.node').count()==1 and cpu()==['49.0%'] and requests[-1]==200
            assert page.locator('#notice').is_hidden()
            assert not errors and not unexpected
            assert 'Demo' not in page.locator('body').inner_text()
            mark('auto_recovered_one_fresh_node')
    assert not th.is_alive() and dashboard.fileno()==-1
    mark('teardown')
    print(json.dumps(dict(result='ISOLATED PASS',browser=ver,komari='1.6.2',sha256=fx.SHA,
      inputs='synthetic reports; backend replacement, not a stored-data recovery',
      elapsed_phases=observations,snapshot_http=requests,unexpected_requests=len(unexpected),
      page_errors=len(errors),hashes={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest()
          for path in ['web/index.html','web/app.js','web/polaris.css','runtime/serve.py']}),indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--komari',required=True)
    parser.add_argument('--chromium',required=True)
    args=parser.parse_args()
    run(args.komari,args.chromium)
