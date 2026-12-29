"""Discover local chat sources and export selected, visible conversation text."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

from .workbuddy_handoff import read_chat, text_content

MAX_BYTES = 8 * 1024 * 1024


def read_text(path):
    before = path.stat()
    with path.open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    after = path.stat()
    if len(data) > MAX_BYTES:
        raise ValueError('文件超过 8 MB，请先保存较短的接续资料')
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError('聊天正在变化，请等任务结束后重试')
    return data.decode('utf-8-sig')


def sources(config):
    settings = json.loads(config.read_text(encoding='utf-8-sig'))
    found = {}
    for name, profile in settings['profiles'].items():
        root = Path(profile['home']).resolve()
        if (root / 'state_5.sqlite').is_file():
            found['codex:' + name] = ('Codex', name, root)
    home = Path.home()
    workbuddy = [home]
    isolated = config.with_name('workbuddy-profile-93.txt')
    if isolated.is_file():
        workbuddy.append(Path(isolated.read_text(encoding='utf-8-sig').strip()))
    for index, root in enumerate(workbuddy, 1):
        root = (root / '.workbuddy').resolve()
        if (root / 'workbuddy.db').is_file():
            found[f'workbuddy:{index}'] = ('WorkBuddy', str(index), root)
    claude = (home / '.claude' / 'projects').resolve()
    if claude.is_dir():
        found['claude'] = ('Claude Code', '', claude)
    for folder in ('APPDATA', 'LOCALAPPDATA'):
        location = os.environ.get(folder)
        if location and (Path(location) / 'Doubao').is_dir():
            found['doubao'] = ('豆包', '', None)
            break
    found['imported'] = ('已导入', '', config.parent / 'task-library')
    return found


def db_rows(path, sql, args=()):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        return db.execute(sql, args).fetchall()


def list_tasks(source, root):
    if source.startswith('codex:'):
        rows = db_rows(root / 'state_5.sqlite',
                       'SELECT id,title FROM threads WHERE archived=0 ORDER BY updated_at DESC LIMIT 150')
    elif source.startswith('workbuddy:'):
        rows = db_rows(root / 'workbuddy.db',
                       'SELECT id,COALESCE(custom_title,title) FROM sessions '
                       'WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT 150')
    elif source in ('claude', 'imported'):
        paths = root.glob('*/*.jsonl' if source == 'claude' else '*.md')
        recent = sorted(paths, key=lambda p: p.stat().st_mtime_ns, reverse=True)[:150]
        rows = []
        for path in recent:
            if source == 'claude':
                with path.open(encoding='utf-8-sig') as stream:
                    title = next((content[:100] for line in (stream.readline(65536) for _ in range(35))
                                  if (content := claude_title(line))), path.stem)
            else:
                title = path.stem.rsplit(' - ', 1)[0]
            rows.append((path.relative_to(root).as_posix(), title))
    else:
        rows = []
    return [{'id': ident, 'title': title or '未命名聊天'} for ident, title in rows]


def claude_title(line):
    try:
        event = json.loads(line)
        if event.get('type') == 'user' and not event.get('isMeta'):
            return text_content((event.get('message') or {}).get('content')).strip()
    except (ValueError, AttributeError):
        pass
    return ''


def safe_path(root, candidate):
    from .history_export import HistoryExporter
    path = HistoryExporter.canonical(candidate).resolve()
    if not path.is_relative_to(HistoryExporter.canonical(root).resolve()):
        raise ValueError('聊天路径不在该来源的数据目录中')
    return path


def markdown(platform, title, cwd, messages):
    if not messages:
        raise ValueError('没有找到可导出的用户或助手消息')
    parts = [f'# {title or "接续资料"}', f'来源：{platform}', f'工作目录：{cwd or "未设置"}',
             '以下是可见聊天文本。继续前请核对原工程和当前进度。']
    for role, content in messages:
        parts.append(('## 用户\n\n' if role == 'user' else '## 助手\n\n') + content)
    content = '\n\n'.join(parts) + '\n'
    if len(content.encode('utf-8')) > MAX_BYTES:
        raise ValueError('接续资料超过 8 MB，请先在原聊天整理进度摘要')
    return content


def conversation(events, platform):
    messages = []
    cwd = None
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get('type')
        if platform == 'Codex':
            item = event.get('payload') or {}
            if kind == 'session_meta':
                if item.get('history_base'):
                    raise ValueError('这条 Codex 聊天继承了其他记录，请在原窗口整理接续资料')
                cwd = item.get('cwd') or cwd
            if kind != 'response_item' or item.get('type') != 'message':
                continue
        else:
            if event.get('isMeta') or kind not in ('user', 'assistant'):
                continue
            cwd = event.get('cwd') or cwd
            item = event.get('message') or {}
        if item.get('role') in ('user', 'assistant'):
            content = text_content(item.get('content')).strip()
            if content:
                messages.append((item['role'], content))
    return cwd, messages


def preview(source, root, ident):
    if source.startswith('workbuddy:'):
        title, cwd, messages = read_chat(root, ident)
        return markdown('WorkBuddy', title, cwd, messages)
    if source.startswith('codex:'):
        rows = db_rows(root / 'state_5.sqlite',
                       'SELECT title,cwd,rollout_path FROM threads WHERE id=?', (ident,))
        if not rows or not rows[0][2]:
            raise ValueError('未找到该 Codex 聊天的本地记录')
        title, cwd, path = rows[0]
        path = safe_path(root, Path(path))
        if path.suffix.lower() != '.jsonl':
            raise ValueError('这条 Codex 聊天使用压缩存储，请先在原窗口整理接续资料')
        _, messages = conversation((json.loads(s) for s in read_text(path).splitlines() if s.strip()), 'Codex')
        return markdown('Codex', title, cwd, messages)
    path = safe_path(root, root / ident)
    if source == 'imported':
        return read_text(path)
    cwd, messages = conversation((json.loads(s) for s in read_text(path).splitlines() if s.strip()), 'Claude Code')
    return markdown('Claude Code', messages[0][1][:80] if messages else path.stem, cwd, messages)


def chatgpt_export(data):
    mapping = data['mapping']
    node = data.get('current_node')
    seen = set()
    messages = []
    while isinstance(node, str) and node not in seen and node in mapping:
        seen.add(node)
        entry = mapping[node] or {}
        item = entry.get('message') or {}
        role = (item.get('author') or {}).get('role')
        body = item.get('content') or {}
        hidden = (item.get('metadata') or {}).get('is_visually_hidden_from_conversation')
        if not hidden and role in ('user', 'assistant') and body.get('content_type') == 'text':
            content = '\n'.join(part for part in body.get('parts', []) if isinstance(part, str)).strip()
            if content:
                messages.append((role, content))
        node = entry.get('parent')
    return list(reversed(messages))


def save_import(library, title, content):
    digest = hashlib.sha256(content.encode()).hexdigest()[:16]
    name = ''.join(char for char in title if char >= ' ' and char not in '<>:"/\\|?*')[:85].rstrip(' .') or '接续资料'
    target = library / f'{name} - {digest}.md'
    if target.exists():
        return target.name
    with tempfile.NamedTemporaryFile(dir=library, delete=False, mode='w', encoding='utf-8') as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target.name


def import_task(path, library):
    content = read_text(path)
    suffix = path.suffix.lower()
    if suffix == '.json':
        data = json.loads(content)
        exported = data if isinstance(data, list) else [data]
        if exported and all(isinstance(item, dict) and isinstance(item.get('mapping'), dict) for item in exported):
            documents = []
            for item in exported[:150]:
                messages = chatgpt_export(item)
                if messages:
                    title = str(item.get('title') or path.stem)
                    documents.append((title, markdown('ChatGPT', title, None, messages)))
            if not documents:
                raise ValueError('没有找到可导入的 ChatGPT 聊天')
            if len(exported) > 150:
                raise ValueError('单个文件最多导入 150 条聊天，请拆分后再试')
            library.mkdir(parents=True, exist_ok=True)
            return ', '.join(save_import(library, title, body) for title, body in documents)
        items = data.get('messages') if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError('JSON 需要包含 messages 列表，每条消息应有 role 和 content')
        messages = []
        for item in items:
            if not isinstance(item, dict):
                continue
            role = item.get('role') or (item.get('info') or {}).get('role')
            body = text_content(item.get('content') or item.get('parts')).strip()
            if role in ('user', 'assistant') and body:
                messages.append((role, body))
        content = markdown('导入文件', path.stem, None, messages)
    elif suffix not in ('.md', '.txt'):
        raise ValueError('请选择 Markdown、文本或聊天 JSON 文件')
    if not content.strip():
        raise ValueError('文件没有内容')
    library.mkdir(parents=True, exist_ok=True)
    return save_import(library, path.stem, content)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('action', choices=['sources', 'list', 'preview', 'import'])
    parser.add_argument('source', nargs='?')
    parser.add_argument('item', nargs='?')
    args = parser.parse_args()
    try:
        found = sources(args.config)
        if args.action == 'sources':
            value = [{'id': key, 'platform': platform, 'account': name, 'readable': root is not None}
                     for key, (platform, name, root) in found.items()]
        elif args.action == 'import':
            value = import_task(Path(args.source), found['imported'][2])
        else:
            root = found[args.source][2]
            if root is None:
                raise ValueError('已检测到客户端，可以从本平台导出文本后手动导入')
            value = list_tasks(args.source, root) if args.action == 'list' else preview(args.source, root, args.item)
        print(json.dumps(value, ensure_ascii=False))
        return 0
    except (ValueError, OSError, KeyError, TypeError, AttributeError, sqlite3.Error) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
