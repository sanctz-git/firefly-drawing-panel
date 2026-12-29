"""Private, per-installation state. Only the panel process writes this directory."""
import json
import math
import os
from pathlib import Path
import re
import secrets
import threading
import time
import uuid

from firefly_models import Problem, validate
from firefly_translation import needs_translation


class Conflict(Problem):
    """A stale tab tried to change the current task or privacy preferences."""


def token(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{32}', value)


def identifier(value):
    return isinstance(value, str) and re.fullmatch('[A-Za-z0-9_-]{1,128}', value)


def output_file(p, name):
    return isinstance(name, str) and re.fullmatch(p['preset'] + r'_[0-9]{1,20}_?\.png', name)


def parameters(p, draft=False):
    if not isinstance(p, dict) or type(p.get('auto', True)) is not bool:
        raise Problem('请检查参数和随机种子设置。')
    values = dict(p)
    values.pop('auto', None)
    custom = values.pop('custom', False)
    enabled = values.pop('translate', False)  # v1.1.0 records used the original strings.
    preview = values.pop('translated', None)
    if type(custom) is not bool or type(enabled) is not bool:
        raise Problem('自定义尺寸和翻译开关必须为布尔值。')
    validate(values, draft=draft, custom=custom)
    needed = enabled and any(needs_translation(values[k]) for k in ('positive', 'negative'))
    if preview is not None:
        if not needed or not isinstance(preview, dict) or set(preview) != {'positive', 'negative'}:
            raise Problem('翻译预览与当前设置不符，请重新翻译。')
        # Both fields are editable. Persist the originals alongside the exact text sent to CLIP.
        values.update(preview)
        validate(values, draft=draft, custom=custom)
    elif needed and not draft:
        raise Problem('请先确认英文预览，或关闭翻译后使用原文。')
    return values


def require(condition):
    if not condition:
        raise ValueError('本地记录格式不正确')


def timestamp(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 < value < 1e11


def check_record(record, active):
    require(isinstance(record, dict))
    expected = {'ticket', 'p', 'port', 'request_id'}
    expected.update({'start', 'uid', 'client', 'state'} if active else {'file', 'time'})
    require(set(record) == expected)
    require(token(record['ticket']) and token(record['request_id']))
    require(type(record['port']) is int and 1 <= record['port'] <= 65535)
    p = parameters(record['p'])
    require(p.get('checkpoint') and (p['preset'] != 'chibi' or p.get('background')))
    if active:
        require(timestamp(record['start']) and identifier(record['uid']) and token(record['client']))
        require(record['state'] in ('submitting', 'checking', 'waiting', 'running', 'uncertain'))
    else:
        require(timestamp(record['time']) and output_file(record['p'], record['file']))


def public(record):
    if record is not None:
        return {k: record[k] for k in ('ticket', 'p', 'start', 'state', 'file', 'time') if k in record}


class Store:
    """One active job per installation. UI tickets are unrelated to ComfyUI IDs."""

    def __init__(self, directory):
        self.path = Path(directory) / 'state.json'
        self.lock = threading.RLock()
        self.revision = secrets.randbits(48)
        self.warning = ''
        self.enabled = True
        self.draft = self.active = None
        self.history = []
        self.used = []
        self.finished = {}  # Short-lived failure messages, never written to disk.
        self.load()

    def load(self):
        try:
            with self.path.open('rb') as handle:
                raw = handle.read(2_000_001)
            require(len(raw) <= 2_000_000)
            data = json.loads(raw.decode('utf-8-sig'))
            require(isinstance(data, dict) and type(data['schema']) is int and data['schema'] == 1)
            require(type(data['enabled']) is bool)
            if not data['enabled']:
                require(set(data) == {'enabled', 'schema'})
                self.enabled = False
                return
            require(set(data) == {'schema', 'enabled', 'draft', 'active', 'history', 'used'})
            draft, active = data['draft'], data['active']
            history, used = data['history'], data['used']
            require(isinstance(history, list) and len(history) <= 12)
            require(isinstance(used, list) and len(used) <= 64 and all(map(token, used)))
            if draft is not None:
                parameters(draft, draft=True)
            if active is not None:
                check_record(active, True)
                if active['state'] == 'submitting':
                    # A crash can happen on either side of the network send.
                    active['state'] = 'uncertain'
            for item in history:
                check_record(item, False)
            records = history + ([active] if active else [])
            for key in ('ticket', 'request_id'):
                require(len({item[key] for item in records}) == len(records))
            self.active, self.draft, self.history, self.used = active, draft, history, used
        except FileNotFoundError:
            pass  # v1.0.0 did not persist state.
        except (OSError, ValueError, KeyError, TypeError, Problem, RecursionError, OverflowError,
                AttributeError, IndexError):
            self.enabled = False
            self.warning = ('本地记录损坏、不可读或版本不兼容。已暂停保存并保留原文件。'
                            '请先核对 ComfyUI 队列，备份 .firefly-data/state.json 后再清除或开启保存。')

    def save(self, force=False):
        if not self.enabled and not force:
            return
        data = {'schema': 1, 'enabled': self.enabled}
        if self.enabled:
            data.update(draft=self.draft, active=self.active, history=self.history, used=self.used)
        temporary = self.path.with_suffix('.tmp')
        try:
            self.path.parent.mkdir(exist_ok=True)
            with temporary.open('w', encoding='utf-8') as stream:
                json.dump(data, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            self.warning = ''
        except (OSError, ValueError) as exc:
            self.warning = '写入本地记录失败，磁盘可能仍有旧记录。请检查目录权限和剩余空间。'
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise Problem(self.warning) from exc

    def save_after_send(self):
        # Never lose an accepted ID, or imply that a failed local write permits resubmission.
        try:
            self.save()
        except Problem:
            pass  # /state reports the warning; the active job stays recoverable in memory.

    def snapshot(self):
        with self.lock:
            return dict(enabled=self.enabled, revision=self.revision, warning=self.warning,
                        active=public(self.active), draft=self.draft,
                        history=[public(item) for item in self.history])

    def current(self, revision):
        if type(revision) is not int or revision != self.revision:
            raise Conflict('本地保存设置已变更，请刷新页面后再操作。')

    def edit(self, p, revision):
        with self.lock:
            self.current(revision)
            parameters(p, draft=True)
            if self.enabled and self.draft != p:
                previous, self.draft = self.draft, p
                try:
                    self.save()
                except Problem:
                    self.draft = previous
                    raise
            return self.snapshot()

    def privacy(self, enabled, clear, revision):
        with self.lock:
            self.current(revision)
            if type(enabled) is not bool or type(clear) is not bool:
                raise Problem('请检查保存设置。')
            if self.active:
                raise Conflict('任务尚未结束，请稍后再修改保存设置或清除记录。')
            if clear or enabled != self.enabled:
                old = self.enabled, self.history, self.draft, self.used
                self.enabled, self.history, self.draft, self.used = enabled, [], None, []
                try:
                    self.save(force=True)
                except Problem:
                    self.enabled, self.history, self.draft, self.used = old
                    raise
                self.finished.clear()
                self.revision += 1
            return self.snapshot()

    def begin(self, p, request_id, revision, port):
        with self.lock:
            self.current(revision)
            if not token(request_id):
                raise Problem('缺少有效请求编号，请刷新面板。')
            for item in ([self.active] if self.active else []) + self.history:
                if item['request_id'] == request_id:
                    if item['p'] != p:
                        raise Conflict('请求编号已被其他参数使用。')
                    return item, False
            if request_id in self.used:
                raise Conflict('该请求已处理，请检查历史和输出目录。')
            if self.active:
                raise Conflict('已有任务正在处理，请刷新查看进度。')
            job = dict(p=p, request_id=request_id, port=port, ticket=secrets.token_hex(16),
                       client=secrets.token_hex(16), uid=str(uuid.uuid4()),
                       start=time.time(), state='submitting')
            previous = self.draft, self.used
            self.active = job
            self.used = (self.used + [request_id])[-64:]
            if self.enabled:
                self.draft = p
            try:
                self.save()
            except Problem:
                self.active = None
                self.draft, self.used = previous
                raise
            return job, True

    def lookup(self, ticket):
        with self.lock:
            if token(ticket):
                if self.active and ticket == self.active['ticket']:
                    return self.active
                for item in self.history:
                    if ticket == item['ticket']:
                        return item
                if ticket in self.finished:
                    return self.finished[ticket]
            raise Problem('任务已过期或不属于本面板，请检查输出目录。')

    def update(self, job, state, **fields):
        with self.lock:
            if self.active is not job:
                raise Conflict('任务已结束或已停止查询，请刷新面板。')
            if job['state'] != state or fields:
                job.update(state=state, **fields)
                self.save_after_send()

    def finish(self, job, file=None, error=None):
        with self.lock:
            if self.active is not job:
                raise Conflict('任务已结束或已停止查询，请刷新面板。')
            self.active = None
            if file:
                item = {k: job[k] for k in ('ticket', 'p', 'request_id', 'port')}
                item.update(file=file, time=time.time())
                self.history = [item] + self.history[:11]
                result = dict(state='done', file=file)
            else:
                result = dict(state='failed', error=error)
                if len(self.finished) >= 32:
                    self.finished.pop(next(iter(self.finished)))
                self.finished[job['ticket']] = result
            self.save_after_send()
            return result

    def forget(self, ticket):
        with self.lock:
            if not self.active or self.lookup(ticket) is not self.active or self.active['state'] != 'uncertain':
                raise Conflict('仅能停止查询状态未确认的本面板任务。')
            self.finish(self.active, error='已停止查询，ComfyUI 任务未被取消。')
            return self.snapshot()
