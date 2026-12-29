<?php
// Read one imported article. No mutation, page content, credentials or URLs cross back to the caller.
use BookStack\Entities\Models\Page;
use BookStack\Permissions\Permission;
use BookStack\Users\Models\User;
use BookStack\Util\HtmlDocument;

set_exception_handler(static function (Throwable $error): void {
    fwrite(STDERR, "Historical article verification failed\n");
    exit(1);
});
require '/var/www/bookstack/vendor/autoload.php';
$app = require '/var/www/bookstack/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

$input = json_decode(file_get_contents('php://stdin'), true, 4, JSON_THROW_ON_ERROR);
$key = $input['key'] ?? null;
$code = $input['author'] ?? null;
if (!is_array($input) || count($input) !== 3 || ($input['op'] ?? null) !== 'historical' ||
    !is_string($key) || !preg_match('/^KB-(?:00[1-9]|0[1-7][0-9]|080)$/D', $key) ||
    !is_string($code) || !preg_match('/^CZ00(?:0[1-9]|[1-3][0-9]|40)$/D', $code)) {
    throw new InvalidArgumentException('Unrecognized historical page request');
}

$user = User::where('external_auth_id', $code)->sole();
auth()->setUser($user);
$page = Page::where('name', 'like', "% [$key]")->sole();
if ($user->external_auth_id !== $code || $page->draft || $page->created_by != $user->id ||
    !$page->revisions()->exists() || !userCan(Permission::PageView, $page)) {
    throw new RuntimeException('Invalid page identity');
}
$lines = [];
$tags = [];
foreach ((new HtmlDocument($page->html))->getBody()->childNodes as $node) {
    if ($node->nodeName === '#text' && trim($node->textContent) === '') {
        continue;
    }
    if (!in_array($node->nodeName, ['h2', 'p'], true) || $node->childElementCount) {
        throw new RuntimeException('Invalid historical page');
    }
    $lines[] = $node->textContent;
    $tags[] = $node->nodeName;
}
$result = [
    'key' => $key,
    'author' => $user->external_auth_id,
    'at' => $page->created_at->getTimestamp(),
    'title' => hash('sha256', $page->name),
    'book' => hash('sha256', $page->book->name),
    'body' => hash('sha256', implode("\n", $lines)),
    'tags' => hash('sha256', implode("\n", $tags)),
];
echo 'H98_RESULT ' . json_encode($result, JSON_THROW_ON_ERROR) . PHP_EOL;
