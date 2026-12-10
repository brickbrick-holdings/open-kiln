import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError, asError, offersUpgrade, parseApiError } from '../src/apiError.ts';

test('retains billing metadata and displays the server message for a row quota error', () => {
  const error = parseApiError(402, { detail: {
    code: 'quota_exceeded', dimension: 'rows', message: 'Dataset row allowance exceeded',
    upgrade_url: '/api/v1/billing/checkout',
  } });
  assert.ok(error instanceof ApiError);
  assert.equal(asError(error), error);
  assert.equal(error.message, 'Dataset row allowance exceeded');
  assert.equal(error.status, 402);
  assert.equal(error.code, 'quota_exceeded');
  assert.equal(error.dimension, 'rows');
  assert.equal(error.upgradeUrl, '/api/v1/billing/checkout');
  assert.equal(offersUpgrade(error), true);
  assert.equal(parseApiError(402, { code: 'quota_exceeded', dimension: 'rows' }).message,
    'This workspace has reached its plan limit for rows.');
  assert.equal(offersUpgrade(parseApiError(402, { detail: 'Paid plan required' })), true);
  assert.equal(offersUpgrade(parseApiError(429, { detail: { code: 'quota_exceeded' } })), true);
  assert.equal(offersUpgrade(parseApiError(429, { detail: { code: 'rate_limited' } })), false);
});

test('validation failures expose only field names and messages', () => {
  const error = parseApiError(422, { detail: [
    { loc: ['body', 'config', 0], msg: 'Field required', input: { password: 'private' } },
  ] });
  assert.equal(error.message, 'config.0: Field required');
  assert.equal(offersUpgrade(error), false);
  assert.equal(parseApiError(503, null).message, 'Request failed (HTTP 503).');
  assert.equal(parseApiError(404, { detail: 'Dataset not found' }).message, 'Dataset not found');
});
