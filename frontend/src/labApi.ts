import {request} from './contractApi'

export const methods=['rules','bilstm-crf','macbert-softmax','macbert-crf'] as const
export type Method=typeof methods[number]
export const names:Record<Method,string>={
 rules:'规则', 'bilstm-crf':'BiLSTM-CRF', 'macbert-softmax':'MacBERT + Softmax', 'macbert-crf':'MacBERT-CRF',
}

type EntityMetrics={entity_precision:number, entity_recall:number, entity_f1:number}
type Training={
 run_id:string, code_commit:string, seed:number, device:string, hardware:string, weights_sha256:string,
 best_epoch:number, config:Record<string,unknown>, parameters:number|null, peak_vram_bytes:number|null,
 epochs:{epoch:number, train_loss:number, entity_f1:number}[],
}
export type Experiment={
 run_id:string, code_commit:string, dataset_version:string, dataset_sha256:string, report_sha256:string, lock_sha256:string, split:string,
 environment:{device:string,cpu:string,gpu:string|null,threads:number}, selected_model:Method, clause_recall:number,
 entity_methods:Record<Method,{overall:EntityMetrics,by_category:Record<string,EntityMetrics>,inference:{mean_ms_per_document:number}}>,
 training:Partial<Record<Method,Training>>,
}
type SplitStats={documents:number,contract_types:Record<string,number>,entity_counts:Record<string,number>,clause_label_counts:Record<string,number>}
export type Dataset={
 version:string, manifest_sha256:string, seed:number, entity_labels:string[], splits:Record<string,SplitStats>,
 review:{program_validated_documents:number,human_reviewed_documents:number,model_reviewed_documents:number},
 origins:Record<string,number>,
 sources:Record<string,{publisher:string,split:string,method:string,version:string,url?:string,annotation_source:string,usage:string}>,
 samples:{id:string,split:string,source:string,text:string,bio:string[]}[],
}
export type Entity={label:string,start:number,end:number,text:string}
type Result={entities:Entity[],ms:number,provenance:{run_id:string,entity_run:string|null}}|{error:string}
export type ArenaResponse={text:string,methods:Record<Method,Result>}

function object(value:unknown):value is Record<string,unknown> {
 return typeof value==='object'&&value!==null
}

export const getExperiment=(signal:AbortSignal)=>request('/lab/experiment',
 (value):value is Experiment=>object(value)&&typeof value.run_id==='string'&&object(value.training)&&
  object(value.entity_methods)&&methods.every(method=>object((value.entity_methods as Record<string,unknown>)[method])),
 {signal})
export const getDataset=(signal:AbortSignal)=>request('/lab/dataset',
 (value):value is Dataset=>object(value)&&typeof value.version==='string'&&object(value.splits)&&Array.isArray(value.samples),
 {signal})
export const compareEntities=(text:string,signal:AbortSignal)=>request('/lab/arena',
 (value):value is ArenaResponse=>object(value)&&value.text===text&&object(value.methods)&&
  methods.every(method=>object((value.methods as Record<string,unknown>)[method])),
 {signal,method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})})
