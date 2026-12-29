import { Router } from 'express'
import { randomUUID, timingSafeEqual } from 'node:crypto'
import { readFileSync } from 'node:fs'
import type { Prisma } from '@prisma/client'
import { z } from 'zod'
import type { BaseService, CurrencyService } from '../controller'
import { Scope, userAuth } from '../server/auth'
import { asyncHandler } from '../server/handlers'
import { context, type Context } from '../utils/context'
import { badRequest, forbidden, notFound } from '../utils/error'
import { BankFunding } from '../bank/funding'

interface Merchant { id: string; secret: string; name: string; returnOrigins: string[]; notifyURL: string }
interface Allocation { payee: string; amountMinor: number; label: string; transferId: string }
interface Checkout {
  id: string; merchant: string; order: string; group: string; currency: string;
  allocations: Allocation[]; amountMinor: number; returnURL: string;
  status: string; created: string; owner?: string; payer?: string; source?: string;
  notified?: boolean;
}
const queues = new Map<string, Promise<unknown>>()
async function serialize<T>(id: string, action: () => Promise<T>): Promise<T> {
  const previous = queues.get(id) ?? Promise.resolve()
  const operation = previous.catch(() => undefined).then(action)
  queues.set(id, operation)
  try { return await operation }
  finally { if (queues.get(id) === operation) queues.delete(id) }
}
function merchants(): Merchant[] {
  return process.env.PAYMENT_MERCHANT_CONFIG ? JSON.parse(readFileSync(process.env.PAYMENT_MERCHANT_CONFIG, 'utf8')) : []
}
function merchant(id: string, authorization?: string) {
  const value = merchants().find(item => item.id === id)
  const supplied = Buffer.from(authorization?.replace(/^Bearer /, '') ?? '')
  const expected = Buffer.from(value?.secret ?? '')
  if (!value || supplied.length !== expected.length || !timingSafeEqual(supplied, expected)) throw forbidden('Merchant credentials are invalid')
  return value
}
const key = (id: string) => `checkout:session:${id}`
async function load(currency: CurrencyService, id: string): Promise<Checkout> {
  const row = await currency.db.value.findUnique({ where: { tenantId_key: { tenantId: currency.model.code, key: key(id) } } })
  if (!row) throw notFound('Checkout not found')
  return row.value as unknown as Checkout
}
async function save(currency: CurrencyService, session: Checkout) {
  await currency.db.value.update({ where: { tenantId_key: { tenantId: currency.model.code, key: key(session.id) } },
    data: { value: JSON.parse(JSON.stringify(session)) as Prisma.InputJsonValue } })
}
function publicSession(session: Checkout) {
  const { owner, payer, source, notified, ...result } = session
  return result
}
const delivering = new Set<string>()
async function notify(currency: CurrencyService, session: Checkout) {
  if (session.status !== 'paid' || session.notified || delivering.has(session.id)) return
  const receiver = merchants().find(item => item.id === session.merchant)
  if (!receiver) return
  delivering.add(session.id)
  try {
    // The receiver independently retrieves this receipt with its merchant secret.
    const result = await fetch(receiver.notifyURL, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: session.id, group: session.group }), signal: AbortSignal.timeout(10000) })
    if (result.ok && (await result.json() as { paid?: boolean }).paid === true) {
      session.notified = true
      await save(currency, session)
    }
  } catch { /* A later delivery can confirm the same paid order. */ }
  finally { delivering.delete(session.id) }
}
const input = z.object({ order: z.string().min(1).max(100), returnURL: z.url(),
  allocations: z.array(z.object({ payee: z.uuid(), amountMinor: z.number().int().positive().max(100000000),
    label: z.string().min(1).max(100) }).strict()).min(1).max(20) }).strict()

