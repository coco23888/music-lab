"""任务边界与 HTTP 上传闭环；用可控 worker 避免测试下载或运行模型。"""
import hashlib
import http.server
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'web'))
from transcribe_service import Jobs, TranscriptionHandler, MAX_BYTES


class FakeJobs(Jobs):
    def capabilities(self):
        return {'available': True}

    def run(self, job):
        self.update(job, 'running', '测试转录')
        if job['input'].read_bytes() == b'fail':
            self.update(job, 'failed', '音频无法识别')
            return
        if job['input'].read_bytes() == b'wait':
            job['cancel'].wait(5)
        if not job['cancel'].is_set():
            job['output'].write_bytes(b'MThd-test')
            self.update(job, 'done', '完成')


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.jobs = FakeJobs(self.temp.name)
        class Handler(TranscriptionHandler, http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        Handler.jobs = self.jobs
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.jobs.close(); self.server.shutdown(); self.server.server_close(); self.temp.cleanup()

    def call(self, path, data=None, method=None, headers=None):
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers or {})
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            raw = response.read()
            return response.status, json.loads(raw) if 'json' in response.headers.get('Content-Type', '') else raw

    def wait(self, ident, status):
        for _ in range(100):
            _, data = self.call('/api/transcription/jobs/' + ident)
            if data['status'] == status:
                return data
            time.sleep(.01)
        self.fail(data)

    def test_upload_poll_download_and_cache(self):
        code, job = self.call('/api/transcription/jobs?name=sample.wav', b'audio')
        self.assertEqual(code, 202)
        self.wait(job['id'], 'done')
        self.assertEqual(self.call('/api/transcription/jobs/' + job['id'] + '/midi'), (200, b'MThd-test'))
        _, cached = self.call('/api/transcription/jobs?name=again.wav', b'audio')
        self.assertEqual(cached['id'], job['id'])

    def test_failed_and_cancelled_tasks_do_not_supply_midi(self):
        _, failed = self.call('/api/transcription/jobs?name=bad.wav', b'fail')
        self.wait(failed['id'], 'failed')
        self.assertEqual(self.call('/api/transcription/jobs/' + failed['id'] + '/midi')[0], 409)
        _, job = self.call('/api/transcription/jobs?name=long.wav', b'wait')
        self.wait(job['id'], 'running')
        self.call('/api/transcription/jobs/' + job['id'], method='DELETE')
        self.wait(job['id'], 'cancelled')
        self.assertEqual(self.call('/api/transcription/jobs/' + job['id'] + '/midi')[0], 409)

    def test_bad_upload_and_cross_origin(self):
        self.assertEqual(self.call('/api/transcription/jobs?name=a.wav&target=unknown', b'audio')[0], 400)
        self.assertEqual(self.call('/api/transcription/jobs?name=a.exe', b'audio')[0], 400)
        self.assertEqual(self.call('/api/transcription/jobs?name=a.wav', b'')[0], 413)
        self.assertEqual(self.call('/api/transcription/jobs?name=a.wav', b'audio', headers={'Origin':'https://elsewhere.invalid'})[0], 403)
        self.assertEqual(self.call('/api/transcription/jobs/../../outside')[0], 404)

    def test_queue_is_bounded_and_names_cannot_escape(self):
        for _ in range(3):
            job = self.jobs.reserve('../../outside.wav')
            self.assertEqual(job['input'].parent.parent, self.jobs.directory)
        with self.assertRaises(RuntimeError):
            self.jobs.reserve('fourth.wav')

    def test_target_is_forwarded_and_part_of_cache_key(self):
        _, first = self.call('/api/transcription/jobs?name=a.wav&target=voice', b'audio')
        self.wait(first['id'], 'done')
        job = self.jobs.items[first['id']]
        self.assertEqual(self.jobs.command(job)[-2:], ['--instruments', 'voice'])
        _, piano = self.call('/api/transcription/jobs?name=a.wav&target=acoustic_piano', b'audio')
        self.assertNotEqual(first['id'], piano['id'])


if __name__ == '__main__':
    unittest.main()
