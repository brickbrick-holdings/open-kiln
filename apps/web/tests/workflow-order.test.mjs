import assert from 'node:assert/strict';
import test from 'node:test';
import {isLinearChain,moveLinearNode,topologicalNodes,withDefaultDataset} from '../src/workflowOrder.ts';
import {inferredPropertyType} from '../src/fieldTypes.ts';
const node=(id,inputs=[])=>({id,type:'filter',label:id,inputs,config:{column:'amount',operator:'gt',value:0}});
test('checklist order follows graph dependencies, independent of storage order',()=>{
 assert.deepEqual(topologicalNodes([node('output',['join']),node('source'),node('join',['source'])]).map(n=>n.id),['source','join','output']);
});
test('moving a checklist step changes the executable chain without mutating original nodes',()=>{
 const input=[node('a'),node('b',['a']),node('c',['b'])];
 const moved=moveLinearNode(input,1,1);
 assert.deepEqual(moved.map(n=>[n.id,n.inputs]),[['a',[]],['c',['a']],['b',['c']]]);
 assert.deepEqual(input.map(n=>n.inputs),[[],['a'],['b']]);
 assert.equal(isLinearChain(moved),true);
});
test('moving the first step reconnects source input and all downstream dependencies',()=>{
 assert.deepEqual(moveLinearNode([node('a'),node('b',['a']),node('c',['b'])],0,1).map(n=>[n.id,n.inputs]),[['b',[]],['a',['b']],['c',['a']]]);
});
test('branched graphs cannot be silently reordered as a linear checklist',()=>{
 const graph=[node('a'),node('b',['a']),node('c',['a']),node('d',['b','c'])];
 assert.equal(isLinearChain(graph),false);
 assert.throws(()=>moveLinearNode(graph,1,1),/branched workflow/);
});
test('engine semantic and analytical numeric types map to numeric properties',()=>{
 for(const type of ['number','DOUBLE','DECIMAL(18,2)','FLOAT','REAL'])assert.equal(inferredPropertyType(type),'number');
 for(const type of ['integer','BIGINT'])assert.equal(inferredPropertyType(type),'integer');
 assert.equal(inferredPropertyType('boolean'),'boolean');
 assert.equal(inferredPropertyType('timestamp'),'date');
 assert.equal(inferredPropertyType('VARCHAR'),'string');
});
test('a delayed first-dataset update cannot overwrite a saved workflow hydrated in the same render',()=>{
 const saved={id:'saved',name:'Invoice totals',dataset_id:'invoices',nodes:[node('total')]};
 const scheduledUpdates=[()=>saved,current=>withDefaultDataset(current,'clients')];
 const hydrated=scheduledUpdates.reduce((current,update)=>update(current),{name:'Untitled workflow',dataset_id:'',nodes:[]});
 assert.equal(hydrated.dataset_id,'invoices');
 assert.equal(hydrated.id,'saved');
 assert.equal(withDefaultDataset({name:'New',dataset_id:'',nodes:[]},'clients').dataset_id,'clients');
});
