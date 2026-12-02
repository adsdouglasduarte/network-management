import { readFileSync } from 'node:fs'
import vue from '@vitejs/plugin-vue'
import { defineConfig, type ProxyOptions } from 'vite'

export default defineConfig(() => {
  const token = process.env.MONITOR_API_READ_TOKEN
  const tokenFile = process.env.MONITOR_API_READ_TOKEN_FILE
  const fs = { deny: ['.env', '.env.*', '*.{crt,pem}', '**/.git/**', '**/.env.pilot/**'] }

  function readToken() {
    if (!tokenFile) return token
    try {
      return readFileSync(tokenFile, 'utf8').trim()
    } catch {
      return undefined
    }
  }
  const site = process.env.MONITOR_DASHBOARD_PG_SITE
  if (site && !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(site)) {
    throw new Error('MONITOR_DASHBOARD_PG_SITE deve ser um UUID.')
  }
  const pgPort = Number(process.env.MONITOR_DASHBOARD_PG_PORT || 8001)
  if (!Number.isInteger(pgPort) || pgPort < 1 || pgPort > 65535) {
    throw new Error('MONITOR_DASHBOARD_PG_PORT deve estar entre 1 e 65535.')
  }
  const inventoryWrite = site && process.env.VITE_MONITOR_INVENTORY_WRITE === '1'
  const devicesRoute = '^/api/devices/[0-9a-fA-F-]{36}(/monitoring)?$'
  const routePrefix = site ? `/v1/sites/${site}/` : '/v1/'
  const dashboardProxy: ProxyOptions = {
    target: site ? `http://127.0.0.1:${pgPort}` : 'http://127.0.0.1:8000',
    rewrite: (path) => path.replace(/^\/api\//, routePrefix),
    configure: (proxy) => {
      proxy.on('proxyReq', (request) => {
        request.removeHeader('authorization')
        const credential = readToken()
        if (credential) request.setHeader('authorization', `Bearer ${credential}`)
      })
    },
  }

  const monitorProxy: Record<string, ProxyOptions> = {
    '^/api/(devices|incidents)(\\?|$)': dashboardProxy,
  }
  if (site && process.env.VITE_MONITOR_DIAGNOSTICS === '1') monitorProxy['^/api/diagnostics(/(url|internet|ports|external-ports))?$'] = dashboardProxy
  if (inventoryWrite) monitorProxy[devicesRoute] = dashboardProxy
  if (site && process.env.VITE_MONITOR_PROFILE === "1") monitorProxy["^/api/profile$"] = dashboardProxy

  return {
    plugins: [vue()],
    server: { host: '127.0.0.1', strictPort: true, cors: false, fs, proxy: monitorProxy },
    preview: { host: '127.0.0.1', strictPort: true, cors: false, proxy: monitorProxy },
  }
})
