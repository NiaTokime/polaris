// Tests the exact mapper shipped in web/app.js; not a second implementation.
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { runInNewContext } from 'node:vm';
const source = readFileSync(new URL('../web/app.js', import.meta.url), 'utf8');
const functionText = source.match(/^function originSnapshot\(snapshot, config, now = Date\.now\(\)\) \{[\s\S]*?^\}$/m)?.[0];
assert.ok(functionText, 'Missing exact mapper in application bundle');
const map = runInNewContext('(' + functionText + ')');
if (process.argv[2] === '--stdin') {
  const input = JSON.parse(readFileSync(0, 'utf8'));
  console.log(JSON.stringify(map(input, {mode:'live'})));
} else {
  const id = 'node-0123456789abcdef', now = 1740000000000;
  const base = {id, name: 'upstream-private-label', region:'JP', flag:'JP', status:'online',
    wayfarer:true, remainingSeconds:3600, updatedAt:now, cpu:0, cores:4, memoryTotal:400,
    memory:25, memoryBytes:100, disk:60, diskTotal:1000, diskBytes:600, upload:21, download:34,
    uploadTotal:999, downloadTotal:777, uptime:200, token:'do-not-project', history:[]};
  const live = {mode:'live'}, demo = {mode:'demo'};
  const project = (overrides={},config=live,when=now) =>
    map({timestamp:now,nodes:[{...base,...overrides}]},config,when).nodes[0];
  let n = 0;
  const test = (title, run) => { run(); console.log('ok', ++n, title); };
  test('exact percentages, byte capacities, direction and uptime', ()=>{
    const o = project();
    assert.equal(o.cpu.usage_percent,0);
    assert.equal(o.memory.ram.used_percent,25);
    assert.equal(o.memory.ram.used_bytes,100);
    assert.equal(o.disk[0].used_percent,60);
    assert.equal(o.disk[0].used_bytes,600);
    assert.equal(o.network.tx_bytes_per_second,21);
    assert.equal(o.network.rx_bytes_per_second,34);
    assert.equal(o.network.tx_bytes_total,999);
    assert.equal(o.network.rx_bytes_total,777);
    assert.equal(o.uptime_seconds,200);
    assert.equal(o.system.logical_processors,4);
    assert.equal(o.system.vcpu_count,undefined);
    assert.equal(o.disk[0].mount,undefined);
  });
  test('unknown is not zero and bad measurements cannot look valid', ()=>{
    const o = project({cpu:-4,disk:120,memory:'45',upload:-1,download:null,uptime:null,cores:1.5,uploadTotal:0});
    for (const x of [o.cpu.usage_percent,o.disk[0].used_percent,o.memory.ram.used_percent,
       o.upload,o.download,o.uptime_seconds,o.cores,o.network.tx_bytes_total]) assert.equal(x,null);
    assert.equal(project({diskTotal:0}).disk[0].used_percent,null);
  });
  test('inaccessible live state hides current readings, not hardware or last timestamp', ()=>{
    for (const status of ['offline','unknown','paused','released']) {
      const o = project({status});
      assert.equal(o.status,status==='offline'?'offline':'unknown');
      for(const x of [o.cpu.usage_percent,o.memory.ram.used_bytes,o.disk[0].used_percent,
          o.upload,o.network.rx_bytes_total,o.uptime]) assert.equal(x,null);
      assert.equal(o.diskTotal,1000);assert.equal(o.updatedAt,now);
    }
  });
  test('current-state validity window mirrors backend', ()=>{
    assert.equal(project({},live,now+35000).status,'online');
    assert.equal(project({},live,now+35001).status,'stale');
    assert.equal(project({updatedAt:now+5001}).status,'stale');
    assert.equal(project({updatedAt:null}).status,'stale');
    assert.equal(project({updatedAt:now-44000}).memory.ram.used_bytes,null);
  });
  test('no live region, name, task or lifecycle inference; config is presentation only', ()=>{
    const o=project();
    assert.equal(o.name,'Node 012345');assert.equal(o.flag,'');assert.equal(o.region,'');
    assert.equal(o.wayfarer,false);assert.equal(o.remainingSeconds,null);
    assert.ok(!JSON.stringify(o).includes('do-not-project'));
    const alias=project({}, {mode:'live', nodes:{[id]:{name:'Sample',region:'Test',flag:'us',status:'released',wayfarer:true}}});
    assert.equal(alias.name,'Sample');assert.equal(alias.region,'Test');assert.equal(alias.flag,'US');
    assert.equal(alias.type,'Wayfarer');assert.equal(alias.status,'online');assert.equal(alias.remainingSeconds,null);
  });
  test('explicit synthetic lifecycle; no mixed identities, duplicate or malformed rows', ()=>{
    const p = {id:'star-1'};
    for (const status of ['paused','released']) {
      const o=project({...p,status},demo);
      assert.equal(o.status,status);assert.equal(o.disk[0].used_bytes,null);
    }
    assert.throws(()=>project({},demo));
    assert.throws(()=>project(p,live));
    assert.throws(()=>project({},{mode:'other'}));
    assert.throws(()=>map({timestamp:now,nodes:[base,base]},live));
    assert.throws(()=>map({timestamp:now,nodes:new Array(51).fill(base)},live));
    assert.throws(()=>project({history:[{t:now},{t:now-10}]}));
    assert.throws(()=>project({history:new Array(674)}));
  });
  test('no historical RAM ratio inferred from present capacity; gaps and boundaries', ()=>{
    const points=project({history:[
      {t:now-22000000,cpu:50},{t:now-700000,aggregate:true,cpu:9,memoryBytes:11,memory:12},
      {t:now-100000,aggregate:true,cpu:5},{t:now-38000,cpu:10,memory:40},
      {t:now-30000,cpu:null,memory:null},{t:now,cpu:0,memory:0}
    ]}).history.points;
    assert.equal(points.length,5);
    assert.equal(points[0].ram_percent,null);assert.equal(points[0].ram_used_bytes,11);
    assert.equal(points[0].ram_total_bytes,null);
    assert.equal(points[1].gapBefore,true);assert.equal(points[2].gapBefore,true);
    assert.equal(points[2].ram_percent,40);assert.equal(points[3].status,'unknown');
    assert.equal(points[4].gapBefore,true);assert.equal(points[4].cpu_percent,0);
  });
  test('empty is empty, not synthetic',()=>assert.equal(map({timestamp:now,nodes:[]},live).nodes.length,0));
  test('V0.2 latency, monthly traffic, packet loss gating, and independent bandwidth utilization', ()=>{
    const plain = project({latencyMs:28.4, lossPercent:5.0, monthUpload:120e9, monthDownload:240e9});
    assert.equal(plain.network.latency_ms, 28.4);
    assert.equal(plain.network.loss_percent, null);
    assert.equal(plain.network.month_tx_bytes, 120e9);
    assert.equal(plain.network.month_rx_bytes, 240e9);
    assert.equal(plain.network.tx_util_percent, null);
    assert.equal(plain.network.rx_util_percent, null);
    assert.equal(plain.quota_bytes, null);

    const ascella = project(
      {latencyMs:142.5, lossPercent:2.5, upload:10500000, download:2000000,
       monthUpload:740e9, monthDownload:900e9, monthPeriod:'2026-12',
       quotaMailState:'sent', quotaMailAt:now},
      {mode:'live', nodes:{[id]:{
        name:'Ascella', packetLoss:true, quotaBytes:2000000000000, quotaWarnPercent:80,
        bandwidthUpBps:100000000, latencyWarnMs:80, latencyHighMs:180
      }}}
    );
    assert.equal(ascella.packetLoss, true);
    assert.equal(ascella.network.loss_percent, 2.5);
    assert.equal(ascella.network.tx_util_percent, 84);
    assert.equal(ascella.network.rx_util_percent, null);
    assert.equal(ascella.quota_bytes, 2000000000000);
    assert.equal(ascella.quota_mail_state, 'sent');
    assert.equal(ascella.latency_warn_ms, 80);
    assert.equal(ascella.latency_high_ms, 180);

    const invalid = project({latencyMs:-5, lossPercent:120, monthUpload:-1, bandwidthUpBps:0, quotaMailState:'forged'},
      {mode:'live', nodes:{[id]:{packetLoss:true, quotaBytes:2000000000000}}});
    assert.equal(invalid.network.latency_ms, null);
    assert.equal(invalid.network.loss_percent, null);
    assert.equal(invalid.network.month_tx_bytes, null);
    assert.equal(invalid.network.tx_util_percent, null);
    assert.equal(invalid.quota_mail_state, '');
  });
  test('bandwidth rate utilization boundary discipline and zero/unbounded safety', ()=>{
    const cfg = {mode:'live', nodes:{[id]:{bandwidthUpBps:100000000, bandwidthDownBps:100000000}}};
    // 79.96% must NOT round up to 80.0% warning; 89.96% must NOT round up to 90.0% high
    const b1 = project({upload:9995000, download:11245000}, cfg);
    assert.equal(b1.network.tx_util_percent, 79.9);
    assert.equal(b1.network.rx_util_percent, 89.9);
    // Exact thresholds 80.0% and 90.0%
    const b2 = project({upload:10000000, download:11250000}, cfg);
    assert.equal(b2.network.tx_util_percent, 80);
    assert.equal(b2.network.rx_util_percent, 90);
    // Zero rate is valid 0%, unbounded direction stays null
    const b3 = project({upload:0, download:5000000}, {mode:'live', nodes:{[id]:{bandwidthUpBps:100000000}}});
    assert.equal(b3.network.tx_util_percent, 0);
    assert.equal(b3.network.rx_util_percent, null);
  });
  console.log('ISOLATED PASS',n);
}
