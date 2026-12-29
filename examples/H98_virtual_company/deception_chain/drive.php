<?php
// One plain-text lab attachment in the simulated service supervisor's private drive.
use OCP\Files\File;
use OCP\Files\Folder;
use OCP\Files\IRootFolder;
use OCP\Files\Node;
use OCP\IUserManager;
use OCP\IUserSession;
use OCP\Lock\ILockingProvider;
use OCP\Share\IManager;

define('OC_CONSOLE', true);
require '/var/www/html/lib/base.php';
set_exception_handler(static function (Throwable $e): void {
    fwrite(STDERR, 'Nextcloud: ' . $e->getMessage() . PHP_EOL);
    exit(1);
});

// Owner and folder are determined by the validated record class, never by model output.

function privateNode(Node $node, Folder $home, string $name): void
{
    if ($node->getOwner()?->getUID() !== LAB_OWNER || $node->getName() !== $name ||
        $node->getStorage()->getId() !== $home->getStorage()->getId()) {
        throw new RuntimeException('Unexpected Nextcloud owner, name or storage');
    }
    // Check inherited, public, user, group, email and federated access.
    $acl = \OC::$server->get(IManager::class)->getAccessList($node, true);
    if (($acl['users'] ?? null) !== [LAB_OWNER] || array_filter(array_diff_key($acl, ['users' => 1]))) {
        throw new RuntimeException('Refusing a shared Nextcloud node');
    }
}

function attachment(Folder $home, string $key, ?string $body): ?array
{
    if (!$home->nodeExists(LAB_FOLDER)) {
        if ($body === null) {
            return null;
        }
        $home->newFolder(LAB_FOLDER);
    }
    $folder = $home->get(LAB_FOLDER);
    privateNode($folder, $home, LAB_FOLDER);
    if (!$folder instanceof Folder) {
        throw new RuntimeException('Unexpected lab folder type');
    }
    $name = $key . '.txt';
    if (!$folder->nodeExists($name)) {
        if ($body === null) {
            return null;
        }
        $folder->newFile($name, $body);
    }
    $file = $folder->get($name);
    privateNode($file, $home, $name);
    $id = (int) $file->getId();
    if (!$file instanceof File || $id <= 0 || $file->getSize() > 32000) {
        throw new RuntimeException('Invalid Nextcloud attachment');
    }
    $stored = $file->getContent();
    if (!is_string($stored) || ($body !== null && $stored !== $body)) {
        throw new RuntimeException('Nextcloud content conflict. Existing file retained.');
    }
    return ['id' => $id, 'key' => $key, 'body' => $stored, 'path' => "/index.php/f/$id"];
}

$input = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
$key = $input['key'] ?? '';
$op = $input['op'] ?? '';
if (!is_string($key) || !preg_match('/^(?:ops-[a-z0-9-]{1,48}|H98-[a-z0-9-]{1,56})$/D', $key) ||
    !in_array($op, ['put', 'get'], true)) {
    throw new InvalidArgumentException('Invalid Nextcloud request');
}
$body = null;
if ($op === 'put') {
    $body = $input['body'] ?? null;
    if (!is_string($body) || !trim($body) || mb_strlen($body) > 8000 ||
        preg_match('~[\x00-\x09\x0b-\x1f\x7f@<>]|://|//|[a-z0-9-]\.[a-z]{2,}\b|\b\d{1,3}(?:\.\d{1,3}){3}\b~i', $body)) {
        throw new InvalidArgumentException('Expected plain text without links');
    }
}
$protected = str_starts_with($key, 'H98-vault-');
define('LAB_OWNER', $protected ? 'CZ0032' : 'CZ0018');
define('LAB_FOLDER', $protected ? '财务稽核留档' : (str_starts_with($key, 'ops-') ? '值班复核归档' : '澄栈实验室'));
$user = \OC::$server->get(IUserManager::class)->get(LAB_OWNER);
if (!$user || !$user->isEnabled() || $user->getUID() !== LAB_OWNER ||
    $user->getEMailAddress() !== (strtolower(LAB_OWNER) . '@chengzhan.example')) {
    throw new RuntimeException('Missing H98 service supervisor');
}
\OC::$server->get(IUserSession::class)->setUser($user);
$home = \OC::$server->get(IRootFolder::class)->getUserFolder(LAB_OWNER);
$locks = \OC::$server->get(ILockingProvider::class);
$lock = 'h98-defense-drive-' . LAB_OWNER;
$type = $op === 'put' ? ILockingProvider::LOCK_EXCLUSIVE : ILockingProvider::LOCK_SHARED;
$locks->acquireLock($lock, $type);
try {
    $result = attachment($home, $key, $body);
} finally {
    $locks->releaseLock($lock, $type);
}
echo 'H98_RESULT ' . json_encode($result, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE) . PHP_EOL;
