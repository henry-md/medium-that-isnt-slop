import test from 'node:test'
import assert from 'node:assert/strict'
import { deliverySettled, raiseLabel, webhookStatus } from '../src/admin-logic.js'

test('raise button label switches between Raise and Save', () => {
  assert.equal(raiseLabel(50, 45), 'Raise target')
  assert.equal(raiseLabel(45, 45), 'Save target')
  assert.equal(raiseLabel(40, 45), 'Save target')
  assert.equal(raiseLabel('46', 45), 'Raise target')
})

test('webhook status covers settled and in-flight deliveries', () => {
  assert.equal(webhookStatus(null), 'No deliveries')
  assert.equal(webhookStatus({ ok: true }), 'Sent')
  assert.equal(webhookStatus({ ok: false, error: 'skipped' }), 'Skipped')
  assert.equal(webhookStatus({ ok: false, pending: true }), 'Sending')
  assert.equal(webhookStatus({ ok: false, pending: false, error: 'HTTP error' }), 'Failed')
})

test('deliverySettled waits through retries then accepts terminal states', () => {
  const id = 'del-1'
  assert.equal(deliverySettled(null, id), false)
  assert.equal(deliverySettled({ delivery_id: 'other', ok: true }, id), false)
  assert.equal(deliverySettled({ delivery_id: id, ok: false, pending: true }, id), false)
  assert.equal(deliverySettled({ delivery_id: id, ok: true, pending: false }, id), true)
  assert.equal(deliverySettled({ delivery_id: id, ok: false, error: 'skipped' }, id), true)
  assert.equal(deliverySettled({ delivery_id: id, ok: false, pending: false }, id), true)
})
