/**
 * 只展开当前输出文档内的 JSON Pointer。保留原始引用，限制递归和展示数量，
 * 避免循环引用或共享子树导致页面无限展开。
 */
const isObject = value => !!value && typeof value === 'object' && !Array.isArray(value);
function own(obj, key) {
  return obj && Object.prototype.hasOwnProperty.call(obj, key) ? obj[key] : undefined;
}
function text(value) {
  return typeof value === 'string' ? value : '';
}

function resolvePointer(root, ref) {
  if (ref === '#') return root;
  if (typeof ref !== 'string' || !ref.startsWith('#/')) return null;
  return ref.slice(2).split('/')
    .reduce((value, part) => {
      const key = part.replace(/~1/g, '/').replace(/~0/g, '~');
      return own(value, key);
    }, root);
}

export function outputSchemaRows(field, outputSchema) {
  const rows = [];
  const root = isObject(outputSchema) ? outputSchema : field.schema;
  const schema = field.schema || own(root && root.properties, field.key);
  const description = text(field.description) || text(field.desc);
  const ancestors = new Set();
  let remaining = 150;

  function visit(node, path, depth, fallback = {}) {
    if (remaining <= 0) return;
    remaining -= 1;
    if (!isObject(node)) return;
    if (!remaining || depth > 12 || ancestors.has(node)) {
      rows.push({ path, type: '…' });
      return;
    }
    ancestors.add(node);
    const ref = resolvePointer(root, node.$ref);
    const type = Array.isArray(node.type) ? node.type.map(text).join(' | ') : text(node.type);
    const row = {
      path,
      type: type || (node.properties ? 'object' : '') || (node.items ? 'array' : ''),
      title: text(node.title),
      description: text(node.description) || text(node.desc),
    };
    if (isObject(ref)) {
      visit(ref, path, depth + 1, {
        type: row.type || fallback.type,
        title: row.title || fallback.title,
        description: row.description || fallback.description,
      });
    } else {
      row.type = row.type || text(node.$ref) || fallback.type || '';
      row.title = fallback.title || row.title;
      row.description = fallback.description || row.description;
      rows.push(row);
    }
    if (isObject(node.properties)) {
      for (const key of Object.keys(node.properties)) {
        visit(node.properties[key], `${path}.${key}`, depth + 1);
        if (remaining <= 0) break;
      }
    }
    if (isObject(node.items)) visit(node.items, `${path}[]`, depth + 1);
    if (isObject(node.additionalProperties)) visit(node.additionalProperties, `${path}.*`, depth + 1);
    for (const kind of ['allOf', 'oneOf', 'anyOf']) {
      if (!Array.isArray(node[kind])) continue;
      for (const variant of node[kind]) {
        visit(variant, path, depth + 1);
        if (remaining <= 0) break;
      }
    }
    ancestors.delete(node);
  }

  visit(isObject(schema) ? schema : {}, field.key, 0, {
    type: text(field.type),
    title: text(field.name),
    description: text(schema && schema.description) || description,
  });
  return rows;
}
