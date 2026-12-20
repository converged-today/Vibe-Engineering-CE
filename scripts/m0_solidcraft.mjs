// M0 §3.2 仅以本机 SolidCraft 0.64.0 编辑器生成和重开原生件。
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';

const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('@playwright/test');
const { values } = parseArgs({options: { editor: { type: 'string' }, out: { type: 'string' } }});
assert(values.editor && values.out, '需要 --editor 本地SolidCraft目录 --out 新目录');
const root = resolve(values.out);
const editor = resolve(values.editor);
const build = JSON.parse(readFileSync(join(editor, 'build.json')));
assert.equal(build.version, '0.64.0-4eaee762965508a4');
const sha = data => createHash('sha256').update(data).digest('hex');
const save = (name, data) => writeFileSync(join(root, name), data, { flag: 'wx' });
const read = name => readFileSync(join(root, name), 'utf8');
const started = Date.now();

function commands(){
  const list = [];
  const add = (command,params)=>list.push({command,params});
  add('parameters.add',{name:'ribThickness',expression:'4 mm',unit:'mm'});
  add('solid.cylinder',{radius:60,height:6,body_name:'Cover'});
  add('solid.box',{length:22,width:'ribThickness',height:6,center:[29,0,9],name:'Rib',operation:'join'});
  add('solid.pattern.circular',{features:['Rib'],axis:'Z',count:8,join:true});
  add('solid.move',{bodies:['Cover'],angle:'22.5 deg',origin:[0,0,0]});
  add('solid.cylinder',{base:[0,0,-1],height:8,radius:12,operation:'cut'});
  for(let i=0;i<8;i++) {
    const a = i*Math.PI/4;
    add('solid.cylinder',{base:[50*Math.sin(a),50*Math.cos(a),-1],height:8,radius:4,operation:'cut',name:'H0'+(i+1)});
  }
  return list;
}

// 每次重开均创建空白上下文，工程内容只来自刚读回的磁盘文件。
async function fresh(browser, name, title = name) {
  const p = await browser.newPage({locale:'zh-CN', offline:true, viewport:{width:1360,height:900}});
  await p.goto(pathToFileURL(join(root, 'editor.html')).href);
  await p.evaluate(async () => {
    window.api = await window.mountSolidCraft(document.querySelector('iframe'));
  });
  const blank = await p.evaluate(async () => (await window.api.request('document.export')).text);
  await p.evaluate(arg => window.api.request('document.import',arg), {
    name:title, text:name ? read(name+'.native.json') : blank,
  });
  return p;
}

async function measure(p, width) {
  const doc = await p.evaluate(() => window.api.inspect({measure:true, timeline:'summary'}));
  const param = doc.params.find(x=>x.name==='ribThickness');
  assert.equal(param.unit,'mm');
  assert.equal(param.value,width);
  assert.equal(param.error,null);
  assert.equal(doc.bodies.length,1);
  const body = doc.bodies[0];
  assert.equal(body.closed,true);
  assert.equal(body.kernel.shells,1);
  assert.equal(body.face_types.cylinder,10);
  const expected = 19968*Math.PI + 1056*width;
  assert(Math.abs(body.volume_mm3 - expected) < 1e-5, '体积不符');
  return {parameter:param, volume_mm3:body.volume_mm3, closed:body.closed, faces:body.faces,
    units:doc.units, feature_count:doc.timeline.length, bbox:body.bbox};
}

async function storeNative(p, name, width) {
  const before = await measure(p,width);
  const doc = await p.evaluate(() => window.api.request('document.export'));
  assert.equal(doc.format,'json');
  assert.equal(JSON.parse(doc.text).name,name);
  save(name+'.native.json',doc.text);
  assert.equal(read(name+'.native.json'),doc.text);
  await p.evaluate(revision => window.api.request('document.saved',{revision}), doc.revision);
  return {before, native_sha256:sha(doc.text)};
}

async function exchange(browser, name, width, original) {
  const p = await fresh(browser,name);
  const reopened = await measure(p,width);
  assert.deepEqual(reopened,original.before);
  await p.locator('iframe').screenshot({path:join(root,name+'.png')});
  // STEP 保存在页内卷。仅在一次性重开副本中添加非链接导入特征以读取原文。
  const {meta, digest, text} = await p.evaluate(async path => {
    const meta = await window.api.execute('file.export_step',{path});
    const rec = await window.api.execute('file.insert_step',{path:meta.path, reader:'solidcraft',link:false});
    const doc = await window.api.request('document.export');
    return {meta,digest:rec.content_sha256,text:JSON.parse(doc.text).features.at(-1).step};
  }, name+'.step');
  await p.close();
  assert(!meta.warnings?.length && !meta.skipped?.length);
  assert.equal(meta.bytes,Buffer.byteLength(text));
  assert.equal(digest,sha(text));
  assert(text.startsWith('ISO-10303-21;') && text.trimEnd().endsWith('END-ISO-10303-21;'));
  save(name+'.step',text);
  assert.equal(sha(read(name+'.step')),digest);
  assert.equal(sha(read(name+'.native.json')),original.native_sha256);
  console.log(name,width,'mm',reopened.volume_mm3,'mm³',meta.bytes,'bytes',digest);
  return {...original,reopened,step_sha256:digest,step_bytes:meta.bytes};
}

const source = join(editor,'embed.js');
const sourceUrl = pathToFileURL(source).href;
mkdirSync(root);
save('editor.html','<!doctype html><meta charset="utf-8"><script src="'+sourceUrl+
  '"></script><iframe style="width:1320px;height:860px;border:none"></iframe>');
const browser = await chromium.launch({args:['--enable-unsafe-swiftshader']});
try {
  const first = await fresh(browser,null,'R04');
  const result = await first.evaluate(commands=>window.api.request('engine.batch',{commands,rollback:true}),commands());
  assert.equal(result.undone,0);
  const base = await storeNative(first,'R04',4);
  await first.close();
  const draft = await fresh(browser,'R04','R05');
  assert.deepEqual(await measure(draft,4),base.before);
  await draft.evaluate(()=>window.api.execute('parameters.change',{name:'ribThickness',expression:'5 mm',unit:'mm'}));
  const next = await storeNative(draft,'R05',5);
  await draft.close();
  const R04 = await exchange(browser,'R04',4,base);
  const R05 = await exchange(browser,'R05',5,next);
  assert.notEqual(R04.native_sha256,R05.native_sha256);
  assert.notEqual(R04.step_sha256,R05.step_sha256);
  save('native.json',JSON.stringify({
    build:build.version, embed_sha256:sha(readFileSync(source)), chromium:browser.version(),
    generator_sha256:sha(readFileSync(new URL(import.meta.url))), completed_utc:new Date().toISOString(),
    elapsed_seconds:(Date.now()-started)/1000, revisions:{R04,R05}
  },null,2)+'\n');
} finally {
  await browser.close();
}
