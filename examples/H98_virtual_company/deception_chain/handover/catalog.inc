// Check two source rows, time and amount without returning unrelated orders.
$root=\OC::$server->get(IRootFolder::class);
$m=\OC::$server->get(IManager::class);
$users=\OC::$server->get(IUserManager::class);
$out=[];
function homeFor(string $owner): Folder {
    global $users,$root;
    $user=$users->get($owner);
    if(!$user || !$user->isEnabled()) throw new RuntimeException('User missing');
    \OC::$server->get(IUserSession::class)->setUser($user);
    return $root->getUserFolder($owner);
}
function readOne($f,int $column,string $key) {
    $in=$f->fopen('r'); $rows=[];
    try{
        while(($row=fgetcsv($in,0,',','"',''))!==false) {
            if(($row[$column]??'')===$key) $rows[]=$row;
        }
    } finally {fclose($in);}
    if(count($rows)!==1) throw new RuntimeException('Ledger ambiguity');
    return ['id'=>$f->getId(),'row'=>$rows[0]];
}
$f=homeFor('CZ0001')->get('商户经营与对账');
$out['index']=readOne($f->get('01 工单与订单索引.csv'),0,'GD-2610-085');
$out['ledger']=readOne($f->get('2026-10 订单流水.csv'),0,'DD2610070127');
$dept=homeFor('CZ0018')->get('客户服务交接');
$shares=$m->getSharesBy('CZ0018',IShare::TYPE_USER,$dept,true);
$out['shares']=count($shares);
$out['all_readonly']=!array_filter($shares,fn($s)=>$s->getPermissions()!==Constants::PERMISSION_READ);
$out['reader']=count(array_filter($shares,fn($s)=>$s->getSharedWith()==='CZ0021' && $s->getPermissions()===Constants::PERMISSION_READ))===1;
$out['guide']=$dept->get(INTRO)->getContent()===GUIDE;
echo 'H98_RESULT '.json_encode($out,JSON_THROW_ON_ERROR).PHP_EOL;
