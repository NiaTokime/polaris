// Only imported by a demo configuration. No fallback from failed real requests.
const samples = [
  // [name, region, flag, cpuName, cores, ramGiB, diskGB, cpu, memory, disk, status, latencyMs, monthRx, monthTx, bwUpMbps, bwDownMbps]
  ['Vega', 'Stockholm', 'SE', 'AMD EPYC 7543', 4, 16, 160, 31.6, 54.2, 28.8, 'online', 28.4, 660e9, 580e9, 100, 100],
  ['Altair', 'Montreal', 'CA', 'Intel Xeon Gold 6338', 8, 32, 500, 92.8, 82.4, 62.3, 'online', 138.6, 184e9, 112e9, 100, 100],
  ['Deneb', 'Helsinki', 'FI', 'Ampere Altra', 2, 8, 80, 8.4, 32.6, 41.2, 'online', 246.5, 48.2e9, 19.6e9, null, null],
  ['Lyra', 'Sydney', 'AU', 'AMD EPYC 7763', 4, 8, 100, 17, 25, 7, 'paused', null, null, null, null, null],
  ['Cygnus', 'London', 'GB', 'Intel Xeon E5', 2, 4, 40, 51, 57, 41, 'offline', null, null, null, null, null],
  ['Rigel', 'Warsaw', 'PL', 'AMD EPYC 7642', 4, 8, 60, 13, 41, 12, 'released', null, null, null, null, null]
];
const GiB = 2 ** 30;
export function demoSnapshot(params) {
  const size = params.get('count') ?? '5';
  const count = /^([0-9]|[1-4][0-9]|50)$/.test(size) ? Number(size) : 5;
  const scene = params.get('scene') || '';
  const edge = params.get('case') === 'edge' || scene === 'missing';
  const warning = scene === 'warning';
  const timestamp = Date.now();
  const period = new Date(timestamp).toISOString().slice(0, 7);
  const nodes = Array.from({length: count}, (_, i) => {
    const index = i % samples.length;
    const [label,region,flag,cpuName,cores,ram,diskGB,cpu,memory,disk,status,baseLatency,baseRx,baseTx,bwUp,bwDown] = samples[index];
    const wayfarer = [2,3,5].includes(index);
    const age = edge && i === 1 ? 1800 : status === 'online' ? i % 7 : 2940;
    const updatedAt = timestamp - age * 1000;
    const missing = edge && i === 2;
    const name = params.get('case') === 'edge' && i === 0
      ? '<sample> – A very long observatory name for a small display · α星'
      : label + (i >= 6 ? ' ' + (i + 1) : '');
    let upload = Math.round(73000 + 720000 * Math.abs(Math.sin(2*i+1)));
    let download = Math.round(upload * (i + 2) * 0.86);
    if (i === 0 && warning) {
      // Showcase independent TX (warm ~84%) vs RX (normal ~32%) on 100 Mbps link.
      upload = Math.round(100e6 * 0.84 / 8);
      download = Math.round(100e6 * 0.32 / 8);
    } else if (i === 1 && !edge) {
      // Showcase independent TX (normal ~24%) vs RX (near-full red ~94%) on 100 Mbps link.
      upload = Math.round(100e6 * 0.24 / 8);
      download = Math.round(100e6 * 0.94 / 8);
    }
    const history = missing ? [] : Array.from({length: 73}, (_, j) => {
      const t = updatedAt - (72 - j) * 300000;
      const w = j + 7*i;
      const a = Math.sin(w * 0.34) + 0.5 * Math.sin(w * 2.8) + 0.29 * Math.cos(w * 8);
      if (j === 72) return {t,cpu,memory,upload,download};
      if ((j >= 23 && j <= 27) || (wayfarer && j < 34)) return {t,cpu:null,memory:null,upload:null,download:null};
      return {t,cpu:Math.max(0,Math.min(100,cpu+a*8)), memory:Math.max(0,Math.min(100,memory+a*2+Math.sin(w*0.09)*6)),
        upload:Math.round(upload*(1-a*0.38)), download:Math.round(download*(1+a*0.36))};
    });
    const active = status === 'online' && !missing;
    let monthUpload = active && baseTx != null ? baseTx : null;
    let monthDownload = active && baseRx != null ? baseRx : null;
    if (i === 0 && warning) { monthUpload = 740e9; monthDownload = 900e9; }
    if (i === 0 && edge) { monthUpload = null; monthDownload = null; }
    const latencyMs = active && !(edge && i === 0) ? (i === 0 && warning ? 128.4 : baseLatency) : null;
    const isQuotaShowcase = i === 0;
    return {
      id: 'star-' + (i + 1), name, region, flag, wayfarer, status,
      os: ['Debian 12','Ubuntu 24.04','Alpine Linux','Fedora','Debian 13','Ubuntu 22.04'][index],
      remainingSeconds: wayfarer && active ? 10080 : null, updatedAt, cpuName, cores,
      memoryTotal: ram * GiB, diskTotal: diskGB * GiB, history,
      cpu: active ? cpu : null, memory: active ? memory : null, disk: active ? disk : null,
      upload: active ? upload : null, download: active ? download : null,
      uploadTotal: active && baseTx != null ? Math.round((Math.max(baseTx, monthUpload ?? 0) + 35e9) * 1.34) : null,
      downloadTotal: active && baseRx != null ? Math.round((Math.max(baseRx, monthDownload ?? 0) + 31e9) * 1.25) : null,
      monthUpload, monthDownload, monthPeriod: monthUpload !== null ? period : null,
      monthPartial: false, monthMeasuredAt: monthUpload !== null ? updatedAt : null,
      latencyMs, latencyAt: latencyMs !== null ? updatedAt : null,
      packetLossEnabled: isQuotaShowcase,
      lossPercent: isQuotaShowcase && active && !edge ? (warning ? 5.0 : 0.4) : null,
      bandwidthUpBps: bwUp ? bwUp * 1e6 : null,
      bandwidthDownBps: bwDown ? bwDown * 1e6 : null,
      quotaBytes: isQuotaShowcase ? 2000000000000 : null,
      quotaWarnPercent: isQuotaShowcase ? 80 : null,
      quotaDirection: isQuotaShowcase ? 'both' : null,
      mailLabel: isQuotaShowcase ? 'QQ 邮件' : '',
      quotaMailState: isQuotaShowcase ? (edge ? '' : warning ? 'pending' : 'idle') : '',
      quotaMailAt: isQuotaShowcase && warning ? updatedAt : null,
      uptime: active ? (wayfarer ? 11520 : 3928121 - 37923 * i) : null
    };
  });
  return {timestamp, nodes};
}
