// Credentials-free rehearsal of the actual built Pages routes, not a deploy.
import {spawn} from 'node:child_process';
import {readFile, readdir, mkdtemp, rm} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {verifyLatexDist,verifyPagesHeaderBudget,MAX_ASSET} from './verify-rh-latex-dist.mjs';
import {ORIGIN,RELEASE_ASSETS,verifyAsset} from './ruoshui-release-readback.mjs';

if(process.argv.length!==4)throw Error('Expected staged site and pinned Wrangler executable');
const root=resolve(process.argv[2]), wrangler=resolve(process.argv[3]);
const extra=[
 '/static/latex/workbench.js','/static/latex/session.js','/static/latex/worker-matching.js',
 '/static/latex/icu-rebuilt.js','/static/latex/rh-siglum-packed-wasm.mjs',
 '/static/latex/icu-rebuilt.wasm.pack','/static/latex/icudt78l.dat',
 '/static/latex/icu-matching/pdflatex.fmt','/static/latex/icu-matching/xelatex.fmt'
];
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
const claim='non-deploying localhost Pages rehearsal';
const assert=(ok,message)=>{if(!ok)throw Error(message)};
const staticProof=await verifyLatexDist(root);
const sandbox=await mkdtemp(join(tmpdir(),'rh-pages-readback-'));
let child;
let logs='';
async function port(){
 const srv=createServer();
 await new Promise((ok,bad)=>{srv.once('error',bad);srv.listen(0,'127.0.0.1',ok)});
 const {port:value}=srv.address();
 await new Promise((ok,bad)=>srv.close(error=>error?bad(error):ok()));
 return value;
}
const credentialsFreeEnv=Object.fromEntries(Object.entries(process.env).filter(([key])=>!(/^CLOUDFLARE_|^CF_|^WRANGLER_/.test(key))));
credentialsFreeEnv.WRANGLER_SEND_METRICS='false';
credentialsFreeEnv.HOME=sandbox;
credentialsFreeEnv.XDG_CONFIG_HOME=sandbox;
try{
 const number=await port(),local='http://127.0.0.1:'+number;
 const cloudConfig=JSON.parse(await readFile('cloudflare-rh/wrangler.jsonc','utf8'));
 assert(/^20\d{2}-\d{2}-\d{2}$/.test(cloudConfig.compatibility_date),'Invalid Pages compatibility date');
 child=spawn(wrangler,['pages','dev',root,'--ip','127.0.0.1','--port',String(number),
                       '--compatibility-date',cloudConfig.compatibility_date,'--persist-to',join(sandbox,'persist')],
             {cwd:sandbox,env:credentialsFreeEnv,detached:true,stdio:['ignore','pipe','pipe']});
 let startupError;
 child.once('error',error=>{startupError=error});
 for(const stream of [child.stdout,child.stderr])stream.on('data',part=>{logs=(logs+part).slice(-4500)});
 let ready=false;
 for(let trial=0;trial<120;trial++){
  if(startupError||child.exitCode!==null)throw Error('Pages emulator exited before ready: '+(startupError?.message||''));
  try{
   const response=await fetch(local+'/',{redirect:'manual',signal:AbortSignal.timeout(2000)});
   ready=response.status===200;await response.body?.cancel();
   if(ready)break;
  }catch{/* wait for the actual Pages server */}
  await sleep(250);
 }
 assert(ready,'Pages emulator did not serve the actual home page');
 // Use production's exact redirect/MIME/nosniff/byte checks with a transport
 // pinned solely to this actual loopback server. Never follows a redirect.
 async function transport(input,options){
  const upstream=new URL(input);
  assert(upstream.origin===ORIGIN&&!upstream.search&&!upstream.hash,'Unexpected release verifier request');
  const request=local+upstream.pathname;
  const actual=await fetch(request,{...options,redirect:'manual'});
  const headers=new Headers(actual.headers);
  if(actual.url!==request||actual.redirected)throw Error('Pages emulator response identity mismatch');
  if(headers.has('location')){
   const next=new URL(headers.get('location'),request);
   assert(next.origin===local,'Pages emulator returned an off-origin redirect');
   headers.set('location',ORIGIN+next.pathname+next.search+next.hash);
  }
  return new Response(actual.body,{status:actual.status,headers});
 }
 for(const file of RELEASE_ASSETS)await verifyAsset(file,await readFile(join(root,file)),transport);
 const ruleCount=verifyPagesHeaderBudget(await readFile(join(root,'_headers'),'utf8'));
 async function head(route){
  const response=await fetch(local+route,{method:'HEAD',redirect:'manual',signal:AbortSignal.timeout(10000)});
  assert(response.status===200&&!response.redirected,route+' did not serve its canonical entry');
  return response.headers;
 }
 const latexCsp=(await head('/latex')).get('content-security-policy');
 assert(latexCsp?.includes("'wasm-unsafe-eval'")&&latexCsp.includes("frame-ancestors 'none'"),
        'Canonical LaTeX route lost its CSP');
 const workerCsp=(await head('/static/latex/worker-matching.js')).get('content-security-policy');
 assert(workerCsp&&workerCsp===(await head('/static/latex/worker.js')).get('content-security-policy'),
        'Matched XeTeX worker does not use the ordinary worker CSP');
 for(const route of ['/personal-workspace','/short-link-challenge','/toolbox/media']){
  const headers=await head(route);
  assert(headers.get('cache-control')?.includes('no-store')&&headers.get('x-robots-tag')?.includes('noindex'),
         route+' lost its privacy headers');
 }
 assert((await head('/public-catalog')).has('content-security-policy'),'Public catalog lost CSP');
 assert((await head('/sculta/vendor/sculta.wasm')).get('content-type')==='application/wasm','Sculta MIME drift');
 const modules=(await readdir(root)).filter(name=>/^gameanything[^/]*\.mjs$/.test(name));
 assert(modules.length>30,'Expected the full GameAnything module tree');
 for(const name of modules)assert((await head('/'+name)).get('cache-control')?.includes('no-cache'),name+' lost its cache policy');

 const actual=[];
 for(const route of extra){
  const source=await readFile(join(root,route.slice(1)));
  const response=await fetch(local+route,{redirect:'manual',headers:{'Accept-Encoding':'identity'},signal:AbortSignal.timeout(10000)});
  const mime=response.headers.get('content-type')?.split(';')[0];
  assert(response.ok&&!response.redirected&&response.url===local+route&&!response.headers.has('content-range'),route+' did not return an exact asset status');
  assert(response.headers.get('x-content-type-options')==='nosniff',route+' lost nosniff');
  assert(!response.headers.has('content-encoding')||response.headers.get('content-encoding')==='identity',route+' has unexpected HTTP encoding');
  if(/\.m?js$/.test(route))assert(/^(text|application)\/(java|ecma)script$/.test(mime||''),route+' has incorrect JS MIME: '+mime);
  if(route.endsWith('.wasm.pack'))assert(mime==='application/octet-stream',route+' has incorrect packed-WASM MIME: '+mime);
  const bytes=Buffer.from(await response.arrayBuffer());
  assert(bytes.length>0&&bytes.length<=MAX_ASSET&&source.equals(bytes),route+' differs from staged bytes');
  actual.push({route,bytes:bytes.length,sha256:hash(bytes),mime});
 }
 for(const route of ['/static/latex/icu-rebuilt.wasm','/static/latex/busytex.wasm']){
  const response=await fetch(local+route,{redirect:'manual',signal:AbortSignal.timeout(10000)});
  await response.body?.cancel();
  // Pages without 404.html can answer missing .wasm with its HTML fallback.
  const mime=response.headers.get('content-type')||'';
  assert(response.status===404||(response.status===200&&mime.startsWith('text/html')),route+' unexpectedly returned a binary or redirect');
 }
 console.log(JSON.stringify({scope:claim,releaseReady:false,staticProof,productionReadbackChecks:RELEASE_ASSETS.length,headerRules:ruleCount,gameModulePolicies:modules.length,packedAssets:actual}));
}catch(error){
 console.error(logs);
 throw error;
}finally{
 if(child?.pid&&child.exitCode===null){
  try{process.kill(-child.pid,'SIGTERM')}catch(error){if(error.code!=='ESRCH')throw error}
 }
 await rm(sandbox,{recursive:true,force:true,maxRetries:4});
}
