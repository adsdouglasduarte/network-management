<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import ExternalPorts from "./ExternalPorts.vue"

interface Target {
  device_id: string
  name: string
  ip_address: string
}
const udpLabels = {
  open: 'Respondeu',
  refused: 'Porta recusada',
  no_response: 'Sem resposta · inconclusivo',
  error: 'Erro na sondagem',
}
interface PortReport {
  protocol: 'tcp' | 'udp'
  observed_at: string
  checked_ports: number[]
  devices: (Target & { open_ports: { port: number; service_hint: string | null }[]; errors: number; udp_results?: { port: number; status: keyof typeof udpLabels; service_hint: string | null }[] })[]
}

const targets = ref<Target[]>([])
const selections = ref<string[]>([''])
const port = ref<number | ''>('')
const protocol = ref<'tcp' | 'udp'>('tcp')
const loading = ref(true)
const busy = ref(false)
const report = ref<PortReport | null>(null)
const error = ref('')
const addEnabled = computed(() => selections.value.length < Math.min(4, targets.value.length)
  && selections.value.every(Boolean))

onMounted(async () => {
  try {
    const response = await fetch('/api/diagnostics/ports')
    if (!response.ok) throw new Error()
    targets.value = await response.json()
  } catch {
    error.value = 'Não foi possível carregar os equipamentos disponíveis.'
  } finally {
    loading.value = false
  }
})

async function run() {
  busy.value = true
  error.value = ''
  report.value = null
  try {
    const response = await fetch('/api/diagnostics/ports', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Monitor-Diagnostic': '1' },
      body: JSON.stringify({ device_ids: selections.value.filter(Boolean), protocol: protocol.value, port: port.value === '' ? null : port.value }),
    })
    const result = await response.json()
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Não foi possível verificar as portas.')
    report.value = result
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : 'Não foi possível verificar as portas.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <header class="page-header">
    <div><h1>Portas da rede</h1><p>Verifique portas TCP e UDP a partir do agente.</p></div>
  </header>
  <section class="panel diagnostic-panel">
    <header class="panel-heading"><h2>Equipamentos para testar</h2></header>
    <div class="diagnostic-body">
      <p v-if="loading" role="status">Carregando equipamentos…</p>
      <p v-else-if="!targets.length && !error">Nenhum equipamento monitorado está disponível na sub-rede do agente.</p>
      <form v-if="targets.length" @submit.prevent="run">
        <div v-for="(_, index) in selections" :key="index" class="port-selection">
          <label :for="'port-device-' + index">Equipamento {{ index + 1 }}</label>
          <select :id="'port-device-' + index" v-model="selections[index]" :disabled="busy" @change="report = null">
            <option value="">Selecione um IP monitorado</option>
            <option v-for="target in targets" :key="target.device_id" :value="target.device_id"
                    :disabled="selections.some((id, row) => row !== index && id === target.device_id)">
              {{ target.ip_address }} · {{ target.name }}
            </option>
          </select>
          <button v-if="selections.length > 1" class="button" type="button" :disabled="busy"
                  :aria-label="'Remover equipamento ' + (index + 1)"
                  @click="selections.splice(index, 1); report = null">Remover</button>
        </div>
        <div class="port-selection">
          <label for="port-protocol">Protocolo</label>
          <select id="port-protocol" v-model="protocol" :disabled="busy" @change="report = null">
            <option value="tcp">TCP</option><option value="udp">UDP</option>
          </select>
          <label for="specific-port">Porta específica (opcional)</label>
          <input id="specific-port" v-model.number="port" type="number" min="1" max="65535" step="1"
                 placeholder="Ex. 8443" :disabled="busy" @input="report = null">
        </div>
        <p class="secondary">Deixe em branco para verificar as portas comuns.</p>
        <div class="port-actions">
          <button class="button" type="button" :disabled="busy || !addEnabled" @click="selections.push('')">Adicionar equipamento</button>
          <button class="button" type="submit" :disabled="busy || !selections.some(Boolean)">
            {{ busy ? 'Verificando…' : 'Verificar portas' }}
          </button>
        </div>
      </form>
      <p v-if="error" class="diagnostic-warning" role="alert">{{ error }}</p>
    </div>
  </section>
  <section v-if="report" class="panel diagnostic-panel" aria-live="polite">
    <header class="panel-heading"><h2>Resultado</h2>
      <p>{{ new Date(report.observed_at).toLocaleString('pt-BR') }} ·
        {{ report.checked_ports.length === 1 ? `Porta ${report.checked_ports[0]}/${report.protocol.toUpperCase()}` : `${report.checked_ports.length} portas ${report.protocol.toUpperCase()} por equipamento` }}
      </p>
    </header>
    <div class="diagnostic-body">
      <article v-for="device in report.devices" :key="device.device_id">
        <h3>{{ device.name }} · {{ device.ip_address }}</h3>
        <ul v-if="report.protocol === 'udp'">
          <li v-for="item in device.udp_results" :key="item.port">
            <strong>{{ item.port }}/UDP</strong><span v-if="item.service_hint"> · {{ item.service_hint }}</span>
            · <span :class="{ 'diagnostic-negative': item.status !== 'open' }">{{ udpLabels[item.status] }}</span>
          </li>
        </ul>
        <ul v-else-if="device.open_ports.length">
          <li v-for="item in device.open_ports" :key="item.port">
            <strong>{{ item.port }}/TCP</strong><span v-if="item.service_hint"> · {{ item.service_hint }}</span>
          </li>
        </ul>
        <p v-else class="diagnostic-negative">Nenhuma das portas verificadas aceitou conexão.</p>
        <p v-if="device.errors" class="diagnostic-negative">{{ device.errors }} verificações com erro local.</p>
      </article>
      <details><summary>Portas verificadas</summary><p>{{ report.checked_ports.join(', ') }}</p></details>
      <p v-if="report.protocol === 'udp'" class="secondary">
        UDP pode permanecer silencioso mesmo com um serviço ativo. O teste é unicast e não envia credenciais SNMP.
      </p>
      <p v-else class="secondary">Os nomes são serviços comuns associados às portas. A conexão TCP confirma que a porta aceitou conexão a partir do agente.</p>
    </div>
  </section>
  <ExternalPorts />
</template>
