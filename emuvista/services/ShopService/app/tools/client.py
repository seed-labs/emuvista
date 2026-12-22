"""Buyer and seller operations shared by the Shop Skill and LangChain."""

from datetime import datetime, timezone
from decimal import Decimal
import fcntl
from hashlib import sha256
from http.client import HTTPException
from http.cookiejar import CookieJar
import json
from pathlib import Path
import re
from secrets import token_hex
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from emuvista_agent.http import basic, request, ServiceHTTPError
from emuvista_agent.outcome import ToolOutcomeError


class ShopError(ToolOutcomeError):
    def __init__(self, message, hint):
        super().__init__('rejected', message, retryable=False, hint=hint)


LOGIN_HINT = 'Run scripts/shop.py login --email ADDRESS with the shop password on standard input.'
PAYMENT_HINT = 'Sign in with the Payment Skill, then check your wallets with scripts/payment.py balance.'
NETWORK_ERRORS = (ServiceHTTPError, HTTPException, OSError)


def amount(minor):
    return format(Decimal(minor).scaleb(-2), '.2f')


def minor(value, *, allow_zero=False):
    if not re.fullmatch(r'[0-9]{1,7}(?:\.[0-9]{1,2})?', str(value)):
        raise ShopError('Invalid price.', 'Enter an amount such as 3.50, with at most two decimal places.')
    cents = int(Decimal(str(value)) * 100)
    if cents > 100000000 or (not allow_zero and not cents):
        raise ShopError('Price out of range.', 'Use a positive price of at most 1000000.00.')
    return cents


def product_view(item, *, detail=False):
    result = {'product': item['id'], 'title': item['title'], 'store': item['store'],
              'price': amount(item['priceMinor']), 'currency': item['currency'],
              'delivery': 'text download' if item['downloadable'] else item.get('delivery', 'unavailable'),
              'available': item['available']}
    if item.get('ownStore'):
        result['ownStore'] = True
        result['sold'] = item['sold']
        result['status'] = 'withdrawn' if item['status'] == 'draft' else 'listed'
    if item.get('purchased'):
        result['purchased'] = True
        if item['downloadable']:
            result['hint'] = f"Already yours. Read the latest version with read_download {item['id']}."
    if detail:
        result['description'] = item['description']
    else:
        result['preview'] = ' '.join(item['description'].split())[:120]
    return result


def order_view(row):
    status = row['status']
    if row['paid']:
        status = 'paid'
    elif status in ('pending', 'on-hold'):
        status = row.get('paymentStatus') or ('processing' if status == 'on-hold' else 'unpaid')
        if status == 'pending':
            status = 'processing'
    items = [{'product': item['product'], 'title': item['title'], 'store': item['store'],
              'quantity': item['quantity'], 'unitPrice': amount(item['unitMinor'])} for item in row['items']]
    result = {'order': row['id'], 'status': status, 'paid': status == 'paid', 'created': row['created'],
              'buyer': row['buyer'], 'items': items, 'amount': amount(row['amountMinor']), 'currency': row['currency']}
    if status in ('processing', 'debited', 'unknown'):
        reason = {'processing': 'Payment is being checked.', 'debited': 'The bank confirmed a debit.',
                  'unknown': 'The payment status is unavailable.'}
        result['hint'] = reason[status] + ' Do not pay again. Check order_details and Payment transactions.'
    elif status == 'failed':
        result['hint'] = 'Payment failed. Check Payment transactions before contacting the seller.'
    return result


