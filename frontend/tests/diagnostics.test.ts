import assert from 'node:assert/strict'
import test from 'node:test'
import { pingWarnings } from '../src/diagnostics.ts'

test('destaca perda parcial, latência alta e jitter nos limites do piloto', () => {
  assert.deepEqual(
    pingWarnings({ status: 'success', loss_percent: 5, average_ms: 100, jitter_ms: 30 }),
    ['Perda de pacotes', 'Latência média alta', 'Jitter alto'],
  )
  assert.deepEqual(pingWarnings({ status: 'success', loss_percent: 0, average_ms: 99, jitter_ms: 29 }), [])
})

test('distingue falta de resposta, execução indisponível e alvo fora do escopo', () => {
  assert.deepEqual(pingWarnings({ status: 'no_reply', loss_percent: 100 }), ['Nenhum pacote respondeu'])
  assert.deepEqual(pingWarnings({ status: 'error' }), ['O ping não pôde ser executado'])
  assert.deepEqual(pingWarnings({ status: 'outside_scope' }), ['Fora do escopo da sondagem'])
})
