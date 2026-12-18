<template>
  <bk-sideslider
    :is-show="visible"
    :transfer="true"
    :width="960"
    ext-cls="plugin-detail-slider"
    :quick-close="true"
    @update:isShow="handleVisibleChange">
    <template slot="header">
      <div class="detail-header">
        <span class="header-title">{{ $t('插件详情') }}</span>
      </div>
    </template>
    <div
      slot="content"
      v-bkloading="{ isLoading: contentLoading, immediate: true }"
      class="detail-content">
      <template v-if="detail">
        <div class="detail-hero">
          <div class="hero-row">
            <div class="hero-message">
              <div class="plugin-logo">
                {{ logoText }}
              </div>
              <div class="hero-title">
                <div class="title-line">
                  <span class="plugin-name">{{ detail.plugin.plugin_name }}</span>
                  <span :class="['status-tag', `is-${statusGroup(detail.plugin.status)}`]">
                    {{ statusInfo.label }}
                  </span>
                </div>
                <p class="plugin-desc">
                  {{ detail.plugin.plugin_desc || '--' }}
                </p>
              </div>
            </div>
            <div class="hero-stats">
              <div class="stats-row">
                <div class="stats-item">
                  <p class="stats-label">
                    {{ $t('当前引用流程') }}
                  </p>
                  <p class="stats-value">
                    {{ detail.refs.flow_count }}
                  </p>
                </div>
                <div class="stats-item">
                  <p class="stats-label">
                    {{ $t('线上版引用') }}
                  </p>
                  <p class="stats-value">
                    {{ detail.refs.published_flow_count }}
                  </p>
                </div>
                <div class="stats-item">
                  <p class="stats-label">
                    {{ $t('仅草稿引用') }}
                  </p>
                  <p class="stats-value">
                    {{ detail.refs.draft_only_flow_count }}
                  </p>
                </div>
              </div>
              <p class="stats-tips">
                <bk-icon type="info-circle" />
                {{ $t('按流程去重；仅统计线上版和草稿，不累计历史版本') }}
              </p>
            </div>
          </div>
          <div class="detail-tabbar">
            <div
              v-for="item in tabs"
              :key="item.value"
              :class="['tabbar-item', { 'is-active': activeTab === item.value }]"
              @click="handleTabChange(item.value)">
              <i :class="item.icon" />
              <span class="tabbar-label">{{ item.label }}</span>
            </div>
          </div>
        </div>

        <!-- 基本信息 -->
        <div
          v-if="activeTab === 'basic'"
          class="detail-panel basic-panel">
          <div class="info-row">
            <span class="info-label">{{ $t('插件类型：') }}</span>
            <span class="info-value">{{ typeText }}</span>
          </div>
          <div class="info-row">
            <span class="info-label">{{ $t('插件来源：') }}</span>
            <span class="info-value">{{ sourceText }}</span>
          </div>
          <div class="info-row">
            <span class="info-label">{{ $t('所属分类：') }}</span>
            <span class="info-value with-icon">
              {{ detail.plugin.directory_name || '--' }}
            </span>
          </div>
          <div class="info-row">
            <span class="info-label">{{ $t('插件身份：') }}</span>
            <span class="info-value">{{ detail.plugin.plugin_code || '--' }}</span>
          </div>
          <div class="info-row">
            <span class="info-label">{{ $t('最近更新人：') }}</span>
            <span class="info-value">{{ detail.plugin.updated_by || '--' }}</span>
          </div>
          <div class="info-row">
            <span class="info-label">{{ $t('最近更新时间：') }}</span>
            <span class="info-value">{{ detail.plugin.update_at || '--' }}</span>
          </div>
        </div>

        <!-- 当前引用 -->
        <div
          v-else
          class="detail-panel reference-panel">
          <bk-alert
            class="reference-alert"
            type="info">
            <template slot="title">
              {{ $t('下架后，现有流程的编辑和执行不受空间下架状态影响。') }}
            </template>
          </bk-alert>
          <div class="reference-toolbar">
            <div class="scope-segmented">
              <div
                v-for="item in scopeOptions"
                :key="item.value"
                :class="['segment-item', { 'is-active': scope === item.value }]"
                @click="scope = item.value">
                {{ item.label }}
              </div>
            </div>
            <bk-input
              v-model="keyword"
              class="reference-search"
              :placeholder="$t('搜索流程名称、维护人')"
              :clearable="true"
              right-icon="bk-icon icon-search"
              @enter="handleSearch"
              @right-icon-click="handleSearch" />
            <bk-button
              class="export-btn"
              @click="handleExportCsv">
              <i class="bk-icon icon-download" />
              {{ $t('导出 CSV') }}
            </bk-button>
          </div>

          <bk-table
            :data="references"
            :size="'small'"
            row-key="id"
            :pagination="referencePagination"
            ext-cls="reference-table"
            @page-change="handlePageChange"
            @page-limit-change="handlePageLimitChange">
            <bk-table-column
              :label="$t('流程')"
              prop="flow_name"
              width="200"
              show-overflow-tooltip />
            <bk-table-column
              :label="$t('线上版')"
              width="200">
              <template slot-scope="{ row }">
                <bk-popover
                  v-if="row.published_node_count > 0"
                  :disabled="!(row.published_node_names && row.published_node_names.length)"
                  placement="top"
                  theme="light"
                  ext-cls="reference-node-popover">
                  <div class="version-cell">
                    <div class="version-count">
                      <span class="node-count">{{ row.published_node_count }}</span>
                      {{ $t('个节点') }}
                    </div>
                    <div
                      v-bk-overflow-tips="{ placement: 'bottom' }"
                      class="version-no">
                      {{ row.published_version }}
                    </div>
                  </div>
                  <div
                    slot="content"
                    class="node-popover">
                    <p class="popover-title">
                      {{ $t('线上版') }} · {{ $t('引用节点') }}
                    </p>
                    <ul class="popover-node-list">
                      <li
                        v-for="(name, index) in row.published_node_names"
                        :key="`pop-p-${index}`">
                        {{ name }}
                      </li>
                    </ul>
                    <div
                      class="popover-link"
                      @click="$emit('viewFlow', { row })">
                      {{ $t('查看流程') }}
                      <i class="common-icon-jump-link" />
                    </div>
                  </div>
                </bk-popover>
                <span
                  v-else
                  class="empty-text">{{ $t('尚未发布') }}</span>
              </template>
            </bk-table-column>
            <bk-table-column
              :label="$t('当前草稿')"
              width="130">
              <template slot-scope="{ row }">
                <bk-popover
                  v-if="row.draft_node_count > 0"
                  :disabled="!(row.draft_node_names && row.draft_node_names.length)"
                  placement="bottom"
                  theme="light"
                  ext-cls="reference-node-popover">
                  <div class="version-cell">
                    <p class="version-count">
                      <span class="node-count">{{ row.draft_node_count }}</span>
                      {{ $t('个节点') }}
                    </p>
                  </div>
                  <div
                    slot="content"
                    class="node-popover">
                    <p class="popover-title">
                      {{ $t('草稿') }} · {{ $t('引用节点') }}
                    </p>
                    <ul class="popover-node-list">
                      <li
                        v-for="(name, index) in row.draft_node_names"
                        :key="`pop-d-${index}`">
                        {{ name }}
                      </li>
                    </ul>
                    <div
                      class="popover-link"
                      @click="$emit('viewFlow', { row })">
                      {{ $t('编辑草稿') }}
                      <i class="common-icon-jump-link" />
                    </div>
                  </div>
                </bk-popover>
                <span
                  v-else
                  class="empty-text">{{ draftCountText(row) }}</span>
              </template>
            </bk-table-column>
            <bk-table-column
              :label="$t('维护人')"
              prop="maintainer"
              width="120"
              show-overflow-tooltip />
            <bk-table-column
              :label="$t('操作')"
              width="100">
              <template slot-scope="{ row }">
                <bk-button
                  text
                  theme="primary"
                  ext-cls="expand-btn"
                  @click="$emit('viewFlow', { row })">
                  {{ $t('查看流程') }}
                </bk-button>
              </template>
            </bk-table-column>
          </bk-table>
        </div>
      </template>
    </div>
  </bk-sideslider>
