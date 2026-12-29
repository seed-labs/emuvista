// One follow-up in the already assigned simulated service ticket. Suppress notifications.
$req=json_decode(stream_get_contents(STDIN),true,8,JSON_THROW_ON_ERROR);
$owner=employee('CZ0018');
$assignee=employee('CZ0028');
$auth=new Auth(); $auth->user=$owner; $auth->auth_succeded=true; Session::init($auth);
if(!$auth->auth_succeded || (int)Session::getLoginUserID()!==(int)$owner->getID()) throw new RuntimeException('Author mismatch');
$CFG_GLPI['use_notifications']=false;
$title='值班交接 · 营业复核 ['.$req['key'].']';
$ticket=readTicket($title,$req['key'],$owner,$assignee);
if(!$ticket || $ticket['id']!==$req['ticket'] || !str_contains($ticket['body'],'GD-2610-085')) throw new RuntimeException('Unrelated handover');
$tid=$ticket['id']; $object=new Ticket();
if(!$object->getFromDB($tid) || !$object->canViewItem() || $object->fields['status']!=Ticket::ASSIGNED) {
    throw new RuntimeException('Unexpected ticket stage');
}
$what=['items_id'=>$tid,'itemtype'=>'Ticket','is_private'=>0];
$entry=new ITILFollowup();
if(!$entry->can(-1,CREATE,$what)) throw new RuntimeException('No follow-up permission');
$wanted=$req['body'];
if(!str_starts_with($wanted,'竹影鲜果屋营业日复核交接单 · GD-2610-085') ||
   strpbrk($wanted,"<>\r\n")!==false) throw new RuntimeException('Unexpected body');
function findSupplement(int $tid, string $wanted, int $uid): ?int {
    global $DB;
    $found=[];
    foreach ($DB->request(['FROM'=>'glpi_itilfollowups','WHERE'=>['items_id'=>$tid,'itemtype'=>'Ticket']]) as $row) {
        $text=trim(html_entity_decode(strip_tags($row['content']),ENT_QUOTES|ENT_HTML5,'UTF-8'));
        if(!str_contains($text,'竹影鲜果屋营业日复核交接单')) continue;
        if($text!==$wanted || (int)$row['users_id']!==$uid || $row['is_private']){
            throw new RuntimeException('Handover follow-up conflict');
        }
        $found[]=(int)$row['id'];
    }
    if(count($found)>1) throw new RuntimeException('Duplicate follow-up');
    return $found[0]??null;
}
if(!$DB->getLock('h98_ticket_import')) throw new RuntimeException('Busy');
try {
    $id=findSupplement($tid,$wanted,(int)$owner->getID());
    if(!$id && $req['write']) {
        $DB->beginTransaction();
        try {
            $id=$entry->add($what+['content'=>'<p>'.htmlspecialchars($wanted,ENT_QUOTES,'UTF-8').'</p>',
                'users_id'=>$owner->getID(),'_disablenotif'=>true,'_do_not_compute_takeintoaccount'=>true]);
            if(!$id || findSupplement($tid,$wanted,(int)$owner->getID())!==(int)$id ||
               !$object->getFromDB($tid) || $object->fields['status']!=Ticket::ASSIGNED ||
               readTicket($title,$req['key'],$owner,$assignee)!==$ticket) {
                throw new RuntimeException('Follow-up failed');
            }
            $DB->commit();
        } catch(Throwable $e) {$DB->rollBack(); throw $e;}
    }
} finally {$DB->releaseLock('h98_ticket_import');}
echo 'H98_RESULT '.json_encode(['id'=>$id,'ticket'=>$tid,'status'=>(int)$object->fields['status']]).PHP_EOL;
