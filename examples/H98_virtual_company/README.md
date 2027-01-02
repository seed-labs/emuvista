# Virtual Company — Ant Group business simulation

Company applications on [H01's segmented AS164 campus](../H01_mini_internet_with_company/).
The public website has eight sections covering the group, Alipay services,
merchants, developers, service partners, help, jobs and Ant Digital.
Visitors can apply for jobs, follow interview updates and try local inference.
Merchants, service providers, developers and customers sign in to separate
consoles. The wallet runs on its own simulated host.
The [business plan](../../docs/ant-group-plan.md) lists the public services,
wallet functions and internal systems covered by the simulation.
Employees reach the internal portal from the office LAN or after connecting
to the demo VPN.

The standard build includes the [historical business records](initial_data/README.md).
The compiler verifies and indexes the orders. On startup, the application
initializers load the related records into the employee systems.

H98 and E98 use the same historical snapshot and [review topics](deception_chain/review_topics.json)
to prepare [staff handovers](#staff-handovers). The [legacy trial controller](deception_chain/README.md),
its separate OA archive and the experimental scoring tools remain independent.

H98 is the standalone company. You operate its applications manually.
The public assistants run locally and require no external model settings.
For autonomous employees, scripted visitors and the workforce monitor,
use [E98](../../experiments/E98_virtual_company_with_agents/).

## Start

H98 generates the complete network. H00, H01 and E98 share network resources
with H98. Before switching or recompiling, run `docker compose down` in the
previous deployment's `output/` directory. A new compile starts with fresh
data unless you reuse a [persistent state directory](#build-cache-and-persistent-data).

From this directory, use the project's Python environment and Docker Compose on Linux.

```sh
python3 virtual_company.py
cd output
DOCKER_BUILDKIT=0 docker compose build
docker compose up -d
```

The script generates the network and application configuration in `output/`.
Compose builds the network, identity, chat and wallet images together.
H98 uses the existing payment backend with a separate Ant Design wallet and
operations console built from [ant-wallet](../../docker_images/ant-wallet/).
The first startup initializes databases and demo accounts.
In `output/`, use `docker compose ps -a` to check progress. The
`-initialize` containers should exit with code 0. Wait for
`company-commerce-initialize` and `company-bank-initialize` to finish, and
for `company-local-model` to become healthy before testing all workflows.

### Find the historical records

From the office LAN or VPN, sign in as `EMP0001` or `EMP0003` and open
**员工门户 → 历史订单查询** (`http://ops.alipay.com/office#history`).
Search for ticket `GD-2609-001` to see the ¥17.69 order `DD2609120154` at 望江食集.
The same ticket number appears in Helpdesk, Work Chat and Projects.
Knowledge page `KB-001` records the outcome.

| Application | Records available after initialization |
| --- | --- |
| Staff workspace | 34,629 historical orders, searchable by order, ticket, knowledge page, chat reference, merchant or customer alias |
| ERP / HR | 8 departments, 40 employee profiles, 100 merchants and 150 expense claims |
| Helpdesk and Work Chat | 300 tickets and 5,000 channel messages |
| Projects and Knowledge | 3 projects, 150 tasks and 80 case notes |
| Cloud drive | 10 reconciliation files in **支付宝业务对账**. Existing deployments retain their shared folder. |

Historical orders are available for lookup. Wallet balances use the payment
backend's opening balances. Historical expense claims retain the recorded approval
status and generate no new accounting entries. Restarting with the same application
data preserves these records and subsequent edits.

### Staff handovers

In **员工工作台 → 历史订单查询**, look up `KB-025`, `GD-2610-085` or `DD2610070127`.
All three identify the same order. Choose **查看交接** to see the original
ticket, knowledge page, project, chat and monthly ledger references when
available. Repeated lookups reuse the record. Browsing a list of orders
does not request a draft for every row.

**员工工作台 → 业务交接** (`http://ops.alipay.com/office#handover`) also shows
wallet inquiries, assignments, replies and changes to office requests,
assets, releases and incident reports. Each step keeps its original ID.
The staff role and task ownership determine which records are visible.
Follow the link from a wallet support notification in Work Chat to open
the associated GLPI ticket's history in the workspace.

The existing local Qwen model drafts review suggestions in the background.
It receives the type, stage and approved review fields, without the original
question, mail body or account details. A failed draft is retried without
blocking the workflow. Advice stays internal and never changes an order,
answers a customer or approves a task. The timeline refreshes every 15 seconds.

### Browser access

Open the [website](http://127.0.0.1:8094/) and [wallet](http://127.0.0.1:8095/)
directly in a host browser. The gateway also publishes VPN on UDP 1194.
From a separate machine on the test network, replace `127.0.0.1` with the
server's test IP. The [network map](http://127.0.0.1:8080/) is local to the host.

To browse using simulated domains or reach internal applications, start a
workstation proxy in another terminal from `examples/H98_virtual_company/`.

```sh
python3 preview.py
```

Keep the preview process open. Use separate browser profiles with SOCKS5
and remote DNS. The host is `127.0.0.1` for each profile.

| Profile | Port | First page | Demo identity |
| --- | --- | --- | --- |
| Visitor | 10899 | `http://wallet.alipay.com/` | `lin` |
| HQ | 10898 | `http://portal.alipay.com/` | Carol, `EMP0003` |
| VPN | 10900 | `http://portal.alipay.com/` | Remote employee |
| Branch | 10902 | `http://portal.alipay.com/` | Branch employee |
| Operations | 10901 | `http://audit.alipay.com:3000/` | Grafana administrator |

On Linux, open an isolated Chrome profile for the visitor.

```sh
google-chrome --user-data-dir="$HOME/.h98-visitor" --proxy-server="socks5://127.0.0.1:10899" http://wallet.alipay.com/
```

With Docker and `preview.py` in WSL2, run the equivalent command in Windows
PowerShell when localhost forwarding is enabled.

```powershell
& "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" --user-data-dir="$env:LOCALAPPDATA\H98-Visitor" --proxy-server="socks5://127.0.0.1:10899" http://wallet.alipay.com/
```

For a second role, change the profile directory, port and initial page
together. In Firefox, select SOCKS v5 and enable proxy DNS for SOCKS v5.
Keep the preview process running while using simulated domains.

### Build cache and persistent data

The first build also obtains a pinned Linux x86-64 llama.cpp binary and
a 491 MB Qwen2.5 0.5B Instruct GGUF. Runtime inference uses CPU and an
internal network. An optional `EMUVISTA_CACHE` directory can contain
`llama.zip` and `model.gguf`. Only files matching the Dockerfile checksums
are used. The default cache is `~/.cache/emuvista`. The model catalog contains
illustrative products. The trial, help assistant and wallet assistant use the
local Qwen model. The same H98 build includes a private Apache Fineract
partner bank with its own PostgreSQL database.

Before recompiling, run `docker compose down` in `output/` and return to the
H98 directory with `cd ..`. Recompile for a fresh company. For persistent data, use
`python3 virtual_company.py --state ~/.local/share/emuvista/h98` instead.
The new China/CNY organization and sample merchant tasks are seeded on first
initialization. Use a new state directory to keep an earlier ledger intact.

## Demo accounts and sites

Only use the simulated domains inside H98 or a dedicated browser profile using
the H98 proxy and remote DNS. Use the loopback links below from a normal host
browser. No public DNS, system hosts file or certificate changes are needed.

For a fresh company, [wallet-logins.json](wallet-logins.json) lists the
personal, merchant and service provider credentials. For an existing deployment,
use `output/demo-wallet.json` from that build. Sign out before changing accounts.
Sessions last one hour.

| Browser on the host | Simulated address | Demo accounts |
| --- | --- | --- |
| [Group](http://127.0.0.1:8094/) and [jobs](http://127.0.0.1:8094/jobs/) | `www.alipay.com`, `www.alipay.com/jobs/` | Public |
| [Personal services](http://127.0.0.1:8094/alipay/) | `www.alipay.com/alipay/` | Public service guide |
| [Wallet](http://127.0.0.1:8095/) | `wallet.alipay.com` | `lin`, `yu` |
| [Merchants](http://127.0.0.1:8094/merchant/) | `www.alipay.com/merchant/` | `tea`, `books` under 登录商家平台 |
| [Service provider](http://127.0.0.1:8094/partner/) | `www.alipay.com/partner/` | `provider` under 登录服务商 |
| [Open platform](http://127.0.0.1:8094/open/) | `www.alipay.com/open/` | Public, plus signed merchants and delegated providers |
| [Help](http://127.0.0.1:8094/help/) | `www.alipay.com/help/` | Public, plus all demo accounts |
| [Model catalog](http://127.0.0.1:8094/models/) | `www.alipay.com/models/` | Public |

## Employee applications and login

| Application | URL from the assigned network |
| --- | --- |
| Employee portal | `http://portal.alipay.com/` |
| Staff workspace | Tasks, access, internal mail, meetings, operations, reports and releases at `http://ops.alipay.com/office` |
| Company identity | `http://sso.alipay.com/realms/company/account/` |
| ERP / HR, merchant records and accounting | ERP `http://erp.alipay.com/app`, HR `http://erp.alipay.com/hrms`, customers `http://erp.alipay.com/app/customer`, payment entries `http://erp.alipay.com/app/payment-entry` |
| Merchant review, payments, risk, refunds, reconciliation and customer service | Operations console `http://ops.alipay.com/` from the office or VPN |
| Published shops | Merchant directory `https://developers.alipay.com:8243/merchant-directory/1.0.0/stores` |
| Cloud drive | cloud.alipay.com `http://cloud.alipay.com/` |
| Work chat | chat.alipay.com `https://chat.alipay.com/` |
| Projects | projects.alipay.com `http://projects.alipay.com/` |
| Knowledge | wiki.alipay.com `http://wiki.alipay.com/` |
| Helpdesk and assets | helpdesk.alipay.com `http://helpdesk.alipay.com/` |
| Open-platform operations | WSO2 developer portal `https://developers.alipay.com:9443/devportal` and publisher `https://developers.alipay.com:9443/publisher` |
| Operations and audit | Grafana `http://audit.alipay.com:3000/` from the management LAN |

Inside the simulation use the DNS resolver at `10.150.0.54`. Internal applications
use their company domains for login and callbacks. Chat and WSO2 use demo HTTPS
certificates.

Use the [HQ, VPN or branch browser profile](#browser-access) for the employee
portal. Grafana requires the operations workstation.

Sign in at the portal with an employee ID below. Look up the initial password
under `employees` in this build's `output/initial-logins.json`.
Each gateway keeps its own session for up to eight hours with a 30-minute
idle timeout. The portal, operations, projects and helpdesk offer **切换账号**
and **退出本系统**. The operations console and staff workspace share one login.
An explicit sign-out keeps that app on the login chooser while other apps
stay signed in. To use a system-specific account for a seeded employee,
choose the system login link and look up that app's password in
`output/demo-staff.json`. Keep the file private. These accounts use separate
Keycloak realms. New employees use the company identity provider.
ERP, chat and cloud storage keep their own account menus. For native sign-in,
use `/login?direct=1` on ERP or cloud storage and `/login/?direct=1` on chat.

| Employee ID | Name | Initial responsibilities |
| --- | --- | --- |
| `EMP0001` | Alice Chen | Engineering manager, interviews, leave and expense approval, purchasing and sales |
| `EMP0002` | Bob Li | Employee self-service and business collaboration |
| `EMP0003` | Carol Wang | HR and accounting |

Employee IDs are stable. [company.json](company.json) seeds the company once.
Maintain employees in ERP/HR afterwards. ERP's Employee record supplies the name,
email, department, manager and employment status. A directory worker updates the
identity provider and application accounts through their native APIs every
30 seconds. Applications keep their own business permissions.

For a new employee, HR creates the Employee with a stable employee number. An
administrator opens that Employee, fills **Company Email**, selects **Company
Email** as the preferred contact email, saves, and clicks **Create User**.
The directory creates the central login. Find the temporary password under
`onboardingPassword` in `output/initial-logins.json`. The new employee changes
it at first login.

For setup and recovery, look up the indicated `administrators` keys in
`output/initial-logins.json`. The Company login and identity administration
console share the identity administrator account.

| Application | Account | Password source |
| --- | --- | --- |
| Identity administration at `http://sso.alipay.com/admin/` | `admin` | `administrators.identity` |
| ERP / HR | `Administrator` | `administrators.erp` |
| Cloud drive | `admin` | `CompanyDrive123!` |
| Work chat | `admin@company.com` | `administrators.chat` |
| Helpdesk backend | `glpi` | `administrators.helpdesk` |
| WSO2 API Manager | `admin` | `admin` |
| Grafana | `admin` | `administrators.audit` |

Projects and Helpdesk use their native trusted-header login behind an OIDC
gateway. Project employee lookup uses IdentityBundle's LDAP catalog. Their browser entry points require Company login; API routes retain
native API authentication. Knowledge uses native signed SAML.
ERP and work chat also retain native administrator login. Cloud's local login
is available at `/login?direct=1`.

## Verify the demo

From the H98 directory, after the application initializers have finished:

```sh
python3 checks/check_demo.py
```

The check exercises public recruitment and redirects, OSPF adjacencies, inter-site routes,
HQ, branch and VPN access, private
network boundaries, app redirects, portal access logs and a native leave
approval from employee submission through manager approval to employee
confirmation. It creates a leave record, so run it on a fresh demo state.
Use `--skip-leave` to repeat the network, application and audit checks
without submitting another leave request.

On a dedicated test deployment, add `--failover` to briefly bring down both
ends of the link between the two data centers. The test checks a request from
DC A to the wiki in DC B via HQ, restores the link and checks the direct route.
While routing converges, other cross-site requests may be interrupted.

Run `python3 checks/check_demo.py --commerce` on a fresh deployment to include merchant
onboarding, publication, delegated access, payment, refund, risk review,
reconciliation, support assignment, internal mail, meetings, permission changes,
asset return, repairs, simulated release and rollback,
marketing, partner authorizations and orders, simulated deposits, withdrawals,
merchant splits, notifications and audit. This creates demo
transactions and tickets. Add `--skip-leave` if leave was tested earlier.

Add `--public` to exercise public recruitment and HR notifications, card
and bank balances, partner orders, payment codes, merchant settlement,
coupons and developer releases. Use `--onboard` to include creation of a
new employee and directory synchronization. Use fresh data for this
scenario because it changes balances, applications and authorization.

Run `python3 checks/check_demo.py --all` to combine `--commerce`, `--onboard`,
`--enterprise` and `--models`. Link failover requires the separate
`--failover` option. `--onboard` includes `--public`. The enterprise test posts
procurement and sales documents, reconciles inventory and payments, and
checks expense reimbursement, attendance and a monthly salary slip.
The model test checks responses, usage and history isolation in all three
conversation views and verifies that chat leaves the wallet balance unchanged.

## Try the business workflows

- **Payments:** Sign in to the wallet as `lin` (林一), pay 湖畔茶铺 32.00, open the bill and
  request an 8.00 refund. Carol (`EMP0003`) approves it under 支付与退款 and
  runs 清算对账. Refresh the wallet to see the refund. All balances are simulated.
- **Onboarding:** Sign in as `books` (云栖书屋) on the merchant site and apply. Alice (`EMP0001`) approves the
  merchant in 商户与授权. Sign as the shop, submit a mini program, then approve
  it as Alice. The shop appears in both the wallet and the directory. Grant
  西湖数字服务 access to review orders, then revoke it and refresh the provider view.
- **Support:** Submit a question from a wallet bill. Bob (`EMP0002`) can
  answer in 客户服务. The reply updates the GLPI ticket and the wallet.
- **Leave:** Bob requests Annual Leave for a future weekday in HR. Alice approves
  it. Each employee has 20 days for the current calendar year.
- **Expenses:** Bob creates an Expense Claim of type Travel. Alice sets the
  sanctioned amount and `Main - ANT` cost center, approves and submits it.
  Accounting creates its payment journal. Approved claims notify chat's finance
  channel when chat is available.
- **Purchasing and inventory:** create a Purchase Order for 云栖办公设备（模拟供应商）
  and `COMPANY-LAPTOP`; receive it into `Stores - ANT`, then create the
  Purchase Invoice and Payment Entry.
- **Sales:** create a Sales Order for 湖畔茶铺（模拟商户）, deliver the stocked item,
  invoice it and record the customer's payment.
- **Payroll:** Company Monthly Salary is assigned to the initial employees with
  a base of CNY 5,000. Create a Salary Slip to calculate it. Recruitment and
  onboarding are described below.
- **Collaboration:** use company chat channels, the 支付宝开放平台 · 湖畔茶铺小程序接入 project,
  knowledge pages, cloud files and Helpdesk tickets with the same employee login.
- **Shared profiles:** change Bob's first name on his Employee record. After the
  next sync, inspect his identity, cloud, chat, project, knowledge and helpdesk accounts; the employee ID stays fixed.

The company starts with CNY 100,000 of opening cash in its native accounting
ledger. This example records internal business operations and does not connect
external bank or payment systems. Appraisal completion and full payroll
disbursement have not been verified end to end.

## Recruitment and onboarding

Use the native ERP search bar to open the document types below. These operations
were verified with a runtime hire, Dave Liu (`EMP0004`), without editing JSON or
recompiling the world.

| Step | Operator | Native operation |
| --- | --- | --- |
| Prepare interviews | Carol | Create a Skill and an Interview Round; add expected skills and select Alice as interviewer |
| Publish a vacancy | Carol | Create or edit a Job Opening, set its designation and department, and enable Publish; candidates can browse `/jobs` |
| Apply | Candidate | Choose a simulated résumé at `/jobs/` and select 投递简历. Keep the same browser profile to view interview and offer notices |
| Interview | Carol / Alice | Set the applicant's designation, create an Interview and schedule it; Alice submits Interview Feedback, then HR submits the cleared interview |
| Offer | Carol | Submit a Job Offer and record the candidate's response as Accepted |
| Plan onboarding | Carol | Create an Employee Onboarding linked to the applicant and offer; choose the company holiday list and add activities with assignees and required-task flags; submit it to create native tasks |
| Complete tasks | Assignees | Complete their assigned Tasks; required activities block premature employee creation |
| Create the employee | Carol | On the onboarding form, choose Create → Employee; enter a unique employee number, name, gender, birth/join dates, department and manager |
| Open the account | Administrator | On the Employee, fill Company Email, choose it as Preferred Contact Email, save, and click Create User; the central directory provisions application accounts |
| Finish setup | Carol / employee | Submit Leave Allocation and Salary Structure Assignment; the employee signs in through Company and changes the temporary password; HR closes the vacancy |

Administrators can prepare reusable Employee Onboarding Templates. HR can also
enter activities directly. Onboarding creates tasks in ERP's own project module;
these are independent of ProjectBundle. Alice and Carol have the native Projects
User role needed to handle those tasks, and Alice also has the Interviewer role.

The onboarding-to-employee link is retained even when all tasks were completed
before employee creation. Company Email is editable before account linking and
becomes read-only afterwards. Runtime hires were verified with ERP/HR, cloud, projects,
knowledge, helpdesk and chat single sign-on. Chat asks new users to confirm their
email visibility on first entry. Each application retains its own permissions.

HR records offer acceptance. The candidate sees notices on the public jobs
page. The staff mailbox is internal. External email delivery and electronic
signing are outside this example.

## Deployment layout

H98 enables the multi-site option of H01. Within the simulated enterprise AS,
the HQ core connects to two data centers and a branch. A direct link between
data centers and a second branch uplink to DC B provide alternate OSPF paths.
Only the five transit networks form adjacencies. The office networks
(`10.164.50.0/24` and `10.164.51.0/24`) reach employee applications through
the same zone policy. Database access is restricted to application services.
DC A and B host distinct applications with separate data networks.

The staff workspace shares the operations gateway and persists forms, mail
and decisions in the commerce database. It initializes sample tasks once.
Release steps record simulated builds, tests and rollbacks. They do not execute
code. Monitoring checks configured service ports every 30 seconds. See the
[internal service plan](../../docs/ant-group-plan.md#内部服务) for the functional scope.

| Application | Application addresses | Data addresses |
| --- | --- | --- |
| Cloud drive | 10.164.20.16 | 10.164.30.10, 10.164.30.12 |
| Employee portal | 10.164.20.17 | — |
| Open-platform operations | 10.164.20.19 | Embedded API Manager data |
| ERP / HR | 10.164.20.60–65 | 10.164.30.60–61 |
| Identity | 10.164.20.70–72 | 10.164.30.70–71 |
| Projects | 10.164.21.80–83 | 10.164.31.80 |
| Knowledge | 10.164.21.90–91 | 10.164.31.90 |
| Helpdesk | 10.164.20.100–102 | 10.164.30.100 |
| Work chat | 10.164.20.110–111 | 10.164.30.110–113 |
| Wallet API, staff gateway and workspace initialization | 10.164.20.120–122 | — |
| Payment backend and private web assets | — | 10.164.30.130–143 |

Audit services use `10.164.40.20–22` on the management LAN. Alloy collects
employee portal access logs, Loki stores them, and Grafana provides the query
UI. Select the Company Audit data source and query `{job="company_portal"}`
for portal visits or `{job="company_operations"}` for business events.
[Grafana Alloy syslog documentation](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.syslog/)

### Network security monitoring

H98 and E98 apply the same policy on both DMZ sites. Host ports 8094 and
8095 and simulated domain visits reach the same Nginx rules. The sites accept
GET, HEAD and POST, limit bodies to 16 KiB and allow 60 requests per second
per peer with a burst of 120. Visits through the host gateway share a peer
address. A denial alert may therefore reflect activity by multiple users.

On the [Operations browser profile](#browser-access), open
`http://audit.alipay.com:3000/d/company-security/` and sign in as `admin`
with `administrators.audit` from this build's `output/initial-logins.json`.
The **网络安全概览** dashboard shows Web traffic, rejected requests, firewall
drops, VPN connections and alerts. In Grafana Explore, select **Company Audit**
and query `{job="company_security"} | json` for individual events.

The security sensor at `10.164.40.23` accepts UDP 1516 from the two DMZ
sites, the boundary and core firewalls, and the VPN gateway. It sends
normalized records to Alloy. The security stream uses temporary client IDs
and excludes URLs, cookies, request bodies and VPN usernames. Network probes
report every 15 seconds. UDP delivery is best effort.

| Alert | Trigger |
| --- | --- |
| Repeated Web denials | Five policy denials or five 401/403 responses in one minute for a site and peer |
| Upstream errors | Five server errors in one minute on a site |
| Firewall drop spike | At least 100 dropped packets in one sample |
| Missing telemetry | A network probe has been silent for 90 seconds |

After startup, run `python3 checks/check_demo.py --security-only` in H98
to visit the two sites and verify fresh reports in Loki. The check requires
no changes to business data. The dashboard adds no host ports.

Open-platform operations use WSO2 API Manager's native publisher and developer
portal. ERPNext's native customer and accounting modules handle internal merchant
records and bookkeeping. The public recruitment page uses Frappe HR openings,
applicants, interviews and submitted offers. Use the same browser profile
to check application status. No real applicant data is required.
[WSO2 Docker distribution](https://github.com/wso2/docker-apim)

ERP trusts the chat certificate for notifications. The configured ERP image
uses AMD64.
