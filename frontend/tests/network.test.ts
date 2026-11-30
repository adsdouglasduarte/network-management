import assert from 'node:assert/strict'
import test from 'node:test'
import { deviceLabel, filterDevices, states, type Device } from '../src/network.ts'

const available: Device = {
  device_id: '10000000-aaaa', name: 'Roteador', ip_address: '192.0.2.1',
  status: 'online', last_observed_at: null, latency_ms: null,
}
const unavailable: Device = {
  ...available, device_id: '20000000-aaaa', name: 'Caixa', ip_address: '192.0.2.2',
  status: 'unavailable',
}

test('mostra primeiro os equipamentos que precisam de atenção e combina filtros', () => {
  const devices = [available, unavailable]
  assert.deepEqual(filterDevices(devices, 'all', ''), [unavailable, available])
  assert.deepEqual(filterDevices(devices, 'unavailable', ' 192.0.2.2 '), [unavailable])
  assert.deepEqual(filterDevices(devices, 'online', 'caixa'), [])
})

test('trata dados desatualizados separadamente de uma falta de resposta', () => {
  assert.notEqual(states.unknown.label, states.unavailable.label)
  assert.match(states.unknown.action, /agente de monitoramento/)
  assert.equal(deviceLabel({ ...available, name: null }), '192.0.2.1')
  assert.equal(deviceLabel({ ...available, name: null, ip_address: null }), 'Dispositivo 10000000')
})
