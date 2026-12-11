
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
    base: '/leadpilot/',

    plugins: [react()],

    server: {
        host: '0.0.0.0',
        port: 5173,
        strictPort: true,

        allowedHosts: [
            'arguably-brunt-aptly.ngrok-free.dev',
        ],

        proxy: {
            '/leadpilot/api': {
                target: 'http://127.0.0.1:8001',
                changeOrigin: true,
                rewrite: (path) => path.replace(/^\/leadpilot/, ''),
            },
        },
    },
})
