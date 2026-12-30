<template>
  <!-- 选择空间 -->
  <div class="menu-select">
    <bk-select
      ref="spaceSelector"
      class="space-select"
      :value="spaceId"
      :placeholder="$t('请选择空间')"
      searchable
      :clearable="false"
      ext-popover-cls="space-select-dropdown"
      enable-scroll-load
      :scroll-loading="bottomLoadingOptions"
      :popover-options="spaceSelectPopoverOptions"
      :remote-method="onRemoteSearch"
      @selected="handleSpaceSelected"
      @scroll-end="handleScrollToBottom">
      <div
        slot="trigger"
        class="select-trigger">
        <span
          v-if="spaceName"
          class="menu-title">
          {{ spaceName[0].toLocaleUpperCase() }}
        </span>
        <span
          v-if="spaceName"
          v-bk-overflow-tips="{
            content: `${spaceName} (${spaceId})`,
            theme: 'light'
          }"
          class="space-label">
          <span class="space-name">{{ spaceName }}</span>
          <span class="space-id">({{ spaceId }})</span>
        </span>
        <i class="bk-icon icon-angle-down space-select-angle" />
      </div>
      <bk-option
        v-for="option in spaceList"
        :id="option.id"
        :key="option.id"
        :name="`${option.name} (${option.id})`">
        <div
          class="space-option"
          :title="`${option.name} (${option.id})`">
          <span class="space-option-name">{{ option.name }}</span>
          <span class="space-option-id">({{ option.id }})</span>
        </div>
      </bk-option>
      <div
        slot="extension"
        style="text-align: center;"
        @click="isVisible = true">
        <i class="bk-icon icon-plus-circle" />
        {{ $t('新建空间') }}
      </div>
    </bk-select>
    <!--新建空间弹框-->
    <SpaceDialog
      :is-show="isVisible"
      @close="isVisible = false" />
  </div>
</template>

<script>
  import { mapActions, mapMutations, mapState } from 'vuex';
  import tools from '@/utils/tools.js';
  import bus from '@/utils/bus.js';
  import SpaceDialog from '@/views/admin/common/SpaceDialog.vue';
  export default {
    name: 'MenuSelect',
    components: {
      SpaceDialog,
    },
    props: {
      isExpand: {
        type: Boolean,
        default: true,
      },
    },
    data() {
      return {
        spaceList: [],
        bottomLoadingOptions: {
          size: 'mini',
          isLoading: false,
        },
        pagination: {
          current: 1,
          count: 0,
          limit: 20,
        },
        totalPage: 1,
        spaceName: '',
        searchValue: '',
        isVisible: false,
      };
    },
    computed: {
      ...mapState({
        spaceId: state => state.spaceId,
        isAdmin: state => state.isAdmin,
        isSpaceSuperuser: state => state.isSpaceSuperuser,
      }),
      spaceSelectPopoverOptions() {
        return {
          appendTo: () => document.body,
          theme: 'light bk-select-dropdown space-select-popper',
        };
      },
    },
    watch: {
      isExpand(val) {
        if (!val) {
          this.$refs.spaceSelector?.close();
        }
      },
      spaceId: {
        handler(val) {
          if (!this.spaceList.length || !val) return;
          this.updateSpaceInfo();
        },
        immediate: true,
      },
      spaceList: {
        handler(val) {
          if (!val || !this.spaceId) return;
          this.updateSpaceInfo();
        },
        immediate: true,
      },
    },
    async created() {
      this.onRemoteSearch = tools.debounce((val) => {
        this.searchValue = val;
        this.pagination.current = 1;
        this.getSpaceList();
      }, 500);

      bus.$on('updateSpaceList', async () => {
        this.pagination.current = 1;
        this.pagination.count = 0;
        this.spaceList = [];
        await this.getSpaceList();
        // 创建成功后切换到最新的空间下并且更新权限信息
        this.loadCurSpacePermission(this.spaceList[0].id);
        this.handleSpaceSelected(this.spaceList[0].id);
      });
      await this.getSpaceList();
      // 如果没有空间列表则打开空间申请弹框
      this.isVisible = !this.spaceList.length && (this.isAdmin || this.isSpaceSuperuser);
    },
    methods: {
      ...mapActions([
        'loadSpaceList',
        'getSpaceDetail',
        'getCurrentSpacePermission',
      ]),
      ...mapMutations([
        'setSpaceId',
        'setSpaceList',
        'setAdmin',
        'setCurSpaceSuperuser',
        'setSpaceSuperuser',
      ]),
      async loadCurSpacePermission(spaceId) {
        try {
          const resp = await this.getCurrentSpacePermission({ space_id: spaceId });
          const { is_admin: isAdmin, is_space_superuser: isCurSpaceSuperuser } = resp.data || {};
          this.setAdmin(isAdmin);
          this.setCurSpaceSuperuser(isCurSpaceSuperuser);
          this.setSpaceSuperuser(isCurSpaceSuperuser);
        } catch (error) {
          console.warn(error);
        }
      },
      async getSpaceList() {
        try {
          const { limit, current } = this.pagination;
          const resp = await this.loadSpaceList({
            limit,
            offset: (current - 1) * limit,
            id_or_name: this.searchValue || undefined,
          });
          // 如果是第一页则直接赋值
          if (current === 1) {
            this.spaceList = resp.data.results;
          } else {
            this.spaceList.push(...resp.data.results);
          }
          // 默认获取第一个
          if (!this.spaceId) {
            this.setSpaceId(this.spaceList[0]?.id);
          }
          // 计算总页数
          this.pagination.count = resp.data.count;
          const totalPage = Math.ceil(this.pagination.count / this.pagination.limit);
          if (!totalPage) {
            this.totalPage = 1;
          } else {
            this.totalPage = totalPage;
          }
          // 将spaceList存到vuex（搜索时不存）
          if (!this.searchValue) {
            this.setSpaceList(this.spaceList);
          }
        } catch (error) {
          console.warn(error);
        }
      },
      async updateSpaceInfo() {
        try {
          let spaceInfo = this.spaceList.find(item => item.id === this.spaceId);
          if (!spaceInfo) {
            const resp = await this.getSpaceDetail({ id: this.spaceId });
            spaceInfo = resp.data;
          }
          this.spaceName = spaceInfo.name;
        } catch (error) {
          console.warn(error);
        }
      },
      handleSpaceSelected(val) {
        this.setSpaceId(val);
        const redirectMap = {
          '/template': {
            name: 'spaceAdmin',
            query: { activeTab: 'template' },
          },
          '/taskflow': {
            name: 'spaceAdmin',
            query: { activeTab: this.$route.query.type === 'mock' ? 'mockTask' : 'task' },
          },
          '/decision': {
            name: 'spaceAdmin',
            query: { activeTab: 'decisionTable' },
          },
          '/admin_decision': {
            name: 'spaceAdmin',
            query: { activeTab: 'decisionTable' },
          },
          '/enginePanel': {
            name: 'spaceAdmin',
            query: { activeTab: this.$route.query.type || 'task' },
          },
        };
        const key = Object.keys(redirectMap).find(key => this.$route.path.indexOf(key) === 0);
        const name = key ? redirectMap[key].name : this.$route.name;
        const query = key ? redirectMap[key].query : this.$route.query;
        this.$router.push({
          name,
          query: {
            ...query,
            space_id: val,
          },
        });
      },
      async handleScrollToBottom() {
        try {
          if (this.pagination.current === this.totalPage) {
            return;
          }
          this.bottomLoadingOptions.isLoading = true;
          this.pagination.current += 1;
          await this.getSpaceList();
        } catch (error) {
          console.warn(error);
        } finally {
          this.bottomLoadingOptions.isLoading = false;
        }
      },
    },
  };
