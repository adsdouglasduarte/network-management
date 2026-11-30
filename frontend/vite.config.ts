import vue from '@vitejs/plugin-vue'
import { defineConfig, type ProxyOptions } from 'vite'

export default defineConfig(() => {
  const token = process.env.MONITOR_API_READ_TOKEN
  const monitorProxy: Record<string, ProxyOptions> = {
    '^/api/(devices|incidents)(\\?|$)': {
      target: 'http://127.0.0.1:8000',
      rewrite: (path) => path.replace(/^\/api\//, '/v1/'),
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
