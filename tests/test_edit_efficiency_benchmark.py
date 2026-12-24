"""Paired edit harness tests, no inference calls and no tokenizer dependency."""
import copy
import pathlib
import sys
import unittest
from unittest import mock

BASE=pathlib.Path(__file__).resolve().parents[1]/'benchmarks/ai-edit-efficiency'
sys.path.insert(0,str(BASE))
try:
    import edit_benchmark as bench
finally:
    sys.path.remove(str(BASE))


class EditEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest=bench.build_manifest()

    def test_identical_instructions_and_explicit_fallback_overheads(self):
        for case in bench.CASES:
            packet=self.manifest['arms'][case.key]['arms']
            whole,targeted=packet['whole'],packet['targeted']
            self.assertEqual(whole['packet'][:2],targeted['packet'][:2])
            for arm in packet.values():
                self.assertEqual(bench.sha(bench.json_text(arm['packet'])),arm['packet_sha256'])
                self.assertTrue(all(arm['packet'][i]['role']=='assistant' for i in arm['scripted_retrieval_turns']))
                self.assertTrue(all(arm['packet'][i+1]['role']=='tool' for i in arm['scripted_retrieval_turns']))
        cold=self.manifest['arms']['cold_shared_clamp']['arms']['targeted']
        self.assertEqual(cold['steps'].count('focused_retrieval'),2)
        self.assertEqual(cold['steps'].count('index_fallback'),2)
        self.assertIn('cold_search',cold['steps'])
        broad=self.manifest['arms']['broad_negative_guards']['arms']['targeted']
        self.assertIn('full_fallback',broad['steps'])

    def test_authored_heldout_and_scope(self):
        for case in bench.CASES:
            with self.subTest(case=case.key):
                self.assertTrue(bench.grade(case,{'edits':list(case.reference)})['success'])
                grade=bench.grade(case,{'edits':list(case.wrong)})
                self.assertFalse(grade['success'])
                if case.key=='known_fibonacci':
                    self.assertTrue(grade['reference']);self.assertFalse(grade['heldout'])
                    public=bench.grade(case,{'edits':list(case.wrong)},public_only=True)
                    self.assertEqual(public,{'scope_and_signatures':True,'reference':True})
        ref=copy.deepcopy(bench.CASES[0].reference[0]);ref['file']='../demo.nr'
        self.assertFalse(bench.grade(bench.CASES[0],{'edits':[ref]})['scope_and_signatures'])

    def test_mock_usage_includes_all_calls_failed_attempts_and_zero_success(self):
        ledger={'format':1,'manifest_sha256':bench.sha(bench.json_text(self.manifest)),
                'provenance':'offline_mock','planned_repeats':1,'trials':[]}
        settings={'provider':'offline fixture','model':'no-model','revision':'mock',
                  'temperature':None,'reasoning_effort':'none','seed':1,'budget':bench.LIMITS}
        def call(i,status,in_,out_,candidate=None):
            rec={'request_id':str(i),'status':status,'usage':{'input_tokens':in_,'output_tokens':out_,
                     'cached_input_tokens':0,'reasoning_output_tokens':0}}
            if candidate is not None:rec['candidate']=candidate
            return rec
        for j,case in enumerate(bench.CASES):
            for k,arm in enumerate(bench.ARMS):
                base=100*j+10*k
                calls=[call(base,'error',100,5),call(base+1,'submission',90,12,{'edits':list(case.wrong)})]
                if arm=='whole':calls.append(call(base+2,'submission',150,15,{'edits':list(case.reference)}))
                ledger['trials'].append({'case':case.key,'repeat':1,'arm':arm,'settings':copy.deepcopy(settings),
                                        'packet_sha256':self.manifest['arms'][case.key]['arms'][arm]['packet_sha256'],
                                        'calls':calls})
        def fake_grade(c,candidate):return {'success':candidate=={'edits':list(c.reference)}}
        with mock.patch.object(bench,'grade',side_effect=fake_grade):
            result=bench.import_ledger(self.manifest,ledger)
            w,t=result['all_trials_totals']['whole'],result['all_trials_totals']['targeted']
            self.assertEqual(w['successful'],3);self.assertEqual(w['input_tokens'],1020);self.assertEqual(w['output_tokens'],96)
            self.assertEqual(w['tokens_per_successful_trial_including_all_failures'],372)
            self.assertEqual(t['successful'],0);self.assertIsNone(t['tokens_per_successful_trial_including_all_failures'])
            self.assertEqual(t['input_tokens'],570)
            for change in ('unpaired','bad_digest','different_model','bad_usage','duplicate_call','bad_repeat'):
                bad=copy.deepcopy(ledger)
                if change=='unpaired':bad['trials'].pop()
                elif change=='bad_digest':bad['trials'][0]['packet_sha256']='oops'
                elif change=='different_model':bad['trials'][1]['settings']['model']='other'
                elif change=='bad_usage':bad['trials'][0]['calls'][0]['usage']['cached_input_tokens']=101
                elif change=='duplicate_call':bad['trials'][0]['calls'][1]['request_id']=bad['trials'][0]['calls'][0]['request_id']
                elif change=='bad_repeat':bad['trials'][0]['repeat']=10
                with self.subTest(change=change),self.assertRaises(ValueError):bench.import_ledger(self.manifest,bad)
            high=copy.deepcopy(ledger);high['trials'][0]['calls'][-1]['usage']['output_tokens']=2049
            result=bench.import_ledger(self.manifest,high)
            self.assertTrue(next(p for p in result['pairs'] if p['case']=='known_fibonacci')['arms']['whole']['over_budget'])
            self.assertEqual(result['all_trials_totals']['whole']['successful'],2)

    def test_retry_replay_charges_intermediate_text_without_hidden_test_feedback(self):
        class ByteCount:
            def encode_ordinary(self,s):return s.encode()
        enc=ByteCount()
        for case in bench.CASES:
            events,turns,steps=(self.manifest['arms'][case.key]['arms']['targeted'][k]
                               for k in ('packet','scripted_retrieval_turns','steps'))
            result=bench.count_plan(enc,events,turns,{'edits':list(case.wrong)},{'edits':list(case.reference)},
                                    {'reference':case.key=='known_fibonacci'})
            self.assertGreater(result['scripted_first_submission_input_replay_tokens'],result['initial_packet_tokens'])
            if case.key=='known_fibonacci':
                self.assertFalse(result['retry_feedback_available'])
                self.assertNotIn('scripted_one_rejected_submission_then_revision_input_tokens',result)
            else:
                self.assertGreater(result['scripted_one_rejected_submission_then_revision_input_tokens'],
                                   result['scripted_first_submission_input_replay_tokens'])
