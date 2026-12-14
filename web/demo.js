// Only imported by a demo configuration. No fallback from failed real requests.
const samples = [
  ['Vega', 'Stockholm', 'SE', 'AMD EPYC 7543', 4, 16, 160, 31.6, 54.2, 28.8, 'online'],
  ['Altair', 'Montreal', 'CA', 'Intel Xeon Gold 6338', 8, 32, 500, 92.8, 82.4, 62.3, 'online'],
  ['Deneb', 'Helsinki', 'FI', 'Ampere Altra', 2, 8, 80, 8.4, 32.6, 41.2, 'online'],
  ['Lyra', 'Sydney', 'AU', 'AMD EPYC 7763', 4, 8, 100, 17, 25, 7, 'paused'],
  ['Cygnus', 'London', 'GB', 'Intel Xeon E5', 2, 4, 40, 51, 57, 41, 'offline'],
  ['Rigel', 'Warsaw', 'PL', 'AMD EPYC 7642', 4, 8, 60, 13, 41, 12, 'released']
];
const GiB = 2 ** 30;
export function demoSnapshot(params) {
  const size = params.get('count') ?? '5';
  const count = /^([0-9]|[1-4][0-9]|50)$/.test(size) ? Number(size) : 5;
  const edge = params.get('case') === 'edge';
  const timestamp = Date.now();
  const nodes = Array.from({length: count}, (_, i) => {
    const index = i % samples.length;
    const [label,region,flag,cpuName,cores,ram,diskGB,cpu,memory,disk,status] = samples[index];
    const wayfarer = [2,3,5].includes(index);
    const age = edge && i === 1 ? 1800 : status === 'online' ? i % 7 : 2940;
    const updatedAt = timestamp - age * 1000;
    const missing = edge && i === 2;
    const name = edge && i === 0 ? '<sample> – A very long observatory name for a small display · α星' :
      label + (i >= 6 ? ' ' + (i + 1) : '');
    const upload = Math.round(73000 + 720000 * Math.abs(Math.sin(2*i+1)));
    const download = Math.round(upload * (i + 2) * 0.86);
    const history = missing ? [] : Array.from({length: 73}, (_, j) => {
      const t = updatedAt - (72 - j) * 300000;
      const w = j + 7*i;
      const a = Math.sin(w * 0.34) + 0.5 * Math.sin(w * 2.8) + 0.29 * Math.cos(w * 8);
      if (j === 72) return {t,cpu,memory,upload,download};
      if ((j >= 23 && j <= 27) || (wayfarer && j < 34)) return {t,cpu:null,memory:null,upload:null,download:null};
      return {t,cpu:Math.max(0,Math.min(100,cpu+a*8)), memory:memory+a*2+Math.sin(w*0.09)*6,
        upload:Math.round(upload*(1-a*0.38)), download:Math.round(download*(1+a*0.36))};
    });
    const active = status === 'online' && !missing;
    return {id:'star-'+(i+1),name,region,flag,wayfarer,status,os:['Debian 12','Ubuntu 24.04','Alpine Linux','Fedora','Debian 13','Ubuntu 22.04'][index],remainingSeconds:wayfarer&&active?10080:null,updatedAt,cpuName,cores,
      memoryTotal:ram*GiB,diskTotal:diskGB*GiB,history,
      cpu:active?cpu:null,memory:active?memory:null,disk:active?disk:null,
      upload:active?upload:null,download:active?download:null,
      uptime:active?(wayfarer?11520:3928121-37923*i):null};
  });
  return {timestamp,nodes};
}
