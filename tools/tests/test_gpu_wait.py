"""22g GPU wait reports must keep recording, event and tick identities separate."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze_gpu_wait import review

TRACE = """Metal binary archive: background write interval=600 s; explicit flush unchanged
GPU submission trace: CPU-recorded candidates, not per-command GPU progress; scheduler=0x1 awaited=42 completed=41
GPU submission trace: LAST_COMPLETED tick=41 command_buffers=0
GPU submission trace: AWAITED tick=42 command_buffers=1 submit_returned=1
GPU submission trace: buffer[0]=0x123 recording=9
GPU submission trace: Metal chunk=3 scheduled_callback=1 completed_callback=0 error=0
GPU submission trace: Metal progress chunk=3 enabled=1 available=1 encoded=7 reached=3 omitted=0 event=0x22
GPU checkpoint map: total=1 retained=1 omitted=0
GPU checkpoint map: recording=9 event=0x22 checkpoint=4 kind=compute_checkpoint operation=dispatch_direct entry=compute_test
GPU watchdog: submission 42 not finished after 120 s (the GPU finished 41, recording 43): the GPU is stuck
"""


class Wait(unittest.TestCase):
    def test_candidate(self):
        report = review(TRACE)
        self.assertEqual(report['intervals_s'], [600])
        wait, = report['waits']
        self.assertEqual(wait['tick'], 42)
        self.assertEqual(wait['chunks'][0]['first_unconfirmed']['entry'], 'compute_test')

    def test_reject_mismatch_and_error(self):
        for old, new in (('recording=9 event=', 'recording=8 event='),
                         ('event=0x22 checkpoint', 'event=0x23 checkpoint'),
                         ('available=1', 'available=0'), ('enabled=1', 'enabled=0'),
                         ('reached=3', 'reached=7'), ('error=0', 'error=1'),
                         ('completed_callback=0', 'completed_callback=1')):
            with self.subTest(change=new):
                wait, = review(TRACE.replace(old, new))['waits']
                self.assertIsNone(wait['chunks'][0]['first_unconfirmed'])

    def test_not_submitted(self):
        line = ('GPU watchdog: waited 120 s for submission 42, not submitted yet '
                '(the GPU finished 41, recording 42, draw pipe backlog 32 bytes)')
        wait, = review(TRACE.split('GPU watchdog:')[0]+line)['waits']
        self.assertFalse(wait['submitted'])
        self.assertEqual(wait['backlog_bytes'], 32)
        self.assertFalse(wait['chunks'])

    def test_missing_and_duplicate(self):
        for text in (TRACE.replace('AWAITED tick=42', 'AWAITED tick=40'),
                     TRACE.replace('completed=41', 'completed=39'), TRACE+TRACE):
            self.assertTrue(review(text)['waits'][0]['gaps'])
            self.assertFalse(review(text)['waits'][0]['chunks'])
        self.assertFalse(review(TRACE.split('GPU watchdog:')[0])['waits'])
        self.assertEqual(review('Metal binary archive: wrote 23 pipelines in 41 ms')['writes'], 1)
