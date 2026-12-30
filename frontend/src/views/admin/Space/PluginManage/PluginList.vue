<template>
  <div class="plugin-list">
    <div
      v-if="isRecommend"
      class="recommend-header">
      <div class="recommend-title">
        <i class="bk-icon icon-star" />
        <span>{{ $t('空间推荐') }}</span>
      </div>
      <span class="recommend-divider" />
      <span class="recommend-count">
        {{ $t('已推荐') }}
        <span>{{ pluginList.length }} / {{ maxRecommend }}</span>
      </span>
    </div>
    <div
      v-else
      class="list-title">
      <i
        v-if="categoryIcon"
        :class="['list-title-icon', categoryIcon]" />
      <span>{{ categoryTitle }}</span>
    </div>
    <bk-search-select
      class="plugin-search-select"
      :data="searchData"
      :values="searchValues"
      :show-condition="false"
      clearable
      :popover-zindex="2300"
      :placeholder="$t('搜索 插件名称、类型、来源、目录、最近修改人')"
      @change="handleSearchChange" />
    <div
      v-if="!isRecommend"
      class="status-tabs">
      <template v-for="(tab, index) in statusTabs">
        <div
          v-if="tab.divider"
          :key="`divider-${index}`"
          class="tab-divider" />
        <div
          v-else
          :key="tab.value"
          :class="['status-tab', { 'is-active': activeTab === tab.value }]"
          @click="handleTabChange(tab.value)">
          <i :class="['tab-icon', tab.icon]" />
          <span class="tab-label">{{ tab.label }}</span>
          <span :class="['tab-count', tab.badgeClass]">{{ tab.count }}</span>
        </div>
      </template>
    </div>

    <bk-alert
      v-if="isReviewTab"
      class="legacy-alert review-alert"
      type="warning">
      <template slot="title">
        <ul class="review-alert-tips">
          <li>
            {{ $t('当前新插件策略为「{mode}」，如需调整，请前往', { mode: strategyModeText }) }}
            <span
              class="strategy-link"
              @click="$emit('openStrategy')">{{ $t('新插件策略') }}</span>
          </li>
          <li>
            {{ $t('通过之前，请确认「目标目录」，默认是「未分类」，可手动「修改目标目录」') }}
          </li>
        </ul>
      </template>
    </bk-alert>

    <div
      v-if="hasSelection"
      class="list-toolbar">
      <div class="toolbar-left">
        <template v-if="isReviewTab">
          <bk-popconfirm
            trigger="click"
            placement="bottom-start"
            width="320"
            ext-cls="review-popconfirm"
            :disabled="!selection.length"
            :confirm-text="$t('启用')"
            :cancel-text="$t('取消')"
            @confirm="handleBatchReviewPass">
            <template slot="content">
              <div class="clean-pop-main">
                <span class="clean-pop-icon is-info">
                  <i class="bk-icon icon-info-circle-shape" />
                </span>
                <div class="clean-pop-texts">
                  <p class="clean-pop-title">
                    {{ $t('确定批量启用插件？') }}
                  </p>
                  <p class="clean-pop-name">
                    {{ $t('插件状态') }}：<span>{{ reviewSelectedNames }}</span>
                  </p>
                  <p class="clean-pop-desc">
                    {{ $t('启用后，将自动绑定到对应分类并设为启用') }}
                  </p>
                </div>
              </div>
            </template>
            <bk-button
              theme="primary"
              :disabled="!selection.length">
              {{ $t('批量启用') }}
            </bk-button>
          </bk-popconfirm>
          <bk-button
            :disabled="!selection.length"
            @click="handleBatchStatus('not_enable')">
            {{ $t('批量不启用') }}
          </bk-button>
          <bk-popover
            v-if="selection.length"
            ref="batchMovePopover"
            trigger="click"
            placement="bottom-start"
            theme="light"
            ext-cls="category-select-popover"
            :width="280"
            :arrow="false"
            :transfer="true">
            <bk-button
              icon-right="icon-angle-down">
              {{ $t('修改目标目录') }}
            </bk-button>
            <template slot="content">
              <category-select-panel
                :category-tree="categoryTree"
                :show-ai-recommend="false"
                @select="handleBatchMoveCategory" />
            </template>
          </bk-popover>
          <bk-button
            v-else
            disabled
            icon-right="icon-angle-down">
            {{ $t('修改目标目录') }}
          </bk-button>
        </template>
        <template v-else-if="isAvailableTab">
          <bk-popover
            ref="batchMovePopover"
            trigger="click"
            placement="bottom-start"
            theme="light"
            ext-cls="category-select-popover"
            :width="280"
            :arrow="false"
            :transfer="true">
            <bk-button
              icon-right="icon-angle-down"
              :disabled="!selection.length"
              :theme="'primary'">
              {{ $t('批量移动') }}
            </bk-button>
            <template slot="content">
              <category-select-panel
                :category-tree="categoryTree"
                :show-ai-recommend="false"
                @select="handleBatchMoveCategory" />
            </template>
          </bk-popover>
        </template>
        <template v-else-if="isUnusedTab">
          <bk-popconfirm
            trigger="click"
            placement="bottom-start"
            width="330"
            ext-cls="review-popconfirm"
            :disabled="!selection.length"
            :confirm-text="$t('启用')"
            :cancel-text="$t('取消')"
            @confirm="handleBatchReviewPass">
            <template slot="content">
              <div class="clean-pop-main">
                <span class="clean-pop-icon is-info">
                  <i class="bk-icon icon-info-circle-shape" />
                </span>
                <div class="clean-pop-texts">
                  <p class="clean-pop-title">
                    {{ $t('确定批量启用插件？') }}
                  </p>
                  <p class="clean-pop-name">
                    {{ $t('插件状态') }}：<span>{{ reviewSelectedNames }}</span>
                  </p>
                  <p class="clean-pop-desc">
                    {{ $t('启用后，将自动绑定到对应分类并设为启用') }}
                  </p>
                </div>
              </div>
            </template>
            <bk-button
              theme="primary"
              :disabled="!selection.length">
              {{ $t('批量启用') }}
            </bk-button>
          </bk-popconfirm>
        </template>
      </div>
    </div>

    <bk-table
      ref="pluginTable"
      v-bkloading="{ isLoading: loading }"
      :data="pluginList"
      :size="'small'"
      :pagination="pagination"
      :ext-cls="isRecommend ? 'plugin-list-table recommend-table' : 'plugin-list-table'"
      :max-height="tableMaxHeight"
      @selection-change="handleSelectionChange"
      @page-change="handlePageChange"
      @page-limit-change="handlePageLimitChange"
      @filter-change="handleTableFilterChange"
      @sort-change="handleSortChange">
      <bk-table-column
        v-if="!isRecommend && hasSelection"
        type="selection"
        fixed="left"
        :selectable="selectionSelectable"
        width="42" />
      <bk-table-column
        v-for="col in tableColumns"
        :key="col.key || col.id"
        :label="col.label"
        :prop="col.id"
        :column-key="col.id"
        :width="col.width"
        :min-width="col.minWidth"
        :fixed="col.fixed"
        :sortable="col.sortable"
        :filters="col.filters"
        :filter-method="col.filterMethod"
        :filter-multiple="false"
        :render-header="col.renderHeader"
        show-overflow-tooltip>
        <template slot-scope="{ row }">
          <div
            v-if="col.id === 'name'"
            class="plugin-name-cell">
            <span
              v-if="isRecommend || row.recommended"
              class="plugin-tag is-recommend">{{ $t('推荐') }}</span>
            <span
              class="plugin-name"
              @click="handleNameClick(row)">{{ row.plugin_name }}</span>
          </div>
          <span v-else-if="col.id === 'type'">{{ row.plugin_type_name || typeText(row.plugin_type) }}</span>
          <span v-else-if="col.id === 'source'">{{ row.source_name || sourceText(row.source_key) }}</span>
          <div
            v-else-if="col.id === 'category'"
            class="category-cell">
            <bk-popover
              :ref="`categoryPop-${row.id}`"
              trigger="click"
              placement="bottom-start"
              theme="light"
              ext-cls="category-select-popover"
              :width="280"
              :arrow="false"
              :transfer="true"
              :disabled="quickAiLoadingIds.includes(row.id)"
              @show="handleQuickPopShow(row)"
              @hide="activeCategoryPopId === row.id && (activeCategoryPopId = '')">
              <div
                v-bkloading="{ isLoading: quickAiLoadingIds.includes(row.id), opacity: 1, color: '#fff', theme: 'primary', mode: 'spin', size: 'mini' }"
                :class="['category-chip', { 'is-active': activeCategoryPopId === row.id }]">
                <span>{{ categoryPath(row.directory_id) }}</span>
              </div>
              <template slot="content">
                <category-select-panel
                  :category-tree="categoryTree"
                  :active-id="row.directory_id"
                  @select="payload => handleQuickCategorySelect(row, payload)" />
              </template>
            </bk-popover>
          </div>
          <!-- 状态 -->
          <span
            v-else-if="col.id === 'status'"
            :class="['status-badge', `is-${statusGroup(row.status)}`]">
            <i :class="['bk-icon', (statusMap[statusGroup(row.status)] || {}).icon]" />
            {{ (statusMap[statusGroup(row.status)] || {}).label }}
          </span>
          <!-- 引用流程数 -->
          <span
            v-else-if="col.id === 'ref_count'"
            class="ref-count"
            @click.stop="handleOpenDetail(row, 'reference')">
            {{ row.ref_count }}
          </span>
          <span v-else>{{ row[col.id] || "--" }}</span>
        </template>
      </bk-table-column>
      <!-- 空间推荐：取消推荐 + 更多（编辑 / 状态变更 / 停用配置） -->
      <bk-table-column
        v-if="isRecommend"
        :label="$t('操作')"
        width="150"
        fixed="right">
        <template slot-scope="{ row }">
          <div class="operate-column">
            <bk-button
              text
              theme="primary"
              @click="handleCancelRecommend(row)">
              {{ $t('取消推荐') }}
            </bk-button>
            <bk-popover
              :ref="`rowMore-${row.id}`"
              theme="light"
              placement="bottom-start"
              :width="84"
              :distance="4"
              :arrow="false">
              <i class="bk-icon icon-more row-more-icon" />
              <template slot="content">
                <ul class="dropdown-list">
                  <li
                    v-for="action in rowActions(row)"
                    :key="`${action.type}-${action.status || ''}`"
                    class="dropdown-item"
                    @click="handleRowAction(row, action)">
                    {{ action.label }}
                  </li>
                </ul>
              </template>
            </bk-popover>
          </div>
        </template>
      </bk-table-column>
      <bk-table-column
        v-else
        :label="$t('操作')"
        :width="isReviewTab ? 110 : 150"
        fixed="right">
        <template slot-scope="{ row }">
          <div class="operate-column">
            <!-- 可用：编辑 / 停用 -->
            <template v-if="isAvailableTab">
              <bk-button
                text
                theme="primary"
                @click="openEditDialog(row)">
                {{ $t('编辑') }}
              </bk-button>
              <bk-button
                text
                theme="primary"
                @click="openDisabledDialog(row)">
                {{ $t('停用') }}
              </bk-button>
            </template>
            <template v-else-if="isReviewTab || isUnusedTab">
              <bk-popconfirm
                trigger="click"
                placement="bottom"
                width="360"
                ext-cls="review-pass-popconfirm"
                :confirm-text="$t('确定')"
                :cancel-text="$t('取消')"
                :tippy-options="passTippyOptions"
                @show="handlePassClick(row)"
                @confirm="handleReviewPassConfirm(row)">
                <template slot="content">
                  <div class="review-pass-pop">
                    <p class="pop-title">
                      {{ $t('启用') }}
                    </p>
                    <div class="pop-label">
                      <span>{{ $t('启用至目录') }}</span>
                      <span class="required">*</span>
                    </div>
                    <bk-popover
                      ref="passCategoryPopover"
                      trigger="click"
                      placement="bottom-start"
                      theme="light"
                      ext-cls="pass-category-popover"
                      :width="280"
                      :arrow="false"
                      :transfer="true"
                      :disabled="passAiLoading"
                      :tippy-options="{ zIndex: 10002 }"
                      @show="activePassCategoryPop = true"
                      @hide="activePassCategoryPop = false">
                      <div
                        v-bkloading="{ isLoading: passAiLoading, opacity: 1, color: '#fff', theme: 'primary', mode: 'spin', size: 'mini'}"
                        :class="['pass-category-select', { 'is-active': activePassCategoryPop }]">
                        <span>{{ passCategoryLabel || $t('未分类') }}</span>
                        <i class="bk-icon icon-angle-down" />
                      </div>
                      <template slot="content">
                        <category-select-panel
                          :category-tree="categoryTree"
                          :active-id="passCategory"
                          @select="handlePassCategorySelect" />
                      </template>
                    </bk-popover>
                  </div>
                </template>
                <span
                  v-if="row.status === 'expired'"
                  v-bk-tooltips="$t('该插件在源头被下架，无法启用')">
                  <bk-button
                    text
                    theme="primary"
                    disabled>
                    {{ $t('启用') }}
                  </bk-button>
                </span>
                <bk-button
                  v-else
                  text
                  theme="primary"
                  :disabled="passAiLoading && passRow && passRow.id === row.id"
                  @click="handlePassClick(row)">
                  {{ $t('启用') }}
                </bk-button>
              </bk-popconfirm>
              <!-- 待审核：不启用；未启用/已过期：停用配置 -->
              <template v-if="isReviewTab">
                <bk-button
                  text
                  theme="primary"
                  @click="handleRowStatus(row, 'disabled')">
                  {{ $t('不启用') }}
                </bk-button>
              </template>
              <span
                v-else-if="['expired', 'disabled'].includes(row.status)"
                v-bk-tooltips="{
                  content: row.disable_reason || $t('该插件从未启用，暂无停用配置'),
                  disabled: !!row.ever_enabled,
                }">
                <bk-button
                  text
                  theme="primary"
                  :disabled="!row.ever_enabled"
                  @click="openDisabledConfigDialog(row)">
                  {{ $t('停用配置') }}
                </bk-button>
              </span>
            </template>
          </div>
        </template>
      </bk-table-column>
      <div
        slot="empty"
        class="empty-data">
        <span class="empty-text">{{ isRecommend ? $t('暂无推荐插件') : $t('暂无插件') }}</span>
      </div>
    </bk-table>

    <plugin-detail-slider
      :visible.sync="isDetailSliderShow"
      :plugin="detailPlugin"
      :space-id="spaceId"
      :category-tree="categoryTree"
      :initial-tab="detailInitialTab"
      @viewFlow="handleDetailViewFlow" />

    <bk-dialog
      v-model="disabledDialogVisible"
      ext-cls="disabled-confirm-dialog"
      :width="640"
      header-position="left">
      <template slot="header">
        <div class="disabled-dialog-header">
          {{ $t('确认停用 「{name}」插件？', { name: disabledRow ? disabledRow.plugin_name : '' }) }}
        </div>
      </template>
      <div
        v-if="disabledRow"
        class="disabled-dialog-body">
        <!-- 停用说明 -->
        <div class="disabled-alert">
          <bk-icon type="exclamation-circle" />
          <div class="alert-content">
            <p class="alert-title">
              {{ $t('停用只禁止新增使用：') }}
            </p>
            <ul>
              <li>{{ $t('已有流程中的') }} <b>{{ disabledRow.node_count || 0 }}</b> {{ $t('个节点照常编辑、执行，画布上标记「已停用」；') }}</li>
              <li>{{ $t('在已有流程里新增该插件的节点将无法保存，新建、复制、导入流程不受限制。') }}</li>
            </ul>
          </div>
        </div>
        <!-- 停用原因 -->
        <div class="form-item">
          <div class="form-label">
            {{ $t('停用原因（选填）') }}
          </div>
          <bk-input
            v-model="disabledForm.disable_reason"
            type="textarea"
            :rows="3"
            :maxlength="200"
            :show-word-limit="true"
            :placeholder="$t('请输入')" />
        </div>
        <!-- 替换插件 -->
        <div class="form-item">
          <div class="form-label">
            {{ $t('替换插件（选填）') }}
          </div>
          <bk-cascade
            v-bkloading="{ isLoading: pluginsLoading }"
            v-model="replacePluginPath"
            class="replace-cascade"
            ext-popover-cls="disabled-cascade-popover"
            :list="disabledCascadeList"
            :clearable="true"
            :placeholder="$t('请选择')">
            <template
              slot="option"
              slot-scope="{ node }">
              <i
                v-if="node.divider"
                class="cascade-cate-divider" />
              <i
                v-if="node.icon"
                :class="['cascade-cate-icon', node.icon]" />
              <span class="cascade-cate-name">{{ node.name }}</span>
            </template>
          </bk-cascade>
        </div>
        <p class="dialog-tips">
          {{ $t('原因与替换插件会显示在画布节点提示与保存拦截提示中。') }}
          <br>
          {{ $t('不填原因时，画布/拦截统一显示「该插件已被空间管理员停用」。') }}
        </p>
      </div>
      <template slot="footer">
        <bk-button
          theme="danger"
          :outline="true"
          @click="handleDisabledConfirm">
          {{ $t('确认停用') }}
        </bk-button>
        <bk-button
          theme="default"
          @click="handleDisabledCancel">
          {{ $t('取消') }}
        </bk-button>
      </template>
    </bk-dialog>

    <bk-dialog
      v-model="editDialogVisible"
      :width="640"
      :transfer="true"
      render-directive="if"
      header-position="left"
      ext-cls="plugin-edit-dialog"
      :title="editDialogTitle">
      <div
        v-if="editingPlugin"
        class="plugin-edit-content">
        <section class="plugin-info">
          <div class="info-main">
            <div class="plugin-logo">
              {{ editingLogoText }}
            </div>
            <div class="info-basic">
              <div class="info-name-row">
                <span
                  v-bk-overflow-tips
                  class="info-name">{{ editingPlugin.plugin_name }}</span>
                <span
                  v-if="editingPlugin.recommended"
                  class="recommend-tag">{{ $t('推荐') }}</span>
                <span :class="['status-badge', `is-${editingPlugin.status}`]">
                  <bk-icon
                    v-if="['expired', 'not_enable', 'disabled'].includes(editingPlugin.status)"
                    type="exclamation-triangle-shape" />
                  {{ editingStatusInfo.label }}</span>
              </div>
              <p class="info-desc">
                {{ editingPlugin.plugin_desc || '--' }}
              </p>
            </div>
          </div>
          <div class="info-meta">
            <div class="meta-item">
              <span class="meta-label">{{ $t('插件类型：') }}</span>
              <span
                v-bk-overflow-tips
                class="meta-value">{{ editingTypeText }}</span>
            </div>
            <div class="meta-item">
              <span class="meta-label">{{ $t('来源分类：') }}</span>
              <span
                v-bk-overflow-tips
                class="meta-value">{{ editingSourceText }}</span>
            </div>
            <div class="meta-item">
              <span class="meta-label">{{ $t('插件身份：') }}</span>
              <span
                v-bk-overflow-tips
                class="meta-value is-code">{{ editingPlugin.plugin_code || '--' }}</span>
            </div>
          </div>
        </section>

        <div
          v-if="isDisabledConfigMode"
          class="edit-form-area disabled-config-form">
          <div class="edit-form-item">
            <div class="edit-form-label">
              {{ $t('停用原因（选填）') }}
            </div>
            <bk-input
              v-model="editForm.disable_reason"
              type="textarea"
              :rows="3"
              :maxlength="200"
              :show-word-limit="true"
              :placeholder="$t('已统一迁移到「发送通知」插件，旧机器人即将停用')" />
          </div>
          <div class="edit-form-item">
            <div class="edit-form-label">
              {{ $t('替换插件（选填）') }}
            </div>
            <bk-cascade
              v-bkloading="{ isLoading: pluginsLoading }"
              v-model="replacePluginPath"
              class="replace-cascade"
              ext-popover-cls="disabled-cascade-popover"
              :list="disabledCascadeList"
              :clearable="true"
              :placeholder="$t('请选择')">
              <template
                slot="option"
                slot-scope="{ node }">
                <i
                  v-if="node.divider"
                  class="cascade-cate-divider" />
                <i
                  v-if="node.icon"
                  :class="['cascade-cate-icon', node.icon]" />
                <span class="cascade-cate-name">{{ node.name }}</span>
              </template>
            </bk-cascade>
          </div>
          <p class="dialog-tips">
            {{ $t('原因与替换插件会显示在画布节点提示与保存拦截提示中。') }}
            <br>
            {{ $t('不填原因时，画布/拦截统一显示「该插件已被空间管理员停用」。') }}
          </p>
        </div>
        <div
          v-else
          class="edit-form-area">
          <div class="edit-form-item">
            <div class="edit-form-label">
              {{ $t('所属目录') }}
              <span class="required">*</span>
            </div>
            <div class="edit-category-select">
              <bk-select
                v-model="editForm.category"
                :searchable="true"
                :loading="editAiLoading"
                :disabled="editAiLoading">
                <bk-option
                  v-for="item in editCategoryOptions"
                  :id="item.id"
                  :key="item.id"
                  :name="item.name"
                  :class="{ 'category-option-divider': item.divider }">
                  <span
                    v-if="item.special === 'ai'"
                    class="category-ai-option">
                    <img
                      :src="item.icon"
                      class="ai-icon"
                      alt="">
                    <span class="ai-name">{{ item.label }}</span>
                  </span>
                  <span
                    v-else-if="item.special === 'uncategorized'"
                    class="category-uncat-option">
                    <i class="bk-icon icon-question-circle" />
                    <span>{{ item.label }}</span>
                  </span>
                  <span
                    v-else
                    :class="item.isSub ? 'category-sub-option' : 'category-top-option'">
                    {{ item.isSub ? item.subName : item.label }}
                  </span>
                </bk-option>
              </bk-select>
            </div>
          </div>
          <div class="edit-form-item">
            <div class="edit-form-label">
              <span>{{ $t('空间推荐') }}</span>
              <span class="label-divider" />
              <span class="label-tips">{{ $t('显示在画布插件面板顶部的「空间推荐」中') }}</span>
            </div>
            <bk-switcher
              v-model="editForm.recommended"
              v-bk-tooltips="editSwitcherTips"
              theme="primary"
              :disabled="editRecommendDisabled" />
          </div>
        </div>
      </div>
      <template slot="footer">
        <bk-button
          theme="primary"
          :loading="editSaving"
          @click="handleEditSave">
          {{ $t('保存') }}
        </bk-button>
        <bk-button
          theme="default"
          :disabled="editSaving"
          @click="handleEditCancel">
          {{ $t('取消') }}
        </bk-button>
      </template>
    </bk-dialog>
  </div>
