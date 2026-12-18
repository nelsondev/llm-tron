import { createRouter, createWebHistory } from 'vue-router'

export const routes = [
  { path: '/', name: 'dashboard' },
  { path: '/dashboard', redirect: '/' },
  { path: '/projects', name: 'projects' },
  { path: '/collections/:groupId(\\d+)', name: 'project-group' },
  { path: '/models', name: 'models' },
  { path: '/settings', name: 'app-settings' },
  { path: '/projects/:id(\\d+)', name: 'project' },
  { path: '/projects/:id(\\d+)/validators', redirect: to => `/projects/${to.params.id}/validator` },
  { path: '/projects/:id(\\d+)/:tab', name: 'project-section' },
  { path: '/:pathMatch(.*)*', name: 'not-found' },
]
export function createAppRouter(history = createWebHistory()) {
  return createRouter({ history, routes, scrollBehavior: () => ({ top: 0 }) })
}
