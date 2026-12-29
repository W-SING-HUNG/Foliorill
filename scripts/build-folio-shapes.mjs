// Rebuild the locally served path interpolator without network dependencies at runtime.
import { build } from 'esbuild';
import { readFile, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
const root=resolve(dirname(fileURLToPath(import.meta.url)), '..');
const name='d3-interpolate-path', version='2.3.0';
const lock=JSON.parse(await readFile(resolve(root,'package-lock.json'),'utf8')).packages['node_modules/'+name];
const info=JSON.parse(await readFile(resolve(root,'node_modules',name,'package.json'),'utf8'));
if(info.version!==version||lock.version!==version||info.license!=='BSD-3-Clause'||!lock.integrity||!lock.resolved?.startsWith('https://registry.npmjs.org/'))throw Error('The installed path interpolator must match its license and locked release.');
const license=await readFile(resolve(root,'node_modules',name,'LICENSE'),'utf8');
const bundle=await build({absWorkingDir:root,stdin:{contents:"export { interpolatePath } from 'd3-interpolate-path'",resolveDir:root,sourcefile:'folio-shapes.mjs'},bundle:true,write:false,platform:'browser',format:'esm',target:'es2022',minify:true,metafile:true,banner:{js:'/*! d3-interpolate-path 2.3.0 — BSD-3-Clause\n'+license.trim()+'\n*/'}});
if(Object.entries(bundle.metafile.inputs).some(([input])=>input!=='folio-shapes.mjs'&&!input.startsWith('node_modules/d3-interpolate-path/')))throw Error('Unexpected path interpolation dependency.');
const bytes=Buffer.from(bundle.outputFiles[0].contents);
const dst=resolve(root,'web/vendor/'+name+'-'+version+'.js');
if(process.argv.includes('--check')){if(!bytes.equals(await readFile(dst)))throw Error('The path interpolation asset differs from the locked build.');}else await writeFile(dst,bytes);
console.log(name+' '+version+': '+bytes.length+' bytes, '+gzipSync(bytes).length+' gzip bytes including the original license.');
