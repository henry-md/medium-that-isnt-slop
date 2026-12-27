/** Label for the admin target control. */
export function raiseLabel(amount, target) {
  return Number(amount) > Number(target) ? 'Raise target' : 'Save target'
}

/**
 * Whether a webhook delivery has reached a terminal state the UI can report.
 * `pending` comes from /admin/stats (in-flight retries); skipped and ok are settled.
 */
export function deliverySettled(delivery, deliveryId) {
  if (!delivery || delivery.delivery_id !== deliveryId) return false
  if (delivery.ok || delivery.error === 'skipped') return true
  return delivery.pending === false
}

/** Human-readable webhook status for the admin summary and toast. */
export function webhookStatus(delivery) {
  if (!delivery) return 'No deliveries'
  if (delivery.ok) return 'Sent'
  if (delivery.error === 'skipped') return 'Skipped'
  if (delivery.pending) return 'Sending'
  return 'Failed'
}
