// Candidate-only loader. No CacheStorage, network fallback, or cloud service.
const PACK_CAP=25*1024*1024;
const WASM_CAP=64*1024*1024;

function checkIdentity(identity,cap){
  if (!Number.isSafeInteger(identity?.bytes)||identity.bytes<1||identity.bytes>cap
     ||!(/^[a-f0-9]{64}$/).test(identity?.sha256??'')) throw Error('Invalid candidate asset identity');
}
async function readExact(stream, size) {
  if (!stream) throw Error('Candidate WASM stream unavailable');
  const reader=stream.getReader(), bytes=new Uint8Array(size);
  let offset=0;
  try {
    for (;;) {
      const {value,done}=await reader.read();
      if (done) break;
      if (offset+value.byteLength>size) throw Error('Candidate WASM size exceeds manifest');
      bytes.set(value,offset);offset+=value.byteLength;
    }
    if (offset!==size) throw Error('Candidate WASM size differs from manifest');
    return bytes;
  } catch (e) {
    try {await reader.cancel()} catch {}
    throw e;
  } finally {
    reader.releaseLock();
  }
}
async function verify(bytes,{sha256}){
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('');
  if (hash!==sha256) throw Error('Candidate WASM digest differs from manifest');
}

export async function decodeVerifiedCandidateWasm(stream,{pack,raw}){
  checkIdentity(pack,PACK_CAP);checkIdentity(raw,WASM_CAP);
  const packed=await readExact(stream,pack.bytes);
  await verify(packed,pack);
  if (typeof DecompressionStream!=='function') throw Error('Browser cannot decompress the candidate WASM');
  const inflated=new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'));
  const bytes=await readExact(inflated,raw.bytes);
  await verify(bytes,raw);
  if (bytes[0]!==0||bytes[1]!==97||bytes[2]!==115||bytes[3]!==109) throw Error('Candidate WASM header is invalid');
  return bytes;
}

export async function loadVerifiedCandidateWasm(value, identity){
  const base = new URL(document.baseURI), url=new URL(value,base);
  if (url.origin!==base.origin||url.pathname!=='/static/latex/icu-rebuilt.wasm.pack'||url.search||url.hash||url.username||url.password){
    throw Error('Invalid candidate WASM origin or path');
  }
  const response=await fetch(url,{credentials:'omit',redirect:'error',cache:'no-store'});
  if(!response.ok){
    await response.body?.cancel();
    throw Error('Candidate WASM HTTP '+response.status);
  }
  const raw=await decodeVerifiedCandidateWasm(response.body,identity);
  return WebAssembly.compile(raw);
}
