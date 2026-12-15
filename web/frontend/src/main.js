import { createApp } from 'vue'
import App from './App.vue'
import { createAppRouter } from './router'
import './style.css'

// Preserve links saved before the move from hash routes.
if (location.hash.startsWith('#/')) history.replaceState(null, '', location.hash.slice(1))
createApp(App).use(createAppRouter()).mount('#app')
