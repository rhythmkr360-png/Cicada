"""o200k_base source counts, including app-specific bootstrap and binding markup.
Shared reusable hosts, build/test tooling, generated Wasm and styles are not
charged as per-app source. This is not measured model inference or billing.
"""
from pathlib import Path
import json
import tiktoken

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
demo=ROOT/'examples/web-light-loom'
page=(demo/'index.html').read_text()
begin=page.index('<figure class="plate">')
binding=page[begin:page.index('</section>',begin)+len('</section>')]
bootstrap=page.split('<script type="module">',1)[1].split('</script>',1)[0].strip()+'\n'
enc=tiktoken.get_encoding('o200k_base')
n=lambda text:len(enc.encode(text))
result={}
for lang,code,boot in [('cicada',(demo/'loom.cicada').read_text(),bootstrap),('javascript',(HERE/'reference.mjs').read_text(),(HERE/'reference-bootstrap.mjs').read_text())]:
    result[lang]=dict(controller=n(code),bootstrap=n(boot),commonBindingRegion=n(binding),separateSourceTotal=n(code)+n(boot)+n(binding))
print(json.dumps(result,indent=2))
