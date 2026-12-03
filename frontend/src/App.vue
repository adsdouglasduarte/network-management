<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import PortDiagnostics from './PortDiagnostics.vue'
import AccountProfile from './AccountProfile.vue'
import UrlDiagnostic from './UrlDiagnostic.vue'
import { HIGH_LATENCY_MS, HIGH_JITTER_MS, pingWarnings, type DiagnosticReport, type ProbeResult } from './diagnostics.ts'
import InternetOverview from './InternetOverview.vue'
import NetworkTutorial from './NetworkTutorial.vue'
import PilotAccounts from './PilotAccounts.vue'
import PilotAccess from './PilotAccess.vue'
import PilotBilling from './PilotBilling.vue'
import { deviceLabel, filterDevices, loadNetwork, states, type Device, type DeviceStatus, type Incident } from './network.ts'

const view = ref<'network' | 'ports' | 'tutorial' | 'tv' | 'accounts' | 'password' | 'billing'>('network')
type PilotSession = { role: 'administrator' | 'collaborator' | null; must_change_password?: boolean }
const localAccess = ref(false)
const checkingAccess = ref(true)
const pilotSession = ref<PilotSession | null>(null)
const pilotAdmin = computed(() => pilotSession.value?.role === 'administrator')
const requiresLogin = computed(() => localAccess.value && !pilotSession.value?.role)
const mustChangePassword = computed(() => !!pilotSession.value?.must_change_password)
const canOpenDashboard = computed(() => !checkingAccess.value && !requiresLogin.value && !mustChangePassword.value)
const logoutError = ref('')
const logoutBusy = ref(false)

function reloadAccess() {
  window.location.reload()
}

async function checkAccess() {
  try {
    const response = await fetch('/api/pilot-account')
    if (response.ok && response.headers.get('Content-Type')?.includes('application/json')) {
      localAccess.value = true
      pilotSession.value = await response.json()
    }
  } finally {
    checkingAccess.value = false
  }
}

async function logout() {
  if (logoutBusy.value) return
  logoutBusy.value = true
  logoutError.value = ''
  try {
    const response = await fetch('/api/pilot-logout', { method: 'POST' })
    if (!response.ok) throw new Error()
    reloadAccess()
  } catch {
    logoutError.value = 'Não foi possível sair. Tente novamente.'
  } finally {
    logoutBusy.value = false
  }
}
const showArchived = ref(false)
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
  const result = { all: devices.value.filter(device => device.monitoring_control !== "archived").length, online: 0, unavailable: 0, degraded: 0, unknown: 0 }
  for (const device of devices.value) {
    if (!device.monitoring_control || device.monitoring_control === "active") result[device.status]++
  }
  return result
})
const visibleDevices = computed(() => filterDevices(devices.value.filter(device =>
  showArchived.value ? device.monitoring_control === 'archived' :
    device.monitoring_control !== 'archived' && (statusFilter.value === 'all' || device.monitoring_control !== 'paused')), showArchived.value ? "all" : statusFilter.value, search.value))
const openIncidents = computed(() => incidents.value.filter((incident) => !incident.closed_at))
const visibleIncidents = computed(() => (showHistory.value ? incidents.value : openIncidents.value).slice(0, 10))
const deviceNames = computed(() => new Map(devices.value.map((device) => [device.device_id, deviceLabel(device)])))
const dateFormat = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
const timeFormat = new Intl.DateTimeFormat('pt-BR', { timeStyle: 'short' })
const latencyFormat = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 })

function formatDate(value: string | null) {
  return value ? dateFormat.format(new Date(value)) : 'Ainda sem observação'
}

const inventoryWrite = import.meta.env.VITE_MONITOR_INVENTORY_WRITE === '1'
const editName = ref('')
const renameMessage = ref('')
const savingName = ref(false)

