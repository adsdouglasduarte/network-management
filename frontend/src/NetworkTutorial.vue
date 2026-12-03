<script setup lang="ts">
import { computed, ref } from 'vue'

const slide = ref(0)
const topologies = [
  {
    title: 'Um link e switch gerenciável',
    providers: ['Internet'],
    gateway: 'Roteador',
    intermediate: 'Switch gerenciável',
    port: 'Porta de acesso · VLAN de gerenciamento',
    instructions: 'Conecte o agente por cabo a uma porta de acesso na VLAN de gerenciamento. A descoberta automática cobre a sub-rede em que o agente está conectado.',
  },
  {
    title: 'Um link e switch não gerenciável',
    providers: ['Internet'],
    gateway: 'Roteador',
    otherDevices: true,
    port: 'Porta LAN do roteador',
    instructions: 'Se houver uma porta LAN livre, conecte o agente direto ao roteador. Assim ele pode continuar medindo o gateway e a internet caso o switch falhe.',
  },
  {
    title: 'Dois ou mais links de internet',
    providers: ['Operadora A', 'Operadora B'],
    gateway: 'FortiGate ou MikroTik',
    port: 'Porta LAN dedicada',
    instructions: 'Conecte o agente por cabo a uma porta LAN dedicada e configurada. Para medir cada WAN, configure sondagens por link ou consulte a telemetria do roteador.',
  },
]
const titles = [...topologies.map(({ title }) => title), 'Energia e conexão', 'Acesso ao painel pela LAN', 'Teste da porta do painel']
const topology = computed(() => topologies[slide.value])
const lanAddress = /^\d{1,3}(\.\d{1,3}){3}$/.test(window.location.hostname)
  && window.location.hostname !== '127.0.0.1' ? window.location.hostname : 'IP_DO_AGENTE'
const url = `https://${lanAddress}:5173/`
</script>

<template>
  <header class="page-header">
    <div>
      <h1>Tutorial</h1>
      <p>Conecte o agente e acesse o painel pela rede local.</p>
    </div>
  </header>

  <section class="panel" aria-labelledby="tutorial-step">
    <header class="panel-heading">
      <h2 id="tutorial-step" aria-live="polite">{{ titles[slide] }}</h2>
    </header>
    <div class="diagnostic-body tutorial-body">
      <template v-if="topology">
        <figure class="tutorial-diagram">
          <div class="diagram-pair" :class="{ paired: topology.providers.length > 1 }">
            <div v-for="provider in topology.providers" :key="provider" class="diagram-column">
              <span class="equipment cloud" aria-hidden="true"></span>
              <strong>{{ provider }}</strong>
            </div>
          </div>
          <div v-if="topology.providers.length > 1" class="cable-junction incoming" aria-hidden="true"></div>
          <div v-else class="network-cable" aria-hidden="true"></div>
          <div class="diagram-column gateway-node" :class="{ 'dual-wan': topology.providers.length > 1 }">
            <span class="equipment network-box" aria-hidden="true"></span>
            <strong>{{ topology.gateway }}</strong>
          </div>
          <template v-if="topology.intermediate">
            <div class="network-cable" aria-hidden="true"></div>
            <div class="diagram-column">
              <span class="equipment network-box switch" aria-hidden="true"></span>
              <strong>{{ topology.intermediate }}</strong>
            </div>
          </template>
          <div v-if="topology.otherDevices" class="cable-junction outgoing" aria-hidden="true"></div>
          <div class="diagram-pair" :class="{ paired: topology.otherDevices }">
            <div class="diagram-column agent-path">
              <div class="network-cable" aria-hidden="true"></div>
              <div class="port-label">{{ topology.port }}</div>
              <div class="network-cable" aria-hidden="true"></div>
              <div class="agent-card">
                <span class="equipment monitor" aria-hidden="true"></span>
                <strong>Agente</strong>
                <small>Ligue o cabo aqui</small>
              </div>
            </div>
            <div v-if="topology.otherDevices" class="diagram-column">
              <div class="network-cable" aria-hidden="true"></div>
              <span class="equipment network-box switch" aria-hidden="true"></span>
              <strong>Switch não gerenciável</strong>
              <div class="network-cable" aria-hidden="true"></div>
              <span class="equipment monitor" aria-hidden="true"></span>
              <small>Outros dispositivos</small>
            </div>
          </div>
          <figcaption>O cabo em destaque indica onde conectar o agente.</figcaption>
        </figure>
        <p>{{ topology.instructions }}</p>
      </template>
      <ul v-else-if="slide === 3">
        <li>Mantenha o agente ligado 24 horas e desative a suspensão automática.</li>
        <li>Use cabo de rede sempre que possível e mantenha o roteador e o switch do caminho energizados.</li>
        <li>Quando o agente ficar sem comunicação, verifique a energia, o cabo e o serviço antes de concluir que houve queda da internet.</li>
      </ul>
      <template v-else-if="slide === 4">
        <p>Em outro aparelho na mesma LAN, abra <code>{{ url }}</code>. Substitua <code>IP_DO_AGENTE</code> pelo IPv4 local do agente quando necessário.</p>
        <p>Entre com o usuário e a senha configurados no piloto. Se o aparelho alertar sobre o certificado, confira o certificado público do painel com o responsável pela instalação antes de continuar.</p>
      </template>
      <template v-else>
        <p>Rode o teste em outro aparelho da mesma rede, usando o IPv4 do agente.</p>
        <p><strong>Windows · PowerShell</strong> <code>Test-NetConnection {{ lanAddress }} -Port 5173</code></p>
        <p><strong>Linux ou macOS · Terminal</strong> <code>nc -vz {{ lanAddress }} 5173</code></p>
        <p>Se o TCP falhar, confira o endereço, a escuta do serviço e o firewall do agente. Se o TCP conectar, teste o HTTPS no navegador e confira o certificado e a credencial.</p>
      </template>
    </div>
    <footer class="tutorial-controls" aria-label="Navegação do tutorial">
      <button class="button" type="button" :disabled="slide === 0" @click="slide--">Anterior</button>
      <span aria-live="polite">{{ slide + 1 }} de {{ titles.length }}</span>
      <button class="button" type="button" :disabled="slide === titles.length - 1" @click="slide++">Próximo</button>
    </footer>
  </section>
