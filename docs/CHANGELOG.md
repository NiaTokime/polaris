# v0.2.0

- Add real network latency (RTT) and billing-period monthly uplink/downlink traffic statistics across permanent and wayfarer cards, showing explicit unknown states when measurements or baselines are absent.
- Add generic per-node packet loss display, monthly traffic quota meter, and notification-only 80% SMTP / QQ Mail alerting via private `--policy` configuration outside `web/`, keeping operator-specific setups (such as Ascella) cleanly separated from MIT-licensed generic code.
- Add network status color feedback reusing Polaris's existing resource color tokens (default / warm yellow / alert red) for latency and independent uplink/downlink rate utilization when reliable bandwidth ceilings are configured.
- Enhance CPU and memory history trend interactions: 1h / 3h / 6h range selector, interactive CPU/RAM legend toggles, hover preview with click-to-pin timestamp preserved across periodic refreshes, keyboard navigation on both plot and slider, and archive RAM byte readout when historical capacity percentage is unavailable.

# v0.1.0-rc3 · ORIGIN (private)

- Restore the interface from the original Astral Dream source instead of polishing the previous candidate's derivative layout. Preserve the read-only Komari boundary.
- Separate display metadata from telemetry. Do not promote missing readings to zero or use synthetic data to complete a Live response.
- Provide a self-contained synthetic preview, bounded local service probe and a reversible Demo-only upgrade check.
- The previous private candidate remains unchanged. This is not a production migration, a device certification, a public release or an open-source license grant.
