import vue from '@vitejs/plugin-vue'
import { defineConfig, type ProxyOptions } from 'vite'

export default defineConfig(() => {
  const token = process.env.MONITOR_API_READ_TOKEN
  const site = process.env.MONITOR_DASHBOARD_PG_SITE
  if (site && !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(site)) {
    throw new Error('MONITOR_DASHBOARD_PG_SITE deve ser um UUID.')
  }
  const routePrefix = site ? `/v1/sites/${site}/` : '/v1/'
  const monitorProxy: Record<string, ProxyOptions> = {
    '^/api/(devices|incidents)(\\?|$)': {
      target: site ? 'http://127.0.0.1:8001' : 'http://127.0.0.1:8000',
      rewrite: (path) => path.replace(/^\/api\//, routePrefix),
      configure: (proxy) => {
        proxy.on('proxyReq', (request) => {
          request.removeHeader('authorization')
          if (token) request.setHeader('authorization', `Bearer ${token}`)
        })
      },
    },
  }

  return {
    plugins: [vue()],
    server: { host: '127.0.0.1', strictPort: true, cors: false, proxy: monitorProxy },
    preview: { host: '127.0.0.1', strictPort: true, cors: false, proxy: monitorProxy },
  }
})