</template>

<script>
import {
  getStatusMap,
  normalizePluginStatus,
  getTypeText,
  getSourceText,
} from './shared';
import { mapActions } from 'vuex';

export default {
  name: 'PluginDetailSlider',
  props: {
    visible: {
      type: Boolean,
      default: false,
    },
    plugin: {
      type: Object,
      default: () => null,
    },
    spaceId: {
      type: [String, Number],
      default: '',
    },
    categoryTree: {
      type: Array,
      default: () => [],
    },
    initialTab: {
      type: String,
      default: 'basic',
    },
  },
  data() {
    return {
      loading: false,
      detail: null,
      activeTab: 'basic',
      references: [],
      scope: 'all',
      keyword: '',
      referencePagination: {
        current: 1,
        count: 0,
        limit: 10,
      },
    };
  },
  computed: {
    tabs() {
      return [
        { value: 'basic', label: this.$t('基本信息'), icon: 'commonicon-icon common-icon-overview-table' },
        { value: 'reference', label: this.$t('当前引用'), icon: 'bk-icon common-icon-link-guanlian' },
        // { value: 'history', label: this.$t('历史引用'), icon: 'commonicon-icon common-icon-clock-reload' },
      ];
    },
    scopeOptions() {
      return [
        { value: 'all', label: this.$t('全部引用范围') },
        { value: 'published', label: this.$t('线上版') },
        { value: 'draft', label: this.$t('仅草稿') },
      ];
    },
    contentLoading() {
      return this.loading || (this.visible && !this.detail);
    },
    statusInfo() {
      const status = this.detail ? this.detail.plugin.status : '';
      return getStatusMap(key => this.$t(key))[normalizePluginStatus(status)] || { label: '--', icon: '' };
    },
    logoText() {
      const name = this.detail ? this.detail.plugin.plugin_name : '';
      return name ? name.charAt(0) : '';
    },
    typeText() {
      return this.detail ? getTypeText(this.detail.plugin.plugin_type, key => this.$t(key)) : '--';
    },
    sourceText() {
      return this.detail
        ? (this.detail.plugin.source_name || getSourceText(this.detail.plugin.source_key, key => this.$t(key)))
        : '--';
    },
  },
  watch: {
    visible(val) {
      if (val) {
        this.initPanel();
        this.$nextTick(this.ensureSliderOnBody);
        return;
      }
      this.activeTab = 'basic';
      this.detail = null;
      this.loading = false;
    },
    // 仅在抽屉打开且停留在「当前引用」Tab 时才因筛选变化刷新
    scope() {
      if (!this.visible || this.activeTab !== 'reference') return;
      this.resetAndFetchReferences();
    },
    keyword(val) {
      if (!val) {
        if (!this.visible || this.activeTab !== 'reference') return;
        this.resetAndFetchReferences();
      }
    },
  },
  methods: {
    ...mapActions('pluginManage', [
      'getPluginDetail',
      'getPluginReferences',
      'getPluginSummary',
    ]),
    statusGroup(status) {
      return normalizePluginStatus(status);
    },
    handleVisibleChange(val) {
      this.$emit('update:visible', val);
    },
    // transfer-dom 偶发未挂到 body，只剩 Mask
    ensureSliderOnBody() {
      const el = this.$el;
      if (el && el.classList && el.classList.contains('bk-sideslider') && el.parentNode !== document.body) {
        document.body.appendChild(el);
      }
    },
    handleTabChange(value) {
      if (this.activeTab === value) return;
      this.activeTab = value;
      if (value === 'reference') {
        this.resetAndFetchReferences();
      }
    },
    handleSearch() {
      this.resetAndFetchReferences();
    },
    async initPanel() {
      this.loading = true;
      this.activeTab = this.initialTab === 'reference' ? 'reference' : 'basic';
      this.scope = 'all';
      this.keyword = '';
      this.references = [];
      this.detail = null;
      this.referencePagination.current = 1;
      this.referencePagination.count = 0;
      try {
        const tasks = [this.loadDetail()];
        if (this.activeTab === 'reference') {
          tasks.push(this.loadReferences());
        }
        await Promise.all(tasks);
      } catch (e) {
        console.error(e);
      } finally {
        this.loading = false;
      }
    },
    async loadDetail() {
      if (!this.plugin) return;
      this.detail = await this.getPluginDetail({
        space_id: this.spaceId,
        plugin_id: this.plugin.id,
      });
    },
    async loadReferences() {
      if (!this.plugin) return;
      const { count, results } = await this.getPluginReferences({
        plugin_id: this.plugin.id,
        space_id: this.spaceId,
        scope: this.scope,
        keyword: this.keyword.trim(),
        page: this.referencePagination.current,
        page_size: this.referencePagination.limit,
      });
      this.references = results;
      this.referencePagination.count = count;
    },
    async fetchReferences() {
      if (!this.plugin) return;
      this.loading = true;
      try {
        await this.loadReferences();
      } catch (e) {
        console.error(e);
      } finally {
        this.loading = false;
      }
    },
    resetAndFetchReferences() {
      this.referencePagination.current = 1;
      this.fetchReferences();
    },
    handlePageChange(page) {
      this.referencePagination.current = page;
      this.fetchReferences();
    },
    handlePageLimitChange(limit) {
      this.referencePagination.limit = limit;
      this.referencePagination.current = 1;
      this.fetchReferences();
    },
    // 草稿引用数展示口径：>0 展示节点数；=0 有草稿但未引用该插件；null 表示无草稿
    draftCountText(row) {
      if (row.draft_node_count > 0) {
        return `${row.draft_node_count} ${this.$t('个节点')}`;
      }
      return row.draft_node_count === 0 ? this.$t('未引用') : this.$t('无草稿');
    },
    // 导出 CSV：按当前筛选条件全量拉取后导出
    async handleExportCsv() {
      if (!this.plugin) return;
      try {
        const list = await this.fetchAllReferences({
          plugin_id: this.plugin.id,
          space_id: this.spaceId,
          scope: this.scope,
          keyword: this.keyword.trim(),
        });
        this.buildAndDownloadCsv(list);
      } catch (e) {
        console.error(e);
        this.$bkMessage({ message: this.$t('导出失败，请重试'), theme: 'error' });
      }
    },
    // 分页拉取全量引用：后端 page_size 上限 200，首页拿到总数后其余页并发请求
    async fetchAllReferences(params) {
      const pageSize = 200;
      const first = await this.getPluginReferences({ ...params, page: 1, page_size: pageSize });
      const count = (first && first.count) || 0;
      const totalPages = Math.ceil(count / pageSize);
      const requests = [];
      for (let page = 2; page <= totalPages; page += 1) {
        requests.push(this.getPluginReferences({ ...params, page, page_size: pageSize }));
      }
      const restPages = await Promise.all(requests);
      return restPages.reduce(
        (all, data) => all.concat((data && data.results) || []),
        (first && first.results) || []
      );
    },
    buildAndDownloadCsv(list) {
      const header = [
        this.$t('流程'),
        this.$t('线上版'),
        this.$t('当前草稿'),
        this.$t('维护人'),
      ];
      // null/undefined 转空串；= + - @ 开头加 ' 前缀，防止 Excel 将内容按公式执行
      const sanitizeCell = (value) => {
        const text = value === null || value === undefined ? '' : String(value);
        return /^[=+\-@]/.test(text) ? `'${text}` : text;
      };
      const rows = list.map(row => [
        row.flow_name,
        row.published_node_count > 0 ? `${row.published_node_count} ${this.$t('个节点')} ${row.published_version}` : this.$t('尚未发布'),
        this.draftCountText(row),
        row.maintainer,
      ]);
      const csv = [header, ...rows]
        .map(cols => cols.map(cell => `"${sanitizeCell(cell).replace(/"/g, '""')}"`).join(','))
        .join('\n');
      const blob = new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = `${this.plugin ? this.plugin.plugin_name : 'plugin'}-${this.$t('当前引用')}.csv`;
      link.click();
      URL.revokeObjectURL(link.href);
    },
  },
};
</script>

