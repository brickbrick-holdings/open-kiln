import {createContext,useContext,useEffect,useId,useMemo,useRef,useState} from 'react';
import type {ReactNode,FormEvent} from 'react';
import {ArrowDown,ArrowUp,ChevronRight,FileSearch,RefreshCw,X} from 'lucide-react';
import {flexRender,getCoreRowModel,getSortedRowModel,useReactTable} from '@tanstack/react-table';
import type {ColumnDef,SortingState} from '@tanstack/react-table';
import {api,short,valueText} from './api';
import type {Row,Workspace} from './api';

export type AppState={workspace:Workspace;version:number;busy:boolean;perform:<T>(work:()=>Promise<T>,success?:string)=>Promise<T|undefined>;navigate:(path:string)=>void;inspect:(row:Row,title?:string)=>void};
export const AppContext=createContext<AppState>(null!);
export const useApp=()=>useContext(AppContext);
export function useResource<T>(path:string|null){
 const {version}=useApp();
 const [state,setState]=useState<{data:T|null;error:string;loading:boolean}>({data:null,error:'',loading:!!path});
 const [retry,setRetry]=useState(0);
 useEffect(()=>{let live=true;if(!path){setState({data:null,error:'',loading:false});return;}
 setState({data:null,error:'',loading:true});api<T>(path).then(data=>{if(live)setState({data,error:'',loading:false});}).catch(e=>{if(live)setState({data:null,error:e.message,loading:false});});
 return()=>{live=false;};},[path,version,retry]);
 return {...state,reload:()=>setRetry(v=>v+1)};
}
export function Field({label,hint,children,wide=false}:{label:string;hint?:string;children:ReactNode;wide?:boolean}){
 const id=useId();return <label className={`field ${wide?'wide':''}`}><span>{label}</span>{children}{hint&&<small id={id}>{hint}</small>}</label>;
}
export function Form({children,onSubmit,className=''}:{children:ReactNode;onSubmit:()=>void;className?:string}){return <form className={className} onSubmit={(e:FormEvent)=>{e.preventDefault();onSubmit();}}>{children}</form>;}
export function Button({children,onClick,kind='',disabled=false,type='button',title}:{children:ReactNode;onClick?:()=>void;kind?:string;disabled?:boolean;type?:'button'|'submit';title?:string}){return <button className={`button ${kind}`} onClick={onClick} disabled={disabled} type={type} title={title}>{children}</button>;}
export function Empty({title,children,action}:{title:string;children?:ReactNode;action?:ReactNode}){return <div className="empty"><FileSearch size={24} strokeWidth={1.4}/><h3>{title}</h3>{children&&<p>{children}</p>}{action}</div>;}
export function ResourceState({loading,error,retry}:{loading:boolean;error?:string;retry?:()=>void}){if(error)return <div className="resource-error" role="alert"><strong>Could not load this data</strong><p>{error}</p>{retry&&<Button onClick={retry}><RefreshCw size={14}/> Retry</Button>}</div>;return loading?<div className="skeleton" role="status"><span>Loading workspace data…</span><i/><i/><i/></div>:null;}
export function Heading({title,children,meta}:{title:string;children?:ReactNode;meta?:ReactNode}){return <header className="page-heading"><div><h1>{title}</h1>{meta&&<div className="heading-meta">{meta}</div>}</div><div className="actions">{children}</div></header>;}
export function Section({title,children,actions,className=''}:{title:string;children:ReactNode;actions?:ReactNode;className?:string}){return <section className={`section ${className}`}><div className="section-head"><h2>{title}</h2>{actions}</div>{children}</section>;}
export function Tabs({items,value,onChange}:{items:string[];value:string;onChange:(v:string)=>void}){return <div className="tabs" role="tablist">{items.map(t=><button role="tab" aria-selected={value===t} key={t} onClick={()=>onChange(t)} className={t===value?'active':''}>{t}</button>)}</div>;}
export function Status({value}:{value:string}){return <span className={`status ${value==='failed'?'failed':value==='completed'?'completed':''}`}><i/>{value}</span>;}
export function Json({value,label='Inspect JSON'}:{value:unknown;label?:string}){return <details className="json-details"><summary>{label}</summary><pre>{JSON.stringify(value,null,2)}</pre></details>;}
export function DataTable({rows,onRow,label='Data preview'}:{rows:Row[];onRow?:(row:Row)=>void;label?:string}){
 const {inspect}=useApp();const [sorting,setSorting]=useState<SortingState>([]);
 const keys=useMemo(()=>Array.from(new Set(rows.flatMap(r=>Object.keys(r)))).filter(k=>k!=='_lineage'),[rows]);
 const columns=useMemo<ColumnDef<Row>[]>(()=>keys.map(key=>({id:key,accessorKey:key,header:key,cell:info=><span className={typeof info.getValue()==='number'?'numeric':''} title={valueText(info.getValue())}>{valueText(info.getValue())}</span>})),[keys]);
 const table=useReactTable({data:rows,columns,state:{sorting},onSortingChange:setSorting,getCoreRowModel:getCoreRowModel(),getSortedRowModel:getSortedRowModel()});
 if(!rows.length)return <Empty title="No matching rows">Change the filter or bring data into this workspace.</Empty>;
 return <div className="table-region" tabIndex={0} role="region" aria-label={label}><table><thead>{table.getHeaderGroups().map(group=><tr key={group.id}><th className="row-number">Row</th>{group.headers.map(header=><th key={header.id}><button className="sort-header" onClick={header.column.getToggleSortingHandler()}>{flexRender(header.column.columnDef.header,header.getContext())}{header.column.getIsSorted()==='asc'?<ArrowUp size={12}/>:header.column.getIsSorted()==='desc'?<ArrowDown size={12}/>:null}</button></th>)}<th>Inspect</th></tr>)}</thead><tbody>{table.getRowModel().rows.map((row,i)=><tr key={row.id}><td className="row-number">{i+1}</td>{row.getVisibleCells().map(cell=><td key={cell.id}>{flexRender(cell.column.columnDef.cell,cell.getContext())}</td>)}<td><button className="inspect-button" aria-label={`Inspect row ${i+1}`} onClick={()=>onRow?onRow(row.original):inspect(row.original)}><ChevronRight size={16}/></button></td></tr>)}</tbody></table></div>;
}
export function Inspector({row,title,onClose}:{row:Row;title:string;onClose:()=>void}){
 const close=useRef<HTMLButtonElement>(null);useEffect(()=>{close.current?.focus();const handler=(e:KeyboardEvent)=>{if(e.key==='Escape')onClose();};window.addEventListener('keydown',handler);return()=>window.removeEventListener('keydown',handler);},[onClose]);
 return <aside className="global-inspector" aria-label="Record inspector"><div className="section-head"><h2>{title}</h2><button className="icon-button" ref={close} aria-label="Close inspector" onClick={onClose}><X size={18}/></button></div><dl className="record-fields">{Object.entries(row).filter(([k])=>k!=='_lineage').map(([k,v])=><div key={k}><dt>{k}</dt><dd>{valueText(v)}</dd></div>)}</dl><Section title="Row lineage">{row._lineage?<pre>{JSON.stringify(row._lineage,null,2)}</pre>:<p className="muted">No provenance references were returned for this row.</p>}</Section></aside>;
}
export function Collection({title,items,selected,onSelect,empty,children}:{title:string;items:{id:string;name:string;detail?:ReactNode}[];selected:string;onSelect:(id:string)=>void;empty:string;children?:ReactNode}){return <aside className="collection"><div className="collection-heading"><h2>{title}</h2><span className="count">{items.length}</span></div>{children}<div className="collection-items">{items.map(item=><button key={item.id} onClick={()=>onSelect(item.id)} className={`collection-item ${item.id===selected?'selected':''}`}><strong>{item.name}</strong><span>{item.detail??short(item.id)}</span></button>)}{!items.length&&<p className="collection-empty">{empty}</p>}</div></aside>;}
export function KeyValueFields({values,onChange}:{values:Row;onChange:(v:Row)=>void}){
 return <div className="property-values">{Object.entries(values).map(([key,value])=><Field label={key} key={key}><input value={valueText(value)==='null'?'':valueText(value)} onChange={e=>onChange({...values,[key]:e.target.value})}/></Field>)}</div>;
}
export function parseValue(text:string){try{return JSON.parse(text);}catch{return text;}}
