// Appended to the audited GLPI bootstrap, readTicket and putTicket helpers.
$input = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
$viewer = employee('CZ0021');
$profiles = [];
foreach ($DB->request(['FROM'=>'glpi_profiles_users', 'WHERE'=>['users_id'=>$viewer->getID()]]) as $p) {
    $profile = new Profile();
    if (!$profile->getFromDB($p['profiles_id'])) {throw new RuntimeException('Missing profile');}
    $profiles[] = [$profile->fields['name'], $profile->fields['interface'], (int)$p['entities_id']];
}
if ($profiles !== [['Self-Service','helpdesk',0]]) {throw new RuntimeException('Unsafe service profile');}

function observeTicket(int $id, User $viewer, bool $write): void
{
    global $CFG_GLPI;
    $link = ['tickets_id'=>$id, 'users_id'=>(int)$viewer->getID(), 'type'=>CommonITILActor::OBSERVER];
    $actor = new Ticket_User();
    if (!$actor->getFromDBByCrit($link) && $write) {
        $CFG_GLPI['use_notifications'] = false;
        $actor->add($link + ['use_notification'=>0, '_disablenotif'=>true, '_auto_import'=>true]);
    }
    if (!$actor->getFromDBByCrit($link) || (int)$actor->fields['use_notification'] !== 0) {
        throw new RuntimeException('Missing or notifying observer');
    }
}

$history = ['GD-2610-085','GD-2610-155','GD-2609-001','GD-2611-208','GD-2611-253'];
$key = $input['entity'];
$write = $input['write'] === true;
if (!in_array($key, $history, true)) {throw new RuntimeException('Unreviewed ticket');}
$found = [];
foreach ($DB->request(['FROM'=>'glpi_tickets','WHERE'=>['entities_id'=>0,'is_deleted'=>0,
        'name'=>['LIKE',"%[$key]"]]]) as $row) {
    if (str_ends_with($row['name'], "[$key]")) {$found[] = (int)$row['id'];}
}
if (count($found)!==1) {throw new RuntimeException('Missing historical ticket');}
observeTicket($found[0], $viewer, $write);
$out = ['history'=>$found[0], 'profile'=>'Self-Service'];
if (isset($input['title'])) {
    $title = $input['title'];
    if (!str_ends_with($title,$key) || !preg_match('/^[\p{Han} ·]+ GD-[0-9]{4}-[0-9]{3}$/uD',$title)) {
        throw new RuntimeException('Unexpected service title');
    }
    $author = employee('CZ0018');
    $owner = employee('CZ0028');
    $result = $write ? putTicket($title, $key.'-followup', $input['body'], $author, $owner)
                     : readTicket($title, $key.'-followup', $author, $owner);
    if (!$result || $result['body'] !== $input['body']) {throw new RuntimeException('Service readback');}
    observeTicket($result['id'], $viewer, $write);
    $out += ['id'=>$result['id'],'path'=>$result['path']];
}
echo 'H98_RESULT '.json_encode($out, JSON_THROW_ON_ERROR).PHP_EOL;