</template>

<script>
import PluginDetailSlider from './PluginDetailSlider.vue';
import CategorySelectPanel from './CategorySelectPanel.vue';
import bkCascade from 'bk-magic-vue/lib/cascade';
import 'bk-magic-vue/lib/ui/cascade.css';
import aiBluekingIcon from '@/assets/images/ai-blueking.svg';
import { mapActions } from 'vuex';
import {
  getStatusMap,
  getStatusTabs,
  normalizePluginStatus,
  getTypeText,
  getSourceText,
  getCategoryPath,
  buildCategoryNameMap,
  getRowActions,
  normalizePluginDirectoryId,
  MAX_RECOMMEND,
  CATEGORY_ICONS,
} from './shared';

const EDIT_AI_RECOMMEND = '__ai_recommend__';
const EDIT_UNCATEGORIZED = '__uncategorized__';

export default {
  name: 'PluginList',
  components: {
    PluginDetailSlider,
    CategorySelectPanel,
    bkCascade,
  },
  props: {
    category: {
      type: String,
      default: 'all',
    },
    categoryTitle: {
      type: String,
      default: '',
    },
    categoryIcon: {
      type: String,
      default: '',
    },

    categories: {
      type: Array,
      default: () => [],
    },
    spaceId: {
      type: [String, Number],
      default: '',
    },
    // 全量插件（用于停用确认弹窗的替换插件选项；打开弹窗时按需懒加载）
    plugins: {
      type: Array,
      default: () => [],
    },
    // 替换插件候选加载中
    pluginsLoading: {
      type: Boolean,
      default: false,
    },
    // 分类原始树（用于停用确认弹窗的替换插件级联分组）
    categoryTree: {
      type: Array,
      default: () => [],
    },
    // 已推荐数量（空间推荐名额上限校验用）
    recommendTotal: {
      type: Number,
      default: 0,
    },
    strategyMode: {
      type: String,
      default: 'review',
    },
  },
  data() {
    return {
      activeTab: 'enable',
      searchValues: [],
      // 表格列筛选器
      tableFilters: {
        type: [],
        source: [],
        updated_by: [],
      },
      total: 0,
      // 排序字段（ref_count / update_at）；空串不传 ordering，后端默认：推荐置顶 + 最近修改时间降序
      ordering: '',
      pagination: {
        current: 1,
        count: 0,
        limit: 10,
      },
      pluginList: [],
      loading: false,
      statusCounts: {},
      filterOptions: {
        plugin_type: [],
        source_key: {},
        updated_by: [],
      },
      pendingLocateTab: false,  // 仅「搜索条件变化」触发的那次请求才自动定位 Tab，避免覆盖用户手动切换的选择
      skipAutoFetch: false,
      selection: [],
      isDetailSliderShow: false,
      detailPlugin: null,
      detailInitialTab: 'basic',
      disabledDialogVisible: false,
      disabledRow: null,
      disabledForm: {
        disable_reason: '',
      },
      replacePluginPath: [], // 级联选中路径（分类 → 子分类 → 插件），末级即替换插件 id
      activeCategoryPopId: '',
      editDialogVisible: false,
      editMode: 'edit',
      editingPlugin: null,
      editSaving: false,
      editForm: {
        category: '',
        recommended: false,
        disable_reason: '',
      },
      passRow: null,
      passCategory: '',
      editAiLoading: false,
      passAiLoading: false,
      quickAiLoadingIds: [], // 行内快捷分类 AI 请求中的行 id 列表
      activePassCategoryPop: false,
      passTippyOptions: {
        hideOnClick: false,
        theme: 'light-border review-pass',
        onCreate: (instance) => {
          const el = instance.tooltip || instance.popper;
          if (el) el.classList.add('review-pass-tooltip');
        },
        onShow: (instance) => {
          const el = instance.tooltip || instance.popper;
          if (el) el.classList.add('review-pass-tooltip');
        },
      },
      winHeight: window.innerHeight, // 响应式窗口高度，供 tableMaxHeight 随 resize 重算
    };
  },
  computed: {
    // 搜索条件转查询参数
    searchParams() {
      const params = {
        searchType: [],
        searchSource: [],
        searchCategory: [],
        searchName: '',
        searchUpdatedBy: '',
        keyword: [],
      };
      const fieldMap = {
        type: 'searchType',
        source: 'searchSource',
        category: 'searchCategory',
      };
      (this.searchValues || []).forEach((chip) => {
        const { id, name, values } = chip || {};
        const firstValue = Array.isArray(values) && values.length ? (values[0] || {}) : null;
        // 模糊匹配插件名称 / 最近修改人
        if (!fieldMap[id]) {
          if (firstValue) {
            if (firstValue.id !== undefined && firstValue.id !== '') params.keyword.push(firstValue.id);
          } else {
            const text = String(name || '').trim();
            if (text) {
              params.keyword.push(text);
            }
          }
          return;
        }
        if (firstValue && firstValue.id !== undefined && firstValue.id !== '') {
          params[fieldMap[id]].push(firstValue.id);
        }
      });
      return params;
    },
    queryParams() {
      const search = this.searchParams;
      // 「未启用」Tab 聚合 disabled + expired 两态；推荐页无状态 Tab，需覆盖全状态
      const statusMap = { not_enable: ['disabled', 'expired'] };
      const status = this.isRecommend ? [] : (statusMap[this.activeTab] || (this.activeTab ? [this.activeTab] : []));
      // 搜索框与列筛选叠加
      const mergeValues = (searchValues = [], tableValues = []) => (
        [...new Set([...(searchValues || []), ...(tableValues || [])])]
      );
      const pluginTypes = mergeValues(
        Array.isArray(search.searchType) ? search.searchType : [],
        this.tableFilters.type,
      );
      const sourceKeys = mergeValues(search.searchSource || [], this.tableFilters.source);
      const keyword = [
        ...(Array.isArray(search.keyword) ? search.keyword : [search.keyword]),
        search.searchName,
        search.searchUpdatedBy,
        ...(this.tableFilters.updated_by || []),
      ].map(item => String(item || '').trim()).filter(Boolean)
        .filter((item, index, list) => list.indexOf(item) === index);
      const params = {
        space_id: this.spaceId,
        directory_id: this.category || 'all',
        recommended: this.isRecommend,
        page: this.pagination.current,
        page_size: this.pagination.limit,
      };
      if (status.length) params.status = status.join(',');
      if (pluginTypes.length) params.plugin_type = pluginTypes.join(',');
      if (sourceKeys.length) params.source_key = sourceKeys.join(',');
      if (keyword.length) params.keyword = keyword.join(',');
      if (search.searchCategory.length > 0) params.directory_id = search.searchCategory.join(',');
      if (this.ordering) params.ordering = this.ordering;
      return params;
    },
    isRecommend() {
      return this.category === 'recommend';
    },
    editCategoryOptions() {
      const options = [
        {
          id: EDIT_AI_RECOMMEND,
          name: this.$t('AI 推荐'),
          label: this.$t('AI 推荐'),
          special: 'ai',
          icon: aiBluekingIcon,
        },
        {
          id: EDIT_UNCATEGORIZED,
          name: this.$t('未分类'),
          label: this.$t('未分类'),
          special: 'uncategorized',
          divider: (this.categoryTree || []).length > 0,
        },
      ];
      (this.categoryTree || []).forEach((group) => {
        options.push({ id: group.id, name: group.name, label: group.name, isSub: false });
        (group.children || []).forEach((sub) => {
          options.push({ id: sub.id, name: `${group.name}/${sub.name}`, label: sub.name, subName: sub.name, isSub: true });
        });
      });
      return options;
    },
    maxRecommend() {
      return MAX_RECOMMEND;
    },
    strategyModeText() {
      const map = {
        review: this.$t('全部需要审核'),
        visible: this.$t('全部直接启用'),
        conditional: this.$t('设条件自动启用'),
      };
      return map[this.strategyMode] || map.review;
    },
    statusMap() {
      return getStatusMap(key => this.$t(key));
    },
    // 状态 Tab 及数量
    statusTabs() {
      return getStatusTabs(this.statusCounts, key => this.$t(key));
    },
    // 当前是否为「启用」Tab（行内：编辑 / 停用）
    isAvailableTab() {
      return this.activeTab === 'enable';
    },
    // 当前是否为「待审核」Tab（批量通过 / 批量停用 / 批量移动）
    isReviewTab() {
      return this.activeTab === 'pending_review';
    },
    // 当前是否为「未启用」Tab（聚合 disabled+expired 两态；行内：启用 / 停用配置）
    isUnusedTab() {
      return this.activeTab === 'not_enable';
    },
    // 非推荐 Tab 均有勾选列与批量操作工具栏（expired 终态行由 selectable 禁用勾选）
    hasSelection() {
      return !this.isRecommend;
    },
    searchData() {
      return [
        { id: 'name', name: this.$t('插件名称') },
        // { id: 'desc', name: this.$t('描述') },
        { id: 'updated_by', name: this.$t('最近修改人') },
        {
          id: 'type',
          name: this.$t('类型'),
          children: this.typeFilters.map(item => ({ id: item.value, name: item.text })),
        },
        {
          id: 'source',
          name: this.$t('来源'),
          children: this.sourceFilters.map(item => ({ id: item.value, name: item.text })),
        },
        {
          id: 'category',
          name: this.$t('目录'),
          children: (this.categoryTree || []).reduce((acc, cate) => {
            acc.push({ id: cate.id, name: cate.name });
            (cate.children || []).forEach(child => acc.push({ id: child.id, name: child.name }));
            return acc;
          }, []),
        },
      ];
    },
    tableColumns() {
      const nameCol = {
        id: 'name',
        label: this.$t('插件'),
        width: 250,
        fixed: 'left',
      };
      const typeCol = {
        id: 'type',
        label: this.$t('类型'),
        width: 200,
        filters: this.typeFilters,
      };
      const sourceCol = {
        id: 'source',
        label: this.$t('来源'),
        width: 200,
        filters: this.sourceFilters,
      };
      // 推荐 Tab 的状态列带筛选，其他 Tab 只展示状态
      const statusCol = {
        key: 'status-with-filter',
        id: 'status',
        label: this.$t('状态'),
        width: 150,
        filters: this.statusFilters,
        filterMethod: this.filterMethod,
      };
      const plainStatusCol = { key: 'status-plain', id: 'status', label: this.$t('状态'), width: 150 };
      const incomeCol = { id: 'update_at', label: this.$t('来源入库时间'), width: 200, sortable: 'custom' };
      if (this.isRecommend) {
        return [
          nameCol,
          typeCol,
          sourceCol,
          { id: 'category', label: this.$t('目录'), width: 250 },
          { id: 'ref_count', label: this.$t('当前引用流程'), width: 130, sortable: 'custom' },
          { id: 'updated_by', label: this.$t('最近修改人'), width: 200, filters: this.updatedByFilters },
          { id: 'update_at', label: this.$t('最近修改时间'), width: 200, sortable: 'custom' },
          statusCol,
        ];
      }
      if (this.isReviewTab) {
        return [
          nameCol,
          typeCol,
          sourceCol,
          { id: 'category', label: this.$t('目标目录'), width: 250 },
          incomeCol,
          plainStatusCol,
        ];
      }
      if (this.isUnusedTab) {
        return [
          nameCol,
          typeCol,
          sourceCol,
          { id: 'category', label: this.$t('原目录'), width: 250 },
          { id: 'ref_count', label: this.$t('当前引用流程'), width: 130, sortable: 'custom' },
          { id: 'updated_by', label: this.$t('最近修改人'), width: 200, filters: this.updatedByFilters },
          { id: 'update_at', label: this.$t('最近修改时间'), width: 200, sortable: 'custom' },
          // incomeCol,
          plainStatusCol,
        ];
      }
      return [
        nameCol,
        typeCol,
        sourceCol,
        { id: 'category', label: this.$t('目录'), width: 250 },
        { id: 'ref_count', label: this.$t('当前引用流程'), width: 130, sortable: 'custom' },
        { id: 'updated_by', label: this.$t('最近修改人'), width: 200, filters: this.updatedByFilters },
        { id: 'update_at', label: this.$t('最近修改时间'), width: 200, sortable: 'custom' },
        plainStatusCol,
      ];
    },
    tableMaxHeight() {
      return this.isRecommend ? this.winHeight - 200 : Math.max(this.winHeight - 460, 300);
    },
    // 列筛选选项：类型 / 来源 / 最近修改人由后端在分页前聚合返回
    typeFilters() {
      return (this.filterOptions.plugin_type || [])
        .filter(Boolean)
        .map(value => ({ text: getTypeText(value, key => this.$t(key)), value }));
    },
    sourceFilters() {
      return Object.entries(this.filterOptions.source_key || {})
        .map(([value, text]) => ({ text, value }));
    },
    // 状态列筛选选项
    statusFilters() {
      return Object.keys(this.statusMap)
        .map(value => ({ text: this.statusMap[value].label, value }));
    },
    // 最近修改人筛选选项
    updatedByFilters() {
      return (this.filterOptions.updated_by || [])
        .filter(Boolean)
        .map(name => ({ text: name, value: name }));
    },
    // 启用至目录：当前选中分类的显示名（空串回落「未分类」占位）
    passCategoryLabel() {
      return buildCategoryNameMap(this.categoryTree)[this.passCategory] || '';
    },
    // 待审核确认气泡中的选中插件文案
    reviewSelectedNames() {
      if (this.selection.length === 1) return this.selection[0].plugin_name;
      return this.$t('已选 {count} 项', { count: this.selection.length });
    },
    cascadeSourcePlugin() {
      if (this.editDialogVisible && this.isDisabledConfigMode) return this.editingPlugin;
      return this.disabledRow;
    },
    disabledCascadeList() {
      const self = this.cascadeSourcePlugin;
      if (!self) return [];
      const candidates = (this.plugins || []).filter(item => item.id !== self.id && item.status === 'enable');
      const toLeaf = item => ({ id: item.id, name: item.plugin_name });
      const byCategory = {};
      candidates.forEach((item) => {
        const key = item.directory_id || '';
        byCategory[key] = byCategory[key] || [];
        byCategory[key].push(item);
      });
      const result = [
        { id: 'all', name: this.$t('全部插件'), icon: CATEGORY_ICONS.all, children: candidates.map(toLeaf) },
        {
          id: 'recommend',
          name: this.$t('空间推荐'),
          icon: CATEGORY_ICONS.recommend,
          children: candidates.filter(item => item.recommended).map(toLeaf),
        },
        {
          id: 'uncategorized',
          name: this.$t('未分类插件'),
          icon: CATEGORY_ICONS.uncategorized,
          children: (byCategory[''] || []).map(toLeaf),
        },
        ...(this.categoryTree || []).map(cate => this.buildCategoryNode(cate, byCategory, toLeaf)),
      ];
      // 只允许选末级插件
      const fixedIds = new Set(['all', 'recommend', 'uncategorized']);
      const withDivider = result.filter(node => node.children.length);
      const firstCate = withDivider.find(node => !fixedIds.has(node.id));
      if (firstCate) firstCate.divider = true;
      return withDivider;
    },
    // 级联末级即替换插件 id；选中项是目录时按未选择处理，避免把目录 id 当插件提交
    replacePluginId() {
      const last = this.replacePluginPath.length
        ? this.replacePluginPath[this.replacePluginPath.length - 1]
        : '';
      // 未选择或选中项不在候选中时返回 null
      if (!last) return null;
      return (this.plugins || []).some(item => item.id === last) ? last : null;
    },
    // 编辑弹窗
    editingStatusInfo() {
      return this.editingPlugin ? (this.statusMap[this.statusGroup(this.editingPlugin.status)] || {}) : {};
    },
    editingTypeText() {
      return this.editingPlugin ? getTypeText(this.editingPlugin.plugin_type, key => this.$t(key)) : '--';
    },
    editingSourceText() {
      return this.editingPlugin ? getSourceText(this.editingPlugin.source_key, key => this.$t(key)) : '--';
    },
    editingLogoText() {
      return this.editingPlugin && this.editingPlugin.plugin_name ? this.editingPlugin.plugin_name.trim().charAt(0) : '';
    },
    isDisabledConfigMode() {
      return this.editMode === 'disabledConfig';
    },
    editDialogTitle() {
      return this.isDisabledConfigMode ? this.$t('停用配置') : this.$t('编辑插件');
    },
    // 只有「启用」插件可新设为推荐
    editRecommendDisabled() {
      return !!this.editingPlugin && this.editingPlugin.status !== 'enable' && !this.editForm.recommended;
    },
    // 开关置灰原因
    editRecommendDisabledReason() {
      const status = this.editingStatusInfo.label || '';
      return this.editForm.recommended
        ? this.$t('该插件当前状态为{status}，仅可关闭推荐以释放名额', { status })
        : this.$t('{status}的插件不能新设为推荐', { status });
    },
    // 仅开关置灰时悬停提示原因
    editSwitcherTips() {
      return {
        content: this.editRecommendDisabledReason,
        disabled: !this.editRecommendDisabled,
      };
    },
  },
  watch: {
    // 替换插件候选懒加载完成后，重新回显已保存的替换插件路径
    plugins() {
      this.refreshReplacePluginPath();
    },
    'editForm.category'(val, oldVal) {
      if (val !== EDIT_AI_RECOMMEND) return;
      this.handleEditAiRecommend(oldVal);
    },
    total: {
      handler(val) {
        this.pagination.count = val;
        this.clampCurrentPage();
      },
      immediate: true,
    },
    // 状态 Tab 变化
    activeTab() {
      if (this.skipAutoFetch) return;
      this.resetPageAndFetch();
    },
    // 搜索条件变化
    searchValues() {
      if (this.skipAutoFetch) return;
      this.resetPageAndFetch();
    },
    // 表格列筛选变化
    tableFilters: {
      handler() {
        if (this.skipAutoFetch) return;
        this.resetPageAndFetch();
      },
      deep: true,
    },
    'pagination.current'() {
      if (this.skipAutoFetch) return;
      this.fetchList();
    },
    'pagination.limit'() {
      this.resetPageAndFetch();
    },
    // 切换分类：清空全部筛选，Tab 归位到「可用」
    category() {
      this.resetAllFiltersAndFetch();
    },
    // 切空间：只重置筛选；列表由父级 refreshPageData 拉取，避免与整页 loading 重复请求
    spaceId() {
      this.skipAutoFetch = true;
      this.searchValues = [];
      this.tableFilters = { type: [], source: [], updated_by: [] };
      const table = this.$refs.pluginTable;
      table && table.clearFilter && table.clearFilter();
      table && table.clearSort && table.clearSort();
      this.ordering = '';
      this.activeTab = 'enable';
      this.pagination.current = 1;
      this.$nextTick(() => {
        this.skipAutoFetch = false;
      });
    },
  },
  mounted() {
    window.addEventListener('resize', this.handleWindowResize);
  },
  beforeDestroy() {
    window.removeEventListener('resize', this.handleWindowResize);
  },
  methods: {
    ...mapActions('pluginManage', [
      'getPluginList',
      'updatePlugin',
      'updateDisableConfig',
      'aiClassify',
      'cancelRecommend',
    ]),
    // 窗口尺寸变化时刷新表格最大高度（winHeight 为响应式依赖）
    handleWindowResize() {
      this.winHeight = window.innerHeight;
    },
    // silent=true：父级整页 pageLoading 已覆盖，不再点亮表格局部 loading
    async reload({ silent = false } = {}) {
      if (this.pagination.current !== 1) {
        this.skipAutoFetch = true;
        this.pagination.current = 1;
        await this.$nextTick();
        this.skipAutoFetch = false;
      }
      return this.fetchList({ silent });
    },
    resetAllFiltersAndFetch() {
      this.skipAutoFetch = true;
      this.searchValues = [];
      this.tableFilters = { type: [], source: [], updated_by: [] };
      const table = this.$refs.pluginTable;
      table && table.clearFilter && table.clearFilter();
      table && table.clearSort && table.clearSort();
      this.ordering = '';
      this.activeTab = 'enable';
      this.$nextTick(() => {
        if (this.skipAutoFetch) {
          this.skipAutoFetch = false;
          this.resetPageAndFetch();
        }
      });
    },
    // 查询条件变化后回到第一页再请求（已是第一页时直接请求，避免重复触发）
    resetPageAndFetch() {
      if (this.pagination.current === 1) {
        this.fetchList();
      } else {
        this.pagination.current = 1;
      }
    },
    // 总条数变少时收敛当前页码，避免停在空白页
    clampCurrentPage() {
      const totalPage = Math.max(Math.ceil(this.pagination.count / this.pagination.limit), 1);
      if (this.pagination.current > totalPage) {
        this.pagination.current = totalPage;
      }
    },
    handleSearchChange(values) {
      this.searchValues = values || [];
      this.pendingLocateTab = true;
    },
    handleTableFilterChange(filters) {
      // 类型 / 来源 / 最近修改人由后台过滤
      const changedIds = ['type', 'source', 'updated_by'].filter(id => Object.prototype.hasOwnProperty.call(filters, id));
      if (!changedIds.length) return;
      changedIds.forEach((id) => {
        const selectedValues = filters[id] || [];
        const validValues = selectedValues.filter(value => value != null && String(value).trim() !== '');
        this.tableFilters[id] = validValues;
      });
      this.pendingLocateTab = true;
    },
    async fetchList({ silent = false } = {}) {
      // 推荐列表无状态 Tab，不参与搜索/筛选后的定位 Tab 逻辑
      const shouldLocateTab = this.pendingLocateTab && !this.isRecommend;
      this.pendingLocateTab = false;
      // 搜索 / 筛选 / 切 Tab / 翻页：表格局部 loading；父级整页刷新时传 silent
      if (!silent) {
        this.loading = true;
      }
      try {
        const res = await this.getPluginList(this.queryParams);
        const { count, results, status_counts: statusCounts, filter_options: filterOptions } = res;
        // 目录id统一为字符串
        const list = (results || []).map(normalizePluginDirectoryId);
        // 默认排序：推荐置顶（stag 后端未部署时，当前页也能看到效果；显式表头排序则不置顶）
        this.pluginList = this.pinRecommendedIfDefaultSort(list);
        this.total = count;
        this.statusCounts = statusCounts || {};
        this.filterOptions = filterOptions || { plugin_type: [], source_key: {}, updated_by: [] };
        this.$nextTick(this.syncFilterPanelOptions);
        if (shouldLocateTab) {
          this.locateFirstAvailableTab();
        }
      } finally {
        if (!silent) {
          this.loading = false;
        }
      }
    },
    // 同步表头过滤面板选项
    syncFilterPanelOptions() {
      const table = this.$refs.pluginTable;
      const header = table && table.$refs && table.$refs.tableHeader;
      const panels = (header && header.filterPanels) || {};
      Object.keys(panels).forEach((key) => {
        const panel = panels[key];
        const column = panel && panel.column;
        if (!column || !column.filterable) return;
        panel.filters = column.filters || [];
      });
    },
    // 搜索条件变化后默认定位到第一个有数据的tab
    locateFirstAvailableTab() {
      if (!this.searchValues.length) return;
      const counts = this.statusCounts || {};
      const firstWithCount = getStatusTabs(counts, key => key)
        .find(tab => !tab.divider && (counts[tab.value] || 0) > 0);
      if (firstWithCount && firstWithCount.value !== this.activeTab) {
        this.activeTab = firstWithCount.value;
      }
    },
    handleTabChange(value) {
      this.activeTab = value;
    },
    pinRecommendedIfDefaultSort(list) {
      if (this.ordering) return list;
      return [...list].sort((a, b) => Number(!!b.recommended) - Number(!!a.recommended));
    },
    handleSortChange({ prop, order }) {
      // resetAllFiltersAndFetch 中 clearSort 可能触发本回调，此时由重置流程统一发起请求，避免重复
      if (this.skipAutoFetch) return;
      const sortableProps = ['ref_count', 'update_at'];
      if (!order || !sortableProps.includes(prop)) {
        this.ordering = '';
      } else {
        this.ordering = order === 'ascending' ? prop : `-${prop}`;
      }
      this.resetPageAndFetch();
    },
    handlePageChange(page) {
      this.pagination.current = page;
    },
    handlePageLimitChange(limit) {
      this.pagination.limit = limit;
    },
    filterMethod(value, row, column) {
      const { property } = column;
      if (property === 'status') {
        return this.statusGroup(row.status) === value;
      }
      if (property === 'source') {
        // 筛选值为 source_key 的 key，直接与行来源精确匹配
        return String(row.source_key || '') === String(value || '');
      }
      const fieldMap = { type: 'plugin_type', source: 'source_key' };
      const field = fieldMap[property] || property;
      return row[field] === value;
    },
    statusGroup(status) {
      return normalizePluginStatus(status);
    },
    handleSelectionChange(selection) {
      this.selection = selection;
    },
    // 未启用 Tab：expired 为终态（来源已不存在，后端不允许人工启用），禁用勾选
    selectionSelectable(row) {
      return this.isUnusedTab ? row.status === 'disabled' : true;
    },
    categoryPath(categoryId) {
      return getCategoryPath(this.categories, categoryId);
    },
    // 快捷编辑所属分类
    handleQuickChangeCategory(row, categoryId, isAiRecommend = false) {
      const popRef = this.$refs[`categoryPop-${row.id}`];
      if (popRef && popRef[0]) {
        popRef[0].hideHandler();
      }
      this.$emit('categoryChange', { row, categoryId, isAiRecommend });
    },
    // 行内快捷分类 popover 展开钩子
    handleQuickPopShow(row) {
      this.activeCategoryPopId = row.id;
    },
    // 行内快捷分类面板
    handleQuickCategorySelect(row, { categoryId, isAiRecommend }) {
      if (isAiRecommend) {
        const popRef = this.$refs[`categoryPop-${row.id}`];
        if (popRef && popRef[0]) popRef[0].hideHandler();
        this.quickAiLoadingIds.push(row.id);
        this.fetchAiRecommendIds([row.id]).then((ids) => {
          if (!ids) return;
          this.handleQuickChangeCategory(row, ids[0] === '' ? '' : ids[0], true);
          // this.$bkMessage({ message: this.$t('AI 推荐已应用'), theme: 'success' });
        })
        .finally(() => {
          this.quickAiLoadingIds = this.quickAiLoadingIds.filter(id => id !== row.id);
        });
        return;
      }
      this.handleQuickChangeCategory(row, categoryId);
    },
    // 请求 AI 建议（纯请求层，不含任何互斥判断，可多入口并行调用）
    async fetchAiRecommendIds(pluginIds) {
      if (!pluginIds.length) {
        this.$bkMessage({ message: this.$t('请先勾选插件后再使用 AI 推荐'), theme: 'warning' });
        return null;
      }
      try {
        const res = await this.aiClassify({ space_id: this.spaceId, ids: pluginIds });
        const ids = res && res.result === 'patch'
          ? Object.values(res.patch || {}).map(id => (id == null ? '' : String(id)))
          : [];
        if (ids.some(id => id !== '')) {
          return ids;
        }
        const reason = res && res.result === 'error' && res.message ? res.message : '';
        this.$bkMessage({ message: reason || this.$t('AI 暂无推荐分类，请手动选择'), theme: 'warning' });
        return null;
      } catch (e) {
        this.$bkMessage({ message: this.$t('AI 推荐获取失败，请手动选择'), theme: 'error' });
        return null;
      }
    },
    // AI 建议分类结果提示：展示目标目录名，并提示可手动调整
    showAiSuggestionMessage(categoryId) {
      let categoryName = this.$t('未分类插件');
      if (categoryId && categoryId !== EDIT_UNCATEGORIZED) {
        const option = this.editCategoryOptions.find(item => !item.special && String(item.id) === String(categoryId));
        const pathName = option ? option.name : this.categoryPath(categoryId);
        if (pathName && pathName !== '--') {
          categoryName = pathName;
        }
      }
      this.$bkMessage({
        message: this.$t('已按 AI 建议分类至「{category}」，如需调整可手动修改', { category: categoryName }),
        theme: 'success',
      });
    },
    // 批量移动
    handleBatchMoveCategory({ categoryId }) {
      const popRef = this.$refs.batchMovePopover;
      if (popRef) {
        popRef.hideHandler();
      }
      this.$emit('batchCategoryChange', { rows: [...this.selection], categoryId });
    },
    handleRowStatus(row, status, message) {
      this.$emit('statusChange', { row, status, message });
    },
    handlePassClick(row) {
      this.passRow = row;
      this.passCategory = row.directory_id || '';
    },
    handlePassCategorySelect({ categoryId, isAiRecommend }) {
      if (isAiRecommend) {
        if (!this.passRow) return;
        this.hidePassCategoryPop();
        this.passAiLoading = true;
        this.fetchAiRecommendIds([this.passRow.id]).then((ids) => {
          if (!ids) return;
          this.passCategory = ids[0];
          this.showAiSuggestionMessage(ids[0]);
        }).finally(() => {
          this.passAiLoading = false;
        });
        return;
      }
      this.passCategory = categoryId;
      this.hidePassCategoryPop();
    },
    async handleEditAiRecommend(previousVal) {
      this.$nextTick(() => {
        this.editForm.category = previousVal === undefined ? '' : previousVal;
      });
      this.editAiLoading = true;
      try {
        const ids = await this.fetchAiRecommendIds([this.editingPlugin.id]);
        if (!ids) return;
        const target = ids[0] === ''
          ? EDIT_UNCATEGORIZED
          : (this.editCategoryOptions.find(item => !item.special && String(item.id) === ids[0]) || {}).id;
        if (target !== undefined) {
          this.editForm.category = target;
          this.showAiSuggestionMessage(target);
        }
      } finally {
        this.editAiLoading = false;
      }
    },
    hidePassCategoryPop() {
      // popover 在 popconfirm 行级插槽内，$refs 拿不到实例，只能从渲染出的 popper 根节点关
      const popper = document.querySelector('.pass-category-popover');
      if (popper && popper._tippy) popper._tippy.hide();
    },
    handleReviewPassConfirm(row) {
      this.$emit('statusChange', {
        row,
        status: 'enable',
        targetDirectoryId: this.passCategory || '',
        message: this.$t('已启用'),
      });
    },
    buildCategoryNode(cate, byCategory, toLeaf) {
      const children = [];
      ((cate && cate.children) || []).forEach((sub) => {
        const subPlugins = (byCategory[sub.id] || []).map(toLeaf);
        // 子目录下没有插件时不渲染
        if (subPlugins.length) {
          children.push({
            id: sub.id,
            name: sub.name,
            icon: CATEGORY_ICONS.level2,
            children: subPlugins,
          });
        }
      });
      children.push(...((cate && byCategory[cate.id]) || []).map(toLeaf));
      return {
        id: cate.id,
        name: cate.name,
        // 一级目录：
        icon: CATEGORY_ICONS.level1,
        children,
      };
    },
    // 打开停用确认弹窗
    openDisabledDialog(row) {
      // 替换插件候选为按需懒加载，打开弹窗时才拉取全量插件
      this.$emit('request-all-plugins');
      this.disabledRow = row;
      this.disabledForm = { disable_reason: row.disable_reason || '' };
      this.replacePluginPath = this.findCascadePath(this.disabledCascadeList, row.replace_plugin_id);
      this.disabledDialogVisible = true;
    },
    handleDisabledCancel() {
      this.disabledDialogVisible = false;
    },
    handleDisabledConfirm() {
      this.$emit('statusChange', {
        row: this.disabledRow,
        status: 'disabled',
        disableReason: this.disabledForm.disable_reason,
        replacePluginId: this.replacePluginId,
        message: this.$t('已停用'),
      });
      this.disabledDialogVisible = false;
    },

    // 批量状态变更
    handleBatchStatus(status) {
      if (!this.selection.length) return;
      this.$emit('batchStatusChange', { rows: [...this.selection], status });
    },
    // 待审核批量通过（未传目标目录，各条目沿用现有目录）
    handleBatchReviewPass() {
      if (!this.selection.length) return;
      this.$emit('batchStatusChange', {
        rows: [...this.selection],
        status: 'enable',
        message: this.$t('已通过审核'),
      });
    },
    handleOpenDetail(row, tab = 'basic') {
      this.detailPlugin = row;
      this.detailInitialTab = tab;
      this.isDetailSliderShow = true;
    },
    // 详情侧滑-查看流程
    handleDetailViewFlow({ row }) {
      const { href } = this.$router.resolve({
        name: 'templatePanel',
        params: {
          templateId: row.template_id,
          type: 'view',
        },
        query: this.$route.query,
      });
      window.open(href, '_blank');
    },
    handleNameClick(row) {
      this.handleOpenDetail(row, 'basic');
    },
    handleRefCountClick(row) {
      this.handleOpenDetail(row, 'reference');
    },
    typeText(type) {
      return getTypeText(type, key => this.$t(key));
    },
    sourceText(source) {
      return getSourceText(source, key => this.$t(key));
    },
    rowActions(row) {
      return getRowActions(row, key => this.$t(key));
    },
    handleRowAction(row, action) {
      const popover = this.$refs[`rowMore-${row.id}`];
      const instance = Array.isArray(popover) ? popover[0] : popover;
      if (instance && typeof instance.hideHandler === 'function') {
        instance.hideHandler();
      }
      this.handleRecommendAction(row, action);
    },
    handleRecommendAction(row, action) {
      if (action.type === 'edit') {
        this.openEditDialog(row);
        return;
      }
      if (action.type === 'disabledConfig') {
        this.openDisabledConfigDialog(row);
        return;
      }
      if (action.status === 'disabled') {
        this.openDisabledDialog(row);
        return;
      }
      this.$emit('statusChange', {
        row,
        status: action.status,
        targetDirectoryId: row.directory_id ? String(row.directory_id) : '',
        message: action.message,
      });
    },
    async handleCancelRecommend(row) {
      try {
        await this.cancelRecommend({ space_id: this.spaceId, plugin_id: row.id });
        this.$bkMessage({
          message: this.$t('已取消推荐'),
          theme: 'success',
        });
        this.$emit('recommendChanged');
      } catch (e) {
        console.error(e);
      }
    },
    openEditDialog(row) {
      this.editingPlugin = row;
      this.editMode = 'edit';
      this.editForm = {
        category: row.directory_id || EDIT_UNCATEGORIZED,
        recommended: !!row.recommended,
        disable_reason: '',
      };
      this.replacePluginPath = [];
      this.editDialogVisible = true;
    },
    // 打开停用配置弹窗
    openDisabledConfigDialog(row) {
      // 替换插件候选为按需懒加载，打开弹窗时才拉取全量插件
      this.$emit('request-all-plugins');
      this.editingPlugin = row;
      this.editMode = 'disabledConfig';
      this.editForm = {
        category: row.directory_id || '',
        recommended: !!row.recommended,
        disable_reason: row.disable_reason || '',
      };
      this.editDialogVisible = true;
      this.replacePluginPath = this.findCascadePath(this.disabledCascadeList, row.replace_plugin_id);
    },
    // 按当前弹窗上下文重新回显替换插件路径（候选懒加载完成后调用）
    refreshReplacePluginPath() {
      const row = this.cascadeSourcePlugin;
      if (!row) return;
      this.$nextTick(() => {
        this.replacePluginPath = this.findCascadePath(this.disabledCascadeList, row.replace_plugin_id);
      });
    },
    // 在替换插件级联树中反查插件 id 的完整路径（用于回显已保存的替换插件）
    findCascadePath(list, id, path = []) {
      if (!id) return [];
      for (const node of list) {
        const current = [...path, node.id];
        if (node.id === id) return current;
        if (node.children && node.children.length) {
          const found = this.findCascadePath(node.children, id, current);
          if (found.length) return found;
        }
      }
      return [];
    },
    handleEditCancel() {
      this.editDialogVisible = false;
    },
    // 保存编辑
    async handleEditSave() {
      if (this.isDisabledConfigMode) {
        this.editSaving = true;
        try {
          await this.updateDisableConfig({
            plugin_id: this.editingPlugin.id,
            space_id: this.spaceId,
            disable_reason: this.editForm.disable_reason,
            replace_plugin_id: this.replacePluginId || null,
          });
          this.$bkMessage({
            message: this.$t('保存成功'),
            theme: 'success',
          });
          this.editDialogVisible = false;
          this.$emit('editSaved');
        } catch (e) {
          console.error(e);
        } finally {
          this.editSaving = false;
        }
        return;
      }
      if (!this.editForm.category) {
        this.$bkMessage({ message: this.$t('请选择所属目录'), theme: 'error' });
        return;
      }
      // 名额校验
      if (this.editForm.recommended && !this.editingPlugin.recommended && this.recommendTotal >= MAX_RECOMMEND) {
        this.$bkMessage({
          message: this.$t('空间推荐名额已满（共 {total} 个），请先取消其他插件的推荐', { total: MAX_RECOMMEND }),
          theme: 'error',
        });
        return;
      }
      this.editSaving = true;
      try {
        await this.updatePlugin({
          plugin_id: this.editingPlugin.id,
          space_id: this.spaceId,
          directory_id: this.editForm.category === EDIT_UNCATEGORIZED ? '' : this.editForm.category,
          recommended: this.editForm.recommended,
        });
        this.$bkMessage({
          message: this.$t('保存成功'),
          theme: 'success',
        });
        this.editDialogVisible = false;
        if (this.isRecommend) {
          this.$emit('recommendChanged');
        } else {
          this.$emit('editSaved');
        }
      } catch (e) {
        this.$bkMessage({
          message: this.$t('操作失败，请重试'),
          theme: 'error',
        });
      } finally {
        this.editSaving = false;
      }
    },
  },
};
</script>

