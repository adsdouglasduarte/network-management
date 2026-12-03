<script setup lang="ts">
import { onMounted, ref } from 'vue'

type User = { username: string; revoked: boolean; must_change_password: boolean }
type Action = 'reset' | 'revoke' | 'restore'
const users = ref<User[]>([])
const username = ref('')
const password = ref('')
const pending = ref<{ user: User; action: Action } | null>(null)
const busy = ref(false)
const message = ref('')
const failed = ref(false)
const endpoint = '/api/pilot-collaborators'
const actions = { reset: 'Resetar senha', revoke: 'Revogar acesso', restore: 'Restaurar acesso' }

async function load() {
  const response = await fetch(endpoint)
  if (!response.ok) throw new Error('Não foi possível consultar os colaboradores.')
  users.value = (await response.json()).users
}

onMounted(async () => {
  try {
    await load()
  } catch {
    failed.value = true
    message.value = 'Não foi possível consultar os colaboradores.'
  }
})

async function save() {
  const change = pending.value
  busy.value = true
  failed.value = false
  message.value = ''
  try {
    const response = await fetch(endpoint, {
      method: change ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(change ? { username: change.user.username, action: change.action }
        : { username: username.value, password: password.value }),
    })
    if (!response.ok) {
      const body = await response.json().catch(() => null)
      throw new Error(typeof body?.detail === 'string' ? body.detail : 'Não foi possível salvar.')
    }
    pending.value = null
    if (!change) {
      username.value = ''
      password.value = ''
    }
    message.value = change?.action === 'reset' ? 'Senha temporária definida como 12345678.'
      : change?.action === 'revoke' ? 'Acesso revogado.' : change?.action === 'restore' ? 'Acesso restaurado.' : 'Colaborador cadastrado.'
    try {
      await load()
    } catch {
      message.value += ' Atualize a página para recarregar a lista.'
    }
  } catch (error) {
    failed.value = true
    message.value = error instanceof Error ? error.message : 'Não foi possível salvar.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <header class="page-header">
    <div><h1>Colaboradores</h1><p>Crie acessos individuais e gerencie as senhas do piloto.</p></div>
  </header>
  <section class="panel">
    <header class="panel-heading"><h2>Novo colaborador</h2></header>
    <form class="diagnostic-body collaborator-form" @submit.prevent="save">
      <label>Usuário
        <input v-model.trim="username" required minlength="3" maxlength="32" autocomplete="off" autocapitalize="none" />
      </label>
      <label>Senha inicial
        <input v-model="password" type="password" required minlength="8" maxlength="128" autocomplete="new-password" />
      </label>
      <p class="secondary">Use pelo menos 8 caracteres na senha.</p>
      <div><button class="button" type="submit" :disabled="busy || pending !== null">Criar colaborador</button></div>
    </form>
  </section>
  <section class="panel collaborator-list">
    <header class="panel-heading"><h2>Colaboradores cadastrados</h2></header>
    <div class="diagnostic-body">
      <p v-if="!users.length">Nenhum colaborador cadastrado.</p>
      <ul v-else>
        <li v-for="user in users" :key="user.username">
          <strong>{{ user.username }}</strong>
          <span class="secondary"> · {{ user.revoked ? 'Acesso revogado' : user.must_change_password ? 'Senha temporária' : 'Ativo' }}</span>
          <div class="actions">
            <button class="button" type="button" :disabled="busy" @click="pending = { user, action: 'reset' }">Resetar senha</button>
            <button class="button" type="button" :disabled="busy" @click="pending = { user, action: user.revoked ? 'restore' : 'revoke' }">
              {{ user.revoked ? 'Restaurar acesso' : 'Revogar acesso' }}
            </button>
          </div>
        </li>
      </ul>
      <div v-if="pending" class="notice">
        <p><strong>{{ actions[pending.action] }} de {{ pending.user.username }}?</strong></p>
        <p v-if="pending.action === 'reset'">A senha temporária será 12345678 e deverá ser alterada no próximo acesso.</p>
        <p v-else-if="pending.action === 'revoke'">As sessões abertas serão encerradas.</p>
        <div class="actions">
          <button class="button" type="button" :disabled="busy" @click="save">Confirmar</button>
          <button class="button" type="button" :disabled="busy" @click="pending = null">Cancelar</button>
        </div>
      </div>
      <p v-if="message" role="status" :class="{ 'diagnostic-negative': failed }">{{ message }}</p>
    </div>
  </section>
</template>

<style scoped>
.collaborator-form, label { display: grid; gap: .45rem; }
.collaborator-form { max-width: 30rem; gap: .8rem; }
input { width: 100%; padding: .55rem; border: 1px solid var(--line); border-radius: 7px; }
.collaborator-list { margin-top: 1rem; }
.collaborator-list ul { padding-left: 1em; }
.actions { display: flex; flex-wrap: wrap; gap: .45rem; margin-block: .4rem .75rem; }
</style>