/** Orders and recipients are fixed by the merchant; only the payer chooses a funding source. */
export function getRoutes(service: BaseService) {
  const router = Router()
  router.post('/:code/checkout/merchants/:merchant/sessions', asyncHandler(async (req, res) => {
    const partner = merchant(req.params.merchant, req.headers.authorization)
    const parsed = input.safeParse(req.body)
    if (!parsed.success) throw badRequest('Checkout requires an order, return URL and positive recipient amounts')
    const data = parsed.data
    if (!partner.returnOrigins.includes(new URL(data.returnURL).origin)) throw badRequest('Return origin is not registered')
    const currency = await service.getCurrencyController(req.params.code)
    if (currency.model.scale !== 2) throw badRequest('Checkout currently supports two-decimal currencies')
    const sessionId = randomUUID()
    for (const item of data.allocations) {
      const account = await currency.accounts.getFullAccount(item.payee)
      if (account.status !== 'active') throw badRequest('Recipient wallet is not active')
    }
    const session: Checkout = { id: sessionId, merchant: partner.id, order: data.order, group: req.params.code,
      currency: currency.model.symbol, allocations: data.allocations.map(item => ({ ...item, transferId: randomUUID() })),
      amountMinor: data.allocations.reduce((sum, item) => sum + item.amountMinor, 0), returnURL: data.returnURL,
      status: 'unpaid', created: new Date().toISOString() }
    // One durable session per merchant order, including concurrent checkout submissions.
    await currency.db.value.create({ data: { key: key(session.id), value: JSON.parse(JSON.stringify(session)) as Prisma.InputJsonValue } })
    const index = `checkout:order:${partner.id}:${data.order}`
    await currency.db.value.upsert({ where: { tenantId_key: { tenantId: currency.model.code, key: index } },
      create: { key: index, value: { id: sessionId } }, update: {} })
    const winner = await currency.db.value.findUniqueOrThrow({ where: { tenantId_key: { tenantId: currency.model.code, key: index } } })
    const id = (winner.value as { id: string }).id
    if (id !== sessionId) {
      await currency.db.value.delete({ where: { tenantId_key: { tenantId: currency.model.code, key: key(session.id) } } })
      const existing = await load(currency, id)
      if (JSON.stringify(existing.allocations.map(item => [item.payee, item.amountMinor, item.label])) !== JSON.stringify(data.allocations.map(item => [item.payee, item.amountMinor, item.label])))
        throw badRequest('Order was already registered with different recipients or amounts')
      res.json(publicSession(existing)); return
    }
    res.json(publicSession(session))
  }))
  router.get('/:code/checkout/merchants/:merchant/sessions/:id', asyncHandler(async (req, res) => {
    const partner = merchant(req.params.merchant, req.headers.authorization)
    const session = await load(await service.getCurrencyController(req.params.code), req.params.id)
    if (session.merchant !== partner.id) throw forbidden('Checkout belongs to another merchant')
    res.json(publicSession(session))
  }))
  router.post('/:code/checkout/merchants/:merchant/sessions/:id/cancel', asyncHandler(async (req, res) => {
    const partner = merchant(req.params.merchant, req.headers.authorization)
    const currency = await service.getCurrencyController(req.params.code)
    // Use the same queue as payment so only one can claim an unpaid checkout.
    const session = await serialize(req.params.id, async () => {
      const current = await load(currency, req.params.id)
      if (current.merchant !== partner.id) throw forbidden('Checkout belongs to another merchant')
      if (current.status === 'cancelled') return current
      if (current.status !== 'unpaid') {
        throw badRequest('Only an unpaid checkout can be cancelled. Check the payment receipt before trying again.')
      }
      current.status = 'cancelled'
      await save(currency, current)
      return current
    })
    res.json(publicSession(session))
  }))
  router.get('/:code/checkout/sessions/:id', asyncHandler(async (req, res) => {
    res.json(publicSession(await load(await service.getCurrencyController(req.params.code), req.params.id)))
  }))
  router.get('/:code/checkout/accounts', userAuth([Scope.AccountingWrite]), asyncHandler(async (req, res) => {
    const currency = await service.getCurrencyController(req.params.code)
    const ctx = context(req)
    await currency.users.checkUser(ctx)
    const accounts = await currency.db.account.findMany({ where: { users: { some: { userId: ctx.type === 'user' ? ctx.userId : '' } } } })
    res.json({ accounts: accounts.map(account => ({ id: account.id, balanceMinor: Number(account.balance), name: account.code })) })
  }))
  router.post('/:code/checkout/sessions/:id/pay', userAuth([Scope.AccountingWrite]), asyncHandler(async (req, res) => {
    const parsed = z.object({ payer: z.uuid(), source: z.string().regex(/^(balance|[a-f0-9]{32})$/) }).strict().safeParse(req.body)
    if (!parsed.success) throw badRequest('Choose a wallet and payment source')
    const currency = await service.getCurrencyController(req.params.code)
    const ctx = context(req)
    await currency.users.checkUser(ctx)
    const session = await serialize(req.params.id, async () => {
      const session = await load(currency, req.params.id)
      if (session.status === 'unpaid') await pay(currency, session, ctx, parsed.data)
      return session
    })
    await notify(currency, session)
    res.json(publicSession(session))
  }))
  return router
}
async function pay(currency: CurrencyService, session: Checkout, ctx: Context, data: { payer: string; source: string }) {
  const account = await currency.accounts.getFullAccount(data.payer)
  if (ctx.type !== 'user' || !account.users?.some(user => user.id === ctx.userId)) throw forbidden('Wallet belongs to another user')
  if (session.allocations.some(item => item.payee === data.payer)) throw badRequest('You cannot purchase from your own wallet')
  if (data.source === 'balance' && account.balance < session.amountMinor)
    throw badRequest('Payment balance is insufficient')
  session.owner = ctx.userId; session.payer = data.payer; session.source = data.source
  session.status = 'processing'
  await save(currency, session)
  await settle(currency, session, ctx)
}