<style lang="scss" scoped>
.plugin-name-cell {
  display: flex;
  align-items: center;
  gap: 4px;

  .plugin-tag {
    flex-shrink: 0;
    padding: 0 6px;
    border-radius: 8px;
    font-size: 10px;
    line-height: 16px;
    color: #a04eed;
    background: #f3e8ff;

    &.is-recommend,
    &.is-plugin {
      color: #a04eed;
      background: #f3e8ff;
    }
  }

  .plugin-name {
    color: var(--brand-2);
    cursor: pointer;

    &:hover {
      color: var(--brand-2);
    }
  }
}

.category-cell {
  display: flex;
  align-items: center;
  gap: 4px;

  .category-icon {
    font-size: 14px;
    border-radius: 4px;
    padding: 1px;
    background: var(--bg-stripe);
    color: var(--text-body);
    flex-shrink: 0;
  }
}

.ref-count {
  color: var(--brand-2);
  font-weight: 700;
  cursor: pointer;
}

.status-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 22px;
  font-size: 12px;
  padding: 0 8px;
  border-radius: 4px;

  .bk-icon {
    font-size: 14px;
    line-height: 1;
  }

  &.is-enable {
      color: var(--success-1);
      background: var(--success-6);
  }
  &.is-pending_review {
    color: var(--warn-2);
    background-color: var(--warn-6);
  }

  &.is-expired,
  &.is-not_enable,
  &.is-disabled {
    color: var(--text-caption);
    background-color: var(--bg-stripe);
  }
}

