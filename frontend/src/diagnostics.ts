export interface ProbeResult {
  name: string
  ip_address: string | null
  ping: { status: string; sent?: number; received?: number; loss_percent?: number; average_ms?: number | null; jitter_ms?: number | null }
  traceroute?: { status: string; hops?: { hop: number; host: string | null; time_ms: number | null }[] }
  route?: { status: string; hops?: { hop: number; host: string; loss_percent?: number; average_ms?: number }[] }
}

export interface DiagnosticReport {
  observed_at: string
  interface: string
  subnet: string
  devices: ProbeResult[]
  gateway?: ProbeResult | null
  devices_not_tested?: number
  conflicts: { ip: string; kind: string; observed_macs?: string[] }[]
  wifi_cached?: { ssid: string; active: boolean }[] | null
  vpn_or_tunnel_indicators?: { type: string; interface: string }[] | null
  default_ipv4_routes?: { interface: string | null; gateway: string | null; metric: number | null }[]
}

export const HIGH_LATENCY_MS = 100
export const HIGH_JITTER_MS = 30

export function pingWarnings(ping: ProbeResult['ping']): string[] {
  const warnings: string[] = []
  if (ping.status === 'outside_scope') return ['Fora do escopo da sondagem']
  if (ping.status === 'error') return ['O ping não pôde ser executado']
  if (ping.status === 'no_reply') warnings.push('Nenhum pacote respondeu')
  else if ((ping.loss_percent ?? 0) > 0) warnings.push('Perda de pacotes')
  if ((ping.average_ms ?? 0) >= HIGH_LATENCY_MS) warnings.push('Latência média alta')
  if ((ping.jitter_ms ?? 0) >= HIGH_JITTER_MS) warnings.push('Jitter alto')
  return warnings
}
