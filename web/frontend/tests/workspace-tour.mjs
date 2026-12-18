import assert from 'node:assert/strict'
import {tourSteps,placeTourCard} from '../src/workspace-tour.js'
const empty=tourSteps(false),existing=tourSteps(true)
assert.equal(empty.length,4);assert.equal(existing.length,9)
assert.ok(existing.filter(s=>s.project).every(s=>s.target.startsWith('section-')))
assert.ok(!empty.some(s=>s.project))
for(const viewport of [{width:1280,height:800},{width:360,height:640},{width:320,height:260}]){
 const target={left:10,top:50,right:50,bottom:90,width:40,height:40}
 const p=placeTourCard(target,{width:340,height:230},viewport)
 assert.ok(p.x>=0 && p.y>=0 && p.x+p.width<=viewport.width)
 assert.ok(p.y+Math.min(230,viewport.height-24)<=viewport.height)
}
assert.equal(placeTourCard({left:20,top:20,right:60,bottom:60,width:40,height:40},{width:340,height:230},{width:1280,height:800}).side,'left')
console.log('Workspace tour steps and card placement handle new and existing projects')
