"""Real output check for the fixed two-page, indented article used by the workbench gate."""
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET


def verify_pair(pdf, synctex):
    root=Path(__file__).resolve().parents[1]
    # Use the actual app's strict parser, not a duplicate of its math. Do not
    # accept PDF coordinates as evidence that the runtime's XDV path works.
    js="""
import {readFileSync} from 'node:fs';
import {inspectSyncHeader,parseSync,forwardPoint} from './cloudflare-rh/latex-workbench/quick/synctex.mjs';
const raw=readFileSync(process.argv[1],'utf8'),header=inspectSyncHeader(raw,{allowXdv:true});
if(!header.supported||header.originSp!==4736287)throw Error('Not a standard XDV inch-origin stream');
const points=parseSync(raw,['main.tex'],'main.tex','project',{allowXdv:true});
console.log(JSON.stringify([3,5].map(line=>forwardPoint(points,'main.tex',line))));
"""
    selected=json.loads(subprocess.check_output(['node','--input-type=module','-e',js,str(Path(synctex).resolve())],cwd=root,timeout=15))
    page_xml=subprocess.check_output(['pdftotext','-bbox',str(pdf),'-'],timeout=15)
    pages=ET.fromstring(page_xml).findall('.//{*}page')
    if len(pages)!=2:
        raise AssertionError('Expected exactly two PDF pages')
    for number,(token,point) in enumerate(zip(('SyncMainMarker','SyncSecondMarker'),selected,strict=True),1):
        words=[w for w in pages[number-1].iterfind('.//{*}word') if w.text==token]
        if len(words)!=1 or not point or point['page']!=number or point['path']!='main.tex':
            raise AssertionError(f'Page or marker mismatch on {number}')
        word=words[0].attrib
        # h records mark the start of the standard 15-pt paragraph indent:
        # a line anchor may precede the first glyph, but not by an inch.
        if not (float(word['xMin'])-16 <= point['x'] <= float(word['xMax'])+1
                and float(word['yMin'])-1 <= point['y'] <= float(word['yMax'])+1):
            raise AssertionError(f'XDV origin misses PDF word on page {number}: {point}')
        print(f'PASS real XDV source line {point["line"]} on page {number} against {token} PDF bounding box',flush=True)
