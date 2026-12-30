<template>
  <div
    class="navigation-menu"
    :class="{ 'is-expand': isExpand }">
    <menu-select
      v-if="isSpaceManager"
      :is-expand="isExpand" />
    <bk-navigation-menu
      ref="menu"
      :key="randomKey"
      :default-active="currentNav"
      :toggle-active="true"
      item-default-icon-color="#a1aec7"
      item-default-color="#a1aec7"
      item-hover-bg-color="#31394f"
      item-hover-color="#fff"
      item-hover-icon-color="#fff"
      item-active-bg-color="#3974ff"
      item-active-icon-color="#fff"
      item-active-color="#fff">
      <bk-navigation-menu-item
        v-for="item in routerList"
        :id="item.id"
        :key="item.name"
        :icon="item.icon"
        :disabled="item.disabled"
        @click="handleNavClick">
        <span>{{ item.name }}</span>
      </bk-navigation-menu-item>
    </bk-navigation-menu>
  </div>
</template>

<script>
  import { mapState } from 'vuex';
  import MenuSelect from './MenuSelect.vue';
  import bus from '@/utils/bus.js';
  import { SPACE_LIST, ROUTE_LIST_MAP } from '@/constants/route.js';


  export default {
    name: 'NavigationMenu',
    components: {
      MenuSelect,
    },
    props: {
      isExpand: {
        type: Boolean,
        default: false,
      },
    },
    data() {
      return {
        currentNav: '',
        routerList: [],
        randomKey: null,
        menuRouteName: '',
      };
    },
    computed: {
      ...mapState({
        spaceId: state => state.spaceId,
      }),
      isSpaceManager() {
        return !['systemAdmin', 'pluginAdmin'].includes(this.$route.name);
      },
    },
    watch: {
      $route: {
        handler(val) {
          const { meta, name } = val;
          const isAdminRouter = meta.admin && ROUTE_LIST_MAP[name];
          this.menuRouteName = isAdminRouter ? name : 'spaceAdmin';
          const list = isAdminRouter ? ROUTE_LIST_MAP[name] : SPACE_LIST;
          this.routerList = [...list];
          this.setNavigationTitle(val);
        },
        immediate: true,
      },
    },
    created() {
      bus.$on('cancelRoute', () => {
        const { name } = this.$route;
        if (name !== this.currentNav) {
            this.setNavigationTitle(this.$route);
            this.randomKey = new Date().getTime();
        }
      });
    },
    methods: {
      setNavigationTitle(route) {
        if (route.meta.admin) {
          const fallbackTab = route.name === 'categoryManage' ? 'pluginManage' : this.routerList[0].id;
          this.currentNav = route.query.activeTab || fallbackTab;
          return;
        }
        this.routerList.some((item) => {
          if (item.subRoutes?.includes(route.name)) {
            this.currentNav = item.id;
            return true;
          }
          return false;
        });
      },
      handleNavClick(id = this.currentNav) {
        this.$router.push({
          name: this.menuRouteName,
          query: {
            space_id: this.isSpaceManager ? this.spaceId : undefined,
            activeTab: id,
          },
        });
      },
    },
  };
</script>

<style lang="scss" scoped>
  .navigation-menu {
    width: 100%;
    background: #242b3b !important;

    ::v-deep .navigation-menu {
      width: 100%;
      box-sizing: border-box;
      align-items: stretch;
      padding: 8px 16px 0;
    }

    ::v-deep .navigation-menu-item {
      box-sizing: border-box;
      flex: 0 0 36px;
      height: 36px;
      min-width: 0;
      width: 100%;
      margin: 0 0 8px;
      padding: 7px 10px;
      border-radius: 6px;
      font-size: 14px;
      line-height: 22px;

      .navigation-menu-item-icon.bk-icon {
        min-width: 16px;
        margin-right: 12px;
        font-size: 16px;
        text-align: center;
      }

      .navigation-menu-item-name {
        color: inherit;
        padding-right: 0;
      }
    }
  }
</style>
