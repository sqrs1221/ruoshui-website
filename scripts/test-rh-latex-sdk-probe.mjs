// CI-only direct SDK probe. Never add this to the public static distribution list.
import {build} from 'esbuild';
import {writeFile,mkdir,readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
const dest=resolve(process.argv[2]||'dist-rh-latex');
await mkdir(dest+'/static/latex',{recursive:true});
// Explicit test-only mode: reuse the exact formal fixtures, changing just the
// compiler's transport. With no profile, the original SDK build is untouched.
const profile=process.argv[3]?JSON.parse(await readFile(process.argv[3],'utf8')):null;
const plugins=[];
if(profile){
 if(Object.keys(profile).sort().join()!= 'pack,raw' ||
    ![profile.pack,profile.raw].every(x=>Number.isSafeInteger(x?.bytes)&&x.bytes>0&&
      /^[0-9a-f]{64}$/.test(x.sha256))) throw Error('Invalid packed SDK profile');
 const replaceOnce=(source,anchor,replacement)=>{
   if(source.split(anchor).length!==2)throw Error('Unexpected SDK probe source: '+anchor);
   return source.replace(anchor,()=>replacement);
 };
 plugins.push({name:'replayed-siglum-sdk-transport',setup(api){
  api.onLoad({filter:/test-rh-latex-sdk-probe-entry\.js$/},async({path})=>{
   let source=await readFile(path,'utf8');
   source=replaceOnce(source,"import {SiglumCompiler} from '@siglum/engine/compiler';",`import {SiglumCompiler as PinnedCompiler} from '@siglum/engine/compiler';
import {loadVerifiedCandidateWasm} from "/static/latex/rh-siglum-packed-wasm.mjs";
if(typeof PinnedCompiler.prototype._loadWasm!=='function')throw Error('Pinned SDK transport hook changed');
class SiglumCompiler extends PinnedCompiler {
 async _loadWasm(){ this.wasmModule=await loadVerifiedCandidateWasm(this.wasmUrl,${JSON.stringify(profile)}); }
}`);
   for(const [old,next] of [
    ["wasmUrl:latexRuntimeOrigin+'/wasm/busytex.wasm'","wasmUrl:new URL('/static/latex/icu-rebuilt.wasm.pack',document.baseURI).href"],
    ["workerUrl:'/static/latex/worker.js'","workerUrl:'/static/latex/worker-matching.js'"],
    ["jsUrl:'/static/latex/busytex.js'","jsUrl:'/static/latex/icu-rebuilt.js'"]
   ])source=replaceOnce(source,old,next);
   return {contents:source,loader:'js',resolveDir:resolve('scripts')};
  });
 }});
}
await build({plugins,external:profile?['/static/latex/rh-siglum-packed-wasm.mjs']:[],entryPoints:['scripts/test-rh-latex-sdk-probe-entry.js'],outfile:dest+'/static/latex/sdk-probe.js',bundle:true,format:'esm',platform:'browser',target:'es2022',alias:{'blake3-wasm/browser.js':'./src/components/tools/siglumHash.ts'},legalComments:'inline'});
await writeFile(dest+'/sdk-probe.html','<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>RHMath CI-only direct SDK probe</title><script type="module" src="/static/latex/sdk-probe.js"></script></html>');