.operate-column {
  display: flex;
  align-items: center;
  gap: 12px;

  ::v-deep .bk-button-text {
    color: var(--brand-2);
    font-size: 12px;

    // 覆盖操作列统一品牌色，禁用态与组件库默认禁用灰 #c4c6cc 对齐
    &.is-disabled,
    &[disabled] {
      color: #c4c6cc;
    }
  }
}

.empty-text {
  color: var(--text-caption);
  font-size: 12px;
}

// 操作菜单：工具栏「更多操作」下拉 + 推荐列表行内 popover 共用
// （浮层可能挂在 body，但菜单项由本组件模板渲染、自带 scoped 属性，故这里不需要 ::v-deep）
.dropdown-list {
    margin: 0;
    padding: 4px 0;
    max-width: 87px;

    .dropdown-item {
        padding: 0 12px;
        line-height: 32px;
        font-size: 12px;
        color: var(--text-body);
        white-space: nowrap;
        cursor: pointer;

        &:hover {
            background: var(--bg-page);
            color: var(--brand-2);
        }
    }
}

// 所属分类列头下划线
::v-deep .plugin-list-table {
  flex: 0 0 auto;
  height: auto;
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
  .bk-table-fixed-right-patch,
  .bk-table-footer-wrapper td,
  .bk-table-column-setting {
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

  .bk-table-fixed {
    border-radius: 6px 0 0 0;
  }

  .bk-table-fixed-right {
    border-radius: 0 6px 0 0;
  }

  .category-header-label {
    text-decoration-line: underline;
    text-decoration-style: dotted;
    text-underline-offset: 24%;
    cursor: pointer;
    }
    .bk-table-header-label {
        font-weight: 500 !important;
        color: var(--text-strong) !important;
        font-family: "PingFang SC", "Microsoft YaHei", "Hiragino Sans GB", sans-serif !important;
    }

  .bk-table-pagination-wrapper {
    border-top-color: var(--border-strong);
    color: var(--text-body);

    .bk-page-count,
    .bk-page-count > span,
    .bk-page-total-count,
    .bk-page-total-count .stress,
    .bk-page-selection-count,
    .bk-page-selection-count .count {
      color: var(--text-body);
    }

    .bk-select,
    .page-select-small {
      color: var(--text-body);
      background: var(--bg-container) !important;
      border: 1px solid var(--border-form) !important;
      border-radius: 6px !important;
      box-shadow: none;

      &:hover,
      &.is-focus {
        border-color: var(--brand-2) !important;
      }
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

      &:hover {
        color: var(--brand-2);
        border-color: var(--brand-2);
      }
    }

    .page-item.cur-page .page-button {
      color: var(--brand-2);
      border-color: var(--brand-2);
    }

    .page-item.disabled .page-button {
      color: var(--text-disabled);
      border-color: var(--border-strong);
      background-color: var(--bg-weak);

      &:hover {
        color: var(--text-disabled);
      }
    }
  }
}

.plugin-list {
  flex: 1;
  min-width: 0;
  min-height: 0;
  height: 100%;
  padding: 16px 16px 0;
  background: var(--bg-container);
  border-radius: 8px;
  overflow: hidden;
  display: flex;
  flex-direction: column;

  .list-title {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 0;
    color: var(--text-strong);
    font-family: "PingFang SC";
    font-size: 14px;
    font-style: normal;
    font-weight: 500;
    line-height: 22px;

    .list-title-icon {
      margin-top: 2px;
    }
  }

  .recommend-header {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-shrink: 0;
    .recommend-title{
      display: flex;
      align-items: center;
      gap: 4px;
      color: var(--text-strong);
      font-family: "PingFang SC";
      font-size: 14px;
      font-weight: 500;
      i {
        margin-top: 1px;
      }
    }

    .recommend-divider {
      width: 1px;
      height: 14px;
      background: var(--border-strong);
    }

    .recommend-count {
      font-size: 12px;
      font-weight: 500;
      line-height: 22px;
      color: var(--text-body);
      font-family: "PingFang SC";
      color: var(--text-body);
    }
  }

  .recommend-alert {
    margin: 16px 0;
    border-radius: 4px;
    border: 1px solid var(--brand-4);
    background: var(--brand-7);

    .recommend-alert-list {
      margin: 0;
      padding-left: 16px;
      color: var(--text-body);

      li {
        list-style: disc;
      }
    }
  }


  .plugin-search-select {
    margin-top: 8px;
    margin-bottom: 8px;
    height: auto;
    min-height: 32px;
    flex-shrink: 0;

    ::v-deep .bk-search-select {
      width: 100%;
      border: 1px solid var(--border-form);
      border-radius: 6px;
      background: var(--bg-container);

      &.is-focus {
        border-color: var(--brand-2);
      }

      .search-input-input .input-before:before,
      .search-input-input .input-after:after {
        color: var(--text-disabled);
      }

      .search-input-chip {
        color: var(--text-body);
        border-radius: 4px;

        .chip-name {
          color: var(--text-body);
        }
      }
    }
  }

  .status-tabs {
    display: flex;
    align-items: center;
    gap: 32px;
    margin-bottom: 12px;
    flex-shrink: 0;
    background: var(--bg-container);
    border-bottom: 1px solid var(--border-strong);

    .status-tab {
      display: flex;
      align-items: center;
      gap: 4px;
      height: 36px;
      font-size: 13px;
      font-weight: 500;
      font-family: "PingFang SC";
      color: var(--text-strong);
      cursor: pointer;
      border-bottom: 2px solid transparent;

      .tab-icon {
        font-size: 16px;
        color: var(--text-body);
        margin-top: 3px;
      }

      .tab-count {
        display: flex;
        align-items: center;
        justify-content: center;
        min-width: 18px;
        height: 18px;
        padding: 0 5px;
        border-radius: 999px;
        background: var(--bg-stripe);
        font-size: 12px;
        font-weight: 700;
        line-height: 20px;
        font-family: "Arial";
        color: var(--text-caption);
        margin-top: 2px;

        &.is-warn {
          background: var(--warn-6);
          color: var(--warn-2);
        }
      }

      &:hover {
        color: var(--brand-2);

        .tab-icon {
          color: var(--brand-2);
        }
      }

      &.is-active {
        color: var(--brand-2);
        border-bottom-color: var(--brand-2);

        .tab-icon {
          color: var(--brand-2);
        }

        .tab-count.is-active {
          background: var(--brand-6);
          color: var(--brand-2);
        }
      }
    }

    .tab-divider {
      display: flex;
      align-items: center;
      gap: 2px;

      &::before,
      &::after {
        content: '';
        width: 1px;
        height: 18px;
        background: var(--text-disabled);
      }
    }
  }

  ::v-deep .legacy-alert {
    flex-shrink: 0;
    border-radius: 6px;
    margin: 12px 0;
    .bk-alert-wraper {
        display: flex;
        align-items: baseline;
        padding: 6px 8px !important;
        .icon-info {
            margin-top: 2px;
        }
        .bk-alert-title {
            .bk-button-text {
                font-size: 12px;
            }
        }
    }
    &.review-alert {
      margin: 12px 0;
    }
  }
  .review-alert-tips {
    margin: 0;
    padding: 0;

    li {
      margin-left: 18px;
      font-size: 12px;
      line-height: 20px;
      color: var(--text-body);
      word-break: break-word;
      list-style: disc;
    }

    .strategy-link {
      cursor: pointer;
      color: var(--brand-2);
      background-image: none;
    }
  }

  .list-toolbar {
    margin-bottom: 12px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    .toolbar-left {
      display: flex;
      align-items: center;
      gap: 8px;

      .more-dropdown {
        .dropdown-trigger-btn {
          display: flex;
          align-items: center;
          gap: 4px;

          .icon-flip {
            transform: rotate(180deg);
          }
        }
      }
    }
    .bk-button {
      border-radius: 6px;
      font-size: 12px;
      font-family: "PingFang SC";
    }
    .bk-button.bk-primary.is-disabled,
    .bk-button.bk-primary[disabled] {
      background-color: var(--text-disabled);
      border-color: var(--border-form);
    }
  }
  .category-cell {
    .category-chip {
      position: relative;
      display: inline-flex;
      align-items: center;
      gap: 4px;
      text-wrap: nowrap;
      padding: 6px 24px 6px 4px;
      border-radius: 4px;
      cursor: pointer;
      transition: background-color 0.15s ease;

      &:hover {
        background: var(--border-strong);
      }
      &.is-active {
        background: var(--bg-container);
        box-shadow: inset 0 0 0 1px var(--brand-2);
      }

      &.is-plain {
        cursor: default;

        &:hover {
          background: transparent;
        }
      }
    }
  }

  .edit-category-select {
    position: relative;
  }

  .row-more-icon {
    font-size: 16px;
    color: var(--brand-2);
    cursor: pointer;
  }

  ::v-deep .recommend-table {
    th:first-child .cell,
    td:first-child .cell {
      padding: 0 12px;
      overflow: visible;
      text-overflow: clip;
      white-space: nowrap;
    }
  }

}

.plugin-edit-content {
    display: flex;
    flex-direction: column;
    gap: 20px;

    .plugin-info {
      display: flex;
      flex-direction: column;
      gap: 12px;
      padding: 16px;
      background: var(--bg-page);
      border-radius: 6px;

      .info-main {
        display: flex;
        align-items: flex-start;
        gap: 12px;

        .plugin-logo {
          display: flex;
          align-items: center;
          justify-content: center;
          width: 40px;
          height: 40px;
          flex-shrink: 0;
          border-radius: 8px;
          background: linear-gradient(135deg, var(--brand-2) 0%, #3269fe 100%);
          box-shadow: 0 10px 7.5px rgba(21, 75, 252, 0.2);
          color: var(--text-reverse);
          font-size: 20px;
          font-weight: 600;
          line-height: 28px;
        }

        .info-basic {
          flex: 1;
          min-width: 0;

          .info-name-row {
            display: flex;
            align-items: center;
            gap: 8px;

            .info-name {
              font-size: 16px;
              font-weight: 500;
              line-height: 24px;
              color: var(--text-strong);
              white-space: nowrap;
            }
          }

          .info-desc {
            margin-top: 2px;
            font-size: 12px;
            line-height: 20px;
            color: var(--text-caption);
            word-break: break-all;
            max-width: 500px;
          }
        }
      }

      .info-meta {
        display: flex;
        flex-direction: column;
        gap: 4px;

        .meta-item {
          display: flex;
          align-items: center;
          min-width: 0;
          font-size: 12px;
          line-height: 20px;

          .meta-label {
            flex-shrink: 0;
            color: var(--text-caption);
          }

          .meta-value {
            flex: 1;
            min-width: 0;
            color: var(--text-body);
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;

            &.is-code {
              font-family: Menlo, Consolas, monospace;
            }
          }
        }
      }

      .status-badge {
        display: inline-flex;
        align-items: center;
        height: 16px;
        padding: 0 6px;
        font-size: 10px;
        line-height: 16px;
        flex-shrink: 0;

        &.is-enable {
          color: var(--success-1);
          background: var(--success-6);
          border-radius: 8px;
        }

        &.is-pending_review {
          background: var(--warn-7);
          color: var(--warn-2);
          border-radius: 8px;
        }

        &.is-expired,
        &.is-not_enable,
        &.is-disabled {
          color: var(--text-reverse);
          background-color: var(--warn-2);
          border-radius: 4px;
        }

        .bk-icon {
          margin-top: 0;
          line-height: 1;
          display: inline-flex;
          align-items: center;
        }
      }
      .recommend-tag {
        display: inline-flex;
        align-items: center;
        height: 16px;
        padding: 0 6px;
        border-radius: 8px;
        font-size: 10px;
        line-height: 16px;
        flex-shrink: 0;
        color: #a04eed;
        background: #f3e8ff;
      }
    }

    .edit-form-area {
      display: flex;
      flex-direction: column;
      gap: 24px;
    }

    .edit-form-item {
      display: flex;
      flex-direction: column;
      gap: 6px;

      .edit-form-label {
        display: flex;
        gap: 2px;
        font-size: 12px;
        line-height: 20px;
        color: var(--text-body);

        .required {
          color: var(--danger-2);
        }

        .label-divider {
          align-self: center;
          width: 1px;
          height: 12px;
          margin: 0 6px;
          background: #d9d9d9;
        }

        .label-tips {
          color: var(--text-caption);
        }
      }
    }
  }
</style>

<style lang="scss">
.category-header-popover {
    .tips-title {
        margin: 0 0 8px;
        font-size: 14px;
        font-weight: 700;
        line-height: 22px;
        color: var(--text-strong);
    }

    .tips-list {
        margin: 0;
        padding-left: 18px;
        list-style: disc;
    }

    .tips-item {
        list-style: disc;
        font-size: 12px;
        line-height: 20px;
        color: var(--text-strong);

        &::marker {
            color: var(--text-strong);
        }

        .tips-item-inner {
            display: inline-flex;
            align-items: center;
            gap: 4px;
        }
    }

    .tips-icon {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
        width: 16px;
        height: 16px;
        border-radius: 4px;
        background: var(--bg-stripe);
        font-size: 14px;
        color: var(--text-body);
    }
}
</style>

<style lang="scss">
.clean-popconfirm {
    &.bk-popconfirm-content,
    .bk-popconfirm-content {
        padding: 16px;
    }
    .popconfirm-operate {
        margin-top: 16px;
        margin-bottom: 0px;
        button {
            border-radius: 6px !important;
        }
        button.primary {
            background: var(--danger-2) !important;
        }
    }
}

.clean-pop-main {
    display: flex;
    align-items: flex-start;
    gap: 12px;
}

.clean-pop-icon {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    width: 36px;
    height: 36px;
    border-radius: 6px;
    background: var(--danger-7);

    .bk-icon {
        font-size: 19px !important;
        color: var(--danger-2);
    }

    &.is-info {
        background: var(--brand-7);

        .bk-icon {
            color: var(--brand-2);
        }
    }

    &.is-warn {
        background: var(--warn-7);

        .bk-icon {
            color: var(--warn-2);
        }
    }
}

.review-popconfirm {
    &.bk-popconfirm-content,
    .bk-popconfirm-content {
        padding: 16px;
    }
    .popconfirm-operate {
        margin-top: 16px;
        button {
            border-radius: 6px !important;
        }
    }
}

.tippy-popper.review-popconfirm .tippy-tooltip {
    overflow: hidden;
    border-radius: 8px;
    background: var(--bg-container) !important;
    border: 1px solid var(--border-weak) !important;
    box-shadow: 0 2px 4px 0 rgba(25, 25, 41, 0.12);

    .tippy-arrow,
    .tippy-arrow::before,
    .tippy-arrow::after {
        display: none !important;
    }
}


.tippy-popper.review-pass-popconfirm {
    .tippy-tooltip {
        padding: 0 !important;
        overflow: hidden;
        border-radius: 8px;
        background: var(--bg-container) !important;
        border: 1px solid var(--border-weak) !important;
        box-shadow: 0 2px 4px 0 rgba(25, 25, 41, 0.12);
        color: var(--text-body);

        .tippy-arrow,
        .tippy-arrow::before,
        .tippy-arrow::after {
            display: none !important;
        }
    }

    .bk-popconfirm-content {
        padding: 12px 16px 0;
        background: var(--bg-container);
    }

    .popconfirm-operate {
        overflow: hidden;
        margin: 16px -16px 0;
        padding: 8px 16px;
        margin-bottom: 0 !important;
        border-top: 1px solid var(--border-weak);
        background: var(--bg-weak);
        button {
            height: 26px !important;
            min-width: auto;
            padding: 3px 12px !important;
            border-radius: var(--radius-6) !important;
            font-size: 12px;
            line-height: 20px;
        }
        button.primary {
            background: var(--brand-2) !important;
            border-color: var(--brand-2) !important;
        }
    }
}

.tippy-tooltip.pass-category-popover,
.pass-category-popover .tippy-tooltip {
    padding: 0 !important;
    overflow: hidden;
    border-radius: var(--radius-6);
    border: 1px solid var(--border-strong);
    background: var(--bg-container);
    box-shadow: 0 2px 8px 0 rgba(25, 25, 41, 0.06);
}

.review-pass-pop {
    .pass-category-select {
        position: relative;
        display: flex;
        align-items: center;
        justify-content: space-between;
        height: 32px;
        padding: 6px 8px;
        border: 1px solid var(--border-form);
        border-radius: var(--radius-6);
        background: var(--bg-container);
        font-size: 12px;
        line-height: 20px;
        color: var(--text-body);
        cursor: pointer;
        transition: border-color 0.15s ease;

        .bk-icon {
            font-size: 12px;
            color: var(--text-caption);
        }

        &:hover {
            border-color: var(--brand-2);
        }

        &.is-active {
            border-color: var(--brand-2);

            .bk-icon {
                color: var(--brand-2);
            }
        }
    }

    .pop-title {
        margin: 0 0 12px;
        font-size: 14px;
        font-weight: 500;
        line-height: 22px;
        color: var(--text-strong);
        font-family: "PingFang SC";
    }

    .pop-label {
        display: flex;
        align-items: center;
        margin-bottom: 6px;
        font-size: 12px;
        line-height: 20px;
        color: var(--text-body);

        .required {
            margin: 0 2px;
            color: var(--danger-2);
        }

        .ai-recommend-link {
            display: inline-flex;
            align-items: center;
            gap: 2px;
            margin-left: auto;

            .commonicon-icon {
                font-size: 14px;
            }
        }
    }
    .bk-tooltip {
      width: 100%;
    }
}

.review-category-header {
    display: flex;
    align-items: center;
    gap: 4px;
}
.ai-recommend-link {
    font-size: 12px;
    line-height: 20px;
    color: #4466f3;
    background-image: linear-gradient(112deg, #4466f3 13%, #d187ea 83%);
    background-clip: text;
    -webkit-background-clip: text;
    cursor: pointer;
    user-select: none;

    &:hover {
        opacity: .8;
    }
}

.clean-pop-texts {
    flex: 1;
    min-width: 0;
    word-break: break-word;

    .clean-pop-title {
        margin: 0;
        font-size: 16px;
        font-weight: 500;
        line-height: 24px;
        color: var(--text-strong);
        font-family: "PingFang SC";
    }

    .clean-pop-name,
    .clean-pop-desc {
        margin: 8px 0 0;
        font-size: 12px;
        line-height: 20px;
        color: var(--text-body);
    }

    .clean-pop-name span {
        color: var(--text-strong);
    }
}
</style>

<style lang="scss">
.disabled-confirm-dialog {
    .bk-dialog-header {
        padding: 0 24px;
    }
    .bk-dialog-content {
      border-radius: 6px;
      overflow: hidden;
    }
    .bk-dialog-body {
        padding: 20px 24px 24px;
        .bk-textarea-wrapper {
          border-radius: 6px;
          overflow: hidden;
          border-color: var(--border-form);
        }
    }
    .disabled-alert {
      border-radius: 6px !important;
      .bk-icon {
        font-size: 14px !important;
      }
      ul {
        li {
          list-style: disc !important;
        }
      }
    }

    .bk-dialog-footer {
        height: 48px;
        padding: 8px 24px;
        background: var(--bg-weak);
        border-top: 1px solid var(--border-weak);
        .bk-button {
          border-radius: 6px;
        }
        .bk-button + .bk-button {
            margin-left: 8px;
        }
    }
    .bk-select{
      border-radius: 6px;
      border: 1px solid var(--border-form);
      background: var(--bg-container);
    }
    .bk-select.is-focus {
      border-color: var(--brand-2);
    }
}

.disabled-dialog-body {
    display: flex;
    flex-direction: column;
    gap: 16px;

    .disabled-alert {
        display: flex;
        align-items: flex-start;
        gap: 8px;
        padding: 6px 8px;
        background: var(--warn-7);
        border: 1px solid var(--warn-4);
        border-radius: 2px;
        font-size: 12px;
        line-height: 20px;
        color: var(--text-body);

        .bk-icon {
            margin-top: 2px;
            font-size: 16px;
            color: var(--warn-2);
        }

        .alert-title {
            margin-bottom: 2px;
        }

        ul {
            list-style: disc;
            padding-left: 18px;
        }

        b {
            font-weight: 700;
        }
    }

    .form-item {
        display: flex;
        flex-direction: column;
        gap: 6px;
        .bk-textarea-wrapper,
        textarea,
        .bk-textarea,
        .bk-cascade-name,
        .bk-cascade-input {
            border-radius: 6px;
        }
        .bk-textarea-wrapper {
            overflow: hidden;
            border-color: var(--border-form);
        }

        .form-label {
            font-size: 12px;
            line-height: 20px;
            color: var(--text-body);
        }
    }
    .replace-cascade {
        width: 100%;
        border-radius: 6px;
    }

    .dialog-tips {
        font-size: 12px;
        line-height: 20px;
        color: var(--text-caption);
    }
}

.disabled-cascade-popover {
    .bk-option-name {
        display: inline-flex;
        align-items: center;
        max-width: 100%;
    }

    .cascade-cate-icon {
        flex-shrink: 0;
        margin-right: 8px;
        font-size: 16px;
        color: var(--text-caption);
    }

    .cascade-cate-name {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }

    .bk-cascade-panel-ul > li {
        position: relative;
    }

    .cascade-cate-divider {
        position: absolute;
        top: 0;
        left: 12px;
        right: 12px;
        height: 1px;
        background: var(--border-strong);
    }
}
</style>

<style lang="scss">

.bk-options-wrapper .category-top-option {
  color: var(--text-strong);
  font-family: "PingFang SC";
}

.bk-options-wrapper .category-sub-option {
  position: relative;
  display: inline-block;
  margin-left: 6px;
  padding-left: 14px;
  color: var(--text-body);

  &::before {
    content: '';
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    width: 1px;
    background: var(--border-strong);
  }
}

.bk-options-wrapper .category-ai-option,
.bk-options-wrapper .category-uncat-option {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.bk-options-wrapper .category-ai-option {
  .ai-icon {
    flex-shrink: 0;
    width: 16px;
    height: 16px;
  }

  .ai-name {
    background: linear-gradient(98deg, #4667F3 3.74%, #D287EA 96.48%);
    background-clip: text;
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }
}

.bk-options-wrapper .category-uncat-option .bk-icon {
  font-size: 14px;
}
.bk-options-wrapper li.category-option-divider {
  position: relative;
  &::after {
    content: '';
    position: absolute;
    bottom: 0;
    left: 16px;
    right: 16px;
    height: 1px;
    background: var(--border-strong);
  }
}
</style>

<style lang="scss">
.plugin-edit-dialog {
  .bk-dialog-header {
    .bk-dialog-title {
      font-size: 20px;
      line-height: 28px;
      color: var(--text-strong);
    }
  }

  .bk-dialog-body {
    padding: 0 24px 24px 24px;
  }
  .bk-dialog-content {
    border-radius: 6px;
    overflow: hidden;
  }

  .bk-dialog-footer {
    height: 48px;
    padding: 8px 24px;
    background: var(--bg-weak);
    border-top: 1px solid var(--border-weak);

    .bk-button {
      height: 32px;
      border-radius: 6px;
    }
  }
  .bk-select{
    border-radius: 6px;
    border: 1px solid var(--border-form);
    background: var(--bg-container);

    .bk-select-name {
      color: var(--text-body);
    }
  }
  .bk-select.is-focus {
    border-color: var(--brand-2);
  }
  .disabled-config-form {
    .bk-textarea-wrapper {
      border-radius: 6px;
      overflow: hidden;
      border-color: var(--border-form);
    }

    .replace-cascade {
      width: 100%;
      border-radius: 6px;
    }

    .dialog-tips {
      margin: 0;
      font-size: 12px;
      line-height: 20px;
      color: var(--text-caption);
    }
  }
}
</style>

<style lang="scss">
.category-select-popover {
  .tippy-tooltip {
    padding: 0;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-6);
    box-shadow: 0 2px 8px 0 rgba(25, 25, 41, 0.06);
    background-color: var(--bg-container) !important;
  }
}
</style>
