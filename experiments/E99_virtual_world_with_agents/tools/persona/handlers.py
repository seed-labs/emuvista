"""Read a resident's own Markdown Wiki in their Agent container."""

from pathlib import Path
import re
from urllib.parse import unquote, urlsplit


PAGE_SIZE = 3500


def read(arguments, context):
    root = (Path(context.config['root']) / 'persona').resolve()
    link = urlsplit(arguments['path'])
    source = arguments.get('relative_to')
    base = (root / source).resolve().parent if source else root
    path = unquote(link.path)
    if link.scheme or link.netloc or link.query or Path(path).is_absolute():
        raise ValueError('Use a relative Wiki path or Markdown link')
    if not base.is_relative_to(root):
        raise ValueError('The reference page must be inside your personal Wiki')

    target = (base / path).resolve() if path else (root / (source or '')).resolve()
    if not target.is_relative_to(root) or target.suffix != '.md' or not target.is_file():
        raise ValueError('Choose an existing Markdown file inside your personal Wiki')

    content = target.read_text(encoding='utf-8')
    if link.fragment:
        heading = re.search(r'^## ' + re.escape(link.fragment) + r'[ \t]*$', content, re.M | re.I)
        if not heading:
            raise ValueError('The linked interview section was not found')
        content = re.split(r'^## ', content[heading.end():], maxsplit=1, flags=re.M)[0]
        content = heading[0] + content.rstrip()

    offset = arguments.get('offset', 0)
    end = offset + PAGE_SIZE
    result = {'path': target.relative_to(root).as_posix(), 'content': content[offset:end]}
    if end < len(content):
        result['next_offset'] = end
    return result
