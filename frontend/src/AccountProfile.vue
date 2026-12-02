<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

const legacyColors: Record<string, string> = {
  blue: '#3565eb', green: '#087056', violet: '#803bbb', teal: '#00788a',
  rose: '#aa315f', orange: '#a64e08', slate: '#48566e',
}

type Profile = {
  theme: 'default' | 'dark'
  palette: string
  avatar: string | null
  cover: string | null
}

const profile = ref<Profile | null>(null)
const draft = ref<Profile | null>(null)
const message = ref('')
const busy = ref(false)
let loading = true

const marker = computed(() => {
  const hex = draft.value?.palette ?? '#3565eb'
  const r = parseInt(hex.slice(1, 3), 16) / 255
  const g = parseInt(hex.slice(3, 5), 16) / 255
  const b = parseInt(hex.slice(5, 7), 16) / 255
  const max = Math.max(r, g, b)
  const min = Math.min(r, g, b)
  const spread = max - min
  const hue = spread === 0 ? 0 :
    max === r ? (g - b) / spread :
    max === g ? (b - r) / spread + 2 : (r - g) / spread + 4
  return { left: `${((hue + 6) % 6) / 6 * 100}%`, top: `${(1 - (max + min) / 2) * 100}%` }
})

function chooseColor(event: PointerEvent) {
  if (busy.value || !draft.value) return
  const element = event.currentTarget as HTMLElement
  if (event.type === 'pointerdown') {
    if (event.button !== 0) return
    element.setPointerCapture(event.pointerId)
  } else if (!element.hasPointerCapture(event.pointerId)) {
    return
  }
  const bounds = element.getBoundingClientRect()
  const hue = Math.min(0.9999, Math.max(0, (event.clientX - bounds.left) / bounds.width))
  const lightness = 1 - Math.min(1, Math.max(0, (event.clientY - bounds.top) / bounds.height))
  // HSL with full saturation, matching the white-to-hue-to-black surface.
  const amplitude = Math.min(lightness, 1 - lightness)
  const rgb = [0, 8, 4].map(channel => {
    const offset = (channel + hue * 12) % 12
    const value = lightness - amplitude * Math.max(-1, Math.min(offset - 3, 9 - offset, 1))
    return Math.round(value * 255).toString(16).padStart(2, '0')
  })
  draft.value.palette = '#' + rgb.join('')
}

function apply(value: Profile) {
  profile.value = value
  const color = legacyColors[value.palette] ?? value.palette
  draft.value = { ...value, palette: color }
  document.documentElement.dataset.theme = value.theme
  document.documentElement.style.setProperty('--account-color', color)
}

onMounted(async () => {
  try {
    const response = await fetch('/api/profile')
    if (!response.ok) throw new Error()
    const value: Profile = await response.json()
    if (loading) apply(value)
  } catch {
    message.value = 'Não foi possível carregar o perfil.'
  }
})
onUnmounted(() => { loading = false })

async function chooseImage(event: Event, field: 'avatar' | 'cover') {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || !draft.value) return
  busy.value = true
  message.value = ''
  try {
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 8 * 1024 * 1024) throw new Error()
    const bitmap = await createImageBitmap(file)
    try {
      const ratio = Math.min(1, (field === 'avatar' ? 300 : 1200) / Math.max(bitmap.width, bitmap.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.max(1, Math.round(bitmap.width * ratio))
      canvas.height = Math.max(1, Math.round(bitmap.height * ratio))
      const context = canvas.getContext('2d')
      if (!context || !draft.value) throw new Error()
      context.fillStyle = '#ffffff'
      context.fillRect(0, 0, canvas.width, canvas.height)
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
      const image = canvas.toDataURL('image/jpeg', 0.75)
      if (!image.startsWith('data:image/jpeg;') || image.length > 520000) throw new Error()
      draft.value[field] = image
    } finally {
      bitmap.close()
    }
  } catch {
    message.value = 'Escolha uma imagem JPEG, PNG ou WebP de até 8 MB.'
  } finally {
    input.value = ''
    busy.value = false
  }
}

async function save() {
  busy.value = true
  message.value = ''
  try {
    const response = await fetch('/api/profile', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', 'X-Monitor-Profile': '1' },
      body: JSON.stringify(draft.value),
    })
    if (!response.ok) throw new Error()
    const value: Profile = await response.json()
    if (loading) apply(value)
    message.value = 'Perfil salvo.'
  } catch {
    message.value = 'Não foi possível salvar o perfil.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="panel diagnostic-panel account-profile">
    <div v-if="profile?.cover || profile?.avatar" class="profile-brand">
      <img v-if="profile?.cover" class="profile-cover" :src="profile.cover" alt="Capa da conta">
      <img v-if="profile?.avatar" class="profile-avatar" :src="profile.avatar" alt="Foto de perfil">
    </div>
    <details class="diagnostic-body">
      <summary>Personalizar painel</summary>
      <form v-if="draft" class="profile-form" @submit.prevent="save">
        <label>Tema
          <select v-model="draft.theme" :disabled="busy">
            <option value="default">Padrão</option><option value="dark">Escuro</option>
          </select>
        </label>
        <fieldset class="profile-palette">
          <legend>Paleta de cores</legend>
          <div class="profile-spectrum" aria-hidden="true" @pointerdown="chooseColor" @pointermove="chooseColor">
            <span class="profile-color-marker" :style="{ ...marker, backgroundColor: draft.palette }"></span>
          </div>
          <label class="profile-color-value">
            <input v-model="draft.palette" type="color" :disabled="busy">
            Cor escolhida · {{ draft.palette.toUpperCase() }}
          </label>
        </fieldset>
        <label>Foto de perfil
          <small class="secondary">JPEG, PNG ou WebP. Use uma imagem quadrada de 300 × 300 px ou maior. Até 8 MB.</small>
          <input type="file" accept="image/jpeg,image/png,image/webp" :disabled="busy" @change="chooseImage($event, 'avatar')">
        </label>
        <button v-if="draft.avatar" type="button" class="button" :disabled="busy" @click="draft.avatar = null">Remover foto</button>
        <label>Imagem de capa
          <small class="secondary">JPEG, PNG ou WebP. Recomendado 1200 × 400 px. Até 8 MB.</small>
          <input type="file" accept="image/jpeg,image/png,image/webp" :disabled="busy" @change="chooseImage($event, 'cover')">
        </label>
        <button v-if="draft.cover" type="button" class="button" :disabled="busy" @click="draft.cover = null">Remover capa</button>
        <button class="button" type="submit" :disabled="busy">Salvar perfil</button>
      </form>
      <p v-if="message" role="status">{{ message }}</p>
    </details>
  </section>
</template>
