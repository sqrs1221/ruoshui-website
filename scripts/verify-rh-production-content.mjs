// Verify the static research and launch metadata shared by deploy and rehearsal.
// This file is deliberately unable to query production or authorize deployment.
import {readFile, lstat} from 'node:fs/promises';
import {join, resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const shaPattern=/^[a-f0-9]{40}$/;
const maxJson=25*1024*1024;

export function checkContent({manifest,declarations,theses,unsolved,release}, revision){
 if(typeof revision!=='string'||!shaPattern.test(revision)||release?.revision!==revision||release.homepage!=='ruoshui-toolbox'
    ||release.openMathSchema!=='0009'||release.rhCollection!=='retired')throw Error('Unexpected build revision or launch metadata');
 if(manifest?.complete!==true||!Array.isArray(manifest.files)||manifest.files.length!==2168
    ||manifest.expectedFiles!==2168)throw Error('Full formal source snapshot not bundled');
 if(declarations?.complete!==true||declarations.sourceFiles!==2168||!Array.isArray(declarations.rows)
    ||!Number.isSafeInteger(declarations.counts?.researchOpen)||declarations.counts.researchOpen<1000
    ||declarations.counts.total!==declarations.rows.length)throw Error('Declaration inventory incomplete');
 if(!Array.isArray(theses?.entries)||theses.entries.length!==5035)throw Error('Thesis index incomplete');
 if(unsolved?.published!==17614||unsolved.archived!==1417||!Array.isArray(unsolved.rows)
    ||!Array.isArray(unsolved.aliases)||unsolved.rows.length+unsolved.aliases.length!==17614)throw Error('UnsolvedMath metadata incomplete');
 return {revision,formal:manifest.files.length,declarations:declarations.rows.length,theses:theses.entries.length,unsolved:unsolved.published};
}

export async function verifyProductionContent(root, revision){
 const names={manifest:'open-math-formal-manifest.json',declarations:'open-math-formal-declarations.json',
              theses:'open-math-thesis-index.json',unsolved:'open-math-unsolved-index.json',release:'open-math-release.json'};
 const data=await Promise.all(Object.entries(names).map(async([key,name])=>{
  const path=join(root,name), info=await lstat(path);
  if(!info.isFile()||info.size<1||info.size>maxJson)throw Error('Invalid static content file: '+name);
  const raw=await readFile(path);
  if(raw.length!==info.size)throw Error('Changed static content file: '+name);
  return [key,JSON.parse(raw)];
 }));
 return checkContent(Object.fromEntries(data),revision);
}

if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href){
 if(process.argv.length!==4||!shaPattern.test(process.argv[3]))throw Error('Expected site root and exact checkout commit');
 console.log('Static release content verified (no authorization):',JSON.stringify(await verifyProductionContent(resolve(process.argv[2]),process.argv[3])));
}
