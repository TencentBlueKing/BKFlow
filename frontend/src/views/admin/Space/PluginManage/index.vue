/**
 * Tencent is pleased to support the open source community by making 蓝鲸智云PaaS平台社区版 (BlueKing PaaS Community
 * Edition) available.
 * Copyright (C) 2017 THL A29 Limited, a Tencent company. All rights reserved.
 * Licensed under the MIT License (the "License"); you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 * http://opensource.org/licenses/MIT
 * Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on
 * an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the
 * specific language governing permissions and limitations under the License.
 */
<template>
  <div class="plugin-manage">
    <plugin-manage-header
      ref="manageHeaderRef"
      :space-id="spaceId"
      :categories="categories"
      @save="handleStrategySave" />
    <div class="page-body">
      <CategorySidebar
        :categories="categories"
        :counts="counts"
        :selected="selectedCategory"
        :loading="categoriesLoading"
        @select="handleCategorySelect"
        @batchManage="handleBatchManage" />
      <PluginList
        ref="pluginListRef"
        :category="selectedCategory"
        :category-title="selectedCategoryMeta.title"
        :category-icon="selectedCategoryMeta.icon"
        :categories="flatCategories"
        :category-tree="categories"
        :space-id="spaceId"
        :plugins="plugins"
        :plugins-loading="pluginsLoading"
        :recommend-total="counts.recommend || 0"
        :strategy-mode="strategyMode"
        @editSaved="handleEditSaved"
        @recommendChanged="handleRecommendChanged"
        @statusChange="handleStatusChange"
        @categoryChange="handleCategoryQuickChange"
        @batchCategoryChange="handleBatchCategoryChange"
        @batchStatusChange="handleBatchStatusChange"
        @openStrategy="handleOpenStrategy"
        @request-all-plugins="ensureAllPlugins" />
    </div>
  </div>
</template>

<script>
import CategorySidebar from './CategorySidebar.vue';
import PluginList from './PluginList.vue';
import PluginManageHeader from './PluginManageHeader.vue';
import { CATEGORY_ICONS, buildCategoryNameMap, flattenCategories, getStatusChangeMessage, mapBackendStatus, normalizePluginDirectoryId } from './shared';
import { mapActions } from 'vuex';

