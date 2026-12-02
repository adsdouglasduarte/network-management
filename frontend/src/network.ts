export type DeviceStatus = 'online' | 'unavailable' | 'degraded' | 'unknown'

export interface Device {
  device_id: string
  name: string | null
  ip_address: string | null
  status: DeviceStatus
  last_observed_at: string | null
  latency_ms: number | null
  mac?: string | null
  identity_state?: 'confirmed' | 'unconfirmed' | 'conflict' | null
  monitoring_control?: 'active' | 'paused' | 'archived'
}

export interface Incident {
  incident_id: string
  device_id: string
  opened_at: string
  closed_at: string | null
}

interface Page<T> {
  items: T[]
  next_cursor: string | null
}

export const states: Record<DeviceStatus, { label: string; action: string }> = {
  online: {
    label: 'Disponível',
    action: 'A última verificação encontrou o equipamento disponível.',
  },
  unavailable: {
    label: 'Sem resposta',
    action: 'Confira se o equipamento tem energia e está conectado à rede. Se continuar sem resposta, avise o suporte.',
  },
  degraded: {
    label: 'Atenção',
    action: 'Verifique se o equipamento está funcionando como esperado. Se houver lentidão ou falhas, avise o suporte.',
  },
  unknown: {
    label: 'Sem confirmação',
    action: 'Confira se o agente de monitoramento está ativo e se há uma observação recente antes de verificar o equipamento.',
  },
}

const urgency: Record<DeviceStatus, number> = {
  unavailable: 0, degraded: 1, unknown: 2, online: 3,
}

export function deviceLabel(device: Device): string {
  return device.name || device.ip_address || `Dispositivo ${device.device_id.slice(0, 8)}`
}

export function filterDevices(
  devices: Device[], status: DeviceStatus | 'all', search: string,
): Device[] {
  const query = search.trim().toLocaleLowerCase('pt-BR')
  return devices
    .filter((device) => status === 'all' || device.status === status)
    .filter((device) => [deviceLabel(device), device.ip_address]
      .some((value) => value?.toLocaleLowerCase('pt-BR').includes(query)))
    .sort((a, b) => urgency[a.status] - urgency[b.status]
      || deviceLabel(a).localeCompare(deviceLabel(b), 'pt-BR'))
}

async function allPages<T>(endpoint: 'devices' | 'incidents', signal: AbortSignal): Promise<T[]> {
  const items: T[] = []
  const seen = new Set<string>()
  let cursor: string | null = null
  do {
    const params = new URLSearchParams({ limit: '100' })
    if (cursor) params.set('cursor', cursor)
    const response = await fetch(`/api/${endpoint}?${params}`, { signal, cache: 'no-store' })
    if (response.status === 401) throw new Error('A API recusou a credencial de leitura. Confira a configuração dos servidores locais.')
    if (!response.ok) throw new Error('A API local está indisponível. Confira se ela está em execução.')
    const page: Page<T> = await response.json()
    if (!Array.isArray(page.items) || (page.next_cursor !== null && typeof page.next_cursor !== 'string')) {
      throw new Error('A API retornou uma resposta inesperada.')
    }
    items.push(...page.items)
    cursor = page.next_cursor
    if (cursor) {
      if (seen.has(cursor)) throw new Error('A API repetiu uma página. Tente atualizar novamente.')
      seen.add(cursor)
    }
  } while (cursor)
  return items
}

export function loadNetwork(signal: AbortSignal) {
  return Promise.all([allPages<Device>('devices', signal), allPages<Incident>('incidents', signal)])
}
