<template>
  <bk-popover
    v-if="rows.length"
    theme="light"
    placement="right-start"
    :max-width="440"
    :tippy-options="{ interactive: true, zIndex: 3000 }">
    <span
      class="field-name with-hint"
      tabindex="0">{{ name }}</span>
    <div
      slot="content"
      class="output-schema">
      <div
        v-for="(row, index) in rows"
        :key="index"
        class="field">
        <code>{{ row.path }}</code>
        <span class="type">{{ row.type }}</span>
        <div v-if="row.title && row.title !== name && row.title !== row.description">
          {{ row.title }}
        </div>
        <div v-if="row.description">
          {{ row.description }}
        </div>
      </div>
    </div>
  </bk-popover>
  <span
    v-else
    class="field-name">{{ name }}</span>
</template>
<script>
  import { outputSchemaRows } from '@/utils/outputSchema.js';

  export default {
    name: 'OutputFieldName',
    props: {
      name: { type: String, default: '' },
      fields: {
        type: Array,
        default: () => [],
      },
      root: { type: Object, default: null },
    },
    computed: {
      rows() {
        return this.fields.reduce((rows, field) => {
          const items = outputSchemaRows(field, this.root);
          if (items.length > 1 || items[0]?.description || items[0]?.type) rows.push(...items);
          return rows;
        }, []);
      },
    },
  };
</script>
<style scoped>
  .field-name {
    display: inline-block;
    max-width: 100%;
    vertical-align: middle;
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
  }
  .with-hint {
    cursor: help;
    border-bottom: 1px dashed #979ba5;
  }
  .output-schema {
    max-width: min(400px, 75vw);
    max-height: 320px;
    padding: 0 4px;
    overflow: auto;
    line-height: 20px;
    overflow-wrap: anywhere;
    color: #63656e;
    white-space: normal;
    min-width: min(230px, 75vw);
    text-align: left;
  }
  .field {
    padding: 6px 0;
  }
  .field + .field {
    border-top: 1px solid #eaebf0;
  }
  code {
    color: #313238;
    font-weight: 600;
  }
  .type {
    margin-left: 8px;
    color: #3a84ff;
  }
</style>
