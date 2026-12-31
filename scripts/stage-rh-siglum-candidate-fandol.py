"""Stage a fixed font pack for the disposable matching Siglum UI candidate only."""
import hashlib
import json
import os
from pathlib import Path
import sys
from zipfile import ZipFile

URL = "https://mirrors.ctan.org/obsolete/fonts/fandol.zip"
ARCHIVE_SHA = "9dedbe62c740eb9c8234c601ab9537907d81044a7942bbfb1626b089bec83839"
# Matches both the maintained CTAN copy and the native font fixture measured in
# Actions run 50044648321, artifact 17116364143. Keep original license and README.
FONTS = {"FandolSong-Regular.otf": {"bytes": 4947904, "sha256": "a3820003227d4abe31fe28b493200d94a849ccfd078b50a019264f70353020b0"}, "FandolSong-Bold.otf": {"bytes": 5777588, "sha256": "ffa76a70e128947a4dd22151d5ee829b23e24ce3cb6fe8ad49891cd1c2d9e9b9"}, "FandolHei-Regular.otf": {"bytes": 5808908, "sha256": "4afa97aa8751e0118617df88272b58d43691b5cffb7ea024c4580496e9f34d28"}, "FandolHei-Bold.otf": {"bytes": 3581972, "sha256": "42ca2de27b45e16a284768673b6205a5add9e17871ee0e7db9c0d03f061d96fd"}, "FandolKai-Regular.otf": {"bytes": 7790552, "sha256": "ea7e7fb4f9b3ac694a68d43946e04d21deed6e8c29a7c2d3081e1a4138f2f827"}, "FandolFang-Regular.otf": {"bytes": 6961384, "sha256": "d838ad32ce2244d8144f408c37fe71065aba6fbbc80759a4d2aa2033948d5bc9"}}
MOUNT = r"""
    // Only the workflow candidate, not project attachments, supplies this optional pack.
    if (engine==='xelatex' && /(?:fontset\s*=\s*fandol|\{ctex(?:book|art|rep)?\})/.test(source)) {
      for (const [name,expected] of Object.entries(FIXED_FANDOL)) {
        const res=await fetch('/static/latex/matched-fandol/'+name,{redirect:'error',credentials:'omit'});
        if (!res.ok) throw Error('Candidate CJK asset unavailable: '+name);
        const data=new Uint8Array(await res.arrayBuffer());
        const sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
        if (data.byteLength!==expected.bytes||sha!==expected.sha256||String.fromCharCode(...data.subarray(0,4))!=='OTTO') throw Error('Candidate CJK asset identity mismatch: '+name);
        accumulatedCtanFiles.set('/texlive/texmf-dist/fonts/opentype/public/fandol/'+name,data);
      }
    }
"""


def stage(archive, target):
    root=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if target.resolve(strict=True)!=root/"matching-workbench/static/latex":
        raise ValueError("refusing non-candidate output")
    if archive.is_symlink() or not 0<archive.stat().st_size<=32_000_000 or hashlib.sha256(archive.read_bytes()).hexdigest()!=ARCHIVE_SHA:
        raise ValueError("Fandol package does not match the pinned archive")
    worker=target/"worker-matching.js"
    source=worker.read_text()
    anchor="    // Load bundles from OPFS/network if names provided (worker-direct loading)"
    if source.count(anchor)!=1 or "/rhmath-matching/" not in source:
        raise ValueError("review matched worker anchor")
    out=target/"matched-fandol"
    out.mkdir(exist_ok=False)
    with ZipFile(archive) as z:
        for name,expected in FONTS.items():
            data=z.read("fandol/"+name)
            if data[:4]!=b"OTTO" or len(data)!=expected["bytes"] or hashlib.sha256(data).hexdigest()!=expected["sha256"]:
                raise ValueError("Fandol member mismatch: "+name)
            (out/name).write_bytes(data)
        for name in ("COPYING","README"):
            (out/name).write_bytes(z.read("fandol/"+name))
    (out/"SOURCE.txt").write_text(URL+"\nSHA-256: "+ARCHIVE_SHA+"\nUnmodified font files. Original license and font exception: COPYING.\n")
    worker.write_text(source.replace(anchor,MOUNT.replace("FIXED_FANDOL",json.dumps(FONTS))+anchor))
    print("Verified 6 unmodified Fandol OTF assets and retained original notices; candidate only")


if __name__=="__main__":
    stage(Path(sys.argv[1]),Path(sys.argv[2]))
