<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { pingWarnings, type ProbeResult } from './diagnostics.ts'

type Route = { interface: string; gateway: string | null; tunnel: string | null }
type Overview = {
  observed_at: string
  status: 'online' | 'degraded' | 'unconfirmed'
  public_ipv4: string | null
  public_asn: number | null
  public_as_organization: string | null
  public_ipv4_status: 'measured' | 'unavailable' | 'unconfigured'
  public_ipv4_route: Route | null
  targets: { name: string; route: Route | null; ping: ProbeResult['ping']; http_status: number | null }[]
  wans: { name: string; status: 'unmeasured' }[]
}
const labels = { online: 'Conectada', degraded: 'Degradada', unconfirmed: 'Conectividade não confirmada' }
const report = ref<Overview | null>(null)
const stale = ref(false)
let refreshTimer: ReturnType<typeof setTimeout>
let controller: AbortController | undefined
let stopped = false

function formatRoute(route: Route) {
  return [route.interface, route.gateway && `Gateway ${route.gateway}`, route.tunnel && `Túnel ${route.tunnel}`].filter(Boolean).join(' · ')
}

async function refresh() {
  controller = new AbortController()
  try {
    const response = await fetch('/api/diagnostics/internet', {
      headers: { 'X-Monitor-Diagnostic': '1' }, signal: controller.signal,
    })
    if (!response.ok) throw new Error()
    report.value = await response.json()
    stale.value = false
  } catch {
    stale.value = true
  } finally {
    if (!stopped) refreshTimer = setTimeout(refresh, 60_000)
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
        (report.public_ipv4_status === 'unconfigured' ? 'Consulta ainda não configurada' : 'Sem medição') }}</p>
      <p v-if="report.public_ipv4">
        <strong>AS da saída</strong> · {{ report.public_asn ? `AS${report.public_asn}` : 'ASN sem medição' }}
        <span v-if="report.public_as_organization"> · {{ report.public_as_organization }}</span>
      </p>
      <p v-if="report.public_ipv4_route" class="secondary">{{ formatRoute(report.public_ipv4_route) }}</p>
      <div class="internet-targets">
        <article v-for="target in report.targets" :key="target.name">
          <h3>{{ target.name }}</h3>
          <p v-if="target.route" class="secondary">{{ formatRoute(target.route) }}</p>
          <p v-else class="secondary">Rota não identificada</p>
          <p>
            <span :class="{ 'diagnostic-negative': pingWarnings(target.ping).length > 0 }">
              {{ target.ping.average_ms == null ? 'Latência sem medição' : `${target.ping.average_ms} ms em média` }}
              <span v-if="target.ping.loss_percent != null"> · Perda {{ target.ping.loss_percent }}%</span>
            </span>
          </p>
          <p v-if="target.ping.status === 'no_reply'" class="secondary">ICMP sem resposta</p>
          <p :class="{ 'diagnostic-negative': target.http_status == null }">
            {{ target.http_status == null ? 'HTTPS sem resposta HTTP' : `HTTPS · HTTP ${target.http_status}` }}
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
