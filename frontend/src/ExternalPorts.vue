<script setup lang="ts">
import { onMounted, ref } from 'vue'

type Wan = { name: string; ip_address: string }
type Status = 'open' | 'refused' | 'no_response' | 'not_reachable'
type Report = { ip_address: string; results: { port: number; status: Status }[] }

const endpoint = '/api/diagnostics/external-ports'
const labels = { open: 'Aberta', refused: 'Fechada · conexão recusada', no_response: 'Sem resposta · pode estar filtrada', not_reachable: 'Inacessível no teste externo' }
const wans = ref<Wan[]>([])
const address = ref('')
const port = ref<number | ''>('')
const ready = ref(false)
const loading = ref(true)
const busy = ref(false)
const message = ref('')
const report = ref<Report | null>(null)

async function loadOptions() {
  try {
    const response = await fetch(endpoint)
    if (!response.ok) throw new Error()
    const options = await response.json()
    wans.value = options.wans
    ready.value = options.verifier_ready
    if (!wans.value.some(wan => wan.ip_address === address.value)) {
      address.value = wans.value.length === 1 ? wans.value[0].ip_address : ''
    }
  } catch {
    message.value = 'Não foi possível carregar a configuração do teste externo.'
  } finally {
    loading.value = false
  }
}
onMounted(loadOptions)

async function run() {
  busy.value = true
  message.value = ''
  report.value = null
  try {
    const response = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Monitor-Diagnostic': '1' },
      body: JSON.stringify({ ip_address: address.value, port: port.value === '' ? null : port.value }),
    })
    const result = await response.json()
    if (response.status === 409) await loadOptions()
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Falha no teste externo.')
    report.value = result
  } catch (error) {
    message.value = error instanceof Error ? error.message : 'Falha no teste externo.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="panel diagnostic-panel">
    <header class="panel-heading"><h2>Portas externas</h2><p>Teste o IP público da WAN a partir de outra rede.</p></header>
    <div class="diagnostic-body">
      <p v-if="loading" role="status">Carregando as WANs…</p>
      <p v-else-if="!message && !ready">Verificador externo ainda não configurado.</p>
      <p v-if="!loading && !message && !wans.length">Nenhum IPv4 público disponível na medição ou na configuração.</p>
      <form v-if="wans.length" @submit.prevent="run">
        <div class="port-selection">
          <label for="external-wan">Saída e IPv4 público</label>
          <select id="external-wan" v-model="address" required :disabled="busy" @change="report = null">
            <option value="">Selecione a saída</option>
            <option v-for="wan in wans" :key="wan.name" :value="wan.ip_address">{{ wan.name }} · {{ wan.ip_address }}</option>
          </select>
        </div>
        <div class="port-selection">
          <label for="external-port">Porta TCP externa (opcional)</label>
          <input id="external-port" v-model.number="port" type="number" min="1" max="65535" step="1"
                 placeholder="Ex. 8443" :disabled="busy" @input="report = null">
        </div>
        <p class="secondary">Deixe em branco para verificar as portas comuns.</p>
        <button class="button" type="submit" :disabled="!ready || !address || busy">
          {{ busy ? 'Verificando…' : 'Testar externamente' }}
        </button>
      </form>
      <p v-if="message" class="diagnostic-warning" role="alert">{{ message }}</p>
      <div v-if="report" role="status">
        <h3>Resultado externo · {{ report.ip_address }}</h3>
        <ul>
          <li v-for="item in report.results" :key="item.port">
            {{ item.port }}/TCP · <span :class="{ 'diagnostic-negative': item.status !== 'open' }">{{ labels[item.status] }}</span>
          </li>
        </ul>
      </div>
    </div>
  </section>
</template>
