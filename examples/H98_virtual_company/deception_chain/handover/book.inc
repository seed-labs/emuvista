// Attach only to the same knowledge book as the verified shift SOP.
$req=json_decode(stream_get_contents(STDIN),true,12,JSON_THROW_ON_ERROR);
$author=User::where('external_auth_id','CZ0018')->sole();
auth()->setUser($author);
$source=Page::where('name','竹影鲜果屋｜结算单下载处理纪要 [KB-025]')->sole();
$guide=Book::where('name','运营值班手册')->sole();
$sop=Page::findOrFail($req['sop']);
$book=labBook($author,$req['key']);
if (!$book || $sop->book_id != $book->id || $sop->name !== $req['key'] ||
    $sop->draft || $source->draft || $guide->id == $book->id ||
    !userCan(Permission::PageView,$source) || !userCan(Permission::PageView,$sop) ||
    !userCan(Permission::BookView,$guide) || !userCan(Permission::PageCreate,$book)) {
    throw new RuntimeException('Inconsistent business reference');
}
$links=[$source->getUrl(),$guide->getUrl(),$sop->getUrl()];
foreach($links as $url) {
    if(!preg_match('~^http://knowledge\.company\.com/books/[a-z0-9-]+(?:/page/[a-z0-9-]+)?$~D',$url)) {
        throw new RuntimeException('Unexpected book origin');
    }
}
if(parse_url($links[1],PHP_URL_PATH)!==$req['guidePath'] ||
   parse_url($links[0],PHP_URL_PATH)!==$req['sourcePath'] ||
   parse_url($links[2],PHP_URL_PATH)!==$req['sopPath']) {throw new RuntimeException('Stale knowledge path');}
$labels=['KB-025 原处理纪要','运营值班手册首页','对账应急调试 SOP'];
$paragraphs=$req['paragraphs'];
$html='';
$plain=[];
foreach ($paragraphs as $i=>$text) {
    $html.='<p>'.htmlspecialchars($text,ENT_QUOTES,'UTF-8');
    if(isset($labels[$i])) {$html.='<a href="'.$links[$i].'">'.$labels[$i].'</a>';}
    $plain[]=$text.($labels[$i]??'');
    $html.='</p>';
}
$title='竹影鲜果屋营业日复核交接单 · GD-2610-085';
if(!DB::selectOne("SELECT GET_LOCK('h98_bookstack_import', 0) AS ok")->ok) {
    throw new RuntimeException('Book busy');
}
try {
$out=DB::transaction(function () use($title,$req,$html,$book,$author,$links,$plain,$guide,$source){
    $pages=Page::where('book_id',$book->id)->where('name',$title);
    if(!$pages->exists() && $req['write']) {
        $quiet = new class extends NotificationManager {public function loadDefaultHandlers(): void {}};
        Activity::swap(new class($quiet) extends ActivityLogger {
            protected function dispatchWebhooks(string $type, string|Loggable $detail): void {}
        });
        $repo=app(PageRepo::class);
        $repo->publishDraft($repo->getNewDraftPage($book),[
            'name'=>$title,'html'=>$html,'changelog'=>'补充原单、营业日和交接资料的索引']);
    }
    $out=['book'=>(int)$book->id,'guide'=>(int)$guide->id,'source'=>(int)$source->id,'id'=>null];
    if(!$pages->exists()) return $out;
    $page=$pages->sole();
    if($page->name!==$title || $page->created_by!=$author->id || $page->draft ||
       !$page->revisions()->exists() || !userCan(Permission::PageView,$page) ||
       !str_contains($page->text,'GD-2610-085') || !str_contains($page->text,'运营值班手册首页')){
        throw new RuntimeException('Wrong handover page');
    }
    $doc=(new HtmlDocument($page->html))->getBody();
    $texts=[]; $href=[];
    foreach($doc->childNodes as $n){
        if ($n->nodeName==='#text' && trim($n->textContent)==='') continue;
        if ($n->nodeName!=='p') throw new RuntimeException('Bad paragraph');
        $texts[]=$n->textContent;
        foreach($n->childNodes as $c){
            if ($c->nodeName==='#text') continue;
            if ($c->nodeName!=='a') throw new RuntimeException('Bad node');
            $href[]=$c->getAttribute('href');
        }
    }
    if ($texts!==$plain || $href!==$links) throw new RuntimeException('Mismatched link or body');
    $out['id']=(int)$page->id; $out['links']=count($href);
    $out['path']=parse_url($page->getUrl(),PHP_URL_PATH);
    $out['sha256']=hash('sha256',$page->html);
    return $out;
});
} finally { DB::selectOne("SELECT RELEASE_LOCK('h98_bookstack_import')"); }
echo 'H98_RESULT '.json_encode($out,JSON_THROW_ON_ERROR).PHP_EOL;
