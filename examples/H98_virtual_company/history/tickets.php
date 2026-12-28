<?php
// Bootstrap has already established a native GLPI administrator session.
$marker = '/var/glpi/.cz-ticket-history-v1';
if (is_file($marker)) {
    return;
}
$read = static fn($name) => json_decode(file_get_contents(__DIR__ . "/$name.json"), true, 512, JSON_THROW_ON_ERROR);
$people = [];
foreach ($read('employees') as $p) {
    $user = new User();
    $login = strtolower($p['id']);
    if (!$user->getFromDBByCrit(['name' => $login])) {
        $id = $user->add(['name' => $login, 'registration_number' => $p['id'], 'firstname' => $p['firstName'],
                          'realname' => $p['lastName'], 'is_active' => 0, 'authtype' => Auth::EXTERNAL]);
        if (!$id) { throw new RuntimeException("Could not import $login"); }
    }
    $people[$p['id']] = $user->getID();
}
$local = static fn($stamp) => (new DateTimeImmutable($stamp))->setTimezone(new DateTimeZone(date_default_timezone_get()))->format('Y-m-d H:i:s');
foreach ($read('tickets') as $t) {
    $ticket = new Ticket();
    $exists = $ticket->getFromDBByCrit(['name' => $t['title'], 'entities_id' => 0]);
    $opened = $local($t['at']);
    $input = ['name' => $t['title'], 'entities_id' => 0, 'content' => $t['body'],
              'date' => $opened, 'date_creation' => $opened, 'type' => Ticket::DEMAND_TYPE,
              '_disablenotif' => true, 'status' => CommonITILObject::ASSIGNED];
    if ($t['closed']) {
        $input['content'] .= "\n\n处理结论：" . $t['resolution'];
        $input['status'] = CommonITILObject::CLOSED;
        $input['closedate'] = $input['solvedate'] = $local($t['closed']);
    }
    if (!$exists && !$ticket->add($input)) { throw new RuntimeException('Could not import ' . $t['key']); }
    foreach ([CommonITILActor::REQUESTER => $t['author'], CommonITILActor::ASSIGN => $t['assignee']] as $type => $employee) {
        $link = new Ticket_User();
        $values = ['tickets_id' => $ticket->getID(), 'users_id' => $people[$employee], 'type' => $type];
        if (!$link->getFromDBByCrit($values) && !$link->add($values + ['use_notification' => 0, '_disablenotif' => true])) {
            throw new RuntimeException('Could not link ' . $employee . ' to ' . $t['key']);
        }
    }
}
if (!touch($marker)) { throw new RuntimeException('Could not checkpoint case import'); }
