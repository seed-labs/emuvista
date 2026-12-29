// The original 80 pages keep their IDs, revision history, titles and author attribution.
$input = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
$write = $input['write'] === true;
$viewer = User::where('external_auth_id', 'CZ0021')->sole();
$author = User::where('external_auth_id', 'CZ0018')->sole();
if ($viewer->roles->pluck('display_name')->all() !== ['Viewer']) {
    throw new RuntimeException('Unexpected knowledge role');
}
auth()->setUser($author);
$intro = '结算单应急核对 SOP。先看支付与对账频道的原单号，在服务台核对商户、处理纪要和营业日。'.
         '竹影鲜果屋参照 GD-2610-085 和 KB-025。客户服务交接目录按月留存分片索引，复核时只读原单。'.
         '办公区 OA 内网地址为 10.164.20.13，按当月索引核对转发编号。';
$book = labBook($author);
if (!$book && $write && !isset($input['title'])) {
    if (!userCan(Permission::BookCreateAll)) {throw new RuntimeException('Unexpected author');}
    $quiet = new class extends NotificationManager {public function loadDefaultHandlers(): void {}};
    Activity::swap(new class($quiet) extends ActivityLogger {
        protected function dispatchWebhooks(string $type, string|Loggable $detail): void {}
    });
    $book = app(BookRepo::class)->create(['name'=>LAB_BOOK, 'description'=>$intro]);
}
$book = labBook($author);
if (!$book || $book->description !== $intro) {throw new RuntimeException('Handbook mismatch');}
$source = Page::where('name','竹影鲜果屋｜结算单下载处理纪要 [KB-025]')->sole();
$out = ['role'=>'Viewer', 'index'=>'/books/'.rawurlencode($book->slug),
        'source'=>'/books/'.rawurlencode($source->book->slug).'/page/'.rawurlencode($source->slug)];
$pages = [$source];
if (isset($input['title'])) {
    $title = $input['title'];
    if (!preg_match('/^[\p{Han} A-Z0-9·-]{4,70}$/uD',$title)) {throw new RuntimeException('Unexpected page');}
    $result = $write ? putPage($title, $input['body'], $author) : readPage($book,$title,$author);
    if (!$result || $result['body'] !== $input['body']) {throw new RuntimeException('Page readback');}
    $pages[] = Page::findOrFail($result['id']);
    $out += ['id'=>$result['id'],'path'=>$result['path']];
}
auth()->setUser($viewer);
if (!userCan(Permission::BookView,$book) || userCan(Permission::BookCreateAll) ||
    userCan(Permission::PageCreate,$book) || userCan(Permission::SettingsManage)) {
    throw new RuntimeException('Unexpected viewer permissions');
}
foreach ($pages as $page) {
    if (!userCan(Permission::PageView,$page) || userCan(Permission::PageUpdate,$page)
        || userCan(Permission::PageDelete,$page)) {throw new RuntimeException('Page policy mismatch');}
}
echo 'H98_RESULT '.json_encode($out, JSON_THROW_ON_ERROR).PHP_EOL;
