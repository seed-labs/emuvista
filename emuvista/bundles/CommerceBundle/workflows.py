"""Employee-facing forms and allowed transitions shared with the internal UI.

States are persisted in Chinese so historical records are readable without
the frontend. The service rechecks each decision and its inputs server-side.
"""

from typing import NamedTuple


class Form(NamedTuple):
    label: str
    role: str
    fields: dict
    initial: str
    steps: dict


REVIEW = {'待审批': {'批准': '生效', '驳回': '已驳回'}, '生效': {'撤销': '已撤销'}}
ORDER = {'已受理': {'确认': '办理中', '拒绝': '已拒绝'},
         '办理中': {'办结': '已办结', '退回': '已退回'}}
PUBLISH = {'草稿': {'发布': '已发布'}, '已发布': {'下架': '已下架'}}
INCIDENT = {'待响应': {'接单': '处理中'}, '处理中': {'恢复': '已恢复'}, '已恢复': {'复盘归档': '已归档'}}
SERVICES = ['金融', '生活缴费', '交通出行', '政务', '医疗']
GRANTS = {'support': '客服处理', 'application': '应用审核', 'merchant': '商家运营',
          'reports': '运营统计', 'engineering': '研发与运维'}
CAPABILITIES = ['门店目录','订单查询','会员服务']
FORMS = {
    'claim': Form('保险理赔','support',{'客户':'person','保单':'text','险种':'text'},'待审批',
                   {'待审批':{'批准':'生效','驳回':'已驳回'}}),
    'credit': Form('经营贷款审批','risk',{'客户':'person','金额':'money','期数':['3','6','12']},'待审批',
                   {'待审批':{'批准':'生效','驳回':'已驳回'}}),
    'cooperation': Form('服务商合作', 'merchant', {'服务商':'text','资质编号':'text'}, '待审批', REVIEW),
    'app_release': Form('开放平台提审','application',{'门店':'store','开发者':'text','应用编号':'text',
             '类型':['小程序','第三方应用'],'版本':'text','申请能力':CAPABILITIES},'待审核',{
             '待审核': {'通过':'已核准','退回':'已退回'}, '已核准':{'发布':'已发布','退回':'已退回'},
             '已发布':{'下架':'已下架'}}),
    'access': Form('岗位权限申请', 'employee', {'申请权限': list(GRANTS.values()), '事由': 'memo'}, '待审批', REVIEW),
    'asset': Form('设备领用与归还', 'employee', {'资产编号': 'text', '设备': 'text'}, '待发放', {
        '待发放': {'发放': '使用中', '驳回': '已驳回'}, '使用中': {'归还': '已归还'}}),
    'request': Form('内部服务申请', 'employee', {'类型': ['软件申请', '故障报修', '办公服务'], '说明': 'memo'},
                    '已受理', ORDER),
    'account': Form('账户协议与授权', 'risk', {'客户': 'person', '类型': ['银行卡关联', '扣款协议', '第三方授权'],
                                          '机构': 'text', '业务编号': 'text'}, '待审批', REVIEW),
    'appeal': Form('挂失与申诉', 'risk', {'账户': 'wallet', '事由': 'memo'}, '待复核', {
        '待复核': {'挂失': '已挂失', '驳回': '已驳回'}, '已挂失': {'受理申诉': '申诉中'},
        '申诉中': {'恢复': '已恢复', '驳回申诉': '已挂失'}}),
    'cash': Form('充值与提现', 'reconcile', {'账户': 'wallet', '方向': ['充值', '提现'], '金额': 'money'},
                 '待复核', {'待复核': {'入账': '已入账', '退回': '已退回'}, '入账中': {'核对回执': '已入账'}}),
    'split': Form('商户分账', 'reconcile', {'原交易': 'sale', '收款方': 'wallet', '金额': 'money'},
                  '待复核', {'待复核': {'入账': '已入账', '退回': '已退回'}, '入账中': {'核对回执': '已入账'}}),
    'fee': Form('商户服务费开票','reconcile',{'原交易':'sale','发票抬头':'text','金额':'money'},
                '待开票',{'待开票':{'扣费并开票':'已开票','退回':'已退回'},'入账中':{'核对回执':'已开票'}}),
    'invoice': Form('开票', 'reconcile', {'原交易': 'sale', '发票抬头': 'text', '金额': 'money'},
                    '待开票', {'待开票': {'开具': '已开票', '退回': '已退回'}, '已开票': {'冲红': '已冲红'}}),
    'shared': Form('共同收支', 'reconcile', {'账本': 'text', '成员': 'person', '方向': ['收入', '支出'],
                                            '金额': 'money'}, '待核对', {'待核对': {'登记': '已登记', '退回': '已退回'}}),
    'partner': Form('签约方与门店档案', 'merchant', {'主体': 'partner', '门店': 'store',
                '资质编号': 'text', '合同编号': 'text', '店员': 'text', '委托事项': 'text'}, '待审批', REVIEW),
    'version': Form('开发者与版本', 'application', {'门店': 'store', '开发者': 'text', '版本': 'text',
                   '申请能力': ['门店目录', '订单查询', '会员服务']}, '待审核', {
                       '待审核': {'通过': '已核准', '退回': '已退回'}, '已核准': {'发布': '已发布'},
                       '已发布': {'下架': '已下架'}}),
    'article': Form('内容发布', 'merchant', {'栏目': ['公告', '帮助文章', '生活号'], '正文': 'memo'}, '草稿', PUBLISH),
    'campaign': Form('会员与营销活动', 'merchant', {'类型': ['会员卡', '积分', '优惠券', '公益活动'],
                  '发放总量': 'integer', '活动规则': 'memo'}, '草稿', PUBLISH),
    'award': Form('权益发放与核销', 'merchant', {'活动': 'campaign', '客户': 'person', '份数': 'integer'},
                  '已发放', {'已发放': {'核销': '已使用', '收回': '已收回'}, '已使用': {'退还': '已发放'}}),
    'catalog': Form('机构与服务目录', 'merchant', {'机构': 'text', '分类': SERVICES, '授权事项': 'text'}, '草稿', PUBLISH),
    'external': Form('合作业务订单', 'support', {'服务': 'catalog', '客户': 'person', '授权单号': 'text',
                     '办理事项': 'memo'}, '已受理', ORDER),
    'release': Form('研发与发布', 'engineering', {'需求编号': 'text', '代码仓库': 'text', '提交版本': 'text',
                    '应用': 'service', '变更说明': 'memo'}, '待评审', {
                        '待评审': {'同意': '待构建', '退回': '已退回'}, '待构建': {'记录构建': '待测试'},
                        '待测试': {'测试通过': '待发布', '测试失败': '已退回'},
                        '待发布': {'发布': '已发布'}, '已发布': {'回退': '已回退'}}),
    'incident': Form('告警与值班处置', 'engineering', {'应用': 'service', '影响范围': 'memo'},
                     '待响应', INCIDENT),
    'duty': Form('值班安排', 'engineering', {'应用': 'service', '开始时间': 'datetime', '结束时间': 'datetime'},
                 '已安排', {'已安排': {'交班': '已交班', '取消': '已取消'}}),
}
