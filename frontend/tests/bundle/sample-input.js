// AC-074. Only a verified omission in the source-only distribution is optional.
import {createHash} from 'node:crypto'
import {existsSync,readFileSync} from 'node:fs'

const root=new URL('../../../',import.meta.url)
const registry='scripts/release-samples.json'
const digest='4b2d318bb94a178208a53a94db9abeec51525226145beeb2d523957758c0c903'
const exists=name=>existsSync(new URL(name,root))

export function sampleOptions(name){
 const key='examples/personal-v1/'+name
 if(exists(key)||exists('.git')||!exists('SOURCE-MANIFEST.json'))return {}
 const raw=readFileSync(new URL(registry,root))
 if(createHash('sha256').update(raw).digest('hex')!==digest)throw Error('公开包样件登记摘要不符')
 const {samples,assets}=JSON.parse(raw)
 const {schema,files,omitted_from:omitted,removed_samples:count}=JSON.parse(readFileSync(new URL('SOURCE-MANIFEST.json',root)))
 const released=new Map(files.map(r=>[r.file,r.sha256]))
 if(schema!==1||released.get(registry)!==digest||count!==samples.length||
    Object.keys(omitted).length!==samples.length+assets.length||assets.some(r=>!Object.hasOwn(omitted,r.file))||
    samples.some(r=>omitted[r.file]!==r.sha256||released.has(r.file)||exists(r.file))){
  throw Error('公开包剔除清单与原件范围不符')
 }
 return samples.some(r=>r.file===key)?{skip:'公开源码包不附待核权原件 '+key}:{}
}
