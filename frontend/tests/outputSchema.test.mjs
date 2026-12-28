import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const source = await readFile(new URL('../src/utils/outputSchema.js', import.meta.url), 'utf8');
const { outputSchemaRows } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

test('V4 reads array items and shared, escaped local references without changing the schema', () => {
  const root = {
    properties: {
      hosts: { type: 'array', items: { $ref: '#/definitions/Host' } },
    },
    definitions: {
      Host: {
        properties: {
          ip: { $ref: '#/$defs/net~1ip~0' },
          backup: { $ref: '#/$defs/net~1ip~0', description: '备用 IP' },
          owner: { type: 'object', properties: { id: { type: 'integer', title: '负责人 ID' } } },
          parent: { $ref: '#/definitions/Host' },
        },
      },
    },
    $defs: { 'net/ip~': { type: 'string', description: '主机内网 IP' } },
  };
  const original = JSON.stringify(root);
  const rows = outputSchemaRows({ key: 'hosts', type: 'list', desc: '成功主机' }, root);
  assert.deepEqual(rows.map(row => [row.path, row.type]), [
    ['hosts', 'array'], ['hosts[]', 'object'], ['hosts[].ip', 'string'], ['hosts[].backup', 'string'],
    ['hosts[].owner', 'object'], ['hosts[].owner.id', 'integer'], ['hosts[].parent', '…'],
  ]);
  assert.equal(rows[0].description, '成功主机');
  assert.equal(rows[2].description, '主机内网 IP');
  assert.equal(rows[3].description, '备用 IP');
  assert.equal(rows[5].title, '负责人 ID');
  assert.equal(JSON.stringify(root), original);
});

test('legacy descriptions, field-only schemas and missing references are safe', () => {
  const field = { key: 'log', description: '说明', desc: '旧说明' };
  assert.equal(outputSchemaRows(field)[0].description, '说明');
  assert.equal(outputSchemaRows({ ...field, description: '' })[0].description, '旧说明');
  const schema = { description: '字段说明', properties: { value: { type: 'string', desc: '变量值' } } };
  const rows = outputSchemaRows({ ...field, schema });
  assert.equal(rows[0].description, '字段说明');
  assert.equal(rows[1].description, '变量值');
  for (const $ref of ['https://example.invalid/host', '#/toString', '#/definitions/Unknown']) {
    assert.equal(outputSchemaRows({ ...field, schema: { $ref } }, {})[0].type, $ref);
  }
});

test('displays alternatives and map entries, bounds expansion of large schemas', () => {
  const schema = {
    anyOf: [{ type: 'null' }, { type: 'object', additionalProperties: { type: 'number' } }],
  };
  assert.equal(outputSchemaRows({ key: 'usage', schema }).at(-1).path, 'usage.*');
  const properties = Object.fromEntries(Array.from({ length: 1000 }, (_, i) => [i, { type: 'string' }]));
  const rows = outputSchemaRows({ key: 'values', schema: { properties } });
  assert.ok(rows.length <= 150);
  assert.equal(rows.at(-1).type, '…');
});
