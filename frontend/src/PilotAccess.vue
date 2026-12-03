<script setup lang="ts">
import { ref } from 'vue'

const props = defineProps<{ mode: 'login' | 'password'; forced?: boolean }>()
const emit = defineEmits<{ done: []; cancel: [] }>()
const username = ref('')
const current = ref('')
const next = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  const login = props.mode === 'login'
  busy.value = true
  error.value = ''
  try {
    const response = await fetch(login ? '/api/pilot-login' : '/api/pilot-password', {
      method: login ? 'POST' : 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(login ? { username: username.value, password: current.value }
        : { current_password: current.value, new_password: next.value }),
    })
    if (!response.ok) {
      const result = await response.json().catch(() => null)
      throw new Error(typeof result?.detail === 'string' ? result.detail : 'Não foi possível concluir a operação.')
    }
    current.value = ''
    next.value = ''
    emit('done')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Não foi possível concluir a operação.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="panel access-panel">
    <header class="panel-heading">
      <h1>{{ mode === 'login' ? 'Entrar no Monitor de rede' : 'Alterar senha' }}</h1>
      <p v-if="forced">Escolha sua própria senha para liberar o painel.</p>
    </header>
    <form class="diagnostic-body" @submit.prevent="submit">
      <label v-if="mode === 'login'">Usuário
        <input v-model.trim="username" required autocomplete="username" autocapitalize="none" />
      </label>
      <label>{{ mode === 'login' ? 'Senha' : 'Senha atual' }}
        <input v-model="current" type="password" required minlength="8" maxlength="128" autocomplete="current-password" />
      </label>
      <label v-if="mode === 'password'">Nova senha
        <input v-model="next" type="password" required minlength="8" maxlength="128" autocomplete="new-password" />
      </label>
      <p v-if="mode === 'password'" class="secondary">Use pelo menos 8 caracteres.</p>
      <p v-if="error" role="alert" class="diagnostic-negative">{{ error }}</p>
      <div class="access-actions">
        <button class="button" type="submit" :disabled="busy">{{ mode === 'login' ? 'Entrar' : 'Salvar senha' }}</button>
        <button v-if="mode === 'password' && !forced" class="button" type="button" @click="emit('cancel')">Cancelar</button>
      </div>
    </form>
  </section>
</template>

<style scoped>
.access-panel { width: min(100%, 32rem); margin-inline: auto; }
form, label { display: grid; gap: .45rem; }
form { gap: .8rem; }
input { width: 100%; padding: .6rem; border: 1px solid var(--line); border-radius: 7px; }
.access-actions { display: flex; flex-wrap: wrap; gap: .5rem; }
</style>
