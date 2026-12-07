import { humanLabel } from '../content/glossary';
import { escape } from './html';

export function entityName(id: string, form: 'label' | 'short' = 'label') {
  return humanLabel(id === 'raw' ? 'raw-stock' : id, form) || id;
}

export function entityTag(id: string) {
  return `<code class="entity-id">${escape(id)}</code>`;
}

export function namedEntity(id: string, form: 'label' | 'short' = 'label', showTag = true) {
  const label = entityName(id, form);
  return `<span class="entity-name">${escape(label)}${showTag && label !== id ? ` ${entityTag(id)}` : ''}</span>`;
}
