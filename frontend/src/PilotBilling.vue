<script setup lang="ts">
import { onMounted, ref } from 'vue'

type Billing = {
  status: string
  order_id?: string
  amount?: string
  paid?: string | null
  checkout_url?: string | null
}
const billing = ref<Billing | null>(null)
const error = ref('')
const busy = ref(false)
const states: Record<string, string> = {
  unconfigured: 'Sandbox não configurado', ready: 'Pronto para criar cobrança',
  created: 'Aguardando pagamento de teste', processed: 'Pagamento de teste processado',
  action_required: 'Ação pendente no checkout', processing: 'Em processamento',
  canceled: 'Cancelada', expired: 'Expirada', refunded: 'Estornada', failed: 'Falhou',
}
const currency = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })

async function load(create = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const response = await fetch('/api/pilot-billing', { method: create ? 'POST' : 'GET' })
    if (response.status === 401 || response.status === 403) {
      error.value = 'Entre como administrador para acessar o faturamento.'
    } else if (response.ok) {
      billing.value = await response.json()
    } else {
      const result = await response.json().catch(() => null)
      error.value = typeof result?.detail === 'string' ? result.detail : 'Não foi possível consultar o faturamento.'
    }
  } catch {
    error.value = 'Não foi possível consultar o faturamento.'
  } finally {
    busy.value = false
  }
}

onMounted(() => void load())
</script>

<template>
  <header class="page-header"><h1>Faturamento</h1></header>
  <section class="panel" aria-label="Situação do faturamento">
    <div class="billing-body">
      <p class="secondary">Ambiente de teste do Mercado Pago. Valores fictícios.</p>
      <p v-if="error" role="alert" class="diagnostic-negative">{{ error }}</p>
      <p v-if="!billing && busy" role="status">Consultando faturamento…</p>
      <dl v-if="billing" aria-live="polite">
        <div><dt>Situação</dt><dd>{{ states[billing.status] ?? billing.status }}</dd></div>
        <div v-if="billing.amount"><dt>Valor de teste</dt><dd>{{ currency.format(Number(billing.amount)) }}</dd></div>
        <div v-if="billing.order_id"><dt>Order</dt><dd>{{ billing.order_id }}</dd></div>
        <div v-if="billing.paid"><dt>Total pago no sandbox</dt><dd>{{ currency.format(Number(billing.paid)) }}</dd></div>
      </dl>
      <div class="billing-actions">
        <button v-if="billing?.status === 'ready'" type="button" class="button" :disabled="busy" @click="load(true)">
          {{ busy ? 'Aguarde…' : 'Criar cobrança de teste' }}
        </button>
        <a v-if="billing?.checkout_url && ['created', 'action_required'].includes(billing.status)"
           class="button" :href="billing.checkout_url" target="_blank" rel="noopener noreferrer">Abrir checkout de teste</a>
        <button type="button" class="button" :disabled="busy" @click="load()">Atualizar situação</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.billing-body { padding: 20px; }
dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr)); gap: 1rem; margin: 0; }
dt { color: var(--muted); }
dd { margin: 4px 0 0; font-weight: 700; overflow-wrap: anywhere; }
.billing-actions { display: flex; flex-wrap: wrap; gap: .6rem; margin-top: 1rem; }
.billing-actions a { text-decoration: none; }
.billing-body p { margin-bottom: .75rem; }
</style>