</template>

<style scoped>
.tutorial-body { display: grid; gap: 1rem; }
.tutorial-diagram {
  --cable: var(--muted);
  --cable-highlight: var(--blue);
  display: grid;
  justify-items: center;
  margin: 0;
  padding: 1.1rem .6rem;
  border: 1px solid var(--line);
  border-radius: 12px;
  text-align: center;
}
.diagram-column, .agent-card { display: grid; justify-items: center; align-content: start; }
.diagram-column strong { overflow-wrap: anywhere; }
.diagram-column .equipment + strong, .diagram-column .equipment + small { margin-top: .35rem; }
.diagram-pair { display: grid; grid-template-columns: minmax(0, 1fr); width: min(100%, 32rem); }
.diagram-pair.paired { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.network-cable { width: 2px; height: 1.2rem; background: var(--cable); }
.cable-junction {
  width: min(50%, 16rem);
  height: .75rem;
  border-inline: 2px solid var(--cable);
}
.gateway-node { width: min(100%, 32rem); }
.dual-wan .network-box { width: calc(50% + .4rem); margin-top: 0; }
.dual-wan .network-box::before { display: none; }
.outgoing {
  border-top: 2px solid var(--cable);
  border-left-color: var(--cable-highlight);
  margin-top: .65rem;
  position: relative;
}
.outgoing::before {
  content: '';
  position: absolute;
  left: calc(50% - 1px);
  bottom: 100%;
  width: 2px;
  height: .7rem;
  background: var(--cable);
}
.agent-path .network-cable { background: var(--cable-highlight); }
.port-label {
  color: var(--blue);
  font-weight: 700;
  font-size: .83rem;
  padding: .3rem .5rem;
  margin-inline: .2rem;
  border: 1px solid currentColor;
  border-radius: 6px;
}
.agent-card { color: var(--blue); }
.tutorial-diagram figcaption { color: var(--muted); margin-top: 1rem; font-size: .85rem; }
.equipment { display: block; position: relative; color: var(--muted); }
.cloud {
  width: 3.3rem;
  height: 1.05rem;
  margin-top: .65rem;
  border-radius: 2rem;
  background: currentColor;
}
.cloud::before, .cloud::after {
  content: '';
  position: absolute;
  bottom: .25rem;
  border-radius: 50%;
  background: currentColor;
}
.cloud::before { left: .55rem; width: 1.35rem; height: 1.35rem; }
.cloud::after { right: .5rem; width: 1.1rem; height: 1.1rem; }
.network-box {
  width: 3.8rem;
  height: 1.25rem;
  margin-top: .6rem;
  border: 2px solid currentColor;
  border-radius: 4px;
}
.network-box::before {
  content: '';
  position: absolute;
  bottom: 100%;
  right: .4rem;
  width: 2px;
  height: .65rem;
  background: currentColor;
}
.network-box.switch::before { display: none; }
.network-box::after {
  content: '';
  position: absolute;
  width: .28rem;
  height: .28rem;
  left: .4rem;
  top: .33rem;
  background: currentColor;
  box-shadow: .65rem 0 currentColor, 1.3rem 0 currentColor, 1.95rem 0 currentColor;
}
.monitor {
  width: 2.3rem;
  height: 1.45rem;
  margin-bottom: .38rem;
  border: 2px solid currentColor;
  border-radius: 4px;
}
.monitor::after {
  content: '';
  position: absolute;
  left: 25%;
  top: calc(100% + .22rem);
  width: 50%;
  border-bottom: 2px solid currentColor;
}
.agent-card .monitor { color: inherit; }
.tutorial-controls {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: .5rem;
  padding: 1rem;
  border-top: 1px solid var(--line);
}
.tutorial-controls :disabled { cursor: default; opacity: .6; }
code { overflow-wrap: anywhere; }
</style>