<style lang="scss" scoped>
.plugin-detail-slider {
    ::v-deep .bk-sideslider-content {
        height: calc(100vh - 60px);
        max-height: calc(100vh - 60px);
        padding: 0;
    }

    .detail-header {
        display: flex;
        align-items: center;
        height: 100%;

        .header-title {
            font-size: 16px;
            line-height: 24px;
            color: var(--text-strong);
        }
    }

    .detail-content {
        position: relative;
        height: 100%;
        min-height: 100%;
        overflow-y: auto;
    }
    .detail-hero {
        padding: 16px 40px 0;
        background: var(--bg-page);

        .hero-row {
            display: flex;
            align-items: flex-start;
            gap: 16px;
            position: relative;
        }

        .hero-message {
            display: flex;
            flex: 1;
            gap: 12px;
            min-width: 0;
        }

        .plugin-logo {
            display: flex;
            flex-shrink: 0;
            align-items: center;
            justify-content: center;
            width: 40px;
            height: 40px;
            border-radius: 8px;
            background: linear-gradient(135deg, var(--brand-2) 0%, #3269fe 100%);
            box-shadow: 0 10px 15px rgba(21, 75, 252, 0.2);
            font-family: "PingFang SC";
            font-size: 20px;
            font-weight: 600;
            line-height: 28px;
            color: var(--text-reverse);
        }

        .hero-title {
            display: flex;
            flex: 1;
            flex-direction: column;
            gap: 2px;
            min-width: 0;

            .title-line {
                display: flex;
                align-items: center;
                gap: 8px;
                min-width: 0;
            }

            .plugin-name {
                font-family: "PingFang SC", "Microsoft YaHei", "Hiragino Sans GB", sans-serif;
                font-size: 16px;
                font-weight: 500;
                line-height: 24px;
                color: var(--text-strong);
            }

            .plugin-desc {
                font-size: 12px;
                line-height: 20px;
                color: var(--text-caption);
                word-break: break-word;
                max-width: 432px;
            }
        }

        .status-tag {
            flex-shrink: 0;
            padding: 0 6px;
            border-radius: 8px;
            font-size: 10px;
            line-height: 16px;

            &.is-enable {
                color: var(--success-1);
                background: var(--success-6);
            }

            &.is-pending_review {
                color: var(--warn-2);
                background: var(--warn-7);
            }

            &.is-expired,
            &.is-not_enable {
                color: var(--text-caption);
                background: var(--bg-stripe);
            }
        }

        .hero-stats {
            flex-shrink: 0;
            width: 380px;
            padding: 8px 8px 4px;
            border: 1px solid var(--border-strong);
            border-radius: 6px;
            background: var(--bg-container);
            position: absolute;
            top: 0;
            right: 0;
            .stats-row {
                display: flex;
                align-items: center;
            }

            .stats-item {
                flex: 1;
                min-width: 0;
                padding: 0 12px;

                & + .stats-item {
                    border-left: 1px solid var(--border-strong);
                }
            }

            .stats-label {
                font-size: 12px;
                line-height: 20px;
                color: var(--text-body);
            }

            .stats-value {
                font-family: Arial;
                font-size: 20px;
                font-weight: 700;
                line-height: 28px;
                color: var(--text-strong);
            }

            .stats-tips {
                display: flex;
                align-items: center;
                gap: 3px;
                padding-left: 12px;
                font-size: 12px;
                line-height: 20px;
                color: var(--text-caption);

                .bk-icon {
                    font-size: 14px !important;
                }
            }
        }

        .detail-tabbar {
            display: flex;
            align-items: flex-start;
            gap: 8px;
            margin-top: 16px;
        }

        .tabbar-item {
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 6px;
            padding: 10px 24px;
            border-radius: 8px 8px 0 0;
            background: var(--border-strong);
            cursor: pointer;

            .bk-icon,
            .commonicon-icon {
                font-size: 16px;
                color: var(--text-body);
            }

            .tabbar-label {
                font-family: "PingFang SC";
                font-size: 14px;
                font-weight: 500;
                line-height: 22px;
                color: var(--text-body);
            }

            &.is-active {
                background: var(--bg-container);
                box-shadow: 0 1px 2px rgba(25, 25, 41, 0.02);
                color: var(--brand-2);
                .bk-icon,
                .commonicon-icon {
                    color: var(--brand-2);
                }
                .tabbar-label {
                    color: var(--brand-2) !important;
                }
            }
        }
    }

    .detail-panel {
        padding: 16px 40px;
    }

    .basic-panel {
        display: flex;
        flex-direction: column;
        gap: 12px;

        .info-row {
            display: flex;
            align-items: center;
            font-size: 12px;
            line-height: 20px;
        }

        .info-label {
            flex-shrink: 0;
            color: var(--text-caption);
        }

        .info-value {
            color: var(--text-body);

            &.with-icon {
                display: flex;
                align-items: center;
                gap: 4px;

                .commonicon-icon {
                    padding: 2px;
                    border-radius: 4px;
                    background: var(--bg-stripe);
                    font-size: 12px;
                }
            }
        }
    }

    .reference-panel {
        display: flex;
        flex-direction: column;
        gap: 12px;

        ::v-deep .reference-alert {
            overflow: hidden;
            border-radius: var(--radius-6);
            border-color: var(--brand-4);
            background-color: var(--brand-7);

            .bk-alert-wraper {
                padding: 6px 8px;
                display: flex;
                align-items: center;
                border-radius: var(--radius-6);
            }

            .bk-alert-title {
                font-size: 12px;
                line-height: 20px;
                color: var(--text-body);
            }
        }

        .reference-toolbar {
            display: flex;
            align-items: center;
            gap: 12px;

            .scope-segmented {
                display: flex;
                align-items: center;
                height: 32px;
                padding: 4px;
                background: var(--bg-stripe);
                border-radius: var(--radius-6);

                .segment-item {
                    position: relative;
                    display: flex;
                    align-items: center;
                    height: 24px;
                    padding: 0 12px;
                    font-size: 12px;
                    line-height: 20px;
                    color: var(--text-body);
                    border-radius: 4px;
                    cursor: pointer;
                    user-select: none;
                    white-space: nowrap;
                    transition: color .15s ease, background-color .15s ease;

                    &:not(.is-active) + .segment-item:not(.is-active)::before {
                        content: '';
                        position: absolute;
                        top: 50%;
                        left: 0;
                        width: 1px;
                        height: 12px;
                        background: var(--border-strong);
                        transform: translateY(-50%);
                    }

                    &.is-active {
                        font-weight: 500;
                        color: var(--brand-2);
                        background: var(--bg-container);
                    }
                }
            }

            .reference-search {
                flex: 1;
                border-radius: 6px;
                ::v-deep .bk-form-input {
                    border: 1px solid var(--border-form);
                    border-radius: 6px;
                    &:focus {
                        border-color: var(--brand-2);
                    }
                }
            }

            .export-btn {
                display: flex;
                align-items: center;
                border-radius: 6px;
                border: 1px solid var(--border-form);
                font-family: "PingFang SC";
                font-size: 12px;
                color: var(--text-body);

                .bk-icon {
                    margin-right: 6px;
                    top: -1px;
                    font-size: 12px;
                }
            }
        }

        ::v-deep .reference-table {
            border-radius: 6px;
            border-color: var(--border-strong);

            .bk-table-empty-block {
                height: auto;
            }

            &:before,
            &:after {
                background-color: var(--border-strong);
            }

            th,
            td,
            .bk-table-header th.has-border,
            .bk-table-fixed,
            .bk-table-fixed-right,
            .bk-table-footer-wrapper td {
                border-color: var(--border-strong);
            }

            th.is-leaf,
            td {
                border-bottom-color: var(--border-strong);
            }

            th {
                background: var(--bg-weak) !important;
                color: var(--text-strong) !important;
            }

            td {
                color: var(--text-body);
            }

            .bk-table-header-label {
                color: var(--text-strong) !important;
                font-weight: 500 !important;
                font-family: "PingFang SC";
            }

            .bk-table-body .bk-table-row {
                cursor: pointer;
                color: var(--text-body);
            }

            .bk-table-empty-text {
                color: var(--text-caption);
            }

            .bk-table-pagination-wrapper {
                border-top-color: var(--border-strong);
                color: var(--text-body);

                .bk-page-count,
                .bk-page-count > span,
                .bk-page-total-count,
                .bk-page-total-count .stress {
                    color: var(--text-body);
                }

                .bk-select,
                .page-select-small {
                    color: var(--text-body);
                    background: var(--bg-container) !important;
                    border: 1px solid var(--border-form) !important;
                    border-radius: 6px !important;
                    box-shadow: none;
                }

                .page-item {
                    border-radius: 6px;
                    overflow: hidden;
                }

                .page-item .page-button {
                    border-color: var(--border-form);
                    border-radius: 6px;
                    color: var(--text-body);
                    background: var(--bg-container);
                }

                .page-item.cur-page .page-button {
                    color: var(--brand-2);
                    border-color: var(--brand-2);
                }
            }
            .version-cell {
                display: flex;
                gap: 4px;
                line-height: 20px;
                color: var(--text-body);
                font-family: "PingFang SC", "Microsoft YaHei", "Hiragino Sans GB", sans-serif;
                font-size: 12px;
                align-items: center;
                text-wrap: nowrap;

                .node-count {
                    font-weight: 700 !important;
                    color: var(--brand-2);
                }
                .version-no {
                    font-size: 12px;
                    color: var(--text-caption);
                    display: inline-block;
                    max-width: 90px;
                    height: 16px;
                    line-height: 16px;
                    padding: 0 6px;
                    border-radius: 4px;
                    vertical-align: middle;
                    background: var(--bg-stripe);
                    overflow: hidden;
                    white-space: nowrap;
                    text-overflow: ellipsis;
                }
            }

            .empty-text {
                color: var(--text-caption) !important;
            }

            .expand-btn {
                .bk-icon {
                    font-size: 16px !important;
                }
            }
        }
    }
}
</style>

<style lang="scss">
.reference-node-popover {
    width: 278px;
    .node-popover {
        .popover-title {
            margin: 0 0 8px;
            font-size: 14px;
            font-weight: 500;
            line-height: 22px;
            color: var(--text-strong);
            font-family: "PingFang SC";
        }

        .popover-node-list {
            font-family: "PingFang SC";
            margin-left: 20px;
            font-size: 12px;
            line-height: 20px;
            color: var(--text-body);
            li {
                list-style: disc;
            }
        }

        .popover-link {
            display: flex;
            align-items: center;
            gap: 4px;
            margin-top: 8px;
            font-size: 12px;
            line-height: 20px;
            font-family: "PingFang SC";
            color: var(--brand-2);
            cursor: pointer;
            .common-icon-jump-link {
                font-size: 14px;
            }
        }
    }
}
</style>
