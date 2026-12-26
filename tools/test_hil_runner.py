"""Device-free framing and payload gates for the maintained HIL collector."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import hil_runner as runner


HEALTHY_SNAPSHOT = (
    '=== Driver Health ===\nState: READY\nOnline: yes\nTotal success: 10\n'
    'Total failures: 0\nConsecutive failures: 0\nSuccess rate: 100.0%\n'
    'Last OK: 2 ms ago (at 45 ms)\nLast error: never\n> '
)


class Clock:
    def __init__(self):self.now=0.
    def monotonic(self):return self.now
    def sleep(self,seconds):self.now+=seconds

class Port:
    def __init__(self, chunks, clock, short=False):
        self.chunks = list(chunks)
        self.clock = clock
        self.writes = []
        self.short = short
        self.timeout = .05
        self.write_delay = 0
        self.query_delay = 0
        self.read_delays = iter(())
        self.read_timeouts = []
        self.overshoot = False
        self.is_open = False

    @property
    def in_waiting(self):
        self.clock.sleep(self.query_delay)
        return len(self.chunks[0]) if self.chunks and not isinstance(self.chunks[0], Exception) else 0

    def read(self, _):
        self.read_timeouts.append(self.timeout)
        delay = next(self.read_delays, .01)
        if not self.overshoot and delay > self.timeout:
            self.clock.sleep(self.timeout)
            return b''
        self.clock.sleep(delay)
        if self.chunks:
            data = self.chunks.pop(0)
            if isinstance(data, Exception):
                raise data
            return data
        return b''

    def write(self, data):
        self.writes.append(data)
        self.clock.sleep(self.write_delay)
        return len(data) - 1 if self.short else len(data)

    def flush(self):raise AssertionError('Unbounded serial.flush must never run')

def session(folder,chunks,clock,short=False):
    obj=runner.SerialSession.__new__(runner.SerialSession)
    obj.timeout_s=.1;obj.transcript_path=Path(folder)/'private.log';obj.verbose=False
    obj.reconnect_count=0;obj.framing_sync_count=0;obj.framing_lost=False
    obj.serial_mod=SimpleNamespace(SerialException=OSError);obj.ser=Port(chunks,clock,short)
    return obj

class DeadlineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.clock = Clock()
        clock_patch = patch.object(runner, 'time', self.clock)
        clock_patch.start()
        self.addCleanup(clock_patch.stop)
        self.obj = session(folder.name, [b'Status: OK\n', b'>', b' '], self.clock)
        self.port = self.obj.ser
        self.probe = next(step for step in runner.make_functional_steps('arduino', 1, False)
                          if step.test_id == 'HIL-009')

    def check_probe(self, last_delay, detected, on_time):
        self.port.read_delays = iter([.04, .04, last_delay])
        capture = self.obj.command(self.probe.command)
        self.assertEqual(capture.prompt_detected, detected)
        self.assertEqual(capture.completed_within_deadline, on_time)
        result = runner.classify(self.probe, capture.output, capture.elapsed_s,
                                 prompt_detected=capture.prompt_detected,
                                 completed_within_deadline=capture.completed_within_deadline)
        self.assertEqual(result.status, 'PASS' if on_time else 'FAIL')
        self.assertEqual(self.obj.framing_lost, not on_time)
        self.assertEqual(self.port.timeout, .05)
        self.assertEqual(len(self.port.read_timeouts), 3)
        self.assertEqual(self.port.read_timeouts[:2], [.05, .05])
        self.assertAlmostEqual(self.port.read_timeouts[2], .02)
        self.assertEqual(self.obj.transcript_path.read_text().count(capture.output), 1)
        if not on_time:
            with self.assertRaises(RuntimeError):
                self.obj.command('drv')
            self.assertEqual(self.port.writes, [b'probe\n'])
        return result

    def test_on_time_prompt(self):
        self.check_probe(.01, True, True)

    def test_prompt_at_deadline(self):
        result = self.check_probe(.02, True, True)
        self.assertEqual(result.elapsed_s, .1)

    def test_late_prompt_is_detected_but_fails_deadline(self):
        self.port.overshoot = True
        result = self.check_probe(.04, True, False)
        self.assertEqual(result.elapsed_s, .12)
        self.assertIn('deadline', result.notes)

    def test_missing_space_stops_at_deadline(self):
        self.port.chunks.pop()
        self.check_probe(.04, False, False)
        self.assertEqual(self.clock.now, .1)

    def test_write_is_outside_response_budget(self):
        self.port.write_delay = .04
        result = self.check_probe(.01, True, True)
        self.assertAlmostEqual(result.elapsed_s, .13)

    def test_slow_transcript_after_final_read(self):
        original_open = Path.open

        def slow_open(path, *args, **kwargs):
            if not self.port.chunks and self.clock.now < .1:
                self.clock.sleep(.04)
            return original_open(path, *args, **kwargs)

        with patch.object(Path, 'open', slow_open):
            result = self.check_probe(.01, True, True)
        self.assertGreater(result.elapsed_s, .1)

    def test_read_error_restores_shortened_timeout(self):
        self.port.chunks[-1] = OSError('synthetic disconnect')
        self.check_probe(.01, False, False)
        self.assertIn('synthetic disconnect', self.obj.transcript_path.read_text())

    def test_timeout_restore_failure_retains_complete_response_and_stops(self):
        class RestoreErrorPort(Port):
            @property
            def timeout(self):
                return self._timeout

            @timeout.setter
            def timeout(self, value):
                if value == .05 and hasattr(self, '_timeout'):
                    raise OSError('timeout restore failed')
                self._timeout = value

        payload = 'Status: OK\n> '
        port = self.obj.ser = RestoreErrorPort([payload.encode()], self.clock)
        capture = self.obj.command('probe', .04)
        self.assertEqual(port.read_timeouts, [.04])
        self.assertEqual(capture.output, payload)
        transcript = self.obj.transcript_path.read_text()
        self.assertEqual(transcript.count(payload), 1)
        self.assertIn('HOST SERIAL READ ERROR', transcript)
        self.assertIn('timeout restore failed', transcript)
        self.assertFalse(capture.prompt_detected)
        self.assertFalse(capture.completed_within_deadline)
        self.assertTrue(self.obj.framing_lost)
        with self.assertRaises(RuntimeError):
            self.obj.command('drv')
        self.assertEqual(port.writes, [b'probe\n'])

    def test_transcript_failure_restores_timeout_without_reporting_serial_error(self):
        with (patch.object(self.obj, 'append_transcript') as log,
              patch.object(Path, 'open', side_effect=OSError('transcript unavailable'))):
            with self.assertRaisesRegex(OSError, 'transcript unavailable'):
                self.obj.command('probe', .04)
        self.assertEqual(self.port.read_timeouts, [.04])
        self.assertEqual(self.port.timeout, .05)
        log.assert_called_once_with('COMMAND probe', '')

    def test_no_read_if_query_consumes_remaining_step_budget(self):
        step = replace(self.probe, timeout_s=.025)
        self.port.query_delay = .025
        results = runner.run_steps(self.obj, [step], .1, runner.Observations())
        self.assertEqual(results[0].status, 'FAIL')
        self.assertEqual(self.port.read_timeouts, [])

    def test_zero_step_budget_does_not_use_default(self):
        step = replace(self.probe, timeout_s=0)
        results = runner.run_steps(self.obj, [step], .1, runner.Observations())
        self.assertEqual(results[0].status, 'FAIL')
        self.assertEqual(self.port.read_timeouts, [])

    def test_zero_soak_step_budget_does_not_use_default(self):
        step = replace(self.probe, timeout_s=0)
        with patch.object(runner, 'make_soak_steps', return_value=[step]):
            summary, results = runner.run_soak(
                self.obj, 'arduino', .01, 1, 0, .1, 1, runner.Observations())
        self.assertEqual(summary.status, 'FAIL')
        self.assertEqual(results[0].status, 'FAIL')
        self.assertEqual(self.port.read_timeouts, [])

    def test_infinite_override_fails_closed_without_reading(self):
        capture = self.obj.command(self.probe.command, float('inf'))
        self.assertFalse(capture.completed_within_deadline)
        self.assertTrue(self.obj.framing_lost)
        self.assertEqual(self.port.read_timeouts, [])

    def test_nonfinite_cli_budget_rejected_before_opening_port(self):
        for value in ('inf', '1e999', 'nan'):
            with (self.subTest(value=value), patch.object(runner, 'SerialSession') as open_session,
                  patch('builtins.print')):
                self.assertEqual(runner.main(['--port', 'fake', '--timeout-s', value]), 2)
                open_session.assert_not_called()

    def test_ambiguous_prompt_and_reset_stop_commands(self):
        for data in (b'Status: OK\n> \n> ', b'ESP-ROM: reset\nStatus: OK\n> '):
            with self.subTest(data=data):
                self.obj.framing_lost = False
                self.port.chunks = [data]
                capture = self.obj.command('probe')
                self.assertFalse(capture.prompt_detected)
                self.assertFalse(capture.completed_within_deadline)
                self.assertTrue(self.obj.framing_lost)

    def run_plan(self, before_late_response, *extra_args):
        # Restrict the real plans to a probe per phase. Keep final diagnostics.
        self.port.chunks[:0] = before_late_response
        self.port.read_delays = iter([0] * len(before_late_response) + [.04, .04, .04])
        self.port.overshoot = True
        self.obj.framing_lost = True
        soak_probe = next(s for s in runner.make_soak_steps('arduino', 1) if s.command == 'probe')
        transcript = self.obj.transcript_path
        report = transcript.with_suffix('.json')
        with (patch.object(runner, 'SerialSession', return_value=self.obj),
              patch.object(runner, 'make_functional_steps', return_value=[self.probe]),
              patch.object(runner, 'make_soak_steps', return_value=[soak_probe]),
              patch('builtins.print')):
            rc = runner.main(['--port', 'fake', '--timeout-s', '.1', '--boot-settle-s', '0',
                              '--soak-duration-s', '.1', '--transcript-path', str(transcript),
                              '--json-path', str(report), '--markdown-path', str(report.with_suffix('.md')),
                              *extra_args])
        return rc, json.loads(report.read_text()) if report.exists() else None

    def test_late_boot_prompt_sends_nothing(self):
        rc, _ = self.run_plan([])
        self.assertEqual(rc, 2)
        self.assertEqual(self.port.writes, [])

    def test_late_functional_prompt_skips_soak_and_final(self):
        rc, report = self.run_plan([b'> '])
        self.assertEqual(rc, 1)
        self.assertIn('deadline', report['functional_results'][0]['notes'])
        self.assertEqual(report['soak_results'], [])
        self.assertEqual(self.port.writes, [b'probe\n'])

    def test_late_soak_prompt_skips_final(self):
        rc, report = self.run_plan([b'> ', b'Status: OK\n> '], '--idle-timeout-s', '.001')
        self.assertEqual(rc, 1)
        self.assertEqual(report['idle_timeout_s'], .001)
        self.assertIn('deadline', report['soak_results'][0]['notes'])
        self.assertEqual(report['soak_summary']['status'], 'FAIL')
        self.assertEqual(self.port.writes, [b'probe\n', b'probe\n'])

    def test_soak_stops_after_first_failed_payload_even_with_higher_limit(self):
        rc, report = self.run_plan(
            [b'> ', b'Status: OK\n> ', b'unexpected payload\n> ', HEALTHY_SNAPSHOT.encode(),
             b'heap: free=30000 min_free=12000 largest=22000\n> '],
            '--strict', '--soak-max-consecutive-failures', '5', '--soak-pacing-s', '0')
        self.assertEqual(rc, 1)
        self.assertEqual(report['strict_gate'], 'FAIL')
        self.assertIn('soak FAIL count is 1', report['strict_failures'])
        summary = report['soak_summary']
        self.assertEqual(summary['status'], 'FAIL')
        self.assertEqual(summary['fail_count'], 1)
        self.assertEqual(summary['consecutive_failure_bursts'], 1)
        self.assertEqual(summary['worst_consecutive_failures'], 1)
        self.assertEqual(self.port.writes, [b'probe\n', b'probe\n', b'drv\n', b'heap\n'])

    def test_late_final_driver_prompt_skips_heap(self):
        self.port.chunks[0] = HEALTHY_SNAPSHOT.removesuffix('> ').encode()
        rc, report = self.run_plan([b'> ', b'Status: OK\n> ', b'Status: OK\n> '])
        self.assertEqual(rc, 1)
        probe, drv = report['functional_results']
        self.assertEqual(probe['status'], 'PASS')
        self.assertEqual(report['soak_summary']['status'], 'PASS')
        self.assertEqual(drv['test_id'], 'FINAL-DRV')
        self.assertEqual(drv['status'], 'FAIL')
        self.assertIn('deadline', drv['notes'])
        self.assertEqual(self.port.writes, [b'probe\n', b'probe\n', b'drv\n'])

    def test_framed_payload_failure_still_allows_final_diagnostics(self):
        rc, report = self.run_plan([b'> ', b'unexpected payload\n> ', HEALTHY_SNAPSHOT.encode(),
                                    b'heap: free=30000 min_free=12000 largest=22000\n> '])
        self.assertEqual(rc, 1)
        self.assertEqual([r['status'] for r in report['functional_results']], ['FAIL', 'PASS', 'PASS'])
        self.assertEqual(report['soak_results'], [])
        self.assertEqual(self.port.writes, [b'probe\n', b'drv\n', b'heap\n'])


class RunnerTests(unittest.TestCase):
    def test_memory_header_and_prompt_do_not_prove_payload(self):
        for cmd,output in [('read 0 32','0000: 00 01 02 03 04 05 06 07 08 09 0A 0B 0C 0D 0E 0F\n> '),
                           ('current 1','current: OK\n> '),('crc 0 64','CRC32\n> '),('text 0 16','0000: "short"\n> ')]:
            step=runner.CommandStep('x','memory',cmd)
            self.assertEqual(runner.classify(step,output,.01).status,'FAIL',cmd)
    def test_complete_arduino_and_idf_memory_responses(self):
        row=' '.join(f'{n:02X}' for n in range(16))
        for cmd,output in [('read 0 16','0000: '+row+' |................|\n> '),
                           ('read 0 16','0x000000: '+row+'\n> '),
                           ('current 1','0010: A5 |.|\n> '),('current 1','current: OK\nA5\n> '),
                           ('crc 0 64','CRC32[0x0000 + 64] = 0x12345678\n> '),
                           ('crc 0 64','crc32=0x12345678 addr=0x000000 len=64\n> '),
                           ('text 0 4','0000: "A\\0\\n\\xFF"\n> ')]:
            self.assertEqual(runner.classify(runner.CommandStep('x','memory',cmd),output,.01).status,'PASS',cmd)
    def test_diagnostic_prompt_requires_all_counters_and_restore_proof(self):
        cases = [
            ('stress 3', '[PASS] restore stress byte\n=== Stress Summary ===\nTarget: 3\nAttempts: 3\nSuccess: 3\nErrors: 0\n> ', 'Attempts: 3\n'),
            ('stress_mix 3', '[PASS] restore stress_mix scratch\n=== stress_mix summary ===\nTotal: ok=3 fail=0 (100%)\n> ', 'Total: ok=3 fail=0 (100%)\n'),
            ('selftest', 'Selftest result: pass=12 fail=0 skip=0\n> ', 'pass=12 '),
            ('rw_suite', 'Read/write suite result: pass=8 fail=0\n> ', 'pass=8 '),
            ('xfer_demo', 'Transfer demo result: pass=8 fail=0\n> ', 'pass=8 '),
            ('stress 3', 'stress restore: OK\nstress_ok=3/3\n> ', 'stress restore: OK\n'),
            ('randbench 3', 'randbench restore: OK\nrandbench_ok=3/3 elapsed_us=2 final_match=yes\n> ', 'final_match=yes'),
        ]
        for command,good,missing in cases:
            step=runner.CommandStep('x','diagnostics',command)
            self.assertEqual(runner.classify(step,good,.01).status,'PASS',command)
            self.assertEqual(runner.classify(step,good.replace(missing,''),.01).status,'FAIL',command)

    def test_health_requires_complete_current_snapshot(self):
        healthy = HEALTHY_SNAPSHOT
        self.assertEqual(runner.classify(runner.CommandStep('x','health','drv'),healthy,.01).status,'PASS')
        for old,new in [('Total failures: 0\n',''),('READY','OFFLINE'),('Consecutive failures: 0','Consecutive failures: 1')]:
            self.assertEqual(runner.classify(runner.CommandStep('x','health','drv'),healthy.replace(old,new),.01).status,'FAIL')

    def test_generated_idf_confirmed_plans_require_complete_diagnostics(self):
        # Use real plan commands, including their required '!'. The fixtures
        # follow the native CLI's distinct summaries rather than Arduino output.
        fixtures = {
            'selftest!': (
                'selftest read original: OK\nselftest write: OK\n'
                'selftest readback: OK\nselftest_pattern=PASS\nselftest restore: OK\n',
                ('selftest restore: OK\n',)),
            'rw_suite!': (
                'rw_suite backup: OK\nrw_suite write: OK\nverify: MATCH\n'
                'rw_suite fill: OK\nrw_suite restore: OK\n',
                ('rw_suite write: OK\n', 'verify: MATCH\n',
                 'rw_suite fill: OK\n', 'rw_suite restore: OK\n')),
            'xfer_demo!': (
                'xfer_demo pollVerifyRestore: PASS\nxfer_demo_result pass=8 fail=0\n',
                ('pass=8 ',)),
            'typed_demo!': (
                'typed_demo backup: OK\ntyped_demo write fixed-width bytes: OK\n'
                'verify: MATCH\ntyped_demo restore: OK\n',
                ('typed_demo write fixed-width bytes: OK\n', 'verify: MATCH\n')),
            'stress!': (
                'stress restore: OK\nstress_ok=3/3\n',
                ('stress restore: OK\n', '3/3')),
            'stress_mix!': (
                'stress_mix restore: OK\nstress_mix_ok=3/3\n',
                ('stress_mix restore: OK\n', '3/3')),
            'randbench!': (
                'randbench final verify: OK\n'
                'randbench_ok=3/3 elapsed_us=2 final_match=yes\nrandbench restore: OK\n',
                ('3/3', ' final_match=yes', 'randbench restore: OK\n')),
        }
        steps = (runner.make_functional_steps('idf', 3, True)
                 + runner.make_soak_steps('idf', 3))
        checked = set()
        for step in steps:
            name = step.command.split()[0]
            if name not in fixtures:
                continue
            checked.add(name)
            good, required = fixtures[name]
            with self.subTest(plan_step=step.test_id, command=step.command):
                self.assertEqual(runner.classify(step, good + '> ', .01).status, 'PASS')
                for field in required:
                    with self.subTest(missing=field):
                        incomplete = good.replace(field, '') + '> '
                        self.assertEqual(runner.classify(step, incomplete, .01).status, 'FAIL')
                if name == 'rw_suite!':
                    self.assertEqual(runner.classify(
                        step, 'rw_suite restore: OK\n> ', .01).status, 'FAIL')
        self.assertEqual(checked, set(fixtures))

    def test_timeout_never_sends_sync_and_stops_next_command(self):
        clock=Clock()
        with tempfile.TemporaryDirectory() as folder,patch.object(runner,'time',clock):
            obj=session(folder,[b'Status: OK\n'],clock)
            result=obj.command('probe',.1)
            self.assertFalse(result.prompt_detected);self.assertTrue(obj.framing_lost)
            self.assertEqual(obj.ser.writes,[b'probe\n'])
            with self.assertRaises(RuntimeError):obj.command('drv',.1)
            self.assertLessEqual(clock.now,.12)
            self.assertIn('Status: OK',obj.transcript_path.read_text())
    def test_short_write_stops_without_reading_queued_prompt(self):
        clock=Clock()
        with tempfile.TemporaryDirectory() as folder,patch.object(runner,'time',clock):
            obj=session(folder,[b'Status: OK\n> '],clock,True)
            result=obj.command('probe',.1)
            self.assertFalse(result.prompt_detected);self.assertTrue(obj.framing_lost)
            self.assertEqual(obj.ser.chunks,[b'Status: OK\n> '])
    def test_partial_read_error_is_retained_without_reconnect(self):
        clock=Clock()
        with tempfile.TemporaryDirectory() as folder,patch.object(runner,'time',clock):
            obj=session(folder,[b'State: DEGRADED\n',OSError('synthetic disconnect')],clock)
            result=obj.command('drv',.1)
            self.assertFalse(result.prompt_detected);self.assertTrue(obj.framing_lost)
            self.assertIn('DEGRADED',obj.transcript_path.read_text())
            self.assertEqual(obj.reconnect_count,0)
    def test_complete_response_is_not_flushed_or_duplicated(self):
        clock=Clock()
        with tempfile.TemporaryDirectory() as folder,patch.object(runner,'time',clock):
            obj=session(folder,[b'Status: OK\n> '],clock)
            result=obj.command('probe',.1)
            self.assertTrue(result.prompt_detected);self.assertFalse(obj.framing_lost)
            self.assertEqual(obj.transcript_path.read_text().count('Status: OK'),1)
    def test_boot_prompt_required_without_transmitting_version(self):
        clock=Clock()
        with tempfile.TemporaryDirectory() as folder,patch.object(runner,'time',clock):
            obj=session(folder,[b'MB85RC library version: 4.1.0\n'],clock)
            obj.wait_for_prompt(0,.1)
            self.assertTrue(obj.framing_lost);self.assertEqual(obj.ser.writes,[])
    def test_stop_on_first_complete_failed_payload(self):
        class Fake:
            reconnect_count=0;framing_sync_count=0
            def __init__(self):self.commands=[]
            def command(self,cmd,*_):self.commands.append(cmd);return runner.CommandCapture('0000:\n> ',.01,True,True)
        obj=Fake();steps=[runner.CommandStep('x','memory','read 0 16'),runner.CommandStep('y','memory','read 16 16')]
        results=runner.run_steps(obj,steps,1,runner.Observations())
        self.assertEqual(len(results),1);self.assertEqual(obj.commands,['read 0 16'])

if __name__=='__main__':unittest.main()
