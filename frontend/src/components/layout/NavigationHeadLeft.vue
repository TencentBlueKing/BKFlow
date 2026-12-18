<template>
  <div class="navigation-head-left">
    <ul class="header-nav">
      <template v-for="nav in headerList">
        <li
          v-if="nav.show"
          :key="nav.id"
          class="header-nav-item"
          :class="{ 'item-active': nav.id === navActive }"
          @click="onHandleNavClick(nav)">
          {{ nav.name }}
        </li>
      </template>
    </ul>
  </div>
</template>

<script>
  import { mapState } from 'vuex';
  import { routeNameMap } from '@/constants/route.js';

  export default {
    name: 'NavigationHeadLeft',
    data() {
      return {
        navActive: '',
      };
    },
    computed: {
      ...mapState({
        isAdmin: state => state.isAdmin,
        isSpaceSuperuser: state => state.isSpaceSuperuser,
        isBkPluginManager: state => state.isBkPluginManager,
      }),
      headerList() {
        return [
          {
            name: this.$t('空间管理'),
            id: 'space-manager',
            show: this.isSpaceSuperuser || this.isAdmin,
          },
          {
            name: this.$t('系统管理'),
            id: 'system-manager',
            show: this.isAdmin,
          },
          {
            name: this.$t('我的插件'),
            id: 'plugin-manager',
            show: this.isBkPluginManager,
          },
        ];
      },
    },
    watch: {
      '$route.name': {
        handler(val) {
          if (!val || val === 'home') {
            this.navActive = '';
            return;
          }
          this.navActive = routeNameMap[val] || 'space-manager';
        },
        deep: true,
        immediate: true,
      },
    },
    methods: {
      onHandleNavClick(nav) {
        const { meta } = this.$route;
        if (this.navActive === nav.id && meta.admin) return;

        const routeInfo = Object.entries(routeNameMap).find(routeInfo => routeInfo[1] === nav.id);
        this.$router.push({ name: routeInfo[0] });
      },
    },
  };
</script>

<style lang="scss" scoped>
  .navigation-head-left {
    height: 100%;
    .header-nav {
      display: flex;
      align-items: stretch;
      height: 52px;
    }
    .header-nav-item {
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
      box-sizing: border-box;
      height: 52px;
      min-width: 88px;
      padding: 8px 16px;
      margin-right: 0;
      font-size: 14px;
      line-height: 22px;
      color: #96a2b9;
      &:hover {
        cursor: pointer;
        color: #d3d9e4;
      }
      &.item-active {
        color: var(--text-reverse);
        &::after {
          content: '';
          position: absolute;
          left: 16px;
          right: 16px;
          bottom: 4px;
          height: 4px;
          background: var(--brand-2);
          border-radius: 999px;
        }
      }
    }
  }
</style>
