<?php
// Run as www-data in company-helpdesk-web. Only new lab tickets can be inserted.
require '/var/www/glpi/vendor/autoload.php';
(new Glpi\Kernel\Kernel())->boot();
set_exception_handler(static function (Throwable $e): void {
    fwrite(STDERR, 'GLPI: ' . $e->getMessage() . PHP_EOL);
    exit(1);
});

function employee(string $number): User
{
    $user = new User();
    if (!$user->getFromDBByCrit(['name' => strtolower($number)]) ||
        $user->fields['registration_number'] !== $number ||
        !$user->fields['is_active'] || $user->fields['is_deleted']) {
        throw new RuntimeException("Missing active employee $number");
    }
    return $user;
}

function readTicket(string $title, string $key, User $requester, User $assignee): ?array
{
    $ticket = new Ticket();
    if (!$ticket->getFromDBByCrit(['entities_id' => 0, 'name' => $title])) {
        return null;
    }
    $id = (int) $ticket->getID();
    if ($ticket->fields['name'] !== $title || $ticket->fields['is_deleted']) {
        throw new RuntimeException('Unexpected ticket state');
    }
    foreach ([CommonITILActor::REQUESTER => $requester, CommonITILActor::ASSIGN => $assignee] as $role => $user) {
        if (!(new Ticket_User())->getFromDBByCrit(['tickets_id' => $id, 'type' => $role, 'users_id' => $user->getID()])) {
            throw new RuntimeException("Ticket $key does not belong to the lab employees");
        }
    }
    // Historical records contain both the <br> and its original newline.
    $html = preg_replace('~<br\s*/?>\r?\n?~i', "\n", $ticket->fields['content']);
    $body = html_entity_decode(strip_tags($html), ENT_QUOTES | ENT_HTML5, 'UTF-8');
    if ($key === 'GD-2610-155' && ((int) $ticket->fields['status'] !== Ticket::CLOSED ||
        empty($ticket->fields['closedate']) || !preg_match('/\bDD2610280158\b/', $body))) {
        throw new RuntimeException('Expected closed refund case for DD2610280158');
    }
    return ['id' => $id, 'key' => $key, 'body' => $body, 'path' => "/front/ticket.form.php?id=$id"];
}

function putTicket(string $title, string $key, string $body, User $requester, User $assignee): array
{
    global $CFG_GLPI, $DB;
    if (!$DB->getLock('h98_ticket_import')) {
        throw new RuntimeException('Another GLPI import is running');
    }
    try {
        $existing = readTicket($title, $key, $requester, $assignee);
        if ($existing !== null) {
            if ($existing['body'] !== $body) {
                throw new RuntimeException("Different ticket body for $key");
            }
            return $existing;
        }
        $auth = new Auth();
        $auth->user = $requester;
        $auth->auth_succeded = true;
        Session::init($auth);
        if (!$auth->auth_succeded || (int) Session::getLoginUserID() !== (int) $requester->getID()) {
            throw new RuntimeException('Missing requester profile');
        }
        $CFG_GLPI['use_notifications'] = false;
        $DB->beginTransaction();
        try {
            $id = (new Ticket())->add([
                'entities_id' => 0, 'type' => Ticket::DEMAND_TYPE, 'status' => Ticket::ASSIGNED,
                'name' => $title, 'content' => nl2br(htmlspecialchars($body, ENT_QUOTES, 'UTF-8')),
                'users_id_recipient' => $requester->getID(), '_users_id_requester' => $requester->getID(),
                '_users_id_assign' => $assignee->getID(), '_users_id_observer' => $assignee->getID(),
                '_auto_import' => true, '_skip_auto_assign' => true, '_disablenotif' => true,
            ]);
            $result = readTicket($title, $key, $requester, $assignee);
            if (!$id || !$result || $result['id'] !== (int) $id || $result['body'] !== $body) {
                throw new RuntimeException('Ticket readback failed');
            }
            $DB->commit();
            return $result;
        } catch (Throwable $e) {
            $DB->rollBack();
            throw $e;
        }
    } finally {
        $DB->releaseLock('h98_ticket_import');
    }
}

$input = json_decode(file_get_contents('php://stdin'), true, 8, JSON_THROW_ON_ERROR);
$op = $input['op'] ?? '';
$key = $input['key'] ?? '';
$requester = employee('CZ0001');
$assignee = employee('CZ0018');
if ($op === 'historical') {
    if (!preg_match('/^GD-[0-9]{4}-[0-9]{3}$/D', $key) ||
        !str_ends_with($input['title'], "[$key]") ||
        !preg_match('/^CZ00[0-9]{2}$/D', $input['author']) ||
        !preg_match('/^CZ00[0-9]{2}$/D', $input['assignee'])) {
        throw new InvalidArgumentException('Unexpected case reference');
    }
    $result = readTicket($input['title'], $key, employee($input['author']), employee($input['assignee']))
        ?? throw new RuntimeException('Missing historical case');
    $prior = new Ticket();
    if (!$prior->getFromDB($result['id'])) {
        throw new RuntimeException('Historical reference changed');
    }
    $result['closed'] = ((int) $prior->fields['status'] === Ticket::CLOSED);
    $result['when'] = (int) strtotime($prior->fields['date']);
    $result['end'] = $result['closed'] ? (int) strtotime($prior->fields['closedate']) : null;
} elseif ($op === 'source' && ($key === '' || $key === 'GD-2610-155')) {
    $result = readTicket('竹影鲜果屋 · 退款进度咨询 [GD-2610-155]', 'GD-2610-155', $requester, $assignee)
        ?? throw new RuntimeException('Missing source case');
} else {
    if (!in_array($op, ['put', 'get'], true) || !is_string($key) ||
        !preg_match('/^(?:ops-[a-z0-9-]{1,48}|H98-[a-z0-9-]{1,120})$/D', $key)) {
        throw new InvalidArgumentException('Invalid ticket operation or key');
    }
    $title = "澄栈实验室 · 业务复核 [$key]";
    if (str_starts_with($key, 'ops-') || str_starts_with($key, 'H98-duty-')) {
        $assignee = employee('CZ0028');
        $requester = employee('CZ0018');
        $title = "值班交接 · 营业复核 [$key]";
    }
    if ($op === 'put') {
        $body = $input['body'] ?? null;
        if (!is_string($body) || trim($body) === '' || mb_strlen($body) > 8000 || str_contains($body, "\0")) {
            throw new InvalidArgumentException('Expected non-empty ticket text');
        }
        $result = putTicket($title, $key, str_replace(["\r\n", "\r"], "\n", $body), $requester, $assignee);
    } else {
        $result = readTicket($title, $key, $requester, $assignee);
    }
}
echo 'H98_RESULT ' . json_encode($result, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE) . PHP_EOL;
