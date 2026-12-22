# Simulated domain purchase

`domain_purchase.purchase` performs a one-year FOSSBilling domain checkout,
submits its signed FakePayment confirmation once, and verifies a paid invoice
and active registrar order. It follows the existing H12 customer API workflow.
It does not buy DNS hosting, set nameservers, add records, or prove Registry/DNS
propagation. Only configured second-level suffixes are accepted (.com/.net in H12).

Arguments: `domain` and `max_amount_minor` (USD cents in H12). The payment limit
is checked against the signed form amount before confirmation. Checkout happens
first, so an over-limit request leaves an unpaid order/invoice. No real payment
gateway is selected: the only supported gateway is FakePayment.

`domain_purchase.status` takes `domain` and rechecks the local order with the
registrar. It never submits a payment. `successful` means both invoice=paid and
order=active; inspect `stage`, `order_status`, `invoice_status`, and
`outcome_unknown` for incomplete operations. No invoice hash or signature is
returned to the model.

Connection and account are bound by the experiment:

```python
agents.addToolsFrom(registrar_service)
persona.setdefault('accounts', {})['domain_purchase'] = {
    'registrar_url': 'http://10.150.0.10:8080',
    'payment_url': 'http://10.160.0.71:8080',
    'email': 'alice@example.com', 'password': 'seedalice',
    'currency': 'USD', 'tlds': ['com', 'net'],
    'state_dir': '/home/emuvista-agent/domain-purchases',
}
agent.setPersona(persona)
```

Use the registrar origin that matches the configured FakePayment callback origin.
The tool rejects redirects, disables environment proxy lookup, and keeps payment
requests separate from registrar cookies. It uses a fresh customer session per
call and never accepts credentials, API endpoints or payment URLs from the model.

Give each agent a customer account and a separate persistent journal volume.
Keep that volume because the journal and file lock prevent repeat
checkouts for the same account/domain, including after a process restart. It is
not a server-wide idempotency guarantee. An existing purchase outside this journal
is not detected by local deduplication. If checkout loses its response before its
order ID is saved, use the customer portal to reconcile; the tool will not retry.
Incomplete orders, including over-limit ones, require portal intervention instead
of clearing the journal and blindly submitting another purchase.

## Nameservers and DNS Hosting

- `domain_purchase.set_nameservers` takes `domain` and two to four distinct
  `nameservers`. The tool looks up the active registration for that domain in
  the current account. This replaces the NS list. It does not create Registry
  host/glue objects. `successful` means the registrar accepted the update, not
  that DNS propagation was verified. Inspect the portal before retrying an
  uncertain result.
- `domain_purchase.hosting_purchase`: pass `domain` and `max_amount_minor` to
  order DNS Hosting (not website hosting). The current experiment product is
  free; a zero limit permits free hosting only. Paid products use the same
  signed FakePayment checks as domain registration. Exactly one DNS product
  must be offered. An over-limit checkout leaves an unpaid order.
- `domain_purchase.hosting_status`: pass `domain` to recheck that hosting order.
  Success requires an active order and a paid invoice, or no invoice for a free
  checkout. It does not verify zone contents or end-to-end DNS resolution.

Hosting journals use separate `.hosting.json` files, so domain registration and
hosting orders cannot be mistaken for one another. Preserve both journals. Do
not run purchase tools concurrently for the same customer: they share the
registrar's shopping cart. Orders created outside these journals are not deduplicated.

Use `agent.setTools([...])` to restrict the tools available to a LangChain agent.

## DNS records

The four `domain_purchase.dns_*` tools find the active DNS Hosting service
by `domain` in the current account. Like `set_nameservers`, they work with
portal purchases even without a local journal. They check the service type,
status and exact domain and refuse ambiguous orders. Remove `order_id` and
`record_id` from earlier calls. The purchase status tools still use journals.

For example, to change the A record for `www.seed.com`, call
`domain_purchase.dns_update` with these arguments.

```json
{"domain":"seed.com","record_name":"www","record_type":"A","record_value":"192.0.2.123"}
```

- `dns_list` accepts optional `record_name` and `record_type` filters. Use
  `@` for the zone apex, a relative host such as `www`, or `www.seed.com`.
- `dns_add` takes the same fields as the update example. The default
  `record_ttl` is 3600 seconds. Check existing records first to avoid duplicates.
- `dns_update` preserves the current TTL and MX priority unless you supply
  `record_ttl` or `record_priority`. Only MX records accept a priority.
- `dns_delete` takes `domain`, `record_name` and `record_type`. It deletes one record.

When several records share a name and type, updates and deletions return
`multiple_records_found` with candidate values without writing. Supply the
exact current value as `old_value` for updates or `record_value` for deletions.
If identical values still match multiple rows, resolve them in the portal.

Writes are submitted once. On `outcome_unknown=true`, query records before
retrying. `successful=true` means API acceptance; `records_readback` reports
whether a subsequent service read succeeded. Neither proves DNS propagation.
The interfaces follow FOSSBilling 0.8.7 `client/order/service` and the pinned
fossbilling-dns v1.2.7 `client/servicedns/{add,update,del}` APIs.
