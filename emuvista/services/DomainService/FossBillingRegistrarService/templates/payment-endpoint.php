<?php
declare(strict_types=1);
require '/var/www/fossbilling/load.php';
$di['translate']();

try {
    $gateway = $di['db']->findOne('PayGateway', 'gateway = ?', ['Payment']);
    if (!$gateway || !$gateway->enabled) throw new RuntimeException('Payment gateway is unavailable');
    $adapter = $di['mod_service']('Invoice', 'PayGateway')->getPaymentAdapter($gateway);
    $return = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) === '/payment-return';
    if ($return) {
        $hash = (string) ($_GET['hash'] ?? '');
        if (!preg_match('/^[a-zA-Z0-9]+$/D', $hash)) throw new RuntimeException('Invalid invoice');
        $invoice = $di['db']->findOne('Invoice', 'hash = ?', [$hash]);
        if (!$invoice) throw new RuntimeException('Invoice not found');
        if ($invoice->status === Model_Invoice::STATUS_PAID) {
            header('Location: ' . $adapter->origin() . '/invoice/' . rawurlencode($invoice->hash), true, 303);
            exit;
        }
        $receipt = $adapter->checkout($invoice);
    } else {
        if ($_SERVER['REQUEST_METHOD'] !== 'POST') throw new RuntimeException('Use POST for notifications');
        $data = json_decode(file_get_contents('php://input', false, null, 0, 4096), true, 512, JSON_THROW_ON_ERROR);
        $receipt = $adapter->receipt((string) ($data['id'] ?? ''));
        $invoice = $adapter->invoice($receipt);
    }
    if (($receipt['status'] ?? '') === 'paid' && $invoice->status !== Model_Invoice::STATUS_PAID) {
        $di['mod_service']('Invoice', 'Transaction')->createAndProcess([
            'invoice_id' => (int) $invoice->id, 'gateway_id' => (int) $gateway->id,
            'txn_id' => 'payment-' . $receipt['id'], 'source' => 'ipn',
            'post' => ['checkout_id' => $receipt['id']], 'get' => [],
        ]);
    }
    $invoice = $di['db']->load('Invoice', $invoice->id);
    if ($return) {
        header('Location: ' . $adapter->origin() . '/invoice/' . rawurlencode($invoice->hash), true, 303);
    } else {
        if ($invoice->status !== Model_Invoice::STATUS_PAID) throw new RuntimeException('Invoice is not paid');
        header('Content-Type: application/json');
        echo json_encode(['paid' => true]);
    }
} catch (Throwable $error) {
    error_log('Domain payment confirmation: ' . $error->getMessage());
    http_response_code(503);
    header('Content-Type: application/json');
    echo json_encode(['error' => 'Payment could not be verified. Retry from the invoice page.']);
}
