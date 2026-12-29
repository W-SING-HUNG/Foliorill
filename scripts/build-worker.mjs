import {build} from 'esbuild';
import {mkdir,readFile} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
execFileSync(process.execPath,['scripts/build-edge-assets.mjs'],{stdio:'inherit'});
await mkdir('dist',{recursive:true});
const license=await readFile('LICENSE','utf8');
await build({banner:{js:'/*!\n'+license+'\n*/'},entryPoints:['edge/index.mjs'],outfile:'dist/worker.mjs',bundle:true,format:'esm',platform:'browser',external:['node:*'],target:'es2022',minify:true,legalComments:'eof'});