export default {
  name: 'PluginManage',
  components: {
    CategorySidebar,
    PluginList,
    PluginManageHeader,
  },
  props: {
    spaceId: { type: [String, Number], default: '' },
  },
  data() {
    return {
      categories: [],
      counts: {},
      plugins: [],
      strategyMode: 'review',
      selectedCategory: 'all',
      categoriesLoading: false,
      // 全量插件（替换插件候选）按需懒加载状态
      pluginsLoading: false,
      allPluginsSpaceId: '',
      summaryRequestSeq: 0,
      allPluginsRequestSeq: 0,
    };
  },
  computed: {
    flatCategories() {
      return flattenCategories(this.categories);
    },
    categoryNameMap() {
      return buildCategoryNameMap(this.categories);
    },
    // 列表标题与图标
    selectedCategoryMeta() {
      const fixedMeta = {
        all: { title: this.$t('全部插件'), icon: CATEGORY_ICONS.all },
        recommend: { title: this.$t('空间推荐'), icon: '' },
        uncategorized: { title: this.$t('未分类插件'), icon: CATEGORY_ICONS.uncategorized },
      };
      return fixedMeta[this.selectedCategory]
        || { title: this.categoryNameMap[this.selectedCategory] || this.$t('全部插件'), icon: '' };
    },
  },
  watch: {
    spaceId() {
      this.selectedCategory = 'all';
      // 切换空间后全量插件缓存失效
      this.allPluginsSpaceId = '';
      this.plugins = [];
      this.$nextTick(() => {
        this.loadSummary();
        this.reloadPluginList();
      });
    },
  },
  created() {
    this.loadSummary();
  },
  methods: {
    ...mapActions('pluginManage', [
      'getPluginSummary',
      'getPluginList',
      'updatePlugin',
      'updatePluginStatus',
      'batchUpdatePluginStatus',
      'batchUpdatePluginCategory',
      'getDirectoryManagePage',
      'saveDirectoryManage',
    ]),
    // summary：目录树 / 三态计数 / 策略摘要 / 推荐计数（全量插件改为停用弹窗按需懒加载）
    async loadSummary() {
      this.summaryRequestSeq += 1;
      const seq = this.summaryRequestSeq;
      this.categoriesLoading = true;
      try {
        const summary = await this.getPluginSummary({ space_id: this.spaceId });
        if (seq !== this.summaryRequestSeq) return;
        // ready=false：该空间尚未启用插件目录，避免把空数据展示成「没有插件」
        if (summary.ready === false) {
          this.categories = [];
          this.counts = { all: 0, recommend: 0, uncategorized: 0, tree: {} };
          this.plugins = [];
          this.allPluginsSpaceId = '';
          this.$bkMessage({
            message: this.$t('本空间尚未启用插件目录，请联系负责人执行初始化命令'),
            theme: 'warning',
          });
          return;
        }
        const treeCounts = {};
        const normalizeTree = nodes => (nodes || []).map((node) => {
          treeCounts[String(node.id)] = node.count || 0;
          return {
            ...node,
            id: String(node.id),
            children: normalizeTree(node.children),
          };
        });
        this.categories = normalizeTree(summary.directory_tree || []);
        this.strategyMode = (summary.strategy_summary || {}).mode || 'review';
        this.counts = {
          all: summary.total_count || 0,
          recommend: summary.recommend_count || 0,
          uncategorized: summary.uncategorized_count || 0,
          tree: treeCounts,
        };
      } catch (e) {
        console.error(e);
      } finally {
        if (seq === this.summaryRequestSeq) {
          this.categoriesLoading = false;
        }
      }
    },
    // 全量插件按需加载（停用弹窗「替换插件」候选依赖）：打开弹窗时才拉取，同空间内复用缓存
    async ensureAllPlugins() {
      if (this.allPluginsSpaceId === this.spaceId || this.pluginsLoading) return;
      this.pluginsLoading = true;
      this.allPluginsRequestSeq += 1;
      const seq = this.allPluginsRequestSeq;
      try {
        const plugins = await this.fetchAllPlugins();
        if (seq !== this.allPluginsRequestSeq) return;
        this.plugins = plugins;
        this.allPluginsSpaceId = this.spaceId;
      } catch (e) {
        console.error(e);
      } finally {
        if (seq === this.allPluginsRequestSeq) {
          this.pluginsLoading = false;
        }
      }
    },
    // 全量拉取插件（仅停用弹窗「替换插件」候选使用，打开弹窗时按需调用）：按页并行取全
    async fetchAllPlugins() {
      const pageSize = 200;
      const first = await this.getPluginList({ space_id: this.spaceId, page: 1, page_size: pageSize });
      const results = (first.results || []).map(normalizePluginDirectoryId);
      const total = first.count || 0;
      if (results.length >= total) return results;
      const pages = Math.ceil(total / pageSize);
      // 依次请求第 2 页到最后一页，并发执行
      const requests = [];
      for (let page = 2; page <= pages; page += 1) {
        requests.push(this.getPluginList({
          space_id: this.spaceId,
          page,
          page_size: pageSize,
        }));
      }
      const rest = await Promise.all(requests);
      rest.forEach((next) => {
        results.push(...(next.results || []).map(normalizePluginDirectoryId));
      });
      return results;
    },
    handleCategorySelect(id) {
      this.selectedCategory = id;
    },
    handleOpenStrategy() {
      if (this.$refs.manageHeaderRef) {
        this.$refs.manageHeaderRef.openStrategy();
      }
    },
    reloadPluginList() {
      if (this.$refs.pluginListRef) {
        this.$refs.pluginListRef.reload();
      }
    },
    handleRecommendChanged() {
      this.loadSummary();
    },
    handleEditSaved() {
      // 编辑保存可能变更目录归属，失效全量插件缓存（停用弹窗「替换插件」候选）
      this.allPluginsSpaceId = '';
      this.loadSummary();
    },
    async handleCategoryQuickChange({ row, categoryId }) {
      try {
        await this.updatePlugin({
          plugin_id: row.id,
          space_id: this.spaceId,
          directory_id: categoryId,
          recommended: !!row.recommended,
        });
        this.allPluginsSpaceId = '';
        await this.loadSummary();
        this.reloadPluginList();
        this.$bkMessage({
          message: this.$t('目录修改成功'),
          theme: 'success',
        });
      } catch (e) {
        console.error(e);
      }
    },
    async handleBatchCategoryChange({ rows, categoryId }) {
      try {
        await this.batchUpdatePluginCategory({
          space_id: this.spaceId,
          ids: rows.map(item => item.id),
          directory_id: categoryId,
        });
        this.allPluginsSpaceId = '';
        await this.loadSummary();
        this.reloadPluginList();
        this.$bkMessage({
          message: this.$t('已移动 {count} 个插件', { count: rows.length }),
          theme: 'success',
        });
      } catch (e) {
        console.error(e);
      }
    },
    async handleStatusChange({ row, status, targetDirectoryId, disableReason, replacePluginId, message }) {
      try {
        const data = {
          plugin_id: row.id,
          space_id: this.spaceId,
          status: mapBackendStatus(status),
        };
        if (data.status === 'enable') {
          Object.assign(data, {
            target_directory_id: targetDirectoryId === undefined ? '' : targetDirectoryId,
          });
        }
        if (data.status === 'disabled') {
          Object.assign(data, {
            disable_reason: disableReason || '',
            replace_plugin_id: replacePluginId || undefined,
          });
        }
        await this.updatePluginStatus(data);
        this.allPluginsSpaceId = '';
        await this.loadSummary();
        this.reloadPluginList();
        this.$bkMessage({
          message: message || getStatusChangeMessage(status, key => this.$t(key)),
          theme: 'success',
        });
      } catch (e) {
        console.error(e);
      }
    },
    async handleBatchStatusChange({ rows, status, message }) {
      try {
        await this.batchUpdatePluginStatus({
          space_id: this.spaceId,
          ids: rows.map(item => item.id),
          status: mapBackendStatus(status),
        });
        this.allPluginsSpaceId = '';
        await this.loadSummary();
        this.reloadPluginList();
        this.$bkMessage({
          message: message || getStatusChangeMessage(status, key => this.$t(key)),
          theme: 'success',
        });
      } catch (e) {
        console.error(e);
      }
    },
    handleStrategySave(saved) {
      if (saved && saved.mode) {
        this.strategyMode = saved.mode;
      }
    },
    handleBatchManage() {
      this.$router.push({
        name: 'categoryManage',
        query: { ...this.$route.query, activeTab: 'pluginManage' },
      });
    },
  },
};
</script>

<style lang="scss">
@import './dropdown.scss';
</style>

<style lang="scss" scoped>
.plugin-manage {
    height: 100%;
    display: flex;
    flex-direction: column;
    background: var(--bg-page);
    .page-body {
        flex: 1;
        display: flex;
        gap: 16px;
        min-height: 0;
        padding: 16px;
    }
}
</style>
