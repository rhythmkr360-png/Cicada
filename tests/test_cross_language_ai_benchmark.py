"""Regression tests for cross-language benchmark contracts (not model calls)."""
import os
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import unittest

BASE=Path(__file__).resolve().parents[1]/'benchmarks/cross-language-ai'
sys.path.insert(0,str(BASE))
try:
    import compare as bench
finally:
    sys.path.remove(str(BASE))


class CrossLanguagePackets(unittest.TestCase):
    def test_identical_semantic_role_selection_and_contracts(self):
        for key,case in bench.CASES.items():
            all_roles=None
            for lang in bench.LANGUAGES:
                packets=bench.packets(key,lang,case)
                full,focused=[json.loads(packets[k]) for k in ('whole','targeted')]
                self.assertEqual({k:full[k] for k in ('task','contract','instructions')},
                                 {k:focused[k] for k in ('task','contract','instructions')})
                self.assertEqual(full['task'],case['task']);self.assertEqual(full['contract'],case['contract'])
                def roles(packet):
                    return {r['role'] for f in packet['files'] for r in f['regions'] if r['role']!='context'}
                if all_roles is None:all_roles=roles(full)
                self.assertEqual(roles(full),all_roles)
                self.assertEqual(roles(focused),set(case['target_roles']))
                self.assertEqual(json.loads(packets['targeted_plus_catalog'])['files'],focused['files'])
                if lang=='Niral':
                    self.assertIn('language_card',json.loads(packets['targeted_with_niral_card']))
                else:self.assertEqual(packets['targeted_with_niral_card'],packets['targeted'])

    def test_receipt_matches_exact_programs_packets_and_all_oracle_outputs(self):
        r=json.loads((BASE/'verification.json').read_bytes())
        self.assertEqual(set(r['tools']),set(bench.LANGUAGES))
        for key,case in bench.CASES.items():
            got=r['cases'][key]['languages']
            want=bench.expected(key)
            for lang in bench.LANGUAGES:
                row=got[lang];packets=bench.packets(key,lang,case)
                self.assertEqual(row['packet_sha256'],{k:bench.sha(v) for k,v in packets.items()})
                self.assertEqual(row['source_file_hashes'],{f.path:bench.sha(bench.file_text(f)) for f in case['programs'][lang]})
                self.assertEqual(row['verification']['output_sha256'],bench.sha(bench.json_text(want)))
                self.assertEqual(row['verification']['scalar_outputs'],len(want))
                if key=='air':self.assertEqual(row['verification']['capped_reference_edit']['output_sha256'],
                                               bench.sha(bench.json_text(bench.expected(key,10))))
        # The optional tokenizer is not a required compiler dependency.
        if os.environ.get('NIRAL_TEST_TOKENIZER')=='1':
            import tiktoken
            for enc in ('o200k_base','cl100k_base'):
                codec=tiktoken.get_encoding(enc)
                for key,case in bench.CASES.items():
                    for lang in bench.LANGUAGES:
                        p=bench.packets(key,lang,case)
                        self.assertEqual(r['cases'][key]['languages'][lang]['counts'][enc],
                                         {k:len(codec.encode_ordinary(v)) for k,v in p.items()})

    def test_oracle_counts_and_boundaries(self):
        self.assertEqual(len(bench.expected('search')),900)
        self.assertEqual(len(bench.expected('signal')),784)
        self.assertEqual(len(bench.expected('air')),64)
        self.assertEqual(bench.search_cases()[0][-1],[0,0,-1,0,0])
        self.assertEqual(bench.signals()[0][-1],[0,0,0])
        self.assertEqual(bench.airs()[6][1],[18,11,4])
        self.assertEqual(bench.airs(10)[6][1],[10,10,4])

    @unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64'),
                         'native Niral target')
    def test_recompiled_languages_equal_oracle(self):
        tools={'Niral':sys.executable,'Python':sys.executable,'JavaScript':'node','Rust':'rustc',
               'C++':'g++','C':'gcc','Go':bench.GO}
        for lang,tool in tools.items():
            if not shutil.which(tool):continue  # optional toolchains outside the reference environment
            if lang=='Go':
                # Some distributions ship an unrelated binary named go.
                p=subprocess.run([tool,'version'],capture_output=True)
                if p.returncode or not p.stdout.startswith(b'go version go'):continue
            for key in bench.CASES:
                with self.subTest(lang=lang,case=key):
                    self.assertEqual(bench.verify(key,lang)['output_sha256'],bench.sha(bench.json_text(bench.expected(key))))
                    if key=='air':self.assertEqual(bench.verify(key,lang,10)['output_sha256'],bench.sha(bench.json_text(bench.expected(key,10))))
        files=bench.shared_niral_descriptors()
        self.assertEqual(bench.verify('air','Niral',files=files)['output_sha256'],bench.sha(bench.json_text(bench.expected('air'))))
        self.assertEqual(bench.verify('air','Niral',10,files)['output_sha256'],bench.sha(bench.json_text(bench.expected('air',10))))
