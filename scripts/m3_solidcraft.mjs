// M3 仅从已核验的公开 R04 原生件派生草稿。这里不发布修订，也不改变分析引用。
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, readdirSync, realpathSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';

const started = Date.now();
const sha = data => createHash('sha256').update(data).digest('hex');
const generator = sha(readFileSync(new URL(import.meta.url)));
const ce = fileURLToPath(new URL('../', import.meta.url));
const publicPair = {
  R04: {
    native: '78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429',
    step: 'fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9',
  },
  R05: {
    native: 'd8b890cf430ec0296f7e1c5a4450580d92e2ef5629485fce84b1e23126428340',
    step: '14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804',
  },
};

function options() {
  const required = ['editor', 'source', 'rib-mm', 'out'];
  const { values, tokens } = parseArgs({
    options: Object.fromEntries(required.map(key => [key, { type: 'string' }])),
    tokens: true,
  });
  assert(required.every(key => values[key]) && tokens.length === required.length,
    '需要各指定一次 --editor 本地SolidCraft目录 --source R04.native.json --rib-mm 5 --out 新目录');
  assert.equal(values['rib-mm'], '5', '只支持公开端盖 4 → 5 mm');
  const source = realpathSync(values.source);
  const output = resolve(values.out);
  const root = join(realpathSync(dirname(output)), basename(output));
  for (const dir of ['workspace', 'frontend/dist']) {
    const path = resolve(ce, dir);
    const reserved = existsSync(path) ? realpathSync(path) : path;
    for (const file of [source, root]) {
      const rel = relative(reserved, file);
      assert(isAbsolute(rel) || rel.startsWith('..' + sep) || rel === '..',
        '请在默认工作区和 frontend/dist 之外操作');
    }
  }
  assert(!root.split(sep).some(part => /^M0-\d{8}-R/i.test(part)), '禁止写入 M0 历史包');
  assert(!existsSync(root), '输出目录已存在，请另选新目录');
  return { source, root, editor: realpathSync(values.editor), width: Number(values['rib-mm']) };
}

function editorBuild(editor) {
  const build = JSON.parse(readFileSync(join(editor, 'build.json'), 'utf8'));
  assert.equal(build.version, '0.64.0-4eaee762965508a4', 'SolidCraft 构建版本不符');
  const embed = join(editor, 'embed.js');
  const embed_sha256 = sha(readFileSync(embed));
  assert.equal(embed_sha256, '83983306c9097282a29b3518b31b82544efe91d9e3f8a4f445a8c154dda50ec6',
    '本地 SolidCraft 装载脚本不符');
  const data = join(editor, 'data');
  const chunks = createHash('sha256');
  for (const name of readdirSync(data).filter(file => file.endsWith('.js')).sort()) {
    chunks.update(name).update(readFileSync(join(data, name)));
  }
  const data_sha256 = chunks.digest('hex');
  assert.equal(data_sha256, '99fe9b8a560d52ab28686b55fc3cd530a1f9e072903d98d8306d34c45a2379c0',
    '本地 SolidCraft 模块缺失或已变动');
  return { build: build.version, embed_sha256, data_sha256 };
}

// 每次重开都创建独立离线上下文。先核验文件，再交给编辑器。
async function openNative(browser, root, file, revision, title = revision) {
  const bytes = readFileSync(file);
  assert.equal(sha(bytes), publicPair[revision].native, revision + ' 原生件摘要不符');
  const page = await browser.newPage({
    locale: 'zh-CN', offline: true, viewport: { width: 1360, height: 900 },
  });
  await page.goto(pathToFileURL(join(root, 'editor.html')).href);
  await page.evaluate(async doc => {
    window.api = await window.mountSolidCraft(document.querySelector('iframe'));
    await window.api.request('document.import', doc);
  }, { name: title, text: bytes.toString('utf8') });
  return page;
}

async function inspect(page, width) {
  const doc = await page.evaluate(() => window.api.inspect({ measure: true, timeline: 'summary' }));
  const parameter = doc.params.find(p => p.name === 'ribThickness');
  assert.equal(doc.units, 'mm');
  assert.equal(parameter.unit, 'mm');
  assert.equal(parameter.expression, width + ' mm');
  assert.equal(parameter.value, width);
  assert.equal(parameter.error, null);
  assert.equal(doc.timeline.length, 13);
  assert.equal(doc.bodies.length, 1);
  const { closed, kernel, face_types, faces, volume_mm3, bbox } = doc.bodies[0];
  assert.equal(closed, true);
  assert.equal(kernel.shells, 1);
  assert.equal(faces, 52);
  assert.equal(face_types.cylinder, 10);
  assert(Math.abs(volume_mm3 - (19968 * Math.PI + 1056 * width)) < 1e-5, '重建体积不符');
  return { parameter, volume_mm3, closed, faces, units: doc.units, feature_count: doc.timeline.length, bbox };
}

