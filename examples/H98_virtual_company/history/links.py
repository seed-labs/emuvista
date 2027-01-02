"""Compile the reviewed topics and cross-application references from the shared snapshot."""

from collections import defaultdict
import json
from pathlib import Path


def index_links(db, tables):
    rules = json.loads((Path(__file__).parents[1] / 'deception_chain' / 'review_topics.json').read_text())
    pages = {p['ticket']: p['key'] for p in tables['knowledge']}
    projects = {t['ticket']: tables['projects'][t['project']] for t in tables['tasks']}
    ticket_by_order = {t['order']: t['key'] for t in tables['tickets']}
    if len(ticket_by_order) != len(tables['tickets']):
        raise ValueError('An order cannot identify a unique historical ticket')
    messages = defaultdict(list)
    for message in tables['messages']:
        ticket = message.get('ticket') or ticket_by_order.get(message.get('order'))
        if ticket:
            messages[ticket].append(message['key'])
    db.execute("""CREATE TABLE review_sources(
        ticket TEXT PRIMARY KEY REFERENCES tickets(key), article TEXT UNIQUE, context TEXT NOT NULL)""")
    db.execute('CREATE TABLE chat_links(message TEXT PRIMARY KEY, ticket TEXT NOT NULL REFERENCES tickets(key))')
    db.executemany('INSERT INTO chat_links VALUES(?,?)',
                   ((mid, key) for key, ids in messages.items() for mid in ids))
    db.execute("""CREATE VIEW order_references AS
        SELECT key AS alias, order_id FROM tickets
        UNION ALL SELECT article, order_id FROM review_sources r JOIN tickets t ON t.key=r.ticket
            WHERE article IS NOT NULL
        UNION ALL SELECT message, order_id FROM chat_links c JOIN tickets t ON t.key=c.ticket""")
    for ticket in tables['tickets']:
        key = ticket['key']
        topic = ticket['title'].split(' · ', 1)[1].split(' [', 1)[0]
        intent, first, second = rules['topics'][topic]
        context = dict(topic=topic, area=rules['labels'][intent], checks=[first, second],
                       closed=ticket['closed'], assignee=ticket['assignee'],
                       project=projects.get(key), messages=messages[key])
        db.execute('INSERT INTO review_sources VALUES(?,?,?)',
                   (key, pages.get(key), json.dumps(context, ensure_ascii=False)))
