#!/opt/emuvista-agent/venv/bin/python -I
"""Use the resident's marketplace, one command at a time."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

from emuvista_agent.outcome import ToolOutcomeError
from emuvista_tools_shop.client import LOGIN_HINT, Shop, ShopError

CONFIG = Path('/etc/emuvista-agent/config.json')


class ShopParser(argparse.ArgumentParser):
    def error(self, message):
        if sys.argv[1:2] == ['login']:
            raise ShopError('Login takes only a shop email on the command line.', LOGIN_HINT)
        if message.startswith('the following arguments are required:') and message.endswith(': --content'):
            raise ShopError('A download is required.', 'Add --content - and supply the text buyers will receive on standard input.')
        # Never echo arbitrary input, which may include a misplaced password.
        if message.startswith('the following arguments are required:'):
            reason = 'Missing ' + message.split(': ')[-1] + '.'
        elif 'invalid int value' in message:
            reason = 'Use a whole number for ' + message.split(':')[0].removeprefix('argument ') + '.'
        elif message.startswith('argument --status:'):
            reason = 'Unknown order status.'
        else:
            reason = 'Unknown shop command or unexpected arguments.'
        raise ShopError(reason, ' '.join(self.format_usage().split()[1:]).replace(' [-h]', ''))


def parser():
    root = ShopParser(prog='scripts/shop.py', description=__doc__, allow_abbrev=False)
    commands = root.add_subparsers(dest='command', required=True)

    def action(name, help_text):
        cmd = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        cmd.add_argument('--instance', help='Shop name if several marketplaces are installed.')
        return cmd

    action('login', 'Supply your shop password on standard input.').add_argument('--email', required=True)
    action('logout', 'End your shop session.')
    for name, text in [('catalog', 'Browse public listings.'), ('my_products', 'See your listings, including withdrawn ones.'),
                       ('orders', 'See your purchases.'), ('sales', 'See orders received by your store.')]:
        cmd = action(name, text)
        cmd.add_argument('--limit', type=int, default=10)
        cmd.add_argument('--page', type=int, default=1)
        if name in ('orders', 'sales'):
            cmd.add_argument('--status', choices=('unpaid', 'processing', 'paid', 'cancelled', 'failed', 'refunded'))
        else:
            cmd.add_argument('--keyword')
            cmd.add_argument('--min-price')
            cmd.add_argument('--max-price')
            if name == 'catalog':
                cmd.add_argument('--store')
    action('product', 'Read a public listing.').add_argument('product', type=int)
    order = action('order', 'Create an unpaid order. Repeat --product for additional items.')
    order.add_argument('--product', required=True, action='append', type=int)
    order.add_argument('--quantity', action='append', type=int, help='One per product, in the same order. Default 1.')
    order.add_argument('--buy-again', action='store_true', help='Confirm an intentional repeat purchase after a reminder.')
    action('checkout', 'Review the order and total without paying.').add_argument('--order', type=int, required=True)
    pay = action('pay', 'Confirm payment using your wallet balance or a linked bank card.')
    pay.add_argument('--order', type=int, required=True)
    pay.add_argument('--bank', help='Name shown in Payment cards.')
    pay.add_argument('--card', help='Last four digits, or full number if ambiguous.')
    for name, text in [('order_details', 'Check one purchase.'), ('sale_details', 'Check one sale.'),
                       ('cancel', 'Cancel an unpaid order and close its checkout.')]:
        action(name, text).add_argument('order', type=int)
    action('downloads', 'List unlocked text downloads.')
    action('read_download', 'Read a purchased text download.').add_argument('product', type=int)

    action('store', 'Check your store and receiving wallet.')
    action('open_store', 'Open a store.').add_argument('--name', required=True)
    bind = action('bind_wallet', 'Connect your signed-in Payment wallet to receive sales.')
    bind.add_argument('--confirm', metavar='WALLET_NUMBER', help='Confirm a switch using the proposed wallet number.')
    for cmd in (bind, pay):
        cmd.add_argument('--wallet', help='Wallet name or number if more than one matches.')
        cmd.add_argument('--payment-instance', help='Payment app if several are installed.')
    for name, text in [('publish', 'List a text download.'), ('edit_product', 'Update your product listing or download.')]:
        cmd = action(name, text)
        cmd.add_argument('--title', required=name == 'publish')
        cmd.add_argument('--price', required=name == 'publish', help='Price in store currency, e.g. 3.50.')
        cmd.add_argument('--description', help='Public product description.')
        cmd.add_argument('--content', required=name == 'publish', help='Download text, up to 64 KiB. Use - to read it from stdin.')
        if name == 'edit_product':
            cmd.add_argument('product', type=int)
    action('withdraw', 'Stop selling a listing. Existing downloads remain available.').add_argument('product', type=int)
    action('relist', 'Offer a withdrawn listing for sale again.').add_argument('product', type=int)
    return root


def operate(settings, command, args):
    providers = settings['tool_config']['shop']
    name = args.get('instance') or (next(iter(providers)) if len(providers) == 1 else None)
    if name not in providers:
        raise ShopError('Choose a marketplace.', 'Use --instance with one of: ' + ', '.join(providers))
    shop = Shop(providers[name], settings['identity'])
    if command == 'login':
        return shop.login(args['email'].strip(), sys.stdin.readline().rstrip('\r\n'))
    if command == 'logout':
        return shop.logout()
    if command not in ('catalog', 'product') or shop.session.is_file():
        shop.signed_in()
    for field in ('name', 'title', 'bank', 'card', 'wallet', 'confirm'):
        if field in args and not args[field].strip():
            raise ShopError(f'Empty --{field}.', f'Supply a value for --{field}. Run scripts/shop.py {command} --help for details.')
    if 'page' in args and (not 1 <= args['limit'] <= 100 or args['page'] < 1):
        raise ShopError('Invalid page or page size.', 'Start with --page 1 and use --limit 1 to 100.')
    if 'order' in args and args['order'] < 1:
        raise ShopError('Invalid order number.', 'Choose a positive number from orders or sales.')
    if 'product' in args:
        products = args['product'] if command == 'order' else [args['product']]
        if any(number < 1 for number in products):
            raise ShopError('Invalid product number.', 'Use a positive product number from the listing.')
    if command == 'order':
        quantities = args.get('quantity', [1] * len(products))
        if len(quantities) != len(products):
            raise ShopError('Products and quantities do not match.',
                            'Use one --quantity per --product or omit all quantities for one of each.')
        args = {**args, 'items': [{'product': p, 'quantity': q} for p, q in zip(products, quantities)]}
    if 'content' in args:
        content = sys.stdin.read(65537) if args['content'] == '-' else args['content']
        if not content.strip():
            raise ShopError('Download text is empty.', 'Use --content - and supply the text buyers will receive on standard input.')
        if len(content.encode()) > 65536:
            raise ShopError('Download text is too long.', 'Supply at most 64 KiB of UTF-8 text.')
        args = {**args, 'content': content}

    def payment(group):
        if not settings['tool_config'].get('payment'):
            raise ShopError('Payment is not installed.', 'Use a device with a Payment app for this operation.')
        from emuvista_tools_payment.client import PaymentSession
        session = PaymentSession(settings, args.get('payment_instance'))
        return session.connection(group=group, wallet=args.get('wallet'))

    return shop.operate(command, args, payment)


def failure(error, command):
    if isinstance(error, ShopError):
        return {'error': str(error), 'hint': error.result['hint']}
    if isinstance(error, ToolOutcomeError):
        hint = error.result['hint']
        if '--instance' in hint:
            hint = hint.replace('--instance', '--payment-instance')
        else:
            hint = 'Use the Payment Skill. ' + hint
        return {'error': str(error), 'hint': hint}
    if command == 'order':
        return {'error': 'Order creation could not be confirmed.',
                'hint': 'Check orders. To recover the submission, repeat the same products and quantities.'}
    if command in ('pay', 'cancel'):
        return {'error': 'Order status could not be verified.',
                'hint': 'Check order_details and Payment transactions. Do not pay again while the outcome is uncertain.'}
    if command in ('publish', 'edit_product', 'withdraw', 'relist', 'open_store', 'bind_wallet'):
        return {'error': 'Store change could not be confirmed.',
                'hint': 'Check store and my_products before repeating the change.'}
    return {'error': 'The shop did not respond as expected.', 'hint': 'Check your connection and try again later.'}


def main():
    started = monotonic()
    settings = json.loads(CONFIG.read_text())
    command, args = 'command', {}
    try:
        args = {k: v for k, v in vars(parser().parse_args()).items() if v is not None}
        command = args.pop('command')
        result = operate(settings, command, args)
    except Exception as error:
        result = failure(error, command)

    # Credentials and receipt internals never enter the command arguments or public result.
    entry = {'event': 'tool_call', 'source': 'agent', 'tool': 'shop.' + command,
             'agent': settings['identity'], 'run_id': os.getenv('DSH_EMUVISTA_RUN_ID'),
             'call_id': uuid4().hex, 'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
             'duration_ms': round((monotonic() - started) * 1000), 'arguments': args,
             'result': result, 'status': 'error' if 'error' in result else 'success'}
    if 'error' in result:
        entry['error'] = result['error']
    try:
        with open(settings['framework']['log_path'], 'ab', buffering=0) as log:
            log.write((json.dumps(entry, ensure_ascii=False) + '\n').encode())
    except OSError:
        print('Could not write the shop activity log.', file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False))
    return int('error' in result)


if __name__ == '__main__':
    raise SystemExit(main())
