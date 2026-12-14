"""ORIGIN verification: same assets in standalone file and CSP-restricted local mode.
Requires Playwright and a Chromium binary. No credentials, live agent or network backend.
"""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from runtime.serve import Dashboard
from deployment.export_offline import render


def check(browser,url,offline):
    page=browser.new_page(viewport={"width":390,"height":844}, reduced_motion="reduce")
    errors=[]
    requests=[]
    page.set_default_timeout(4500)
    page.on("pageerror",lambda e: errors.append(str(e)))
    page.on("console",lambda m: errors.append(m.text) if m.type=="error" else None)
    page.on("request",lambda q: requests.append(q.url))
    def local(route):
        if route.request.url.startswith(url.split("?")[0]):
            route.continue_()
        else:
            errors.append("off-origin request")
            route.abort()
    page.route("**/*",local)
    page.goto(url+"?theme=dark&count=5")
    page.wait_for_selector(".node:nth-child(5)")
    assert page.locator(".node-name h2").all_text_contents()==["Vega","Altair","Deneb","Lyra","Cygnus"]
    assert page.locator(".node").count()==5
    assert page.locator(".wayfarer-card").count()==2
    assert page.locator(".badge").all_text_contents()[-2:]==["已暂停","离线"]
    assert page.locator(".node").nth(1).locator('[data-risk="high"] .lunar-mark').is_visible()
    assert page.locator(".node").nth(1).locator('[data-risk="high"] [role="meter"]').get_attribute("aria-valuetext").endswith("高负载")
    assert page.locator(".node").nth(3).locator('[data-resource="cpu"] .signal-number').text_content()=="—"
    assert page.evaluate('new Set(Array.from(document.querySelectorAll("[id]"),e=>e.id)).size===document.querySelectorAll("[id]").length')
    assert 'Demo' in page.locator('#runtime-label').text_content()
    page.locator('#theme').click()
    assert page.locator("html").get_attribute("data-theme")=="light"
    for idx in (0,2):
        card=page.locator(".node").nth(idx)
        card.locator(".history-toggle").click()
        card.locator(".history-plot svg").wait_for()
        if idx==0: assert card.locator("path.chart-cpu").count()>=2
        card.locator(".history-head select").select_option("1")
        card.locator(".history-slider").press("ArrowLeft")
        card.locator(".node-foot button:last-child").click()
        assert card.locator(".node-foot button:last-child").get_attribute("aria-expanded")=="true"
    if offline:
        for mode,count in [('1',1),('6',6),('20',20),('edge',5),('0',0)]:
            page.locator("#example").select_option(mode)
            assert page.locator(".node").count()==count
            if count==6: assert page.locator(".badge").last.text_content()=="已释放"
            if mode=='edge':
                assert page.locator(".badge").nth(1).text_content()=="数据过期"
                assert page.locator(".node-name h2").first.text_content().startswith("<sample>")
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
        assert len(requests)==1
    else:
        assert set(x.split('?')[0][len(url):] for x in requests)=={'','app.js','config.json','demo.js','polaris.css'}
    assert not errors,errors
    page.close()
    return {"mode":"offline" if offline else "loopback","requests":len(requests),"external":0,
            "errors":errors,"scope":"synthetic data only","result":"ISOLATED PASS"}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--chromium",required=True)
    args=parser.parse_args()
    with TemporaryDirectory() as tmp,Dashboard(0) as dashboard,sync_playwright() as p:
        Thread(target=dashboard.serve_forever,daemon=True).start()
        try:
            demo=Path(tmp)/"demo.html"
            demo.write_bytes(render())
            browser=p.chromium.launch(executable_path=args.chromium,chromium_sandbox=True)
            tests=[check(browser,demo.as_uri(),True),check(browser,dashboard.origin+"/",False)]
            print(json.dumps({"browser":browser.version,"tests":tests},indent=2))
            browser.close()
        finally:
            dashboard.shutdown()
