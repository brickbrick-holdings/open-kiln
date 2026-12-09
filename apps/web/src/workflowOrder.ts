import type {Workflow,WorkflowNode} from './api';

/** A delayed dataset response may fill only a still-empty draft. */
export function withDefaultDataset(workflow:Workflow,datasetId:string):Workflow{
 return workflow.id||workflow.dataset_id?workflow:{...workflow,dataset_id:datasetId};
}

/** Stable execution order for a DAG. Invalid references/cycles remain inspectable
 * at the end; the engine owns authoritative validation before execution. */
export function topologicalNodes(nodes:WorkflowNode[]):WorkflowNode[]{
 const ordered:WorkflowNode[]=[];const remaining=[...nodes];const visited=new Set<string>();const ids=new Set(nodes.map(n=>n.id));
 while(remaining.length){
  const index=remaining.findIndex(n=>n.inputs.every(id=>!ids.has(id)||visited.has(id)));
  if(index<0)return [...ordered,...remaining];
  const [node]=remaining.splice(index,1);ordered.push(node);visited.add(node.id);
 }
 return ordered;
}
export function isLinearChain(nodes:WorkflowNode[]):boolean{
 const ordered=topologicalNodes(nodes);
 return ordered.every((node,index)=>index===0?node.inputs.length===0:node.inputs.length===1&&node.inputs[0]===ordered[index-1].id);
}
/** Reorder a simple checklist and reconnect its entire source-to-output chain. */
export function moveLinearNode(nodes:WorkflowNode[],index:number,delta:-1|1):WorkflowNode[]{
 if(!isLinearChain(nodes))throw new Error('Reorder is available only for a single linear chain. Edit dependencies in the graph for a branched workflow.');
 const ordered=topologicalNodes(nodes);const target=index+delta;
 if(index<0||index>=ordered.length||target<0||target>=ordered.length)return ordered;
 [ordered[index],ordered[target]]=[ordered[target],ordered[index]];
 return ordered.map((node,i)=>({...node,inputs:i?[ordered[i-1].id]:[]}));
}
