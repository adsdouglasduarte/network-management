<script setup lang="ts">
import { onMounted, ref } from 'vue'

type Billing = { status: 'unconfigured'; plan: string | null }
const billing = ref<Billing | null>(null)
const error = ref('')

onMounted(async () => {
  try {
    const response = await fetch('/api/pilot-billing')
    if (response.status === 401 || response.status === 403) {
      error.value = 'Entre como administrador para acessar o faturamento.'
    } else if (response.ok) {
      billing.value = await response.json()
    } else {
      error.value = 'Não foi possível consultar o faturamento.'
    }
  } catch {
    error.value = 'Não foi possível consultar o faturamento.'
  }
})
</script>

<template>
  <header class="page-header"><h1>Faturamento</h1></header>
  <section class="panel" aria-label="Situação do faturamento">
    <div class="billing-body">
      <p v-if="error" role="alert" class="diagnostic-negative">{{ error }}</p>
      <p v-else-if="!billing" role="status">Consultando faturamento…</p>
      <dl v-else>
        <div><dt>Situação</dt><dd>{{ billing.status === 'unconfigured' ? 'Cobrança não configurada' : 'Indisponível' }}</dd></div>
        <div><dt>Plano</dt><dd>{{ billing.plan ?? 'A definir' }}</dd></div>
      </dl>
    </div>
  </section>
</template>

<style scoped>
.billing-body { padding: 20px; }
dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr)); gap: 1rem; margin: 0; }
dt { color: var(--muted); }
dd { margin: 4px 0 0; font-weight: 700; }
</style>
