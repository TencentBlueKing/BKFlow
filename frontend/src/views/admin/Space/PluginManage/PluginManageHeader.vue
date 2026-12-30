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
  <div class="page-header">
    <span class="header-title">{{ $t('插件管理') }}</span>
    <div class="header-right">
      <div
        class="strategy-entry"
        @click="isStrategySliderShow = true">
        <i class="commonicon-icon common-icon-new new-icon" />
        <span class="entry-text">{{ $t('新插件策略') }}</span>
      </div>
    </div>
    <strategy-sideslider
      :visible.sync="isStrategySliderShow"
      :space-id="spaceId"
      :categories="categories"
      :saving="saving"
      @save="handleSave" />
  </div>
</template>

<script>
import { mapActions } from 'vuex';
import StrategySideslider from './StrategySideslider.vue';

export default {
  name: 'PluginManageHeader',
  components: {
    StrategySideslider,
  },
  props: {
    spaceId: {
      type: [String, Number],
      default: '',
    },
    categories: {
      type: Array,
      default: () => [],
    },
  },
  data() {
    return {
      isStrategySliderShow: false,
      saving: false,
    };
  },
  methods: {
    ...mapActions('pluginManage', [
      'savePluginStrategy',
    ]),
    openStrategy() {
      this.isStrategySliderShow = true;
    },
    async handleSave(strategyDraft) {
      if (this.saving) return;
      this.saving = true;
      try {
        const saved = await this.savePluginStrategy({
          space_id: this.spaceId,
          ...strategyDraft,
        });
        this.isStrategySliderShow = false;
        this.$emit('save', saved);
        this.$bkMessage({ message: this.$t('新插件策略保存成功'), theme: 'success' });
      } catch (e) {
        console.error(e);
      } finally {
        this.saving = false;
      }
    },
  },
};
</script>

<style lang="scss" scoped>
.page-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    height: 52px;
    padding: 0 0 0 16px;
    background: var(--bg-container);
    box-shadow: 0 1px 2px 0 rgba(25, 25, 41, 0.02);
    position: relative;
    z-index: 1;
    flex-shrink: 0;

    .header-title {
        font-size: 16px;
        line-height: 24px;
        color: var(--text-strong);
    }

    .header-right {
        display: flex;
        align-items: center;
        align-self: stretch;
        .strategy-entry {
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 1px;
            height: 100%;
            padding: 0 16px;
            border-left: 1px solid var(--border-strong);
            cursor: pointer;
            .new-icon {
                font-size: 20px;
                color: var(--text-strong);
            }

            .entry-text {
                font-size: 12px;
                line-height: 20px;
                color: var(--text-strong);
            }
        }
    }
}
</style>
