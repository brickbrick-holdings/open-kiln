import test from 'node:test';
import assert from 'node:assert/strict';
import { uploadFiles } from '../src/uploadFiles.ts';

const files = (...names) => names.map((name) => new File(['value\n1'], name));

test('combine uses the first successful file as parent, keeps progress, and continues after an error', async () => {
  const forms = [];
  const progress = [];
  const error = new Error('Invalid CSV');
  const id = await uploadFiles(files('bad.csv', 'first.csv', 'bad.csv', 'last.csv'), 'combine', 'Bronze',
    async (form) => {
      forms.push(form);
      if (form.get('file').name === 'bad.csv') throw error;
      return { id: 'combined' };
    }, (index, state) => progress.push([index, state]));
  assert.equal(id, 'combined');
  assert.deepEqual(forms.map((f) => [f.get('name'), f.get('dataset_id'), f.get('mode')]), [
    ['Bronze', null, 'append'], ['Bronze', null, 'append'],
    [null, 'combined', 'append'], [null, 'combined', 'append'],
  ]);
  assert.deepEqual(progress.map(([index, state]) => [index, state.status]), [
    [0, 'Uploading'], [0, 'Failed'], [1, 'Uploading'], [1, 'Imported'],
    [2, 'Uploading'], [2, 'Failed'], [3, 'Uploading'], [3, 'Imported'],
  ]);
  assert.equal(progress[1][1].error, error);
});

test('separate uploads keep the legacy create-per-file request', async () => {
  const uploaded = [];
  const last = await uploadFiles(files('a.csv', 'b.csv'), 'separate', 'unused',
    async (form) => {
      assert.deepEqual([...form.keys()], ['file']);
      uploaded.push(form.get('file').name);
      return { id: String(uploaded.length) };
    }, () => {});
  assert.deepEqual(uploaded, ['a.csv', 'b.csv']);
  assert.equal(last, '2');
});