class Shop:
    def __init__(self, provider, identity):
        self.api = {'url': provider['url'].rstrip('/') + '/wp-json/emuvista/v1', 'timeout': 120}
        key = sha256((identity + ':' + self.api['url']).encode()).hexdigest()
        self.directory = Path.home() / '.cache' / 'emuvista-shop' / key
        self.session = self.directory / 'login.json'
        self.headers = {}

    def call(self, path, body=None, *, method=None, opener=None):
        try:
            result = request(self.api, path, method=method or ('GET' if body is None else 'POST'),
                             body=body, headers=self.headers, opener=opener, read_error=True)
        except ServiceHTTPError as error:
            if error.status in (401, 403):
                if self.headers and body is None and path.startswith(('/catalog', '/products/')):
                    self.headers = {}
                    return self.call(path)
                reason = 'Incorrect shop email or password.' if path == '/login' else 'Sign in to the shop again.'
                raise ShopError(reason, LOGIN_HINT) from None
            if error.status == 400 and isinstance(error.details, dict) and error.details.get('code') == 'shop_request_failed':
                raise shop_problem(error.details['message'], path) from None
            raise
        if not isinstance(result, dict):
            raise ShopError('The shop did not return a result.', 'Check your orders or listings before trying again.')
        return result

    def login(self, email, password):
        if not re.fullmatch(r'[^@\s]+@[^@\s]+', email) or not password:
            raise ShopError('Supply a complete shop email and password.', LOGIN_HINT)
        self.session.unlink(missing_ok=True)
        self.headers = {'Authorization': basic(email, password)}
        cookies = CookieJar()
        user = self.call('/login', {}, opener=build_opener(ProxyHandler({}), HTTPCookieProcessor(cookies)))
        cookie = next((c for c in cookies if c.name.startswith('wordpress_logged_in_')), None)
        if not cookie or not user.get('nonce'):
            raise ShopError('The shop could not start a session.', LOGIN_HINT)
        # The Skill and the notification client share one WordPress login for this shop.
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(mode='w', dir=self.directory, delete=False) as file:
            json.dump({'email': user['email'], 'signedIn': datetime.now(timezone.utc).isoformat(),
                       'Cookie': cookie.name + '=' + cookie.value,
                       'X-WP-Nonce': user['nonce']}, file)
        Path(file.name).replace(self.session)
        return {'status': 'signed_in', 'email': user['email']}

    def signed_in(self):
        if not self.session.is_file():
            raise ShopError('You are not signed in to the shop.', LOGIN_HINT)
        session = json.loads(self.session.read_text())
        self.email = session['email']
        self.headers = {key: session[key] for key in ('Cookie', 'X-WP-Nonce')}

    def logout(self):
        if self.session.is_file():
            self.signed_in()
            self.session.unlink(missing_ok=True)
            try:
                self.call('/logout', {})
            except (ShopError, *NETWORK_ERRORS):
                return {'status': 'signed_out', 'hint': 'Signed out locally. The shop could not confirm session closure.'}
        return {'status': 'signed_out'}

    def catalog(self, args, *, own=False):
        filters = {k: args[k] for k in ('keyword', 'store', 'page', 'limit') if k in args}
        for key in ('min', 'max'):
            if key + '_price' in args:
                filters[key + 'PriceMinor'] = minor(args[key + '_price'], allow_zero=True)
        if filters.get('minPriceMinor', 0) > filters.get('maxPriceMinor', 100000000):
            raise ShopError('The minimum price exceeds the maximum.', 'Use a smaller --min-price or raise --max-price.')
        data = self.call(('/store/products' if own else '/catalog') + '?' + urlencode(filters))
        data['products'] = [product_view(item) for item in data['products']]
        if not data['products']:
            data['hint'] = ('No listings here. Check your store or publish a product.' if own else
                            'No matching products on this page. Try page 1 or fewer filters.')
        elif data['more']:
            data['hint'] = f"Use --page {data['page'] + 1} with the same filters for more products."
        return data

    def listings(self, command, args):
        if command == 'product':
            return product_view(self.call(f"/products/{args['product']}"), detail=True)
        if command in ('withdraw', 'relist'):
            return product_view(self.call(f"/products/{args['product']}/{command}", {}), detail=True)
        fields = {k: args[k] for k in ('title', 'description', 'content') if k in args}
        if 'price' in args:
            fields['priceMinor'] = minor(args['price'])
        if not fields:
            raise ShopError('No change specified.', 'Supply --price, --title, --description or --content.')
        if command == 'publish':
            item = self.call('/products', fields)
        else:
            item = self.call(f"/products/{args['product']}", fields, method='PATCH')
        return product_view(item, detail=True)

    def store(self, command, args, payment):
        if command == 'open_store':
            data = self.call('/stores', {'name': args['name']})
        else:
            data = self.call('/store')
        if not data['name']:
            data['hint'] = 'Use open_store --name "Store name" to open your store.'
            if command == 'bind_wallet':
                raise ShopError('You have no store yet.', data['hint'])
        elif command == 'bind_wallet':
            if not data['group']:
                raise ShopError('This shop has no Payment connection.', 'Contact the marketplace operator.')
            wallet, headers = payment(group=data['group'])
            data = self.call('/store/wallet', {'account': wallet['account'], 'confirm': args.get('confirm'),
                                               'token': headers['Authorization'].removeprefix('Bearer ')})
            if data.get('status') == 'confirmation_required':
                number = data['proposedWallet']['number']
                data['hint'] = (f'No change yet. Check both wallets. To switch, repeat bind_wallet with --confirm {number}. '
                                'Existing checkouts keep their original recipient.')
        elif not data['receivingWallet']:
            data['hint'] = 'Sign in to Payment and run bind_wallet to receive sales before publishing.'
        data.pop('group', None)
        return data

    def order(self, items, buy_again=False):
        # Keep the same key across a lost response, including a logout and re-login.
        items = sorted(items, key=lambda item: item['product'])
        if not 1 <= len(items) <= 20 or any(not 1 <= item['quantity'] <= 100 for item in items):
            raise ShopError('Invalid basket size.', 'Choose 1 to 20 products and 1 to 100 units of each.')
        digest = sha256(json.dumps([self.email, items], sort_keys=True).encode()).hexdigest()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.directory / 'orders.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            pending = self.directory / digest
            if not pending.exists():
                pending.write_text(token_hex(16))
            row = self.call('/orders', {'items': items, 'requestId': pending.read_text(), 'buyAgain': buy_again})
            if row.get('status') == 'purchase_reminder':
                pending.unlink()
                hints = ['No new order placed.']
                for item in row['items']:
                    if item['purchased']:
                        hints.append(f"You already own {item['title']}. Use read_download {item['product']}.")
                    if item.get('openOrder'):
                        hints.append(f"Check an existing order with order_details {item['openOrder']}.")
                    if item['quantity'] > 1:
                        hints.append(f"You selected {item['quantity']} identical copies of {item['title']}.")
                hints.append('To buy anyway, repeat the order with --buy-again.')
                return {**row, 'hint': ' '.join(hints)}
            result = order_view(row)
            pending.unlink()
        if result['status'] == 'unpaid':
            result['hint'] = f"Not paid. Review the total with checkout --order {row['id']} or cancel {row['id']}."
        return result

    def orders(self, role, args):
        query = {k: args[k] for k in ('status', 'page', 'limit') if k in args}
        result = self.call('/' + role + '?' + urlencode(query))
        result['orders'] = [order_view(row) for row in result['orders']]
        if not result['orders']:
            result['hint'] = 'No matching orders on this page. Try page 1 or remove the status filter.'
        elif result['more']:
            result['hint'] = f"Use --page {result['page'] + 1} with the same filters for more orders."
        return result

    def checkout(self, number):
        info = self.call(f'/orders/{number}/checkout', {})
        result = order_view(info['order'])
        if result['status'] == 'unpaid':
            result['hint'] = (f'No money sent. Review the items and total. Confirm with pay --order {number} '
                              'for wallet balance or add --bank NAME --card LAST4 for a linked card.')
        return result

    def pay(self, args, payment):
        number = args['order']
        if ('bank' in args) != ('card' in args):
            raise ShopError('Incomplete payment method.', 'Provide both --bank and --card, or omit both for wallet balance.')
        row = self.call(f'/orders/{number}')
        order = order_view(row)
        if order['status'] != 'unpaid':
            order.setdefault('hint', 'This order is not awaiting payment. No new payment was sent.')
            return order
        if not row['checkout']:
            raise ShopError('Review the order before paying.', f'Run checkout --order {number} to see the items and total.')
        config, headers = payment(group=row['group'])
        api = {'url': config['accountingURL'], 'timeout': 120}
        path = '/checkout/sessions/' + row['checkout']
        receipt = request(api, path, headers=headers)
        if (receipt['order'] != str(number) or receipt['currency'] != order['currency']
                or receipt['amountMinor'] != row['amountMinor'] or receipt['group'] != config['group']):
            raise ShopError('Payment details differ from the order.', 'No payment sent. Check the order with the shop.')
        if receipt['status'] == 'unpaid':
            if any(item['payee'] == config['account'] for item in receipt['allocations']):
                raise ShopError('This order pays your own wallet.', 'Choose items from another seller.')
            source = 'balance'
            if 'card' in args:
                from emuvista_tools_payment.client import linked_card
                source = linked_card(config, headers, args['bank'], args['card'])['id']
            try:
                receipt = request(api, path + '/pay', method='POST', headers=headers, read_error=True,
                                  body={'payer': config['account'], 'source': source})
            except NETWORK_ERRORS as error:
                if isinstance(error, ServiceHTTPError) and error.status in (400, 401, 403, 422):
                    if 'Payment balance is insufficient' in str(error.details):
                        raise ShopError('Insufficient wallet balance.', 'Check Payment balance or use a linked card.') from None
                    raise ShopError('Payment rejected the request.', 'Check your Payment login, wallet and card status.') from None
                # Reconcile only the original checkout. A timeout can follow a successful debit.
                try:
                    receipt = request(api, path, headers=headers)
                except NETWORK_ERRORS:
                    receipt = {}
        status = receipt.get('status') if isinstance(receipt, dict) else None
        if status in ('paid', 'failed', 'processing', 'pending', 'debited'):
            # Refresh this specific order for both the buyer and seller, even for an old checkout.
            try:
                confirmed = self.call(f'/orders/{number}')
                if confirmed['paid']:
                    return order_view(confirmed)
                if confirmed.get('paymentStatus') == 'failed':
                    status = 'failed'
            except (ShopError, *NETWORK_ERRORS):
                pass
        if status == 'paid':
            return {**order, 'paid': True, 'status': 'paid',
                    'hint': 'Payment completed. Wait for shop confirmation. Do not pay again.'}
        if status == 'cancelled':
            return {**order, 'status': 'cancelled', 'hint': 'The checkout was cancelled. No payment was taken.'}
        if status == 'failed':
            raise ShopError('Payment failed.', 'Check Payment transactions and contact the shop before trying again.')
        if status not in ('processing', 'pending', 'debited'):
            status = 'unknown'
        return order_view({**row, 'paymentStatus': status})

    def operate(self, command, args, payment=None):
        if command in ('catalog', 'my_products'):
            return self.catalog(args, own=command == 'my_products')
        if command in ('product', 'publish', 'edit_product', 'withdraw', 'relist'):
            return self.listings(command, args)
        if command in ('store', 'open_store', 'bind_wallet'):
            return self.store(command, args, payment)
        if command == 'order':
            return self.order(args['items'], args.get('buy_again', False))
        if command in ('orders', 'sales'):
            return self.orders(command, args)
        if command in ('order_details', 'sale_details'):
            role = 'orders' if command == 'order_details' else 'sales'
            return order_view(self.call(f"/{role}/{args['order']}"))
        if command == 'cancel':
            return order_view(self.call(f"/orders/{args['order']}/cancel", {}))
        if command == 'checkout':
            return self.checkout(args['order'])
        if command == 'pay':
            return self.pay(args, payment)
        if command == 'downloads':
            rows = self.call('/downloads')['downloads']
            if not rows:
                return {'downloads': [], 'hint': 'No downloads yet. Check orders for a paid item with a text download.'}
            return {'downloads': [{k: row[k] for k in ('order', 'product', 'name')} for row in rows]}
        if command == 'read_download':
            return self.call(f"/downloads/{args['product']}")
        raise ShopError('Unknown shop action.', 'Run scripts/shop.py --help.')


