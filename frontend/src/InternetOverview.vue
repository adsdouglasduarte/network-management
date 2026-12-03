<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { pingWarnings, type ProbeResult } from './diagnostics.ts'

type Route = { interface: string; gateway: string | null; tunnel: string | null }
type Extra = { name: string; destination: string }
type Overview = {
  observed_at: string
  status: 'online' | 'degraded' | 'unconfirmed'
  public_ipv4: string | null
  public_ipv4_source?: string | null
  public_asn: number | null
  public_asn_source?: string | null
  public_as_organization: string | null
  public_ipv4_status: 'measured' | 'unavailable' | 'unconfigured'
  public_ipv4_route: Route | null
  extra_targets: Extra[]
  can_edit_targets: boolean
  targets: { name: string; destination: string; route: Route | null; ping: ProbeResult['ping']; http_status: number | null }[]
  wans: { name: string; status: 'unmeasured' }[]
}
const labels = { online: 'Conectada', degraded: 'Degradada', unconfirmed: 'Conectividade não confirmada' }
const report = ref<Overview | null>(null)
const editing = ref(false)
const saving = ref(false)
const error = ref('')
const rows = ref<Extra[]>([])
const stale = ref(false)
let refreshTimer: ReturnType<typeof setTimeout>
let controller: AbortController | undefined
let stopped = false

function formatRoute(route: Route) {
  return [route.interface, route.gateway && `Gateway ${route.gateway}`, route.tunnel && `Túnel ${route.tunnel}`].filter(Boolean).join(' · ')
}

function edit() {
  rows.value = (report.value?.extra_targets ?? []).map((item) => ({ ...item }))
  error.value = ''
  editing.value = true
}

async function save() {
  saving.value = true
  error.value = ''
  try {
    const response = await fetch('/api/diagnostics/internet', {
      method: 'PUT',
      headers: { 'X-Monitor-Diagnostic': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify({ targets: rows.value }),
    })
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      throw new Error(typeof body.detail === 'string' ? body.detail : 'Não foi possível salvar os serviços.')
    }
    editing.value = false
    clearTimeout(refreshTimer)
    controller?.abort()
    await refresh()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Não foi possível salvar os serviços.'
  } finally {
    saving.value = false
  }
}

async function refresh() {
  const request = new AbortController()
  controller = request
  try {
    const response = await fetch('/api/diagnostics/internet', {
      headers: { 'X-Monitor-Diagnostic': '1' }, signal: request.signal,
    })
    if (!response.ok) throw new Error()
    report.value = await response.json()
    stale.value = false
  } catch {
    if (!request.signal.aborted) stale.value = true
  } finally {
    if (!stopped && controller === request) refreshTimer = setTimeout(refresh, 60_000)
  }
}

onMounted(refresh)
onUnmounted(() => {
  stopped = true
  clearTimeout(refreshTimer)
  controller?.abort()
})
</script>

<template>
  <section class="panel diagnostic-panel">
    <header class="panel-heading">
      <h2>Saúde da internet</h2>
      <p v-if="!report && !stale" role="status">Medindo a conexão do agente…</p>
      <p v-if="stale" class="diagnostic-negative" role="status">Sem dados recentes da conexão.</p>
      <template v-if="report">
        <p>
          <strong :class="{ 'diagnostic-negative': report.status !== 'online' || stale }">{{ labels[report.status] }}</strong>
          · Medido às {{ new Date(report.observed_at).toLocaleTimeString('pt-BR') }}
        </p>
      </template>
    </header>
    <div v-if="report" class="diagnostic-body">
      <p><strong>IPv4 público de saída</strong> · {{ report.public_ipv4 ??
        (report.public_ipv4_status === 'unconfigured' ? 'Consulta ainda não configurada' : 'Sem medição') }}
        <span v-if="report.public_ipv4_source" class="secondary"> · {{ report.public_ipv4_source }}</span>
      </p>
      <p v-if="report.public_ipv4">
        <strong>Rede de saída</strong> · <template v-if="report.public_asn && report.public_as_organization">
          {{ report.public_as_organization }} · AS{{ report.public_asn }}
          <span v-if="report.public_asn_source" class="secondary"> · {{ report.public_asn_source }}</span>
        </template><template v-else>Sem identificação</template>
      </p>
      <p v-if="report.public_asn_source === 'DB-IP'" class="secondary">
        <a href="https://db-ip.com">IP Geolocation by DB-IP</a>
      </p>
      <p v-if="report.public_ipv4_route" class="secondary">{{ formatRoute(report.public_ipv4_route) }}</p>
      <p v-if="report.can_edit_targets && !editing">
        <button type="button" @click="edit">Editar serviços monitorados</button>
      </p>
      <form v-if="editing" class="diagnostic-body" @submit.prevent="save">
        <p>Google e Cloudflare são padrão. Adicione até dois serviços com URL HTTP/HTTPS ou IPv4 público.</p>
        <fieldset :disabled="saving">
          <div v-for="(row, index) in rows" :key="index">
            <label>Nome <input v-model.trim="row.name" required maxlength="80" /></label>
            <label>URL ou IPv4 público <input v-model.trim="row.destination" required maxlength="512" /></label>
            <button type="button" @click="rows.splice(index, 1)">Remover</button>
          </div>
          <button v-if="rows.length < 2" type="button" @click="rows.push({ name: '', destination: '' })">Adicionar serviço</button>
          <button type="submit">Salvar</button>
          <button type="button" @click="editing = false">Cancelar</button>
        </fieldset>
        <p v-if="error" role="alert" class="diagnostic-negative">{{ error }}</p>
      </form>
      <div class="internet-targets">
        <article v-for="(target, index) in report.targets" :key="index">
          <h3>{{ target.name }}</h3>
          <p class="secondary">{{ target.destination }}</p>
          <p v-if="target.route" class="secondary">{{ formatRoute(target.route) }}</p>
          <p v-else class="secondary">Rota não identificada</p>
          <p>
            <span :class="{ 'diagnostic-negative': pingWarnings(target.ping).length > 0 }">
              {{ target.ping.average_ms == null ? 'Latência sem medição' : `${target.ping.average_ms} ms em média` }}
              <span v-if="target.ping.loss_percent != null"> · Perda {{ target.ping.loss_percent }}%</span>
            </span>
          </p>
          <p v-if="target.ping.status === 'no_reply'" class="secondary">ICMP sem resposta</p>
          <p v-if="target.destination.includes('://')" :class="{ 'diagnostic-negative': target.http_status == null }">
            {{ target.http_status == null ? 'Sem resposta HTTP' : `HTTP ${target.http_status}` }}
          </p>
        </article>
        <article v-for="wan in report.wans" :key="wan.name">
          <h3>{{ wan.name }}</h3>
          <p>WAN · Sem medição individual</p>
        </article>
      </div>
    </div>
  </section>
</template>
