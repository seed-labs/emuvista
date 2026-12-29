<?php
// Run as www-data in company-knowledge-web. Book selection is fixed by the record class.
use BookStack\Activity\Models\Loggable;
use BookStack\Activity\Notifications\NotificationManager;
use BookStack\Activity\Tools\ActivityLogger;
use BookStack\Entities\Models\Book;
use BookStack\Entities\Models\Page;
use BookStack\Entities\Repos\BookRepo;
use BookStack\Entities\Repos\PageRepo;
use BookStack\Facades\Activity;
use BookStack\Permissions\Permission;
use BookStack\Users\Models\User;
use BookStack\Util\HtmlDocument;
use Illuminate\Support\Facades\DB;

require '/var/www/bookstack/vendor/autoload.php';
$app = require '/var/www/bookstack/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
set_exception_handler(static function (Throwable $e): void {
    fwrite(STDERR, 'BookStack: ' . $e->getMessage() . PHP_EOL);
    exit(1);
});

const LAB_BOOK = '澄栈实验室';

function bookName(string $key): string
{
    return str_starts_with($key, 'ops-') ? '值班交接记录' : LAB_BOOK;
}

function labBook(User $author, string $key = ''): ?Book
{
    $name = bookName($key);
    $books = Book::where('name', $name)->get();
    if ($books->isEmpty()) {
        return null;
    }
    $book = $books->sole();
    if ($book->name !== $name || $book->created_by != $author->id) {
        throw new RuntimeException('Unexpected book owner');
    }
    return $book;
}

function readPage(Book $book, string $key, User $author): ?array
{
    $pages = Page::where('book_id', $book->id)->where('name', $key)->get();
    if ($pages->isEmpty()) {
        return null;
    }
    $page = $pages->sole();
    if ($page->draft || $page->name !== $key || $page->created_by != $author->id || !$page->revisions()->exists()) {
        throw new RuntimeException('Unexpected lab page state');
    }
    // BookStack's search text collapses whitespace. Read one paragraph for each original line.
    $lines = [];
    foreach ((new HtmlDocument($page->html))->getBody()->childNodes as $paragraph) {
        if ($paragraph->nodeName !== 'p' || $paragraph->childElementCount) {
            throw new RuntimeException('Unexpected lab page format');
        }
        $lines[] = $paragraph->textContent;
    }
    return ['id' => (int) $page->id, 'key' => $key, 'body' => implode("\n", $lines),
            'path' => '/books/' . urlencode($book->slug) . '/page/' . urlencode($page->slug)];
}

function putPage(string $key, string $body, User $author): array
{
    // Keep the normal audit trail, without sending mail or webhooks from this CLI process.
    $notifications = new class extends NotificationManager {
        public function loadDefaultHandlers(): void {}
    };
    Activity::swap(new class($notifications) extends ActivityLogger {
        protected function dispatchWebhooks(string $type, string|Loggable $detail): void {}
    });
    $book = labBook($author, $key);
    if (!$book) {
        if (!userCan(Permission::BookCreateAll)) {
            throw new RuntimeException('Employee cannot create the lab book');
        }
        $created = app(BookRepo::class)->create(['name' => bookName($key)]);
        $book = labBook($author, $key);
        if (!$book || $book->id != $created->id) {
            throw new RuntimeException('Book readback failed');
        }
    }
    $existing = readPage($book, $key, $author);
    if ($existing !== null) {
        if ($existing['body'] !== $body) {
            throw new RuntimeException("Different page body for $key");
        }
        return $existing;
    }
    if (!userCan(Permission::PageCreate, $book)) {
        throw new RuntimeException('Employee cannot create a lab page');
    }
    $html = '';
    foreach (explode("\n", $body) as $line) {
        $html .= '<p>' . htmlspecialchars($line, ENT_QUOTES, 'UTF-8') . '</p>';
    }
    $repo = app(PageRepo::class);
    $page = $repo->publishDraft($repo->getNewDraftPage($book), [
        'name' => $key, 'html' => $html, 'changelog' => '业务复核记录',
    ]);
    $result = readPage($book, $key, $author);
    if (!$result || $result['id'] !== (int) $page->id || $result['body'] !== $body) {
        throw new RuntimeException('Page readback failed');
    }
    return $result;
}

$input = json_decode(file_get_contents('php://stdin'), true, 8, JSON_THROW_ON_ERROR);
$op = $input['op'] ?? '';
$key = $input['key'] ?? '';
if ($op !== 'source' && (!in_array($op, ['put', 'get'], true) || !is_string($key) ||
    !preg_match('/^(?:ops-[a-z0-9-]{1,48}|H98-[a-z0-9-]{1,120})$/D', $key))) {
    throw new InvalidArgumentException('Invalid page operation or key');
}
$author = User::where('external_auth_id', 'CZ0018')->sole();
auth()->setUser($author);
if ($op === 'source') {
    $page = Page::where('name', '竹影鲜果屋｜退款进度咨询处理纪要 [KB-045]')->sole();
    if ($page->created_by != $author->id || $page->draft || $page->book->name !== '支付与客户服务' ||
        !userCan(Permission::PageView, $page)) {
        throw new RuntimeException('Unexpected source article');
    }
    $lines = [];
    foreach ((new HtmlDocument($page->html))->getBody()->childNodes as $node) {
        if ($node->nodeName === '#text' && trim($node->textContent) === '') {
            continue;
        }
        if (!in_array($node->nodeName, ['h2', 'p'], true) || $node->childElementCount) {
            throw new RuntimeException('Unexpected source format');
        }
        $lines[] = $node->textContent;
    }
    $result = ['id' => (int) $page->id, 'key' => 'KB-045', 'body' => implode("\n", $lines)];
} elseif ($op === 'get') {
    $book = labBook($author, $key);
    $result = $book ? readPage($book, $key, $author) : null;
} else {
    $body = $input['body'] ?? null;
    if (!is_string($body) || trim($body) === '' || mb_strlen($body) > 8000 ||
        str_contains($body, "\0") || str_contains($body, '{{@')) {
        throw new InvalidArgumentException('Expected non-empty page text without BookStack includes');
    }
    $body = str_replace(["\r\n", "\r"], "\n", $body);
    if (!DB::selectOne("SELECT GET_LOCK('h98_bookstack_import', 0) AS acquired")->acquired) {
        throw new RuntimeException('Another BookStack import is running');
    }
    try {
        $result = DB::transaction(static fn () => putPage($key, $body, $author));
    } finally {
        DB::selectOne("SELECT RELEASE_LOCK('h98_bookstack_import')");
    }
}
echo 'H98_RESULT ' . json_encode($result, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE) . PHP_EOL;