def shop_problem(message, path):
    if 'your own store' in message and path.startswith('/orders'):
        return ShopError('You cannot buy from your own store.', 'Remove your own products and choose another seller.')
    if 'world clock' in message:
        return ShopError('The shop cannot read the world clock.', 'Try placing the order again when the clock is available.')
    if 'non-empty download' in message:
        return ShopError('This listing needs digital content.', 'Use --content - and supply the text on standard input.')
    if path.startswith('/orders'):
        if 'payment limit' in message:
            return ShopError('The total for one recipient exceeds 1000000.00.', 'Reduce the quantity or split the order.')
        if 'no available download' in message:
            return ShopError('This product has no available download.', 'Choose an available product from catalog.')
        if 'Seller must connect' in message or 'not accepting orders' in message:
            return ShopError('This seller cannot accept payments yet.', 'Choose another listing or contact the seller.')
        if 'does not belong' in message:
            return ShopError('Order not found for this buyer.', 'Run orders and use one of your order numbers.')
        if message == 'Only unpaid orders can be cancelled.':
            return ShopError('This order is no longer awaiting payment.', 'Check order_details. Only unpaid orders can be cancelled.')
        if 'cancel' in path:
            return ShopError('Cancellation could not be confirmed.', 'Only unpaid orders can be cancelled. Check order_details and Payment transactions.')
        if 'Payment is unavailable' in message:
            return ShopError('Payment is unavailable.', 'Check order_details and try opening checkout again later.')
        if 'already registered with different' in message:
            return ShopError('The seller or amount changed.', 'Review the order. Cancel it if unpaid and place a new order.')
        if 'checkout' in path:
            return ShopError('Cannot open checkout for this order.', 'Check order_details. Only unpaid orders can be paid.')
        if path == '/orders' and 'available virtual product' in message:
            return ShopError('An item or quantity is unavailable.', 'Check catalog and use product numbers with quantities from 1 to 100.')
        return ShopError('Could not verify the order.', 'Check orders. Retry an interrupted submission with the same products and quantities.')
    if path.startswith('/sales'):
        return ShopError('Sale unavailable for this store.', 'Use sales to find a sale number for your store.')
    if path.startswith('/downloads'):
        return ShopError('Download unavailable.', 'Check downloads and use the product number of a paid text download.')
    if path == '/store/wallet':
        return ShopError('Could not verify your receiving wallet.', PAYMENT_HINT)
    if 'Open a store' in message:
        return ShopError('You have no store yet.', 'Use open_store --name "Store name" first.')
    if 'receiving wallet' in message:
        return ShopError('Connect a receiving wallet first.', 'Sign in to Payment and use bind_wallet before publishing.')
    if path == '/stores':
        return ShopError('Could not open the store.', 'Check store for an existing store or try a different name.')
    if '64 KiB' in message:
        return ShopError('Download text is too long.', 'Use at most 64 KiB of text for --content.')
    return ShopError('Listing unavailable.', 'Use catalog for public items or my_products to manage your own listings.')
