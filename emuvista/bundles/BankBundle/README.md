# BankBundle

Apache Fineract with customer and Mifos staff websites, PostgreSQL databases, Redis and account initializer. Each container uses a SEED IP and the emulated router. SMTP/IMAP are supplied by an independent mailbox service.

| Built-in administrator | Password | Tenant |
| --- | --- | --- |
| `mifos` | `password` | `default` |

Administrator credentials are fixed.

```python
from emuvista.bundles.BankBundle import BankBundle

emu.render()
bank = BankBundle(emu, resolver='10.150.0.54')
bank.setInitialConfiguration('bank.json')
bank.addInternalNetwork('151', 'net0',
    [f'10.151.0.{i}' for i in range(10, 10 + len(bank.getContainers()))], '10.151.0.254')
bank.connectEmail(email)
bank.enableHostAccess(8444, staff_port=8446)
# Optional: bank.setSavePath('./bank-state')
compiler.addContainerBundle(bank)
```

Here `email` is an existing EmailBundle. Add it to the compiler before BankBundle.
`connectEmail(email, username=None)` records a mail partnership; during `configure()`,
BankBundle obtains its exported SMTP/IMAP connection and initializer dependency.
Call it again to add another mail provider. The first supplies outgoing SMTP;
initial customer verification chooses IMAP by the customer's email domain. The
sender defaults to `sender` in bank initialization data, or `bank@<first domain>`.
Banks sharing a sender initialize in order automatically. BankBundle does not
import EmailBundle; mail providers export domains, mailbox access and SMTP
connections. Mail clients use authenticated SMTP on 587 and IMAP on 143.

For an external server, use `connectEmail(host, username, password, port=587,
imap_port=143, initializer=None)` with its connection settings.

`setHostname(name)` selects the customer/API domain; configure DNS separately.
Customer and staff websites use HTTP. Host-mapped browser access remains available.

`setInitialConfiguration(path_or_dict)` accepts savings products and customers with accounts, opening balances and optional loans. Omit `customers` when there are no personal accounts. Customer `email` and `password` configure bank access. `emailPassword` lets the initializer complete native registration using that customer's real IMAP mailbox. Examples supply all identities and balances; the library supplies no sample customers. Existing passwords and mail are retained on resume.

`getAPIConnection()` exports staff API access. `getInitialAccount(id)` returns account ownership and currency metadata without customer passwords.

`payment.connectBank(bank)` records both sides of a partnership, using
`bank.connectPayment(payment)` internally. During `configure()`, BankBundle
registers the client's callbacks and OAuth access. `getOpenBankingConnection()` exports the
resulting connection to the payment application; pass its client ID when there
are multiple partners. Client configurations are generated separately in
`payment-clients.json`. Card payments directly withdraw from the authorized
bank account; no destination bank account or intermediary customer is created.
The Bundle classes do not import
one another. No customer card is linked by this declaration: users still sign in
and consent through the bank website.

Multiple payment partnerships require rebuilding the customized bank consumer
image, whose bootstrap reads the generated client list. Each debit records its
actual recipient, platform and description in bank history and the core
transaction note. Customers can read `/api/v1/card-payments`; third parties can
query their own debit at `/api/v1/openbanking/payments/{id}`.

The nine component roles are `gateway`, `core`, `core-db`, `bff`, `bff-db`, `frontend`, `redis`, `initialize`, `staff`, in address order. The customer gateway and staff website publish browser ports on `127.0.0.1`; other components stay inside the emulator. Pass `staff_port=None` to omit the staff host port. Emulated clients use HTTP on the gateway IP: customer APIs at `/api/v1/` and staff APIs at `/fineract-provider/api/v1/`. The staff IP serves the management website and the same staff API.

Without `setSavePath`, recompilation creates fresh storage outside `output`. Saved state includes both databases, Redis, initialization records, database credentials, JWT signing keys. Stop the stack before recompiling, and resume with the same configuration and addresses. Existing eight-component saved deployments can add the staff address without resetting their bank data.

Build the customized customer images from [docker_images](../../../docker_images/README.md): `handsonsecurity/emuvista-bank-consumer:1.0` and `handsonsecurity/emuvista-bank-frontend:1.0`. Sources use revision `ce2621c0fe76c28f58de5cf5627c49f20f5980ca`. The core image remains `apache/fineract:4a61d7c218413eca8310d30b098722047e891bb7`.

From the repository root:

```sh
docker compose -f docker_images/bank/compose.yml build
```

The staff website uses the public `openmf/web-app:1.14` image, pinned by digest in `DEFAULT_IMAGES`. It connects to the bundle's Fineract through its own HTTP proxy; no external demo backend is used. PostgreSQL, Redis, nginx and Python also use public images. Override references with `BankBundle(emu, images={role: reference})`. See [H22](../../../examples/H22_bank_service/README.md) for browser operations and the complete bank and email example.

