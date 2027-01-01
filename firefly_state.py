"""Private, per-installation state. Only the panel process writes this directory."""
from collections import Counter
from copy import deepcopy
from itertools import islice
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import threading
import time
import uuid

from firefly_models import HIGH_PIXELS, Problem, validate
from firefly_translation import needs_translation
import firefly_editor as editor


class Conflict(Problem):
    """A stale tab tried to change the current task or privacy preferences."""


def token(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{32}', value)


def identifier(value):
    return isinstance(value, str) and re.fullmatch('[A-Za-z0-9_-]{1,128}', value)


def output_file(p, name):
    if p.get('preset') == 'edit':
        return isinstance(name, str) and re.fullmatch(r'edit_[0-9a-f]{32}\.png', name)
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


def checked(p):
    args = parameters(p)
    if not args.get('checkpoint') or (args['preset'] == 'chibi' and not args.get('background')):
        raise Problem('请从本机模型列表选择预设需要的模型。')
    return args


def check_record(record, kind, legacy=False):
    require(isinstance(record, dict))
    expected = {'ticket', 'p', 'port', 'request_id'}
    if legacy:
        record.update(batch=record['ticket'], index=1, count=1)
        if kind == 'done':
            record.update(hidden=False, favorite=False)
    expected.update({'batch', 'index', 'count'})
    expected.update({'active': {'start', 'uid', 'client', 'state'}, 'queued': {'time'},
                     'failed': {'time', 'error'}, 'done': {'time', 'file', 'favorite', 'hidden'}}[kind])
    if kind == 'active' and record['p'].get('preset') == 'edit' and record.get('discard') is True:
        expected.add('discard')
    require(set(record) == expected)
    require(all(token(record[k]) for k in ('ticket', 'request_id', 'batch')))
    require(type(record['index']) is type(record['count']) is int and 1 <= record['index'] <= record['count'] <= 8)
    require(type(record['port']) is int and 1 <= record['port'] <= 65535)
    if record['p'].get('preset') == 'edit':
        editor.validate_edit(record['p'])
        require(record['count'] <= 3 and (kind != 'done' or record['file'] == 'edit_'+record['ticket']+'.png'))
    else:
        checked(record['p'])
    if kind == 'active':
        require(timestamp(record['start']) and identifier(record['uid']) and token(record['client']))
        require(record['state'] in ('submitting', 'checking', 'waiting', 'running', 'uncertain'))
    else:
        require(timestamp(record['time']))
    if kind == 'done':
        require(output_file(record['p'], record['file']))
        require(type(record['favorite']) is type(record['hidden']) is bool)
    if kind == 'failed':
        require(isinstance(record['error'], str) and len(record['error']) <= 600)


def public(record):
    if record is not None:
        return {k: v for k, v in record.items() if k not in ('uid', 'client', 'request_id', 'port')}


MAX_STATE = 64 * 1024 * 1024


class Store:
    """One atomic ledger for dispatch, receipts, private settings and gallery metadata."""

    def __init__(self, directory):
        self.path = Path(directory) / 'state.json'
        self.lock = threading.RLock()
        self.revision = secrets.randbits(48)
        self.warning = self.connection = ''
        self.enabled = True
        self.draft = self.active = None
        # Deliberately absent from state.json, even with history enabled.
        self.editor_draft = None
        self.editor_version = 0
        self.position = None
        self.art_version = 0
        self.library, self.pending, self.failed = [], [], []
        self.paused = False
        self.used, self.batches = [], {}
        self.finished = {}
        self.load()

    @property
    def history(self):
        # The original strip remains limited to the 12 most recent visible results.
        return list(islice((r for r in self.library if not r['hidden']), 12))

    def load(self):
        try:
            with self.path.open('rb') as handle:
                raw = handle.read(MAX_STATE + 1)
            require(len(raw) <= MAX_STATE)
            data = json.loads(raw.decode('utf-8-sig'))
            require(isinstance(data, dict) and type(data['schema']) is int and data['schema'] in (1, 2))
            require(type(data['enabled']) is bool)
            if not data['enabled']:
                require(set(data) == {'enabled', 'schema'})
                self.enabled = False
                return
            legacy = data['schema'] == 1
            keys = {'schema', 'enabled', 'draft', 'active', 'history', 'used'}
            if not legacy:
                keys.update({'paused', 'pending', 'failed', 'batches'})
            require(set(data) == keys)
            draft, active = data['draft'], data['active']
            history, used = data['history'], data['used']
            pending, failed = data.get('pending', []), data.get('failed', [])
            paused, batches = data.get('paused', False), data.get('batches', {})
            require(type(paused) is bool and isinstance(batches, dict))
            require(all(token(k) and isinstance(v, str) and re.fullmatch('[a-f0-9]{64}', v)
                        for k, v in batches.items()))
            require(isinstance(history, list) and (not legacy or len(history) <= 12))
            require(isinstance(used, list) and all(map(token, used)))
            require(isinstance(pending, list) and len(pending) + int(active is not None) <= 32)
            require(isinstance(failed, list) and len(failed) <= 64)
            if draft is not None:
                parameters(draft, draft=True)
            if active is not None:
                check_record(active, 'active', legacy)
                if active['state'] == 'submitting':
                    active['state'] = 'uncertain'
            for rows, kind in ((history, 'done'), (pending, 'queued'), (failed, 'failed')):
                for row in rows:
                    check_record(row, kind, legacy)
            records = history + failed + pending + ([active] if active else [])
            for key in ('ticket', 'request_id'):
                require(len({item[key] for item in records}) == len(records))
            require(len({(r['batch'], r['index']) for r in records}) == len(records))
            require(not set(used).intersection(batches))
            # A retried single can keep the original ticket as its one-item batch.
            counts = {}
            for row in records:
                batch = row['batch']
                require(row['count'] == counts.setdefault(batch, row['count']))
                require(batch in batches or row['count'] == 1)
                require(row['request_id'] not in batches)
            self.active, self.draft, self.library, self.used = active, draft, history, used
            self.pending, self.failed, self.paused, self.batches = pending, failed, paused or bool(pending), batches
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
            data.update(schema=2, draft=self.draft, active=self.active, history=self.library, used=self.used,
                        pending=self.pending, paused=self.paused, failed=self.failed, batches=self.batches)
        temporary = self.path.with_suffix('.tmp')
        try:
            self.path.parent.mkdir(exist_ok=True)
            raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
            if len(raw) > MAX_STATE:
                raise Problem('本地记录已达到 64 MiB 上限，请备份本地记录后清理。')
            with temporary.open('wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            self.warning = ''
        except (OSError, ValueError, Problem) as exc:
            self.warning = str(exc) if isinstance(exc, Problem) else '写入本地记录失败，磁盘可能仍有旧记录。请检查目录权限和剩余空间。'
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
                        editorDraft=self.editor_draft is not None, editorVersion=self.editor_version,
                        history=[public(item) for item in self.history])

    def editor_snapshot(self, revision, version):
        with self.lock:
            self.current(revision)
            if not self.enabled:
                raise Problem('隐私模式不保存编辑草稿。')
            if type(version) is not int or version != self.editor_version:
                raise Problem('另一页面已更新或丢弃草稿，未覆盖。请刷新后查看。')
            return self.editor_draft

    def update_editor(self, revision, version, body=None):
        previous = self.editor_snapshot(revision, version)
        draft = editor.read_draft(body, previous) if body is not None else None
        with self.lock:
            self.editor_snapshot(revision, version)
            self.editor_draft = draft
            self.editor_version += 1
            return dict(version=self.editor_version)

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

    def commit(self, force=False, **changes):
        # Callers replace collections instead of editing rows in place.
        old = {key: getattr(self, key) for key in changes}
        vars(self).update(changes)
        try:
            self.save(force=force)
        except Problem:
            vars(self).update(old)
            raise

    def privacy(self, enabled, clear, revision):
        with self.lock:
            self.current(revision)
            if type(enabled) is not bool or type(clear) is not bool:
                raise Problem('请检查保存设置。')
            if self.active or self.pending:
                raise Conflict('请先完成任务或移除未提交项，再更改隐私设置。')
            if clear or enabled != self.enabled:
                self.commit(force=True, enabled=enabled, library=[], draft=None, used=[], batches={},
                            paused=False, failed=[], finished={}, connection='')
                self.editor_draft = None
                self.editor_version += 1
                self.revision += 1
            return self.snapshot()

    def activate(self, row, **changes):
        job = dict(row, client=secrets.token_hex(16), uid=str(uuid.uuid4()),
                   start=time.time(), state='submitting')
        job.pop('time', None)
        self.commit(active=job, position=None, connection='', **changes)
        return job

    def begin(self, p, request_id, revision, port, keep_draft=False):
        with self.lock:
            self.current(revision)
            if not token(request_id):
                raise Problem('缺少有效请求编号，请刷新面板。')
            for item in ([self.active] if self.active else []) + self.library:
                if item['request_id'] == request_id:
                    if item['p'] != p:
                        raise Conflict('请求编号已被其他参数使用。')
                    return item, False
            if request_id in self.used or request_id in self.batches:
                raise Conflict('该请求已处理，请检查历史和输出目录。')
            if self.active or self.pending:
                raise Conflict('已有绘图任务，请使用加入队列。')
            ticket = secrets.token_hex(16)
            row = dict(p=deepcopy(p), request_id=request_id, port=port, ticket=ticket, batch=ticket, index=1, count=1)
            draft = self.draft if keep_draft else p
            return self.activate(row, used=self.used + [request_id], draft=draft if self.enabled else None), True

    def enqueue(self, revision, request_id, p, count, confirm, port, edit_data=None):
        with self.lock:
            self.current(revision)
            if not token(request_id) or type(count) is not int or not 1 <= count <= 8 or type(confirm) is not bool:
                raise Problem('每批可加入 1–8 张，请检查数量和确认选项。')
            if edit_data is None:
                checked(p)
            else:
                editor.validate_edit(p)
                if count > 3:
                    raise Problem('每次最多选择 3 张候选。')
            digest = hashlib.sha256(json.dumps([p, count], sort_keys=True).encode()).hexdigest()
            if request_id in self.batches:
                if self.batches[request_id] != digest:
                    raise Problem('该批次已使用其他参数，请刷新后核对。')
                return self.tasks(revision)
            if request_id in self.used:
                raise Problem('请求编号已使用。')
            if len(self.pending) + bool(self.active) + count > 32:
                raise Problem('等待与生成中合计最多 32 张，请等待部分任务完成。')
            pixels = p['width'] * p['height']
            if (pixels > HIGH_PIXELS or pixels * count * max(28, p['steps']) > 12_582_912 * 28) and not confirm:
                raise Problem('本批分辨率或总采样量较高，请确认显存和耗时提醒。')
            items = []
            seeds = set()
            for n in range(count):
                seed = (p['seed'] + n) % (2**32)
                if p.get('auto'):
                    seed = secrets.randbits(32)
                    while seed in seeds:
                        seed = (seed + 1) % (2**32)
                seeds.add(seed)
                values = dict(deepcopy(p), seed=seed)
                if edit_data is None:
                    values['auto'] = False
                items.append(dict(p=values, batch=request_id, index=n+1, count=count, port=port,
                                  time=time.time(), ticket=secrets.token_hex(16), request_id=secrets.token_hex(16)))
            if edit_data is not None:
                editor.save_source(self.path.parent, request_id, *edit_data)
            try:
                self.commit(pending=self.pending + items, batches={**self.batches, request_id: digest})
            except Problem:
                self.release_edit(items[0])
                raise
            return self.tasks(revision)

    def release_edit(self, row):
        if row['p']['preset'] != 'edit':
            return
        batch = row['batch']
        if not ((self.active and self.active['batch'] == batch) or any(r['batch'] == batch for r in self.pending)):
            editor.remove_source(self.path.parent, batch)

    def cancel_edit(self, revision, batch):
        with self.lock:
            self.current(revision)
            if not token(batch) or batch not in self.batches:
                raise Problem('无效的编辑批次。')
            def target(row):
                return row and row['batch'] == batch and row['p']['preset'] == 'edit'
            removed = [r for r in self.pending if target(r)]
            active = self.active if target(self.active) else None
            already_cancelled = active and active.get('discard')
            if active:
                active['discard'] = True
            try:
                self.commit(pending=[r for r in self.pending if not target(r)])
            except Problem:
                if active and not already_cancelled:
                    active.pop('discard', None)
                raise
            if removed:
                self.release_edit(removed[0])
            return dict(removed=len(removed), draining=bool(active))

    def head(self):
        with self.lock:
            if not self.active and not self.paused and self.pending:
                return self.pending[0]

    def claim(self, row):
        with self.lock:
            # Graph checks happen outside this lock. Pause/reorder/remove can win the race.
            if self.head() is row:
                return self.activate(row, pending=self.pending[1:])

    def task(self, revision, action, ticket, confirm):
        with self.lock:
            self.current(revision)
            if type(confirm) is not bool:
                raise Problem('请确认操作。')
            if action in ('pause', 'resume') and ticket == '':
                self.commit(paused=action == 'pause', connection='')
            elif action == 'retry' and token(ticket):
                row = next((r for r in self.failed if r['ticket'] == ticket), None)
                if not row or not confirm:
                    raise Problem('只能在确认后重试尚未重试的失败任务。')
                if row['p']['preset'] == 'edit':
                    raise Problem('请在 AI 编辑中核对原图与蒙版后重新生成。')
                if len(self.pending) + bool(self.active) >= 32:
                    raise Problem('队列已满，请稍后重试。')
                retry = dict(row, request_id=secrets.token_hex(16), ticket=secrets.token_hex(16), time=time.time())
                retry.pop('error')
                self.commit(failed=[r for r in self.failed if r is not row], pending=self.pending + [retry])
            elif action in ('up', 'down', 'remove') and token(ticket):
                rows = self.pending.copy()
                i = next((n for n, row in enumerate(rows) if row['ticket'] == ticket), None)
                if i is None:
                    raise Problem('此任务已提交或已移除，无法更改。')
                if action == 'remove':
                    rows.pop(i)
                else:
                    j = i + (1 if action == 'down' else -1)
                    if not 0 <= j < len(rows):
                        raise Problem('队列位置已变化，请刷新后再试。')
                    rows[i], rows[j] = rows[j], rows[i]
                removed = self.pending[i]
                self.commit(pending=rows, connection='')
                if action == 'remove':
                    self.release_edit(removed)
            else:
                raise Problem('未知的队列操作。')
            return self.tasks(revision)

    def tasks(self, revision):
        with self.lock:
            self.current(revision)
            completed = Counter(r['batch'] for r in self.library)
            def show(row, state):
                return dict(public(row), state=state, completed=completed[row['batch']])
            rows = []
            if self.active:
                rows.append(dict(show(self.active, self.active['state']), position=self.position))
            rows.extend(show(r, 'queued') for r in self.pending)
            recent = [show(r, 'done') for r in self.library[:32] if not r['hidden']]
            recent.extend(show(r, 'failed') for r in self.failed)
            rows.extend(sorted(recent, key=lambda r: r['time'], reverse=True))
            return dict(rows=rows, artVersion=self.art_version, recent=[r['ticket'] for r in self.history],
                        active=self.active and self.active['ticket'], paused=self.paused,
                        warning=self.warning or self.connection)

    def gallery(self, revision, page, query, filter, preset):
        with self.lock:
            self.current(revision)
            if (type(page) is not int or page < 1 or not isinstance(query, str) or len(query) > 200
                    or filter not in ('all', 'favorite', 'hidden') or preset not in ('', 'portrait', 'wide', 'chibi', 'edit')):
                raise Problem('请检查页码和筛选条件。')
            query = query.strip().casefold()
            matches = []
            for row in self.library:
                p = row['p']
                if row['hidden'] != (filter == 'hidden') or (filter == 'favorite' and not row['favorite']):
                    continue
                if preset and p['preset'] != preset:
                    continue
                if query:
                    fields = [row['file'], row['ticket'], row['batch'], str(p['seed']), p['checkpoint'],
                              p['positive'], p['negative'], p.get('background', ''), *(p.get('translated') or {}).values()]
                    if not any(query in s.casefold() for s in fields):
                        continue
                matches.append(row)
            pages = max(1, (len(matches)+11)//12)
            page = min(page, pages)
            return dict(items=[public(r) for r in matches[(page-1)*12:page*12]],
                        page=page, pages=pages, total=len(matches))

    def art(self, revision, action, ticket, value=None):
        with self.lock:
            self.current(revision)
            row = next((r for r in self.library if r['ticket'] == ticket), None)
            if row is None:
                raise Problem('作品记录不存在或已清除。')
            if action == 'detail':
                return public(row)
            if action not in ('favorite', 'hide') or type(value) is not bool:
                raise Problem('请检查作品操作。')
            updated = dict(row, **{'favorite' if action == 'favorite' else 'hidden': value})
            self.commit(library=[updated if r is row else r for r in self.library], art_version=self.art_version+1)
            return {'ok': True}

    def lookup(self, ticket):
        with self.lock:
            if token(ticket):
                if self.active and ticket == self.active['ticket']:
                    return self.active
                for item in self.library:
                    if ticket == item['ticket']:
                        return item
                for item in self.failed:
                    if ticket == item['ticket']:
                        return dict(state='failed', error=item['error'])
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

    def finish(self, job, file=None, error=None, forgotten=False):
        with self.lock:
            if self.active is not job:
                raise Conflict('任务已结束或已停止查询，请刷新面板。')
            self.active = None
            self.connection = ''
            item = {k: job[k] for k in ('ticket', 'p', 'request_id', 'port', 'batch', 'index', 'count')}
            item['time'] = time.time()
            if file:
                item.update(file=file, favorite=False, hidden=False)
                self.library = [item] + self.library
                self.art_version += 1
                result = dict(state='done', file=file)
            else:
                error = str(error)[:600].encode('utf-8', 'replace').decode()
                if not forgotten:
                    self.failed = [dict(item, error=error)] + self.failed[:63]
                result = dict(state='failed', error=error)
                if len(self.finished) >= 32:
                    self.finished.pop(next(iter(self.finished)))
                self.finished[job['ticket']] = result
            self.save_after_send()
            self.release_edit(job)
            return result

    def forget(self, ticket):
        with self.lock:
            if not self.active or self.lookup(ticket) is not self.active or self.active['state'] != 'uncertain':
                raise Conflict('仅能停止查询状态未确认的本面板任务。')
            self.paused = True
            self.finish(self.active, error='已停止查询，ComfyUI 任务未被取消。', forgotten=True)
            return self.snapshot()
