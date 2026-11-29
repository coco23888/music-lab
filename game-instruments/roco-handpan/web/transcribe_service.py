"""本地 WEB 音频任务：单推理队列、限额、可取消；模型沿用 lab/ 环境。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
import uuid

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 128 * 1024 * 1024
SUFFIXES = {'.wav', '.mp3', '.flac', '.ogg', '.m4a', '.aac'}

sys.path.insert(0, str(ROOT / 'tools'))
from instruments import IDS as INSTRUMENT_IDS    # noqa: E402  与 web/instruments.js 同源

# 35 个乐器组 + auto（自动检测）。前端下拉按 tools/instruments.py 的中文名显示，
# 服务端只回「哪些能用」，两边靠 tests/test_instruments.py 保证一致。
TARGETS = {'auto', *INSTRUMENT_IDS}


class Jobs:
    def __init__(self, root=ROOT, backend=None):
        self.root = Path(root)
        self.directory = self.root / 'out/transcription-jobs'
        self.backend = backend or os.environ.get('HANDPAN_TRANSCRIBE_BACKEND', 'muscriptor')
        if self.backend not in ('muscriptor', 'transkun'):
            raise ValueError('HANDPAN_TRANSCRIBE_BACKEND 必须为 muscriptor 或 transkun')
        self.items = {}
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1)

    def capabilities(self):
        exe = self.root / 'lab' / self.backend / '.venv' / ('Scripts' if os.name == 'nt' else 'bin') / (
            ('muscriptor.exe' if os.name == 'nt' else 'muscriptor') if self.backend == 'muscriptor' else ('python.exe' if os.name == 'nt' else 'python'))
        available = exe.exists() and bool(shutil.which('ffmpeg')) and bool(shutil.which('ffprobe'))
        if self.backend == 'muscriptor':
            available = available and (self.root / 'lab/_weights/muscriptor-small/muscriptor-small.safetensors').is_file()
        return {'available': available, 'backend': self.backend,
                'reason': '' if available else '本机尚未装好转录环境、模型或 ffmpeg；请按 lab/README.md 配置',
                'maxBytes': MAX_BYTES, 'targets': sorted(TARGETS) if self.backend == 'muscriptor' else ['auto', 'acoustic_piano']}

    def reserve(self, name, target='auto'):
        if target not in TARGETS or (self.backend == 'transkun' and target not in ('auto', 'acoustic_piano')):
            raise ValueError('当前转录后端不支持该声部')
        suffix = Path(name).suffix.lower()
        if suffix not in SUFFIXES:
            raise ValueError('不支持的音频格式')
        with self.lock:
            if sum(j['status'] in ('uploading', 'queued', 'running') for j in self.items.values()) >= 3:
                raise RuntimeError('已有三个转换任务，请稍后重试')
            # 只清理本进程创建、已结束的任务；每个任务目录由随机 ID 确定。
            completed = [j for j in self.items.values() if j['status'] in ('done', 'failed', 'cancelled')]
            for old in sorted(completed, key=lambda j: j['created'])[:-12]:
                shutil.rmtree(old['directory'], ignore_errors=True)
                self.items.pop(old['id'], None)
            ident = uuid.uuid4().hex
            directory = self.directory / ident
            directory.mkdir(parents=True)
            job = {'id': ident, 'status': 'uploading', 'message': '正在接收音频', 'created': time.time(),
                   'directory': directory, 'input': directory / (ident + suffix), 'output': directory / 'result.mid',
                   'cancel': threading.Event(), 'process': None, 'digest': None, 'target': target}
            self.items[ident] = job
            return job

    def enqueue(self, job, digest):
        with self.lock:
            for existing in self.items.values():
                if existing['id'] != job['id'] and existing['digest'] == digest and existing['target'] == job['target'] and existing['status'] == 'done' and existing['output'].exists():
                    job['status'] = 'cancelled'
                    job['input'].unlink(missing_ok=True)
                    return existing
            job.update(status='queued', message='音频已接收，等待转录', digest=digest)
            job['future'] = self.pool.submit(self.run, job)
            return job

    def update(self, job, status, message):
        with self.lock:
            if not job['cancel'].is_set():
                job.update(status=status, message=message)

    def command(self, job):
        cmd = [sys.executable, str(self.root / 'lab/run.py'), str(job['input']), '--backend', self.backend,
               '--proxy', 'none', '--no-score', '-o', str(job['output'])]
        # auto 也显式传：lab/run.py 的 --instruments 默认是 acoustic_piano，
        # 不传就会把「自动检测」悄悄变成钢琴。
        if self.backend == 'muscriptor':
            cmd += ['--instruments', job['target']]
        return cmd

    def run(self, job):
        try:
            if job['cancel'].is_set():
                return
            self.update(job, 'running', '正在检查音频时长')
            probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(job['input'])], capture_output=True, timeout=30, check=True)
            duration = float(json.loads(probe.stdout)['format']['duration'])
            if not 0 < duration <= 900:
                raise ValueError('音频时长需在 15 分钟以内')
            if job['cancel'].is_set():
                return
            self.update(job, 'running', '正在转录音符，请稍候（可继续浏览或取消）')
            cmd = self.command(job)
            with (job['directory'] / 'worker.log').open('wb') as log:
                with self.lock:
                    if job['cancel'].is_set():
                        return
                    process = subprocess.Popen(cmd, cwd=self.root, stdout=log, stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0, start_new_session=os.name != 'nt')
                    job['process'] = process
                try:
                    code = process.wait(timeout=1800)
                except subprocess.TimeoutExpired:
                    self.stop_process(process)
                    raise ValueError('转录超过 30 分钟，请裁短音频后重试')
            if job['cancel'].is_set():
                return
            if code != 0 or not job['output'].exists() or job['output'].read_bytes()[:4] != b'MThd':
                raise ValueError('模型转录失败；详情保存在本机任务 worker.log，可重新选择文件重试')
            self.update(job, 'done', '转录完成，正在准备智能编配')
        except ValueError as exc:
            self.update(job, 'failed', str(exc))
        except (OSError, subprocess.SubprocessError, KeyError, json.JSONDecodeError):
            self.update(job, 'failed', '无法读取音频或启动转录，请确认文件可播放和模型环境正常')
        finally:
            with self.lock:
                job['process'] = None
            (self.root / 'lab/_audio' / (job['id'] + '.wav')).unlink(missing_ok=True)

    @staticmethod
    def stop_process(process):
        if process.poll() is not None:
            return
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, timeout=15)
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait(timeout=15)

    def cancel(self, job):
        with self.lock:
            if job['status'] in ('done', 'failed', 'cancelled'):
                return
            job['cancel'].set()
            job.update(status='cancelled', message='转换已取消')
            process = job['process']
        if process:
            self.stop_process(process)

    def close(self):
        for job in list(self.items.values()):
            self.cancel(job)
        self.pool.shutdown(wait=True, cancel_futures=True)


class TranscriptionHandler:
    jobs: Jobs

    def reply(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def same_origin(self):
        origin = self.headers.get('Origin')
        return not origin or urlparse(origin).netloc == self.headers.get('Host')

    def find_job(self):
        parts = urlparse(self.path).path.strip('/').split('/')
        if len(parts) not in (4, 5) or parts[:3] != ['api', 'transcription', 'jobs']:
            return None
        if len(parts) == 5 and parts[-1] != 'midi':
            return None
        return self.jobs.items.get(parts[3])

    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/api/transcription/capabilities':
            return self.reply(200, self.jobs.capabilities())
        if path.startswith('/api/transcription/'):
            job = self.find_job()
            if not job:
                return self.reply(404, {'error': '任务不存在或已清理'})
            if path.endswith('/midi'):
                if job['status'] != 'done':
                    return self.reply(409, {'error': '转录尚未完成'})
                body = job['output'].read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'audio/midi')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)
                return
            return self.reply(200, {k: job[k] for k in ('id', 'status', 'message')})
        return super().do_GET()

    def do_POST(self):
        if not self.same_origin():
            return self.reply(403, {'error': '不接受跨站上传'})
        if urlparse(self.path).path != '/api/transcription/jobs':
            return self.reply(404, {'error': '接口不存在'})
        if not self.jobs.capabilities()['available']:
            return self.reply(503, {'error': self.jobs.capabilities()['reason']})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_BYTES:
                return self.reply(413, {'error': '音频需在 128 MB 以内且不能为空'})
            name = parse_qs(urlparse(self.path).query).get('name', [''])[0]
            target = parse_qs(urlparse(self.path).query).get('target', ['auto'])[0]
            job = self.jobs.reserve(name, target)
        except ValueError as exc:
            return self.reply(400, {'error': str(exc)})
        except RuntimeError as exc:
            return self.reply(429, {'error': str(exc)})
        try:
            self.connection.settimeout(60)
            digest = hashlib.sha256()
            with job['input'].open('wb') as out:
                remaining = size
                while remaining:
                    data = self.rfile.read(min(remaining, 65536))
                    if not data:
                        raise ValueError('音频上传不完整')
                    out.write(data); digest.update(data); remaining -= len(data)
            queued = self.jobs.enqueue(job, digest.hexdigest())
            return self.reply(202, {'id': queued['id']})
        except (OSError, ValueError):
            self.jobs.update(job, 'failed', '音频上传中断，请重试')
            return self.reply(400, {'error': '音频上传中断，请重试'})

    def do_DELETE(self):
        if not self.same_origin():
            return self.reply(403, {'error': '不接受跨站操作'})
        job = self.find_job()
        if not job:
            return self.reply(404, {'error': '任务不存在'})
        self.jobs.cancel(job)
        self.reply(200, {'status': job['status']})