async function renameDevice(id: string) {
  const name = editName.value.trim()
  if (!name || savingName.value) return
  savingName.value = true
  renameMessage.value = ''
  try {
    const response = await fetch(`/api/devices/${id}`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }),
    })
    if (response.status === 403) throw new Error('A sessão atual permite apenas consultar os dispositivos.')
    if (!response.ok) throw new Error('Não foi possível salvar o nome.')
    const updated = await response.json()
    const local = devices.value.find(device => device.device_id === id)
    if (local) local.name = updated.name
    renameMessage.value = 'Nome salvo.'
  } catch (cause) {
    renameMessage.value = cause instanceof Error ? cause.message : 'Não foi possível salvar o nome.'
  } finally {
    savingName.value = false
  }
}

const monitoringBusy = ref(false)
const monitoringMessage = ref('')
async function changeMonitoring(device: Device, action: 'active' | 'paused' | 'archived') {
  if (action === 'archived' && !window.confirm(`Arquivar ${deviceLabel(device)} e manter seu histórico?`)) return
  monitoringBusy.value = true
  monitoringMessage.value = ''
  try {
    const response = await fetch(`/api/devices/${device.device_id}/monitoring`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', 'X-Monitor-Diagnostic': '1' },
      body: JSON.stringify({ action }),
    })
    const result = await response.json()
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Não foi possível mudar o monitoramento.')
    const current = devices.value.find(item => item.device_id === device.device_id)
    if (current) current.monitoring_control = result.monitoring_control
    if (!devices.value.some(item => item.monitoring_control === "archived")) showArchived.value = false
  } catch (cause) {
    monitoringMessage.value = cause instanceof Error ? cause.message : 'Falha ao atualizar o monitoramento.'
  } finally {
    monitoringBusy.value = false
  }
}

const profileEnabled = import.meta.env.VITE_MONITOR_PROFILE === "1"
const diagnosticsEnabled = import.meta.env.VITE_MONITOR_DIAGNOSTICS === '1'
const diagnostic = ref<DiagnosticReport | null>(null)
const diagnosticTitle = ref('')
const diagnosticError = ref('')
const diagnosing = ref(false)
let diagnosticRequest: AbortController | undefined

function clearDiagnostic() {
  diagnosticRequest?.abort()
  diagnosticRequest = undefined
  diagnostic.value = null
  diagnosticTitle.value = ''
  diagnosticError.value = ''
  diagnosing.value = false
}

function navigate(section: typeof view.value) {
  clearDiagnostic()
  view.value = section
}

function refreshView() {
  clearDiagnostic()
  void refresh()
}
const probes = computed(() => diagnostic.value
  ? [...(diagnostic.value.gateway ? [diagnostic.value.gateway] : []), ...diagnostic.value.devices] : [])

async function runDiagnostic(device?: Device) {
  if (diagnosing.value) return
  const controller = new AbortController()
  diagnosticRequest = controller
  diagnosing.value = true
  diagnostic.value = null
  diagnosticError.value = ''
  diagnosticTitle.value = device ? `Diagnóstico de ${deviceLabel(device)}` : 'Diagnóstico geral da rede'
  await nextTick()
  document.getElementById('diagnostico')?.scrollIntoView({ block: 'nearest' })
  try {
    const response = await fetch('/api/diagnostics', {
      method: 'POST',
      signal: controller.signal,
      headers: { 'Content-Type': 'application/json', 'X-Monitor-Diagnostic': '1' },
      body: JSON.stringify(device ? { device_id: device.device_id } : {}),
    })
    if (!response.ok) {
      const error = await response.json()
      throw new Error(typeof error.detail === 'string' ? error.detail : 'Não foi possível concluir o diagnóstico.')
    }
    const result = await response.json()
    if (diagnosticRequest === controller) diagnostic.value = result
  } catch (cause) {
    if (diagnosticRequest !== controller) return
    diagnosticError.value = cause instanceof Error ? cause.message : 'Não foi possível concluir o diagnóstico.'
  } finally {
    if (diagnosticRequest === controller) {
      diagnosticRequest = undefined
      diagnosing.value = false
    }
  }
}

function describePing(ping: ProbeResult['ping']) {
  if (ping.status === 'outside_scope') return 'Fora da sub-rede ou da rota autorizada'
  if (ping.status === 'error') return 'Ping indisponível'
  return `${ping.received} de ${ping.sent} respostas, ${ping.loss_percent}% de perda`
}

