<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { deviceLabel, filterDevices, loadNetwork, states, type Device, type DeviceStatus, type Incident } from './network.ts'

const devices = ref<Device[]>([])
const incidents = ref<Incident[]>([])
const statusFilter = ref<DeviceStatus | 'all'>('all')
const search = ref('')
const selectedId = ref<string | null>(null)
const showHistory = ref(false)
const loading = ref(false)
const error = ref('')
const updatedAt = ref<Date | null>(null)
let request: AbortController | undefined
const requestedRefresh = Number(import.meta.env.VITE_MONITOR_REFRESH_SECONDS)
const refreshMilliseconds = Number.isInteger(requestedRefresh) && requestedRefresh >= 1 && requestedRefresh <= 60
  ? requestedRefresh * 1000 : 30000
let refreshTimer: ReturnType<typeof setInterval> | undefined

const filters: { status: DeviceStatus | 'all'; label: string }[] = [
  { status: 'all', label: 'Todos' }, { status: 'unavailable', label: 'Sem resposta' },
  { status: 'degraded', label: 'Atenção' }, { status: 'unknown', label: 'Sem confirmação' },
  { status: 'online', label: 'Disponíveis' },
]
const cards = [
  { key: 'all', label: 'Dispositivos', color: 'blue', mark: '▦' },
  { key: 'online', label: 'Disponíveis', color: 'green', mark: '✓' },
  { key: 'unavailable', label: 'Sem resposta', color: 'red', mark: '!' },
  { key: 'unknown', label: 'Sem confirmação', color: 'amber', mark: '?' },
] as const
const counts = computed(() => {
  const result = { all: devices.value.length, online: 0, unavailable: 0, degraded: 0, unknown: 0 }
  for (const device of devices.value) result[device.status]++
  return result
})
const visibleDevices = computed(() => filterDevices(devices.value, statusFilter.value, search.value))
const openIncidents = computed(() => incidents.value.filter((incident) => !incident.closed_at))
const visibleIncidents = computed(() => (showHistory.value ? incidents.value : openIncidents.value).slice(0, 10))
const deviceNames = computed(() => new Map(devices.value.map((device) => [device.device_id, deviceLabel(device)])))
const dateFormat = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
const timeFormat = new Intl.DateTimeFormat('pt-BR', { timeStyle: 'short' })
const latencyFormat = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 })

function formatDate(value: string | null) {
  return value ? dateFormat.format(new Date(value)) : 'Ainda sem observação'
}

function selectDevice(id: string) {
  if (selectedId.value === id) {
    selectedId.value = null
    return
  }
  selectedId.value = id
}

async function openIncident(id: string) {
  statusFilter.value = 'all'
  search.value = ''
  selectedId.value = id
  await nextTick()
  const device = document.getElementById(`device-${id}`)
  device?.focus({ preventScroll: true })
  device?.scrollIntoView({ block: 'nearest' })
}

async function refresh() {
  if (loading.value) return
  request = new AbortController()
  const signal = request.signal
  loading.value = true
  error.value = ''
  const timeout = setTimeout(() => request?.abort(), 8000)
  try {
    const [nextDevices, nextIncidents] = await loadNetwork(signal)
    devices.value = nextDevices
    incidents.value = nextIncidents
    updatedAt.value = new Date()
  } catch (cause) {
    error.value = signal.aborted
      ? 'A API demorou para responder. Tente atualizar novamente.'
      : cause instanceof Error && !(cause instanceof TypeError)
        ? cause.message : 'Não foi possível acessar a API local.'
  } finally {
    clearTimeout(timeout)
    loading.value = false
  }
}

onMounted(() => {
  void refresh()
  refreshTimer = setInterval(() => void refresh(), refreshMilliseconds)
})
onUnmounted(() => {
  clearInterval(refreshTimer)
  request?.abort()
})
</script>