</script>

<style lang="scss" scoped>
  .menu-select {
    position: relative;
    box-sizing: border-box;
    display: flex;
    align-items: center;
    width: 100%;
    height: 52px;
    margin: 0;
    padding: 0 16px;
    box-shadow: 0 1px 0 0 rgba(255, 255, 255, 0.1);
    .space-select {
      width: 100%;
      height: 34px;
      line-height: 34px;
      border: none;
      border-radius: 6px;
      color: #f2f6fc;
      background: #31394f;
      transition: background-color 0.15s ease;
      &:hover,
      &.is-focus {
        background: #3a4458;
      }
      &.is-focus ::v-deep .space-select-angle {
        transform: rotate(-180deg);
      }
      ::v-deep .select-trigger {
        display: flex;
        align-items: center;
        height: 34px;
        padding: 0 4px 0 8px;
        .menu-title {
          flex-shrink: 0;
          width: 20px;
          height: 20px;
          text-align: center;
          line-height: 20px;
          margin-right: 6px;
          font-size: 12px;
          font-weight: 500;
          color: #fff;
          background: linear-gradient(135deg, #3967ff 0%, #5151fc 100%);
          box-shadow: 0 2px 3px 0 rgba(21, 75, 252, 0.4);
          border-radius: 4px;
          overflow: hidden;
        }
        .space-label {
          flex: 1;
          display: flex;
          align-items: center;
          min-width: 0;
          font-size: 13px;
          font-weight: 500;
          line-height: 22px;
        }
        .space-name {
          overflow: hidden;
          white-space: nowrap;
          text-overflow: ellipsis;
          color: #f2f6fc;
        }
        .space-id {
          flex-shrink: 0;
          margin-left: 4px;
          color: var(--text-caption);
        }
        .space-select-angle {
          flex-shrink: 0;
          margin-left: auto;
          font-size: 20px;
          color: #8f9fbd;
          transition: transform 0.3s cubic-bezier(0.4, 0, 0.2, 1);
        }
      }
      ::v-deep .tippy-popper {
        max-width: none !important;
        .tippy-tooltip {
          background: #242b3b;
          border: none;
          border-radius: 6px;
          box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55), 0 2px 8px rgba(0, 0, 0, 0.4);
          overflow: hidden;
        }
        .tippy-content {
          padding: 0 !important;
        }
      }
      ::v-deep .bk-select-dropdown-content {
        background: #242b3b;
        border: 1px solid rgba(255, 255, 255, 0.1);
        border-radius: 6px;
        color: #f2f6fc;
      }
      ::v-deep .bk-select-search-input {
        background: #242b3b;
        color: #f2f6fc;
        border-bottom-color: rgba(255, 255, 255, 0.1);
        &::-webkit-input-placeholder {
          color: #8f9fbd;
        }
      }
      ::v-deep .bk-select-search-wrapper .left-icon {
        color: #8f9fbd;
      }
      ::v-deep .bk-options {
        &::-webkit-scrollbar-thumb {
          background-color: rgba(255, 255, 255, 0.16);
        }
        .bk-option {
          color: #f2f6fc;
          &:hover,
          &.is-highlight {
            color: #fff;
            background-color: #31394f;
          }
          &.is-selected {
            color: #fff;
            background-color: #3974ff;
          }
          &.is-selected:hover {
            color: #fff;
            background-color: #3974ff;
          }
        }
        &.bk-options-single .bk-option {
          &:hover,
          &.is-highlight {
            background-color: #31394f;
          }
          &.is-selected {
            background-color: #3974ff;
          }
        }
        .bk-option-name {
          color: inherit;
        }
      }
      .space-id,
      .space-option-id {
        color: var(--text-caption);
      }
      ::v-deep .bk-select-empty {
        color: #8f9fbd;
      }
      ::v-deep .bk-select-extension {
        background: #31394f;
        border-top: 1px solid rgba(255, 255, 255, 0.1);
        color: #a1aec7;
        &:hover {
          background-color: #3a4458;
          color: #f2f6fc;
        }
      }
    }
  }