function downloadDiagnostic() {
  const url = URL.createObjectURL(new Blob([JSON.stringify(diagnostic.value, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'diagnostico-rede.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function selectDevice(id: string) {
  monitoringMessage.value = ''
  editName.value = devices.value.find(device => device.device_id === id)?.name ?? ''
  renameMessage.value = ''
  if (selectedId.value === id) {
    selectedId.value = null
    return
  }
  selectedId.value = id
}

async function openIncident(id: string) {
  statusFilter.value = 'all'
  search.value = ''
  selectedId.value = null
  selectDevice(id)
  await nextTick()
  const device = document.getElementById(`device-${id}`)
  device?.focus({ preventScroll: true })
  device?.scrollIntoView({ block: 'nearest' })
}

async function refresh() {
  if (loading.value || !canOpenDashboard.value) return
  request = new AbortController()
  const signal = request.signal
  loading.value = true
  error.value = ''
  const timeout = setTimeout(() => request?.abort(), 8000)
  try {
    const [nextDevices, nextIncidents] = await loadNetwork(signal)
    devices.value = nextDevices
    if (!nextDevices.some(device => device.monitoring_control === "archived")) showArchived.value = false
    incidents.value = nextIncidents
    updatedAt.value = new Date()
  } catch (cause) {
    if (localAccess.value) void checkAccess().catch(() => {})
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
  void checkAccess().catch(() => {}).finally(() => refresh())
  refreshTimer = setInterval(() => void refresh(), refreshMilliseconds)
})
onUnmounted(() => {
  clearInterval(refreshTimer)
  diagnosticRequest?.abort()
  request?.abort()
})
</script>

<template>
  <a class="skip-link" href="#conteudo">Ir para o conteúdo</a>
  <aside v-if="canOpenDashboard && view !== 'tv'" class="sidebar">
    <a class="brand" href="#conteudo" @click="navigate('network')"><span class="brand-mark" aria-hidden="true">▥</span> Monitor de rede</a>
    <nav aria-label="Seções do painel">
      <a href="#conteudo" class="nav-link" :aria-current="view === 'network' ? 'page' : undefined" @click="navigate('network')"><span aria-hidden="true">◫</span> Visão da rede</a>
      <a href="#dispositivos" class="nav-link" @click="navigate('network')"><span aria-hidden="true">▣</span> Dispositivos</a>
      <a href="#incidentes" class="nav-link" @click="navigate('network')"><span aria-hidden="true">◷</span> Incidentes</a>
      <a v-if="diagnosticsEnabled" href="#conteudo" class="nav-link" :aria-current="view === 'ports' ? 'page' : undefined"
         @click="navigate('ports')"><span aria-hidden="true">⇄</span> Portas da rede</a>
      <a href="#conteudo" class="nav-link" :aria-current="view === 'tutorial' ? 'page' : undefined"
         @click="navigate('tutorial')"><span aria-hidden="true">?</span> Tutorial</a>
      <a href="#conteudo" class="nav-link" @click="navigate('tv')"><span aria-hidden="true">▰</span> Visão para TV</a>
      <a v-if="pilotAdmin" href="#conteudo" class="nav-link" :aria-current="view === 'accounts' ? 'page' : undefined"
         @click="navigate('accounts')"><span aria-hidden="true">♙</span> Colaboradores</a>
      <a v-if="pilotAdmin" href="#conteudo" class="nav-link" :aria-current="view === 'billing' ? 'page' : undefined"
         @click="navigate('billing')">Faturamento</a>
    </nav>
    <div v-if="localAccess" class="account-actions">
      <button class="button" type="button" @click="navigate('password')">Alterar senha</button>
      <button class="button" type="button" :disabled="logoutBusy" @click="logout">Sair</button>
      <p v-if="logoutError" role="alert">{{ logoutError }}</p>
    </div>
    <div class="local-tag"><span aria-hidden="true"></span> Ambiente local</div>
  </aside>

  <main v-if="checkingAccess" id="conteudo" class="tv-view"><p role="status">Verificando a sessão…</p></main>
  <main v-else-if="requiresLogin" id="conteudo" class="tv-view">
    <PilotAccess mode="login" @done="reloadAccess" />
  </main>
  <main v-else-if="mustChangePassword" id="conteudo" class="tv-view">
    <PilotAccess mode="password" forced @done="reloadAccess" />
    <div class="access-exit">
      <button class="button" type="button" :disabled="logoutBusy" @click="logout">Sair</button>
      <p v-if="logoutError" role="alert">{{ logoutError }}</p>
    </div>
  </main>
  <main v-else-if="view === 'password' && localAccess" id="conteudo">
    <PilotAccess mode="password" @done="reloadAccess" @cancel="navigate('network')" />
  </main>
  <main v-else-if="view === 'tv'" id="conteudo" class="tv-view">
    <header class="page-header">
      <div>
        <h1>Monitor de rede</h1>
        <p>{{ updatedAt ? `Última atualização às ${timeFormat.format(updatedAt)}` : 'Aguardando dados da API' }}</p>
      </div>
      <div class="tv-actions">
        <button class="button" type="button" @click="navigate('network')">Voltar ao painel</button>
        <button v-if="localAccess" class="button" type="button" :disabled="logoutBusy" @click="logout">Sair</button>
        <p v-if="logoutError" role="alert">{{ logoutError }}</p>
      </div>
    </header>
    <p v-if="error" class="notice error" role="status">{{ error }}</p>
    <section class="summary" aria-label="Resumo dos dispositivos">
      <div v-for="card in cards" :key="card.key" class="metric">
        <span class="metric-icon" :class="card.color" aria-hidden="true">{{ card.mark }}</span>
        <span class="metric-label">{{ card.label }}</span>
        <strong>{{ updatedAt ? counts[card.key] : '—' }}</strong>
      </div>
    </section>
    <section class="panel" aria-labelledby="tv-incidents">
      <header class="panel-heading"><h2 id="tv-incidents">Incidentes em aberto</h2></header>
      <ul v-if="openIncidents.length" class="incident-list">
        <li v-for="incident in openIncidents" :key="incident.incident_id" class="tv-incident">
          <strong>{{ deviceNames.get(incident.device_id) || 'Dispositivo' }}</strong>
          <span>Desde {{ formatDate(incident.opened_at) }}</span>
        </li>
      </ul>
      <p v-else class="empty">{{ updatedAt ? 'Nenhum incidente aberto.' : 'Aguardando o histórico da API.' }}</p>
    </section>
  </main>
  <main v-else-if="view === 'billing' && pilotAdmin" id="conteudo"><PilotBilling /></main>
  <main v-else-if="view === 'accounts' && pilotAdmin" id="conteudo"><PilotAccounts /></main>
  <main v-else-if="view === 'tutorial'" id="conteudo"><NetworkTutorial /></main>
  <main v-else-if="view === 'ports'" id="conteudo"><PortDiagnostics /></main>
  <main v-else id="conteudo">
    <header class="page-header">
      <div>
        <h1>Visão da rede</h1>
        <p>Acompanhe a disponibilidade dos seus equipamentos.</p>
      </div>
      <div class="refresh">
        <span aria-live="polite">{{ updatedAt ? `Atualizado às ${timeFormat.format(updatedAt)}` : 'Aguardando dados da API' }}</span>
        <button class="button" type="button" :disabled="loading" @click="refreshView">
          <span aria-hidden="true">↻</span> {{ loading ? 'Atualizando…' : 'Atualizar' }}
        </button>
      </div>
    </header>

    <AccountProfile v-if="profileEnabled" />
    <InternetOverview v-if="diagnosticsEnabled" />
    <div v-if="diagnosticsEnabled" class="diagnostic-tools">
      <button class="button" type="button" :disabled="diagnosing" @click="runDiagnostic()">Diagnóstico geral</button>
    </div>
    <UrlDiagnostic v-if="diagnosticsEnabled" />
    <section v-if="diagnosticTitle" id="diagnostico" class="panel diagnostic-panel" aria-live="polite">
      <header class="panel-heading diagnostic-heading">
        <h2>{{ diagnosticTitle }}</h2>
        <button class="button" type="button" @click="clearDiagnostic">Fechar diagnóstico</button>
      </header>
      <div class="diagnostic-body">
        <p v-if="diagnosing">Executando as sondagens locais…</p>
        <p v-else-if="diagnosticError" class="diagnostic-warning" role="alert">{{ diagnosticError }}</p>
        <template v-else-if="diagnostic">
          <p class="secondary">{{ formatDate(diagnostic.observed_at) }} · {{ diagnostic.interface }} · {{ diagnostic.subnet }}</p>
          <p v-if="diagnostic.gateway === null" class="diagnostic-warning">Gateway indisponível para teste nesta interface.</p>
          <ul>
            <li v-for="probe in probes" :key="probe.name + probe.ip_address">
              <strong>{{ probe.name }}</strong> <span v-if="probe.ip_address">({{ probe.ip_address }})</span>
              <span :class="{ 'diagnostic-negative': probe.ping.status !== 'success' || (probe.ping.loss_percent ?? 0) > 0 }">
                · {{ describePing(probe.ping) }}
              </span>
              <span v-if="probe.ping.average_ms != null" :class="{ 'diagnostic-negative': probe.ping.average_ms >= HIGH_LATENCY_MS }"> · Média {{ latencyFormat.format(probe.ping.average_ms) }} ms</span>
              <span v-if="probe.ping.jitter_ms != null" :class="{ 'diagnostic-negative': probe.ping.jitter_ms >= HIGH_JITTER_MS }"> · Jitter {{ latencyFormat.format(probe.ping.jitter_ms) }} ms</span>
              <div v-if="pingWarnings(probe.ping).length" class="diagnostic-warning">
                Atenção: {{ pingWarnings(probe.ping).join(' · ') }}
              </div>
              <details v-if="probe.traceroute?.hops?.length">
                <summary>Saltos da rota (traceroute)</summary>
                <ol>
                  <li v-for="hop in probe.traceroute.hops" :key="hop.hop">
                    <span :class="{ 'diagnostic-negative': !hop.host }">{{ hop.host || 'Sem resposta' }}</span>
                    <span v-if="hop.time_ms != null" :class="{ 'diagnostic-negative': hop.time_ms >= HIGH_LATENCY_MS }"> · {{ latencyFormat.format(hop.time_ms) }} ms</span>
                  </li>
                </ol>
              </details>
              <small v-else-if="probe.traceroute" class="diagnostic-negative"> Traceroute sem dados suficientes.</small>
              <details v-if="probe.route?.hops?.length">
                <summary>Saltos da rota (MTR)</summary>
                <ol>
                  <li v-for="hop in probe.route.hops" :key="hop.hop">
                    {{ hop.host }}
                    <span :class="{ 'diagnostic-negative': (hop.loss_percent ?? 0) > 0 }">
                      · Perda {{ hop.loss_percent ?? '—' }}%
                    </span>
                    <span v-if="hop.average_ms != null" :class="{ 'diagnostic-negative': hop.average_ms >= HIGH_LATENCY_MS }">
                      · Média {{ latencyFormat.format(hop.average_ms) }} ms
                    </span>
                  </li>
                </ol>
              </details>
              <small v-else-if="probe.route" class="diagnostic-negative"> Rota MTR sem dados suficientes.</small>
            </li>
          </ul>
          <p v-if="diagnostic.devices_not_tested">Equipamentos fora desta amostra: {{ diagnostic.devices_not_tested }}.</p>
          <p v-if="diagnostic.conflicts.length" class="diagnostic-warning">
            Sinais de conflito de IP: {{ [...new Set(diagnostic.conflicts.map(item => item.ip))].join(', ') }}.
          </p>
          <template v-if="diagnostic.default_ipv4_routes">
            <h3>Conexões de rede do agente</h3>
            <p v-for="(route, index) in diagnostic.default_ipv4_routes" :key="index">
              Rota padrão IPv4 · {{ route.interface ?? 'Interface desconhecida' }}
              <span v-if="route.gateway"> · Gateway {{ route.gateway }}</span>
              <span v-if="route.metric != null"> · Métrica {{ route.metric }}</span>
            </p>
            <p v-if="diagnostic.vpn_or_tunnel_indicators?.length">
              VPN ou túnel detectado · {{ diagnostic.vpn_or_tunnel_indicators.map(item => `${item.interface} (${item.type})`).join(', ') }}
            </p>
            <p v-else>{{ diagnostic.vpn_or_tunnel_indicators ? 'Nenhum túnel encontrado nas interfaces consultadas.' : 'Consulta de VPN e túneis indisponível.' }}</p>
            <p>Wi-Fi ativo · {{ diagnostic.wifi_cached?.filter(item => item.active).map(item => item.ssid).join(', ') || 'SSID não identificado' }}</p>
            <details v-if="diagnostic.wifi_cached?.length">
              <summary>Redes Wi-Fi no cache do agente</summary>
              <ul><li v-for="network in diagnostic.wifi_cached" :key="network.ssid">
                {{ network.ssid }}<span v-if="network.active"> · Ativa</span>
              </li></ul>
            </details>
          </template>
          <p class="secondary">As sondagens partem do agente. Uma falta de resposta indica que o teste não recebeu retorno.</p>
          <button class="button" type="button" @click="downloadDiagnostic">Baixar relatório JSON</button>
        </template>
      </div>
    </section>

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
          <label v-if="devices.some(device => device.monitoring_control === 'archived')">
            <input v-model="showArchived" type="checkbox"> Mostrar arquivados
          </label>
          <label v-if="!showArchived">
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
              <span class="device-name"><strong>{{ deviceLabel(device) }}</strong><small v-if="device.ip_address && device.name">{{ device.ip_address }}</small><small v-if="device.mac">MAC {{ device.mac }}</small></span>
              <span class="state" :class="device.monitoring_control && device.monitoring_control !== 'active' ? 'unknown' : device.status">{{ device.monitoring_control === 'archived' ? 'Arquivado' : device.monitoring_control === 'paused' ? 'Pausado' : states[device.status].label }}</span>
              <span class="observed"><small>Última observação</small><span>{{ formatDate(device.last_observed_at) }}</span></span>
              <span class="chevron" aria-hidden="true">{{ selectedId === device.device_id ? '−' : '+' }}</span>
            </button>
            <div :id="`details-${device.device_id}`" v-show="selectedId === device.device_id" class="device-details">
              <p v-if="device.mac" class="secondary">MAC {{ device.mac }}</p>
              <p v-if="device.identity_state === 'conflict'">O IP pode estar em uso por outro aparelho. Execute uma nova descoberta para confirmar a identidade.</p>
              <p v-else-if="device.identity_state === 'unconfirmed'">A descoberta ainda precisa confirmar o endereço deste aparelho.</p>
              <form v-if="inventoryWrite && selectedId === device.device_id" class="rename-form"
                @submit.prevent="renameDevice(device.device_id)">
                <label>Nome <input v-model="editName" required maxlength="128"></label>
                <button class="button" :disabled="savingName || !editName.trim()" type="submit">Salvar nome</button>
                <p v-if="renameMessage" role="status">{{ renameMessage }}</p>
              </form>
              <p>{{ device.monitoring_control && device.monitoring_control !== 'active' ? 'As sondagens automáticas estão pausadas.' : states[device.status].action }}</p>
              <button v-if="inventoryWrite && device.monitoring_control !== undefined" class="button" type="button"
                :disabled="monitoringBusy" @click="changeMonitoring(device, device.monitoring_control === 'active' ? 'paused' : 'active')">
                {{ device.monitoring_control === 'archived' ? 'Restaurar equipamento' : device.monitoring_control === 'paused' ? 'Retomar monitoramento' : 'Pausar monitoramento' }}
              </button>
              <button v-if="inventoryWrite && device.monitoring_control && device.monitoring_control !== 'archived' && device.status === 'unavailable'"
                class="button" type="button" :disabled="monitoringBusy" @click="changeMonitoring(device, 'archived')">
                Arquivar equipamento
              </button>
              <p v-if="monitoringMessage && selectedId === device.device_id" role="alert">{{ monitoringMessage }}</p>
              <button v-if="diagnosticsEnabled && device.ip_address" class="button" type="button"
                :disabled="diagnosing" @click="runDiagnostic(device)">Diagnosticar aparelho</button>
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
