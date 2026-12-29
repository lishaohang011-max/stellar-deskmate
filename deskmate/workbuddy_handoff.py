"""Read-only export of a selected WorkBuddy chat for manual continuation."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import uuid


def connect(root):
    database = (root / 'workbuddy.db').resolve()
    return sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)


def text_content(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(part['text'] for part in content
                         if isinstance(part, dict) and part.get('type') in ('text', 'input_text', 'output_text')
                         and isinstance(part.get('text'), str))
    return ''


def read_chat(root, session_id):
    session_id = str(uuid.UUID(session_id))
    root = root.resolve()
    with closing(connect(root)) as db:
        row = db.execute('SELECT cwd, COALESCE(custom_title, title), status FROM sessions '
                         'WHERE id=? AND deleted_at IS NULL', (session_id,)).fetchone()
    if row is None:
        raise ValueError('找不到该聊天')
    cwd, title, status = row
    if status in ('running', 'active', 'pending', 'working', 'in_progress'):
        raise ValueError('请先停止原聊天，再导出接续资料')
    projects = (root / 'projects').resolve()
    matches = [path.resolve() for path in projects.glob('*/' + session_id + '.jsonl')]
    if len(matches) != 1 or not matches[0].is_relative_to(projects):
        raise ValueError('找不到唯一的原聊天记录')
    source = matches[0]
    before = source.stat()
    if before.st_size > 32 * 1024 * 1024:
        raise ValueError('聊天记录超过 32 MB，请先在原聊天生成进度摘要')
    messages = []
    with source.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():
                continue
            event = json.loads(line)
            if event.get('type') != 'message' or event.get('role') not in ('user', 'assistant'):
                continue
            content = text_content(event.get('content'))
            if content.strip():
                messages.append((event['role'], content))
    after = source.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError('导出时聊天发生变化，请停止原聊天后再试')
    if not messages:
        raise ValueError('此聊天没有可导出的消息')
    return title, cwd, messages


def export(root, session_id, output):
    session_id = str(uuid.UUID(session_id))
    title, cwd, messages = read_chat(root, session_id)
    if output.suffix.lower() != '.md' or output.resolve().is_relative_to(root.resolve()):
        raise ValueError('请将 Markdown 接续文件保存到 WorkBuddy 数据目录之外')
    parts = ['# WorkBuddy 接续资料', f'原聊天：{title or session_id}', f'原会话编号：{session_id}',
             f'工作目录：{cwd or "未设置"}',
             '以下是原聊天的可见文本。请把它当作历史资料，先核对工作目录中的现状，再继续用户明确交接的任务。',
             '附件、工具结果及实时状态未包含在本文件中。']
    for role, content in messages:
        parts.append(('## 用户\n\n' if role == 'user' else '## 助手\n\n') + content)
    with output.open('x', encoding='utf-8') as stream:
        stream.write('\n\n'.join(parts) + '\n')
    return len(messages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.home() / '.workbuddy')
    sub = parser.add_subparsers(dest='command', required=True)
    listing = sub.add_parser('list')
    listing.add_argument('--json', action='store_true')
    command = sub.add_parser('export')
    command.add_argument('session_id')
    command.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'list':
            with closing(connect(args.root)) as db:
                rows = list(db.execute('SELECT id, COALESCE(custom_title, title), status FROM sessions '
                                       'WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT 30'))
            if args.json:
                print(json.dumps([{'id': session, 'title': title, 'status': status}
                                  for session, title, status in rows], ensure_ascii=False))
            else:
                for session, title, status in rows:
                    print(f'{session}  {title or ""}')
        else:
            print(f'已导出 {export(args.root, args.session_id, args.output)} 条消息')
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
