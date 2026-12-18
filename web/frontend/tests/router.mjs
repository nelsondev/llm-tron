import assert from 'node:assert/strict'
import { createMemoryHistory } from 'vue-router'
import { createAppRouter } from '../src/router.js'
const router = createAppRouter(createMemoryHistory())
assert.equal(router.resolve('/').name, 'dashboard')
assert.equal(router.resolve('/projects').name, 'projects')
assert.equal(router.resolve('/collections/2').name, 'project-group')
assert.equal(router.resolve('/models').name, 'models')
assert.equal(router.resolve('/settings').name, 'app-settings')
assert.equal(router.resolve('/projects/12').name, 'project')
const section = router.resolve('/projects/12/runs')
assert.equal(section.name, 'project-section')
assert.equal(section.params.id, '12')
assert.equal(section.params.tab, 'runs')
assert.equal(router.resolve('/projects/12/validator').params.tab, 'validator')
await router.push('/projects/12/validators')
assert.equal(router.currentRoute.value.fullPath, '/projects/12/validator')
assert.equal(router.resolve('/projects/nope/runs').name, 'not-found')
console.log('Workspace routes resolve correctly')
