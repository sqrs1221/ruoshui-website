import assert from 'node:assert/strict';
import {checkContent} from './verify-rh-production-content.mjs';
const sha='a'.repeat(40);
const sample=()=>({
 release:{revision:sha,homepage:'ruoshui-toolbox',openMathSchema:'0009',rhCollection:'retired'},
 manifest:{complete:true,expectedFiles:2168,files:Array(2168).fill({})},
 declarations:{complete:true,sourceFiles:2168,counts:{total:2000,researchOpen:1100},rows:Array(2000).fill({})},
 theses:{entries:Array(5035).fill({})},
 unsolved:{published:17614,archived:1417,rows:Array(17613).fill({}),aliases:[{}]}
});
assert.deepEqual(checkContent(sample(),sha),{revision:sha,formal:2168,declarations:2000,theses:5035,unsolved:17614});
const changed=[
 d=>d.release.revision='b'.repeat(40),d=>d.release.homepage='open-math',d=>d.release.openMathSchema='0008',
 d=>d.release.rhCollection='active',d=>d.manifest.complete='true',d=>d.manifest.files.pop(),
 d=>d.manifest.expectedFiles--,d=>d.declarations.counts.total--,d=>d.declarations.counts.researchOpen='1100',
 d=>d.declarations.complete=false,d=>d.theses.entries.pop(),d=>d.unsolved.published--,
 d=>d.unsolved.archived--,d=>d.unsolved.aliases.pop()
];
for(const edit of changed){const fixture=sample();edit(fixture);assert.throws(()=>checkContent(fixture,sha));}
console.log('Static release content: positive and 14 negative contract checks passed.');
