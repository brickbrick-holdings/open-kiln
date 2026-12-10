import { parseApiError } from './apiError';
export { ApiError, asError } from './apiError';

export type Row = Record<string, any>;
export type Column = {name:string;type:string;nullable?:boolean;primary_key?:boolean};
export type Dataset = {id:string;name:string;row_count:number;schema:Column[];primary_key:string|null;revision_id:string;created_at:string;updated_at:string;schema_diff?:Row};
export type Workspace = {id:string;name:string;created_at:string};
export type Property = {name:string;source_column:string;type:string;required?:boolean};
export type ObjectType = {id:string;name:string;dataset_id:string;primary_key:string;properties:Property[];version:number};
export type Ontology = {object_types:ObjectType[];link_types:Row[];actions:Row[]};
export type WorkflowNode = {id:string;type:string;label:string;inputs:string[];config:Row;position?:{x:number;y:number};execution_mode?:'auto'|'draft_review'};
export type WorkflowTrigger = {type:'on_ingest';dataset_id:string} | {type:'cron';schedule:string;timezone?:string};
export type Workflow = {id?:string;name:string;dataset_id:string;nodes:WorkflowNode[];triggers?:WorkflowTrigger[];version?:number;updated_at?:string;roi?:{minutes_per_record:number;labor_hourly_usd:number}};
export type Step = {node_id:string;type:string;label:string;status:string;input_count:number;output_count:number;input:Row[];output:Row[];duration_ms:number;error?:string;traceback?:string;schema_diff?:Row;ai_calls?:Row[];ai_call_count?:number;cache_hit_count?:number;usage?:Row};
export type Run = {id:string;workflow_id:string;workflow_version:number;status:string;trigger_source?:'manual'|'on_ingest'|'cron'|'mcp';started_at:string;finished_at?:string;input_revision_id:string;steps:Step[];error?:string;replayed_from?:string;token_count?:number;cache_hit_count?:number;workflow_name?:string;created_at?:string};

let connection:{base_url:string;token:string;mcp_executable?:string} = {base_url:import.meta.env.VITE_API_URL??'',token:''};
export function setSessionToken(token:string) { connection.token=token; }
export function getMcpExecutable(){return connection.mcp_executable;}
export function sessionHasToken(){return Boolean(connection.token);}
export function getApiOrigin(){return connection.base_url;}
export function setSessionConnection(base_url:string,token:string){
 if(base_url){const url=new URL(base_url);if(!['http:','https:'].includes(url.protocol))throw new Error('Use an http or https engine origin.');}
 connection={base_url:base_url.replace(/\/$/,''),token};
}
export async function initializeConnection(){
  if ('__TAURI_INTERNALS__' in window || '__TAURI__' in window) {
    const {invoke}=await import('@tauri-apps/api/core');
    connection=await invoke('connection');
  }
}
async function request(path:string, options:RequestInit = {}):Promise<Response>{
  const headers = new Headers(options.headers);
  if(connection.token) headers.set('Authorization',`Bearer ${connection.token}`);
  if(options.body && !(options.body instanceof FormData)) headers.set('Content-Type','application/json');
  const response=await fetch(`${connection.base_url.replace(/\/$/,'')}/api/v1${path}`,{...options,headers});
  if(!response.ok){
    const payload: unknown = await response.json().catch(() => null);
    throw parseApiError(response.status, payload);
  }
  return response;
}
export const apiText=async(path:string)=>(await request(path)).text();
export async function api<T=Row>(path:string, options:RequestInit = {}):Promise<T>{
  const response=await request(path,options);
  if(response.status===204) return undefined as T;
  return response.json();
}
export const post=<T=Row>(path:string,body:unknown={})=>api<T>(path,{method:'POST',body:JSON.stringify(body)});
export const put=<T=Row>(path:string,body:unknown)=>api<T>(path,{method:'PUT',body:JSON.stringify(body)});
export const date=(value?:string)=>value?new Date(value).toLocaleString(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}):'Not yet';
export const valueText=(value:unknown)=>value===null?'null':value===undefined?'—':typeof value==='object'?JSON.stringify(value):String(value);
export const short=(value?:string)=>value?value.slice(0,12):'—';
