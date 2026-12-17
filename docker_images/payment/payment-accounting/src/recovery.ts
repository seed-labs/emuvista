import type { BaseService } from './controller'
import { BankFunding } from './bank/funding'
import { recoverCheckouts } from './checkout/routes'

/** Check the original receipts even when the customer has closed the checkout. */
export function startPaymentRecovery(service: BaseService): () => void {
  const banks = Boolean(process.env.BANK_PROVIDER_CONFIG)
  const merchants = Boolean(process.env.PAYMENT_MERCHANT_CONFIG)
  if (!banks && !merchants) return () => undefined

  let running = false
  const timer = setInterval(async () => {
    if (running) return
    running = true
    try {
      const groups = await service.privilegedDb().currency.findMany({ where: { status: 'active' }, select: { code: true } })
      for (const { code } of groups) {
        try {
          const currency = await service.getCurrencyController(code)
          if (banks) await BankFunding.recover(currency)
          if (merchants) await recoverCheckouts(currency)
        } catch { /* Retry this currency on the next pass. */ }
      }
    } catch { /* The database may be starting up. */ }
    finally { running = false }
  }, 10000)
  timer.unref()
  return () => clearInterval(timer)
}
