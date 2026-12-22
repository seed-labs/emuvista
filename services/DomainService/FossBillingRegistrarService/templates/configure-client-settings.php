<?php
declare(strict_types=1);
require '/var/www/fossbilling/load.php';
try {
    $di['is_cron'] = true;
    $di['translate']();
    $extensions = $di['mod_service']('Extension');
    // Private-world signup must not depend on public blocklist downloads.
    $settings = $extensions->getConfig('mod_antispam');
    $extensions->setConfig(array_replace($settings, [
        'ext' => 'mod_antispam', 'check_temp_emails' => false, 'sfs' => false,
    ]));
    // Use the registrar's own invoice and domain email templates and cron queue.
    $mail = json_decode(file_get_contents('/opt/fossbilling/setup-config.json'), true)['mail'] ?? null;
    if ($mail) {
        $extensions->setConfig(array_replace($extensions->getConfig('mod_email'), [
            'ext' => 'mod_email', 'mailer' => 'smtp', 'from_email' => $mail['username'],
            'smtp_host' => $mail['host'], 'smtp_port' => $mail['port'],
            'smtp_username' => $mail['username'], 'smtp_password' => $mail['password'],
        ]));
    }
    echo "Local signup checks configured\n";
} catch (Throwable $error) {
    fwrite(STDERR, $error->getMessage() . "\n");
    exit(1);
}