async function saveNative(page, root, name, width) {
  const before = await inspect(page, width);
  const doc = await page.evaluate(() => window.api.request('document.export'));
  assert.equal(doc.format, 'json');
  assert.equal(JSON.parse(doc.text).name, name);
  const native_sha256 = sha(doc.text);
  assert.equal(native_sha256, publicPair[name].native, name + ' 导出件不符合公开模板');
  writeFileSync(join(root, name + '.native.json'), doc.text, { flag: 'wx' });
  await page.evaluate(revision => window.api.request('document.saved', { revision }), doc.revision);
  await page.close();
  return { before, native_sha256 };
}

async function exchange(browser, root, name, width, saved) {
  const file = join(root, name + '.native.json');
  const page = await openNative(browser, root, file, name);
  const reopened = await inspect(page, width);
  assert.deepEqual(reopened, saved.before, name + ' 重开前后不一致');
  const png = await page.locator('iframe').screenshot();
  writeFileSync(join(root, name + '.png'), png, { flag: 'wx' });
  // 仅在这次重开副本中非链接导入页内卷的 STEP，取回原文字节，不保存导入特征。
  const { meta, digest, text } = await page.evaluate(async path => {
    const meta = await window.api.execute('file.export_step', { path });
    const rec = await window.api.execute('file.insert_step', {
      path: meta.path, reader: 'solidcraft', link: false,
    });
    const doc = await window.api.request('document.export');
    return { meta, digest: rec.content_sha256, text: JSON.parse(doc.text).features.at(-1).step };
  }, name + '.step');
  await page.close();
  assert(!meta.warnings?.length && !meta.skipped?.length, 'STEP 导出存在警告或跳过项');
  assert.equal(meta.bytes, Buffer.byteLength(text));
  assert.equal(digest, sha(text));
  assert.equal(digest, publicPair[name].step, name + ' STEP 不符合公开模板');
  writeFileSync(join(root, name + '.step'), text, { flag: 'wx' });
  console.log(name, width, 'mm', reopened.volume_mm3, 'mm³', meta.bytes, 'bytes', digest);
  return { ...saved, reopened, step_sha256: digest, step_bytes: meta.bytes, png_sha256: sha(png) };
}

async function main() {
  const { source, root, editor, width } = options();
  const source_native_sha256 = sha(readFileSync(source));
  assert.equal(source_native_sha256, publicPair.R04.native, '来源不是固定公开 R04 原生件');
  const build = editorBuild(editor);
  const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('@playwright/test');
  mkdirSync(root);
  const url = pathToFileURL(join(editor, 'embed.js')).href;
  writeFileSync(join(root, 'editor.html'), '<!doctype html><meta charset="utf-8"><script src="' + url +
    '"></script><iframe style="width:1320px;height:860px;border:none"></iframe>', { flag: 'wx' });
  const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader'] });
  try {
    const original = await openNative(browser, root, source, 'R04');
    const base = await saveNative(original, root, 'R04', 4);
    const draft = await openNative(browser, root, join(root, 'R04.native.json'), 'R04', 'R05');
    assert.deepEqual(await inspect(draft, 4), base.before);
    const params = { name: 'ribThickness', expression: width + ' mm', unit: 'mm' };
    await draft.evaluate(params => window.api.execute('parameters.change', params), params);
    const next = await saveNative(draft, root, 'R05', width);
    const R04 = await exchange(browser, root, 'R04', 4, base);
    const R05 = await exchange(browser, root, 'R05', width, next);
    for (const [name, record] of Object.entries({ R04, R05 })) {
      for (const [ext, key] of [['native.json', 'native_sha256'], ['step', 'step_sha256'], ['png', 'png_sha256']]) {
        assert.equal(sha(readFileSync(join(root, name + '.' + ext))), record[key], name + ' 落盘文件已变动');
      }
    }
    assert.equal(sha(readFileSync(source)), source_native_sha256, '编辑期间 R04 来源已变动');
    assert.equal(sha(readFileSync(new URL(import.meta.url))), generator, '生成程序已变动');
    const report = {
      ...build, chromium: browser.version(), generator_sha256: generator,
      completed_utc: new Date().toISOString(), elapsed_seconds: (Date.now() - started) / 1000,
      edit: { source_native_sha256, command: 'parameters.change', params },
      revisions: { R04, R05 },
    };
    writeFileSync(join(root, 'native.json'), JSON.stringify(report, null, 2) + '\n', { flag: 'wx' });
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error('SolidCraft 草稿生成失败，' + error.message);
  process.exitCode = 1;
});
