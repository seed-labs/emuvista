<?php
declare(strict_types=1);
require '/var/www/fossbilling/load.php';
try {
    if (!is_file('/run/fossbilling-initialized')) throw new RuntimeException('Registrar initialization did not complete');
    $di['translate']();
    $service = $di['mod_service']('Invoice', 'PayGateway');
    $gateway = $di['db']->findOne('PayGateway', 'gateway = ?', ['Payment']);
    if (!$gateway) {
        $service->install('Payment');
        $gateway = $di['db']->findOne('PayGateway', 'gateway = ?', ['Payment']);
    }
    $settings = json_decode(file_get_contents('/opt/domain-payment/settings.json'), true, 512, JSON_THROW_ON_ERROR);
    $service->update($gateway, ['title' => 'Payment balance or bank card', 'enabled' => 1,
        'allow_single' => 1, 'allow_recurrent' => 0, 'test_mode' => 0,
        'accepted_currencies' => [$settings['currency']]]);
    touch('/run/domain-payment-initialized');
    echo "Payment merchant gateway initialized\n";
} catch (Throwable $error) {
    fwrite(STDERR, $error->getMessage() . "\n");
    exit(1);
}
