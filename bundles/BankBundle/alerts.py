"""Email bank customers about posted savings transactions without initiating customer logins."""

from email.message import EmailMessage
import json
from pathlib import Path
import smtplib
import time

from initialize import CONFIG, core, progress

OPENING_TRANSACTIONS = {
    str(account['id']): progress['steps'].get('deposit:' + name, {}).get('resourceId', 0)
    for name, account in progress['accounts'].items()
}


def send(recipient, subject, body):
    mail = CONFIG['mail']
    message = EmailMessage()
    message['From'] = mail['username']
    message['To'] = recipient
    message['Subject'] = f"[{CONFIG['bankName']}] {subject}"
    message.set_content(body)
    with smtplib.SMTP(mail['host'], mail['port'], timeout=20) as smtp:
        smtp.login(mail['username'], mail['password'])
        smtp.send_message(message)


def notify(customer, cursors):
    client = progress['customers'][customer['id']]
    accounts = core(f'/clients/{client}/accounts').get('savingsAccounts', [])
    for account in accounts:
        key = str(account['id'])
        statement = core(f'/savingsaccounts/{key}?associations=transactions')
        if str(statement['clientId']) != str(client):
            continue
        suffix = str(statement['accountNo'])[-4:]
        currency = statement['currency']['code']
        transactions = sorted(statement.get('transactions', []), key=lambda tx: tx['id'])
        if key not in cursors:
            if key in OPENING_TRANSACTIONS:
                # Opening balances are part of the initial state, not new deposits.
                cursors[key] = OPENING_TRANSACTIONS[key]
            else:
                send(customer['email'], 'New account', f'{currency} account ending in {suffix} opened.')
                cursors[key] = 0
        for tx in transactions:
            if tx['id'] <= cursors[key]:
                continue
            kind = tx['transactionType']
            if not tx.get('reversed') and (kind.get('deposit') or kind.get('withdrawal')):
                label = 'Deposit' if kind.get('deposit') else 'Withdrawal'
                payment = (tx.get('paymentDetailData') or {}).get('paymentType') or {}
                if tx.get('externalId') and payment.get('name') == 'Simulation':
                    label = 'Card credit' if kind.get('deposit') else 'Card debit'
                amount = f"{tx['amount']:.2f} {currency}"
                send(customer['email'], f'{label} · {amount}',
                     f'Account ending in {suffix}. {label} of {amount}. Transaction #{tx["id"]}.')
            cursors[key] = tx['id']


if __name__ == '__main__':
    path = Path('/bank-state/alerts.json')
    cursors = json.loads(path.read_text()) if path.exists() else {}
    while True:
        previous = cursors.copy()
        for customer in CONFIG['initial']['customers']:
            if not customer.get('email'):
                continue
            try:
                notify(customer, cursors)
            except Exception as error:
                print('Bank notification retry:', type(error).__name__)
        if cursors != previous:
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(cursors))
            temporary.replace(path)
        time.sleep(30)
