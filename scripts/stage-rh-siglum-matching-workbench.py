"""CI only: pair a verified same-run engine and formats in a disposable workbench.
Never used by the actual distribution build or mounted in production.
"""
from pathlib import Path
import gzip
import hashlib
import json
import os
import re
import shutil
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return {"bytes":len(raw), "sha256":hashlib.sha256(raw).hexdigest()}


def bounded(path, maximum):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= maximum, str(path.name) + ": invalid size/type")
    return path.read_bytes()


def substitute(source, old, new, count=1):
    require(source.count(old) == count, "review changed candidate anchor: " + old)
    return source.replace(old, new)


def stage(target, engine, formats, sha, run):
    require(re.fullmatch(r"[a-f0-9]{40}",sha) and re.fullmatch(r"[0-9]+",run), "bad run identity")
    report=json.loads(bounded(formats/"format-evidence.json",65536))
    require(report["kind"]=="siglum-matching-formats-not-release" and report["releaseReady"] is False and
            report["checkout"]==sha and report["run"]==run, "format evidence belongs to a different run")
    wasm_meta=bounded(engine/"icu-rebuilt.json",4096)
    require(wasm_meta==bounded(formats/"icu-rebuilt.json",4096), "format compiler differs")
    meta=json.loads(wasm_meta)
    require(meta["kind"]=="rhmath-siglum-source-diagnostic" and set(meta["assets"])=={"icu-rebuilt.js","icu-rebuilt.wasm"}, "unknown compiler metadata")
    for name,expected in meta["assets"].items():
        require(digest(bounded(engine/name,128*1024*1024))==expected, name + ": compiler mismatch")
    require((engine/"icu-rebuilt.wasm").read_bytes()[:8]==b"\0asm\1\0\0\0","invalid wasm")
    names=("pdftex/pdflatex.fmt","xetex/xelatex.fmt","luahbtex/luahblatex.fmt")
    sizes={**dict.fromkeys(names,32*1024*1024),"icu-rebuilt.json":4096,"icu-data.sha256":512,
           "native-helper.sha256":512,"texlive-basic-formats.sha256":4096,"texlive-packages.lock.json":1024*1024}
    require(set(report["files"])==set(sizes),"unexpected format evidence inventory")
    for name, size in sizes.items():
        require(digest(bounded(formats/name,size))==report["files"][name],"format evidence mismatch: "+name)
    icu=bounded(engine/"icudt78l.dat",21953264)
    require(len(icu)==21953264 and (formats/"icu-data.sha256").read_text().split()==[hashlib.sha256(icu).hexdigest(),"icudt78l.dat"],"format ICU differs")
    worker=(engine/"worker-icu-candidate.js").read_text()
    # Use the already staged, pinned diagnostic ICU worker. Put the formats outside
    # /texlive so its per-pass reset cannot erase them or restore an old bundle.
    identities={Path(name).name:report["files"][name] for name in names[:2]}
    mount="""
    FS.mkdirTree('/rhmath-matching');
    for (const [name,expected] of Object.entries(FORMAT_IDENTITIES)){
        const res=await fetch('/static/latex/icu-matching/'+name,{redirect:'error',credentials:'omit'});
        if (!res.ok) throw Error('Matching format HTTP '+res.status);
        const bytes=new Uint8Array(await res.arrayBuffer());
        const hex=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
        if (bytes.length!==expected.bytes||hex!==expected.sha256) throw Error('Matching format identity mismatch '+name);
        FS.writeFile('/rhmath-matching/'+name,bytes);
    }
""".replace("FORMAT_IDENTITIES",json.dumps(identities))
    anchor="    workerLog('[RHMATH ICU] verified ICU 78 data mounted');"
    worker=substitute(worker,anchor,anchor+mount)
    for name,count in zip(names[:2],(1,2)):
        worker=substitute(worker,"/texlive/texmf-dist/texmf-var/web2c/"+name,"/rhmath-matching/"+Path(name).name,count)
    # Preamble precompile (not normally enabled) must use the same inputs too.
    for name in names[:2]:
        stem=name.removesuffix(".fmt")
        worker=substitute(worker,"'&/texlive/texmf-dist/texmf-var/web2c/"+stem+"'","'&/rhmath-matching/"+Path(stem).name+"'")
    raw=bounded(engine/"icu-rebuilt.wasm",64*1024*1024)
    packed=gzip.compress(raw,compresslevel=6,mtime=0)
    require(len(packed)<=25*1024*1024 and gzip.decompress(packed)==raw, "invalid candidate WASM pack")
    wasm_transport={"pack":digest(packed),"raw":digest(raw)}
    require(not (target/"icu-rebuilt.wasm").exists(), "refusing raw WASM in candidate output")
    copies={}
    for name in ("workbench.js","session.js"):
        source=(target/name).read_text()
        source=substitute(source,'wasmUrl: latexRuntimeOrigin + "/wasm/busytex.wasm"',
                          'wasmUrl: new URL("/static/latex/icu-rebuilt.wasm.pack", document.baseURI).href')
        start='async _loadWasm() {'
        end='async _initWorker() {'
        require(source.count(start)==1 and source.count(end)==1 and source.index(start)<source.index(end),"review changed SDK loader anchors")
        pack_loader=(start+'\n'
                    +'    this.wasmModule = await loadVerifiedCandidateWasm(this.wasmUrl, '+json.dumps(wasm_transport)+');\n'
                    +'    this._log("Verified and compiled opaque packed WASM");\n  }\n  ')
        source='import {loadVerifiedCandidateWasm} from "/static/latex/rh-siglum-packed-wasm.mjs";\n'+source[:source.index(start)]+pack_loader+source[source.index(end):]
        # Only replace the compiler constructor's options, not unrelated asset inventories.
        for field,old,new in (("workerUrl","worker.js","worker-matching.js"),("jsUrl","busytex.js","icu-rebuilt.js")):
            left=field+': '+('absolute(' if name=="session.js" else '')+'"/static/latex/'
            source=substitute(source,left+old+'"',left+new+'"')
        if name=="workbench.js":
            # This *disposable matched-pair build* also emits the standard XeTeX
            # XDV inch-origin. Reject every nonstandard header as before. A real
            # two-page PDF/SyncTeX coordinate comparison checks the opt-in in CI.
            source=substitute(source,'identity2.runtime === "busytex" && identity2.engine === "xelatex"',
                              '["busytex","siglum"].includes(identity2.runtime) && identity2.engine === "xelatex"')
        copies[name]=source
    out=target/"icu-matching"
    out.mkdir(exist_ok=False)
    for name in names[:2]:
        shutil.copyfile(formats/name,out/Path(name).name)
    with (target/"icu-rebuilt.wasm.pack").open("xb") as f:
        f.write(packed)
    shutil.copyfile(Path(__file__).with_name("rh-siglum-packed-wasm.mjs"),target/"rh-siglum-packed-wasm.mjs")
    for name in ("icu-rebuilt.js","icudt78l.dat"):
        shutil.copyfile(engine/name,target/name)
    (target/"worker-matching.js").write_text(worker)
    for name,src in copies.items():
        (target/name).write_text(src)
    print(json.dumps({"scope":"isolated workbench input only","releaseReady":False,"run":run,"checkout":sha,
          "formatsForBrowser":identities,"wasmTransport":wasm_transport,"luaFormat":"verified, not executed; SDK does not expose LuaLaTeX"}))


if __name__=="__main__":
    root=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    target, engine, formats=map(lambda arg:Path(arg).resolve(strict=True),sys.argv[1:])
    require(target==root/"matching-workbench/static/latex","refusing non-diagnostic destination")
    stage(target,engine,formats,os.environ["GITHUB_SHA"],os.environ["GITHUB_RUN_ID"])