Each entry in a customer's optional `cards` list has a unique `id`, `number` (16–19 digit
simulated Luhn-valid number), `account` (one of that customer's account IDs),
`expires` (`YYYY-MM`) and optional `status` (`active` or `blocked`). The bank
currently issues only debit cards, so `type` defaults to `debit`. Cards are
initialized in the bank database. Balances remain in their linked Fineract
accounts. Multiple cards can reference separate accounts or the same account.
The bank checks holder identity, expiry, status and card-scoped consent on access
and payment. Existing configurations without cards retain basic banking. See
[H99](../../../examples/H99_virtual_world/) for multi-bank, multi-card usage.

The customer website shows card numbers on Summary, Savings and account
detail pages, with a copy button. `GET /api/v1/cards` returns only the signed-in
bank customer's cards and their account numbers, balances, status and expiry.
Card authorization exposes the last four digits. Payment can check card
availability and initiate payments. Only partners registered with
`read_card_balance=True`, such as Stock, can request a balance, and the
customer must grant that permission. Multiple cards may share one account.

## Agent tools

Before compilation, `bank.addCustomer(customer)` adds an initial customer using
the same fields as an entry in the initial configuration's `customers` list.

DSH installs one [Skill](app/skill/SKILL.md) per bank, such as `south-bank` or
`north-bank`. Each has its own login session. Run commands from that bank's
Skill directory. When prompted, run `scripts/bank.py login --email ADDRESS`
and supply the bank password on standard input. Read the latest verification
email tagged with the bank name, then supply the code on standard input to
`scripts/bank.py verify-email`.

```sh
scripts/bank.py accounts
scripts/bank.py cards
scripts/bank.py balance --card 0042
scripts/bank.py transactions
scripts/bank.py transactions --account 0000017 --direction in
scripts/bank.py transactions --card 0042 --direction out
scripts/bank.py savings-products
scripts/bank.py open-account --currency USD
scripts/bank.py issue-card --account 0000017
```

`savings-products` lists deposit products and their nominal annual interest rates.
When several products share a currency, `open-account` shows the choices before
opening an account. In H22, for example, choose between USD Checking (0%) and
USD Savings (3%) by adding `--product "USD Checking"` or `--product "USD Savings"`.

`cards` lists the full simulated card number, type, linked account, currency,
status and expiry. Monitor shows full simulated card numbers in Bank Skill
calls. `balance --card 0042` reports the card status, linked account number,
book balance and available funds. Blocked and expired cards still show the
account balances with a warning that the card cannot pay.

`transactions` covers all deposit accounts at the selected bank. Use `--account`
for an account's entire history, including deposits and all linked cards, or
`--card` for activity on one card. It combines posted entries and card requests
so each card debit appears once. Only posted movements count toward `--direction`.
The default page contains up to 10 entries. Pass `nextBefore` to `--before` with
the same filters for the next page. See the [Skill](app/skill/SKILL.md) for filters.

One bank login can manage several deposit accounts. `accounts` shows each
balance once, with the last four digits of all cards linked to it. Opening
an account creates a separate balance. Use its full account number to request
a debit card. If the account already has an active card, `issue-card` returns
`confirmation_required` and the existing card endings. Add `--additional` to
request another card sharing that account's currency and balance.

If several cards end in the same four digits, enter the full number. The app
looks up internal IDs and retains the request UUID for an unconfirmed application.
LangChain selects the bank by its alias in `accounts.bank`. Loan tools are not implemented.

## Runtime registration and accounts

The customer website's **Register** page creates a new bank customer and uses the
existing email OTP flow. No customer ID or initial JSON entry is needed. After
verification and login, **Savings → Open account** opens an empty account; the
account detail page has **Apply for a debit card**. Several accounts and cards may
belong to the same customer. Existing customer identity registration remains at
`/register-existing`.

The simulation approves and activates new accounts immediately. Opening an
account or issuing a card never deposits funds. Staff use the existing Fineract
**Deposit** action with payment type **Simulation** to put money into an account.

| API | Request |
| --- | --- |
| `POST /api/v1/registration/open` | `firstName`, `lastName`, `email`, `password` |
| `POST /api/v1/registration/otp/send` | `registrationId`, `deliveryMethod: "email"` |
| `POST /api/v1/registration/otp/verify` | `registrationId`, `token` |
| `GET /api/v1/customer-accounts/products` | Product ID, name, currency and `nominalAnnualInterestRate` in percent |
| `POST /api/v1/customer-accounts` | `id` (UUID), `productId` |
| `POST /api/v1/cards` | `id` (UUID), `accountId` |
| `GET /api/v1/transactions` | Customer history filtered by `account`, `cardId`, `direction`, `from`, `to`, `payee`, `keyword` or `status`. Page with `limit` and `before`. |

Account/card requests use the customer's normal bank session and device fingerprint.
Reuse the same UUID and body after an uncertain response; another application uses
a new UUID. Ownership is checked by the backend.