<template>
  <a class="skip-link" href="#conteudo">Ir para o conteúdo</a>
  <aside class="sidebar">
    <a class="brand" href="#conteudo"><span class="brand-mark" aria-hidden="true">▥</span> Monitor de rede</a>
    <nav aria-label="Seções do painel">
      <a href="#conteudo" class="nav-link"><span aria-hidden="true">◫</span> Visão da rede</a>
      <a href="#dispositivos" class="nav-link"><span aria-hidden="true">▣</span> Dispositivos</a>
      <a href="#incidentes" class="nav-link"><span aria-hidden="true">◷</span> Incidentes</a>
    </nav>
    <div class="local-tag"><span aria-hidden="true"></span> Ambiente local</div>
  </aside>

  <main id="conteudo">
    <header class="page-header">
      <div>
        <h1>Visão da rede</h1>
        <p>Acompanhe a disponibilidade dos seus equipamentos.</p>
      </div>
      <div class="refresh">
        <span aria-live="polite">{{ updatedAt ? `Atualizado às ${timeFormat.format(updatedAt)}` : 'Aguardando dados da API' }}</span>
        <button class="button" type="button" :disabled="loading" @click="refresh">
          <span aria-hidden="true">↻</span> {{ loading ? 'Atualizando…' : 'Atualizar' }}
        </button>
      </div>
    </header>

    <div v-if="error" class="notice error" role="alert">
      <strong>{{ updatedAt ? 'Exibindo os últimos dados recebidos' : 'Não foi possível carregar o painel' }}</strong>
      <span>{{ error }}</span>
    </div>
    <div v-else-if="loading && !updatedAt" class="notice" role="status">Carregando dispositivos e incidentes…</div>

    <section class="summary" aria-label="Resumo dos dispositivos">
      <button v-for="card in cards" :key="card.key" class="metric" type="button"
        :class="{ chosen: statusFilter === card.key }" :aria-pressed="statusFilter === card.key"
        @click="statusFilter = card.key">
        <span class="metric-icon" :class="card.color" aria-hidden="true">{{ card.mark }}</span>
        <span class="metric-label">{{ card.label }}</span>
        <strong>{{ updatedAt ? counts[card.key] : '—' }}</strong>
      </button>
    </section>

    <div class="layout">
      <section id="dispositivos" class="panel">
        <header class="panel-heading">
          <div><h2>Dispositivos</h2><p>Selecione um equipamento para ver o que verificar.</p></div>
        </header>
        <div class="filters">
          <label>
            <span class="sr-only">Buscar dispositivo</span>
            <input v-model="search" type="search" placeholder="Buscar por nome ou IP">
          </label>
          <label>
            <span class="sr-only">Filtrar por estado</span>
            <select v-model="statusFilter">
              <option v-for="item in filters" :key="item.status" :value="item.status">{{ item.label }}</option>
            </select>
          </label>
        </div>

        <ul v-if="visibleDevices.length" class="devices">
          <li v-for="device in visibleDevices" :key="device.device_id">
            <button :id="`device-${device.device_id}`" type="button" class="device" :aria-expanded="selectedId === device.device_id"
              :aria-controls="`details-${device.device_id}`" @click="selectDevice(device.device_id)">
              <span class="device-name"><strong>{{ deviceLabel(device) }}</strong><small v-if="device.ip_address && device.name">{{ device.ip_address }}</small></span>
              <span class="state" :class="device.status">{{ states[device.status].label }}</span>
              <span class="observed"><small>Última observação</small><span>{{ formatDate(device.last_observed_at) }}</span></span>
              <span class="chevron" aria-hidden="true">{{ selectedId === device.device_id ? '−' : '+' }}</span>
            </button>
            <div :id="`details-${device.device_id}`" v-show="selectedId === device.device_id" class="device-details">
              <p>{{ states[device.status].action }}</p>
              <p v-if="device.latency_ms !== null" class="secondary">Duração da última sondagem {{ latencyFormat.format(device.latency_ms) }} ms</p>
            </div>
          </li>
        </ul>
        <p v-else-if="updatedAt" class="empty">
          {{ devices.length ? 'Nenhum dispositivo corresponde à busca ou ao filtro.' : 'Nenhum dispositivo vinculado ao agente.' }}
        </p>
        <p v-else class="empty">Os equipamentos aparecem quando a API responder.</p>
      </section>

      <section id="incidentes" class="panel incident-panel">
        <header class="panel-heading">
          <div><h2>Incidentes</h2><p v-if="updatedAt">{{ openIncidents.length }} {{ openIncidents.length === 1 ? 'incidente aberto' : 'incidentes abertos' }}</p></div>
        </header>
        <div class="incident-tabs" aria-label="Filtrar incidentes">
          <button type="button" :aria-pressed="!showHistory" @click="showHistory = false">Em aberto</button>
          <button type="button" :aria-pressed="showHistory" @click="showHistory = true">Recentes</button>
        </div>
        <ul v-if="visibleIncidents.length" class="incident-list">
          <li v-for="incident in visibleIncidents" :key="incident.incident_id">
            <button type="button" class="incident" @click="openIncident(incident.device_id)">
              <span class="incident-indicator" :class="{ resolved: incident.closed_at }" aria-hidden="true"></span>
              <span><strong>{{ deviceNames.get(incident.device_id) || 'Dispositivo' }}</strong>
                <small>Início {{ formatDate(incident.opened_at) }}</small>
                <small v-if="incident.closed_at">Recuperação {{ formatDate(incident.closed_at) }}</small>
              </span>
              <span aria-hidden="true" class="incident-arrow">↗</span>
            </button>
          </li>
        </ul>
        <p v-else-if="updatedAt" class="empty">{{ showHistory ? 'Nenhum incidente registrado.' : 'Nenhum incidente aberto.' }}</p>
        <p v-else class="empty">Aguardando o histórico da API.</p>
      </section>
    </div>
  </main>
</template>