</style>

<style lang="scss">
  /* 空间选择下拉：跟随左侧导航深色，覆盖 bk-select light-theme */
  .menu-select {
    .tippy-popper {
      max-width: none !important;
    }
    .tippy-tooltip.light-theme,
    .tippy-tooltip.bk-select-dropdown-theme {
      color: #f2f6fc;
      background-color: #242b3b !important;
      border: none;
      border-radius: 6px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55), 0 2px 8px rgba(0, 0, 0, 0.4) !important;
      overflow: hidden;
    }
  }
  .tippy-tooltip.space-select-popper-theme {
    color: #f2f6fc;
    background-color: #242b3b !important;
    border: none;
    border-radius: 6px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55), 0 2px 8px rgba(0, 0, 0, 0.4) !important;
    overflow: hidden;
  }
  .space-select-dropdown.bk-select-dropdown-content {
    background: #242b3b;
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 6px;
    color: #f2f6fc;
    .bk-select-search-wrapper .left-icon {
      color: #8f9fbd;
    }
    .bk-select-search-input {
      background: #242b3b;
      color: #f2f6fc;
      border-bottom-color: rgba(255, 255, 255, 0.1);
      &::-webkit-input-placeholder {
        color: #8f9fbd;
      }
    }
    .bk-options {
      &::-webkit-scrollbar-thumb {
        background-color: rgba(255, 255, 255, 0.16);
      }
      .bk-option {
        color: #f2f6fc;
        &:hover,
        &.is-highlight {
          color: #fff;
          background-color: #31394f;
        }
        &.is-selected {
          color: #fff;
          background-color: #3974ff;
        }
        &.is-selected:hover,
        &.is-selected.is-highlight {
          color: #fff;
          background-color: #3974ff;
        }
        .bk-option-name {
          color: inherit;
        }
        .bk-option-icon {
          color: #fff;
        }
        .space-option {
          display: flex;
          align-items: center;
          min-width: 0;
          overflow: hidden;
        }
        .space-option-name {
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .space-option-id {
          flex-shrink: 0;
          margin-left: 4px;
          color: var(--text-caption);
        }
        &.is-selected .space-option-id,
        &.is-selected:hover .space-option-id {
          color: var(--text-caption);
        }
      }
      &.bk-options-single .bk-option {
        &:hover,
        &.is-highlight {
          color: #fff;
          background-color: #31394f;
        }
        &.is-selected,
        &.is-selected:hover,
        &.is-selected.is-highlight {
          color: #fff;
          background-color: #3974ff;
        }
      }
    }
    .bk-select-empty {
      color: #8f9fbd;
    }
    .bk-select-extension {
      background: #31394f;
      border-top: 1px solid rgba(255, 255, 255, 0.1);
      color: #a1aec7;
      &:hover {
        background-color: #3a4458;
        color: #f2f6fc;
      }
    }
  }
</style>
