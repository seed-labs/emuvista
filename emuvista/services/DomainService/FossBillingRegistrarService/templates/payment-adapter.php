<?php
declare(strict_types=1);

/** Merchant checkout through the world's Payment system. */
class Payment_Adapter_Payment implements FOSSBilling\InjectionAwareInterface
{
    protected ?Pimple\Container $di = null;

    public function __construct(private array $config) {}
    public function setDi(Pimple\Container $di): void { $this->di = $di; }
    public function getDi(): ?Pimple\Container { return $this->di; }

    public static function getConfig(): array
    {
        return ['supports_one_time_payments' => true, 'supports_subscriptions' => false,
            'description' => 'Pay with your Payment balance or a linked bank card.',
            'logo' => ['logo' => 'default.png', 'height' => '50px', 'width' => '100px'], 'form' => []];
    }

    public function settings(): array
    {
        return json_decode(file_get_contents('/opt/domain-payment/settings.json'), true, 512, JSON_THROW_ON_ERROR);
    }

    private function request(string $path, ?array $body = null): array
    {
        $settings = $this->settings();
        $url = $settings['apiURL'] . '/' . rawurlencode($settings['group'])
            . '/checkout/merchants/' . rawurlencode($settings['merchant']) . '/sessions' . $path;
        $curl = curl_init($url);
        curl_setopt_array($curl, [CURLOPT_RETURNTRANSFER => true, CURLOPT_CONNECTTIMEOUT => 5,
            CURLOPT_TIMEOUT => 30, CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . $settings['secret'],
                'Content-Type: application/json']]);
        if ($body !== null) {
            curl_setopt($curl, CURLOPT_POST, true);
            curl_setopt($curl, CURLOPT_POSTFIELDS, json_encode($body, JSON_THROW_ON_ERROR));
        }
        $response = curl_exec($curl);
        $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
        if ($response === false || $status < 200 || $status >= 300) {
            throw new Payment_Exception('Payment is unavailable. Please retry this invoice.');
        }
        return json_decode($response, true, 512, JSON_THROW_ON_ERROR);
    }

    private function amount(Model_Invoice $invoice): int
    {
        $total = $this->di['mod_service']('Invoice')->getTotalWithTax($invoice);
        return (int) round((float) $total * 100);
    }

    public function origin(): string
    {
        $settings = $this->settings();
        $origin = 'http://' . strtolower($_SERVER['HTTP_HOST'] ?? '');
        return in_array($origin, $settings['origins'], true) ? $origin : $settings['origins'][0];
    }

    public function checkout(Model_Invoice $invoice): array
    {
        $settings = $this->settings();
        if (strtoupper((string) $invoice->currency) !== $settings['currency'] || $this->amount($invoice) <= 0) {
            throw new Payment_Exception('This gateway requires a positive invoice in ' . $settings['currency']);
        }
        return $this->request('', [
            'order' => 'invoice-' . $invoice->id . '-' . $invoice->hash,
            'returnURL' => $this->origin() . '/payment-return?hash=' . rawurlencode($invoice->hash),
            'allocations' => [['payee' => $settings['payee'], 'amountMinor' => $this->amount($invoice),
                'label' => 'Domain registrar invoice #' . $invoice->id]],
        ]);
    }

    public function getHtml(FOSSBilling\Api\Proxy $api_admin, int $invoice_id, bool $subscription): string
    {
        if ($subscription) throw new Payment_Exception('Subscriptions are not supported');
        $invoice = $this->di['db']->load('Invoice', $invoice_id);
        if (!$invoice instanceof Model_Invoice) throw new Payment_Exception('Invoice not found');
        if ($invoice->status === Model_Invoice::STATUS_PAID) return '<p>This invoice is already paid.</p>';
        $session = $this->checkout($invoice);
        $settings = $this->settings();
        $origin = str_starts_with($this->origin(), 'http://localhost:')
            || str_starts_with($this->origin(), 'http://127.0.0.1:') ? $settings['browserURL'] : $settings['url'];
        $url = $origin . '/checkout/' . rawurlencode($settings['group']) . '/' . rawurlencode($session['id']);
        return '<p>Pay with your wallet balance or a bank card linked to Payment.</p>'
            . '<a class="btn btn-primary" target="_top" href="' . htmlspecialchars($url, ENT_QUOTES)
            . '">Continue to Payment</a>';
    }

    public function receipt(string $id): array
    {
        if (!preg_match('/^[a-f0-9-]{36}$/D', $id)) throw new Payment_Exception('Invalid checkout ID');
        return $this->request('/' . $id);
    }

    public function invoice(array $receipt): Model_Invoice
    {
        if (!preg_match('/^invoice-([1-9][0-9]*)-([a-zA-Z0-9]+)$/D', $receipt['order'] ?? '', $match)) {
            throw new Payment_Exception('Invalid invoice reference');
        }
        $invoice = $this->di['db']->load('Invoice', (int) $match[1]);
        if (!$invoice instanceof Model_Invoice || !hash_equals((string) $invoice->hash, $match[2])) {
            throw new Payment_Exception('Payment does not belong to this invoice');
        }
        $settings = $this->settings();
        $items = $receipt['allocations'] ?? [];
        if (($receipt['merchant'] ?? '') !== $settings['merchant']
            || ($receipt['group'] ?? '') !== $settings['group']
            || ($receipt['currency'] ?? '') !== strtoupper((string) $invoice->currency)
            || ($receipt['amountMinor'] ?? 0) !== $this->amount($invoice)
            || count($items) !== 1 || ($items[0]['payee'] ?? '') !== $settings['payee']
            || ($items[0]['amountMinor'] ?? 0) !== $this->amount($invoice)) {
            throw new Payment_Exception('Payment receipt does not match the invoice');
        }
        return $invoice;
    }

    public function processTransaction($api_admin, $id, $data, $gateway_id): void
    {
        $receipt = $this->receipt((string) ($data['post']['checkout_id'] ?? ''));
        $invoice = $this->invoice($receipt);
        if (($receipt['status'] ?? '') !== 'paid') throw new Payment_Exception('Payment is not complete');
        $tx = $api_admin->invoice_transaction_get(['id' => $id]);
        if ((int) $tx['invoice_id'] !== (int) $invoice->id) throw new Payment_Exception('Transaction invoice mismatch');
        $lock = fopen('/var/www/fossbilling/data/payment-invoice-' . $invoice->id . '.lock', 'c');
        if (!$lock || !flock($lock, LOCK_EX)) throw new Payment_Exception('Invoice is busy');
        try {
            $invoice = $this->di['db']->load('Invoice', $invoice->id);
            $transaction = 'payment-' . $receipt['id'];
            if ($invoice->status !== Model_Invoice::STATUS_PAID) {
                if (!$api_admin->invoice_transaction_claim_for_processing(['id' => $id])) {
                    throw new Payment_Exception('Payment confirmation is already processing');
                }
                $service = $this->di['mod_service']('Invoice');
                $service->validatePaymentAmount($receipt['amountMinor'] / 100, $service->getTotalWithTax($invoice));
                // Retry confirmation after a crash without crediting the customer twice.
                $credited = $this->di['em']->getRepository(\Box\Mod\Client\Entity\ClientBalance::class)
                    ->findOneBy(['type' => 'PaymentCheckout', 'relId' => (string) $invoice->id]);
                if ($credited && ($credited->getClientId() !== (int) $invoice->client_id
                    || (int) round((float) $credited->getAmount() * 100) !== $receipt['amountMinor'])) {
                    throw new Payment_Exception('Existing invoice credit requires reconciliation');
                }
                if (!$credited) {
                    $api_admin->client_balance_add_funds(['id' => $invoice->client_id,
                        'amount' => $receipt['amountMinor'] / 100, 'description' => 'Payment ' . $receipt['id'],
                        'type' => 'PaymentCheckout', 'rel_id' => (string) $invoice->id]);
                }
                if (!$invoice->approved) $service->approveInvoice($invoice, ['use_credits' => false]);
                $api_admin->invoice_pay_with_credits(['id' => $invoice->id]);
            }
            $api_admin->invoice_transaction_update(['id' => $id, 'invoice_id' => $invoice->id,
                'txn_id' => $transaction, 'txn_status' => 'completed', 'status' => 'processed',
                'amount' => $receipt['amountMinor'] / 100, 'currency' => $receipt['currency']]);
        } finally {
            flock($lock, LOCK_UN);
            fclose($lock);
        }
    }
}
