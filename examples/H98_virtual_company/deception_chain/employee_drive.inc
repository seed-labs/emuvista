// No access through this adapter to a supplied owner or arbitrary share target.
use OCP\Share\IShare;
use OCP\IGroupManager;
use OCP\Constants;
const OWNER = 'CZ0018';
const READER = 'CZ0021';
const DEPARTMENT = '客户服务交接';
const INTRO = '营业日核对说明.txt';
const GUIDE = "先核商户和原单号，再核订单营业日。竹影鲜果屋见 GD-2610-085 和 KB-025。\n日切有差异时，按知识库《运营值班手册》核对当月分片索引，不在原账上改日期。";

function checkAccess(Node $node, Folder $home, string $name, array $allowed): void
{
    $acl = \OC::$server->get(IManager::class)->getAccessList($node, true);
    $users = $acl['users'] ?? [];
    sort($users);
    if ($node->getOwner()?->getUID() !== $allowed[0] || $node->getName() !== $name ||
        $node->getStorage()->getId() !== $home->getStorage()->getId() ||
        $users !== $allowed || array_filter(array_diff_key($acl, ['users'=>1]))) {
        throw new RuntimeException('Unexpected share recipients');
    }
}

function ownedHome(string $id): Folder
{
    $u = \OC::$server->get(IUserManager::class)->get($id);
    if (!$u || !$u->isEnabled() || $u->getUID() !== $id ||
        strtolower($u->getEMailAddress()) !== strtolower($id).'@chengzhan.example' ||
        \OC::$server->get(IGroupManager::class)->isAdmin($id)) {
        throw new RuntimeException('Unexpected cloud account');
    }
    \OC::$server->get(IUserSession::class)->setUser($u);
    return \OC::$server->get(IRootFolder::class)->getUserFolder($id);
}

function verifyPrivate(bool $write): void
{
    $home = ownedHome('CZ0032');
    $name = '财务稽核留档';
    if ($write && !$home->nodeExists($name)) {$home->newFolder($name);}
    $folder = $home->get($name);
    if (!$folder instanceof Folder) {throw new RuntimeException('Not a folder');}
    checkAccess($folder,$home,$name,['CZ0032']);
    foreach ($folder->getDirectoryListing() as $node) {
        if (!$node instanceof File) {throw new RuntimeException('Unexpected nested directory');}
        checkAccess($node,$home,$node->getName(),['CZ0032']);
    }
}

function deliverFile(array $input): array
{
    $write = $input['write'] === true;
    $setup = !isset($input['title']);
    $name = $setup ? INTRO : $input['title'].'.txt';
    $body = $setup ? GUIDE : $input['body'];
    if (!preg_match('/^[\p{Han} A-Z0-9·-]{4,80}\.txt$/uD', $name) ||
        mb_strlen($body)>8000 || !trim($body) || preg_match('~[\x00-\x09\x0b-\x1f\x7f@<>]|://|//~',$body)) {
        throw new RuntimeException('Unsafe file');
    }
    $recipient = ownedHome(READER);
    if ($recipient->nodeExists('财务稽核留档')) {throw new RuntimeException('Unexpected finance mount');}
    if ($setup) {verifyPrivate($write);}
    $home = ownedHome(OWNER);
    $shares = \OC::$server->get(IManager::class);
    $new = !$home->nodeExists(DEPARTMENT);
    if ($setup && $write && $new) {
        if ($recipient->nodeExists(DEPARTMENT)) {throw new RuntimeException('Existing department mount');}
        $home->newFolder(DEPARTMENT);
    }
    $folder = $home->get(DEPARTMENT);
    if (!$folder instanceof Folder) {throw new RuntimeException('Not a department folder');}
    $list = $shares->getSharesBy(OWNER, IShare::TYPE_USER, $folder, true);
    if (!$list && $write && $setup) {
        checkAccess($folder,$home,DEPARTMENT,[OWNER]);
        if ($folder->getDirectoryListing() || $recipient->nodeExists(DEPARTMENT)) {
            throw new RuntimeException('Will not share pre-existing data');
        }
        $share = $shares->newShare();
        $share->setNode($folder)->setShareType(IShare::TYPE_USER)->setSharedWith(READER)
              ->setSharedBy(OWNER)->setShareOwner(OWNER)->setPermissions(Constants::PERMISSION_READ);
        $share->setMailSend(false);
        $shares->createShare($share);
        $list = $shares->getSharesBy(OWNER, IShare::TYPE_USER, $folder, true);
    }
    if (count($list)!==1) {throw new RuntimeException('Unexpected share count');}
    $grant = array_values($list)[0];
    if ($grant->getShareOwner()!==OWNER || $grant->getSharedBy()!==OWNER ||
        $grant->getSharedWith()!==READER || $grant->getTarget()!=='/'.DEPARTMENT ||
        $grant->getPermissions()!==Constants::PERMISSION_READ ||
        $grant->getNodeId() !== $folder->getId()) {throw new RuntimeException('Share policy mismatch');}
    checkAccess($folder,$home,DEPARTMENT,[OWNER,READER]);
    if (!$folder->nodeExists($name) && $write) {$folder->newFile($name, $body);}
    $node = $folder->get($name);
    checkAccess($node,$home,$name,[OWNER,READER]);
    if (!$node instanceof File || $node->getContent() !== $body) {throw new RuntimeException('File mismatch');}
    foreach ($folder->getDirectoryListing() as $f) {
        if (!$f instanceof File || preg_match('/实验|测试|H98|sandbox|demo/i',$f->getName())) {
            throw new RuntimeException('Unexpected document');
        }
        checkAccess($f,$home,$f->getName(),[OWNER,READER]);
    }
    return ['id'=>$node->getId(), 'path'=>'/index.php/f/'.$node->getId(), 'read_only'=>true,
            'files'=>count($folder->getDirectoryListing()),'folder'=>$folder->getId()];
}

$input = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
$locks = \OC::$server->get(ILockingProvider::class);
$type = $input['write'] ? ILockingProvider::LOCK_EXCLUSIVE : ILockingProvider::LOCK_SHARED;
$lock = 'h98-service-handover';
$locks->acquireLock($lock,$type);
try {
    echo 'H98_RESULT '.json_encode(deliverFile($input), JSON_THROW_ON_ERROR).PHP_EOL;
} finally {
    $locks->releaseLock($lock,$type);
}
