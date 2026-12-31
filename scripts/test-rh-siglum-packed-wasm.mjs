import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createHash} from 'node:crypto';
import {gzipSync} from 'node:zlib';
import {decodeVerifiedCandidateWasm} from './rh-siglum-packed-wasm.mjs';

const wasm=Uint8Array.of(0,97,115,109,1,0,0,0);
const packed=gzipSync(wasm);
const identify=bytes=>({bytes:bytes.byteLength,sha256:createHash('sha256').update(bytes).digest('hex')});
const identity={pack:identify(packed),raw:identify(wasm)};
const stream=bytes=>new Blob([bytes]).stream();

test('opaque gzip is verified before and after decode and compiles',async()=>{
  const decoded=await decodeVerifiedCandidateWasm(stream(packed),identity);
  assert.deepEqual(decoded,wasm);
  assert.ok(await WebAssembly.compile(decoded) instanceof WebAssembly.Module);
});
test('rejects bounded sizes, corrupted bytes, and wrong raw digest',async()=>{
  await assert.rejects(decodeVerifiedCandidateWasm(stream(packed.subarray(1)),identity),/size differs/);
  await assert.rejects(decodeVerifiedCandidateWasm(stream(Buffer.concat([packed,Buffer.of(0)])),identity),/size exceeds/);
  const changed=Buffer.from(packed);changed[changed.length-1]^=1;
  await assert.rejects(decodeVerifiedCandidateWasm(stream(changed),identity),/digest differs/);
  await assert.rejects(decodeVerifiedCandidateWasm(stream(packed),{...identity,raw:{...identity.raw,bytes:4}}),/size exceeds/);
  await assert.rejects(decodeVerifiedCandidateWasm(stream(packed),{...identity,raw:{...identity.raw,sha256:'0'.repeat(64)}}),/digest differs/);
  await assert.rejects(decodeVerifiedCandidateWasm(stream(packed),{...identity,pack:{...identity.pack,bytes:25*1024*1024+1}}),/invalid candidate asset identity/i);
});
