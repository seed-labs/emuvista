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
    echo "Local signup checks configured\n";
} catch (Throwable $error) {
    fwrite(STDERR, $error->getMessage() . "\n");
    exit(1);
}