/** Only the original submission carries authorization to initiate transfers. */
async function settle(currency: CurrencyService, session: Checkout, authorization?: Context) {
  const { payer, source, owner } = session
  if (!owner || !payer || !source) return
  const ctx: Context = authorization ?? { type: 'user', userId: owner }
  let credited = 0
  let status = 'pending'
  try {
    for (const item of session.allocations) {
      const description = `Order ${session.order}: ${item.label}`
      if (source === 'balance') {
        const transfer: Awaited<ReturnType<typeof currency.transfers.getTransfer>> = authorization
          ? await currency.transfers.createTransfer(ctx, { id: item.transferId, amount: item.amountMinor,
              state: 'committed', payer: { type: 'accounts', id: payer },
              payee: { type: 'accounts', id: item.payee }, meta: { description } })
          : await currency.transfers.getTransfer(ctx, item.transferId)
        if (transfer.id !== item.transferId || transfer.amount !== item.amountMinor ||
            transfer.payer.id !== payer || transfer.payee.id !== item.payee) break
        if (transfer.state === 'failed' && !credited) status = 'failed'
        if (transfer.state !== 'committed') break
      } else {
        const bank = new BankFunding(currency, ctx)
        const receipt: Awaited<ReturnType<BankFunding['receipt']>> = authorization
          ? await bank.pay({ id: item.transferId, source, payer, payee: item.payee, amountMinor: item.amountMinor, description })
          : await bank.receipt(item.transferId)
        if (receipt.id !== item.transferId || receipt.source !== source || receipt.payer !== payer ||
            receipt.payee !== item.payee || receipt.amountMinor !== item.amountMinor || receipt.currency !== session.currency) break
        if (receipt.status !== 'completed') {
          if (receipt.bankTransactionId) status = 'debited'
          else if (receipt.status === 'failed' && !credited) status = 'failed'
          break
        }
      }
      credited++
    }
  } catch { /* Missing or uncertain receipts stay open for reconciliation. */ }

  if (credited === session.allocations.length) status = 'paid'
  if (status === 'pending' && session.status === 'debited') return
  if (session.status === status) return
  session.status = status
  if (status === 'paid') session.notified = false
  await save(currency, session)
}

/** Reconcile original receipts and redeliver unacknowledged merchant notifications. */
export async function recoverCheckouts(currency: CurrencyService) {
  const rows = await currency.db.value.findMany({ select: { key: true }, where: {
    tenantId: currency.model.code, key: { startsWith: 'checkout:session:' },
    OR: [...['processing', 'pending', 'debited'].map(status => ({ value: { path: ['status'], equals: status } })),
      { value: { path: ['notified'], equals: false } }]
  } })
  for (const row of rows) {
    const id = row.key.slice('checkout:session:'.length)
    try {
      const session = await serialize(id, async () => {
        const current = await load(currency, id)
        if (['processing', 'pending', 'debited'].includes(current.status)) await settle(currency, current)
        return current
      })
      // Merchants call the receipt endpoint to verify the payment before acknowledging it.
      await notify(currency, session)
    } catch { /* Leave the order available for the next check. */ }
  }
}
