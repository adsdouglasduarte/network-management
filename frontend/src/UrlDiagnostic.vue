<script setup lang="ts">
import { ref } from 'vue'
import { pingWarnings, type ProbeResult } from './diagnostics.ts'

const stepLabels = { dns: 'DNS', tcp: 'Conexão TCP', tls: 'Certificado TLS', http: 'Resposta HTTP' }
type UrlReport = {
  host: string
  connected_ipv4: string | null
  public_ipv4_addresses: string[]
  steps: Record<keyof typeof stepLabels, { status: 'ok' | 'error' | 'skipped'; message: string }>
  network?: {
    address: string
    interface: string | null
    gateway: string | null
    tunnel_type?: string | null
    ping: ProbeResult['ping'] & { min_ms?: number | null; max_ms?: number | null }
    route: NonNullable<ProbeResult['route']>
    traceroute: NonNullable<ProbeResult['traceroute']>
  }
  findings?: string[]
}

const url = ref('')
const busy = ref(false)
const error = ref('')
const report = ref<UrlReport | null>(null)

async function run() {
  busy.value = true
  error.value = ''
  report.value = null
  try {
    const response = await fetch('/api/diagnostics/url', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Monitor-Diagnostic': '1' },
      body: JSON.stringify({ url: url.value.trim() }),
    })
    if (!response.ok) {
      const result = await response.json().catch(() => null)
      throw new Error(typeof result?.detail === 'string' ? result.detail : 'Não foi possível testar a URL.')
    }
    report.value = await response.json()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : 'Não foi possível testar a URL.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="panel diagnostic-panel">
    <header class="panel-heading"><h2>Validador de URL ou IP público</h2></header>
    <div class="diagnostic-body">
      <form class="url-diagnostic-form" @submit.prevent="run">
        <div>
          <label for="diagnostic-url">URL do serviço ou IPv4 público</label>
          <input id="diagnostic-url" v-model="url" type="text" placeholder="https://cloudflare.com/ ou 1.1.1.1"
                 maxlength="2048" autocomplete="off" spellcheck="false" required :disabled="busy">
        </div>
        <button class="button" type="submit" :disabled="busy">{{ busy ? 'Testando…' : 'Executar diagnóstico' }}</button>
      </form>
      <p class="secondary">Para um IP sem URL, o teste verifica a rota, o ping e a conexão TCP na porta 443.</p>
      <p v-if="error" class="diagnostic-warning" role="alert">{{ error }}</p>
      <div role="status">
        <template v-if="report">
          <p><strong>{{ report.host }}</strong></p>
          <p v-if="report.connected_ipv4"><strong>IP público usado na conexão</strong> · {{ report.connected_ipv4 }}</p>
          <p v-if="report.public_ipv4_addresses?.length && (!report.connected_ipv4 || report.public_ipv4_addresses.length > 1)">
            <strong>IPv4 públicos encontrados</strong> · {{ report.public_ipv4_addresses.join(', ') }}
          </p>
          <ul>
            <li v-for="(label, step) in stepLabels" :key="step">
              <strong>{{ label }}</strong> ·
              <span :class="{ 'diagnostic-negative': report.steps[step].status === 'error' }">
                {{ report.steps[step].message }}
              </span>
            </li>
          </ul>
          <template v-if="report.network">
            <h3>Sondagens de rede para {{ report.network.address }}</h3>
            <p v-if="report.network.interface" class="secondary">
              Interface {{ report.network.interface }}<span v-if="report.network.gateway"> · Gateway {{ report.network.gateway }}</span>
              <span v-if="report.network.tunnel_type"> · Rota por túnel {{ report.network.tunnel_type }}</span>
            </p>
            <p v-if="report.network.ping.sent">
              <strong>Ping</strong> · {{ report.network.ping.received }}/{{ report.network.ping.sent }} respostas
              · Perda {{ report.network.ping.loss_percent }}%
            </p>
            <p v-if="report.network.ping.average_ms != null">
              Latência mín./média/máx. {{ report.network.ping.min_ms }}/{{ report.network.ping.average_ms }}/{{ report.network.ping.max_ms }} ms
              <span v-if="report.network.ping.jitter_ms != null"> · Jitter {{ report.network.ping.jitter_ms }} ms</span>
            </p>
            <p v-for="warning in pingWarnings(report.network.ping)" :key="warning" class="diagnostic-negative">{{ warning }}</p>
            <details>
              <summary>MTR</summary>
              <p v-if="!report.network.route.hops?.length" class="diagnostic-negative">Sem dados de MTR.</p>
              <ol v-else>
                <li v-for="hop in report.network.route.hops" :key="hop.hop">
                  {{ hop.host === '???' ? 'Sem resposta' : hop.host }}
                  <span v-if="hop.host !== '???' && hop.average_ms != null"> · {{ hop.average_ms }} ms</span>
                  <span v-if="hop.loss_percent != null"> · Perda neste salto {{ hop.loss_percent }}%</span>
                </li>
              </ol>
              <p class="secondary">A perda em um salto intermediário pode indicar limitação de ICMP. Compare com os saltos seguintes e com o ping ao destino.</p>
            </details>
            <details>
              <summary>Traceroute</summary>
              <p v-if="!report.network.traceroute.hops?.length" class="diagnostic-negative">Sem dados de traceroute.</p>
              <ol v-else>
                <li v-for="hop in report.network.traceroute.hops" :key="hop.hop">
                  {{ hop.host ?? 'Sem resposta' }}<span v-if="hop.time_ms != null"> · {{ hop.time_ms }} ms</span>
                </li>
              </ol>
            </details>
            <h3>Conclusões</h3>
            <ul><li v-for="finding in report.findings" :key="finding">{{ finding }}</li></ul>
          </template>
        </template>
      </div>
    </div>
  </section>
</template>
