<template>
  <bk-navigation
    :class="{ 'is-nav-collapsed': !isExpand }"
    :side-title="appName"
    :default-open="true"
    :hover-width="isExpand ? 240 : 60"
    theme-color="#242b3b"
    navigation-type="top-bottom"
    :need-menu="isNeedMenu"
    @toggle="isExpand = $event">
    <div
      slot="side-icon"
      class="logo-area"
      @click="$router.push({ name: 'home' })">
      <img
        :src="platformInfo.appLogo || logo"
        height="32"
        class="logo">
    </div>
    <template slot="header">
      <navigator-head-left />
      <navigator-head-right />
    </template>
    <template slot="menu">
      <navigation-menu :is-expand="isExpand" />
    </template>
    <slot name="page-content" />
  </bk-navigation>
</template>

<script>
  import logoUrl from '../../assets/images/logo.png';
  import { mapState, mapActions, mapMutations } from 'vuex';
  import NavigatorHeadLeft from './NavigationHeadLeft.vue';
  import NavigatorHeadRight from './NavigationHeadRight.vue';
  import NavigationMenu from './NavigationMenu.vue';
  export default {
    name: 'Navigation',
    components: {
      NavigatorHeadLeft,
      NavigatorHeadRight,
      NavigationMenu,
    },
    data() {
      return {
        logo: logoUrl,
        isExpand: false,
      };
    },
    computed: {
      ...mapState({
        platformInfo: state => state.platformInfo,
        isAdmin: state => state.isAdmin,
        spaceId: state => state.spaceId,
        isCurSpaceSuperuser: state => state.isCurSpaceSuperuser,
      }),
      isNeedMenu() {
        const { name, meta } = this.$route;
        let isShow = meta.admin || this.isAdmin || this.isCurSpaceSuperuser;
        isShow = isShow && name && name !== 'home';
        return isShow;
      },
      appName() {
        const { i18n, name } = this.platformInfo;
        return i18n.name || name;
      },
    },
    watch: {
      spaceId: {
        handler(val) {
          if (val) {
            this.loadCurSpacePermission();
          }
        },
        immediate: true,
      },
    },
    methods: {
      ...mapActions([
        'getCurrentSpacePermission',
      ]),
      ...mapMutations([
        'setAdmin',
        'setCurSpaceSuperuser',
        'setSpaceSuperuser',
      ]),
      async loadCurSpacePermission() {
        try {
          const resp = await this.getCurrentSpacePermission({ space_id: this.spaceId });
          const { is_admin: isAdmin, is_space_superuser: isCurSpaceSuperuser } = resp.data || {};
          this.setAdmin(isAdmin);
          this.setCurSpaceSuperuser(isCurSpaceSuperuser);
          this.setSpaceSuperuser(isCurSpaceSuperuser);
        } catch (error) {
          console.warn(error);
        }
      },
    },
  };
</script>

<style lang="scss" scoped>
  .bk-navigation {
    min-width: 1366px;
    .logo-area {
      cursor: pointer;
    }
    ::v-deep .header-right {
      justify-content: space-between;
    }
    ::v-deep .navigation-container {
      max-width: 100% !important;
    }
    ::v-deep .container-content {
      position: relative;
      padding: 0 !important;
    }

    ::v-deep .nav-slider {
      background: #242b3b !important;
      border-right: none !important;
      .nav-slider-list {
        height: 100% !important;
        padding: 0;
      }
      .nav-slider-footer {
        flex: 0 0 52px;
        padding-left: 20px;
        .footer-icon {
          width: 28px;
          height: 28px;
          border-radius: 50%;
          color: #8f9fbd;
          transition: background-color .15s ease;
          &:hover {
            background: rgba(255, 255, 255, 0.08) !important;
            color: #c4cddd;
          }
        }
      }

    }
    &.is-nav-collapsed {
      ::v-deep .nav-slider {
        overflow: hidden;

        .nav-slider-footer {
          padding-left: 0;
          justify-content: center;
        }

        .navigation-menu .navigation-menu {
          padding: 8px 0 0;
        }

        .navigation-menu-item {
          width: 36px;
          min-width: 36px;
          margin-left: auto;
          margin-right: auto;
          padding: 10px 0;
          justify-content: center;
        }

        .navigation-menu-item-icon.bk-icon {
          margin-right: 0 !important;
        }

        .navigation-menu-item-name {
          display: none !important;
        }

        .menu-select {
          padding: 0;
          justify-content: center;
        }

        .space-select {
          width: 34px !important;
          min-width: 34px;
          background: none !important;
        }

        .select-trigger {
          padding: 0 !important;
          justify-content: center;
        }

        .space-name,
        .space-label,
        .bk-select-angle,
        .bk-icon.icon-angle-down {
          display: none !important;
        }

        .menu-title {
          margin-right: 0 !important;
        }
      }
    }
    ::v-deep .bk-navigation-header {
      overflow: visible !important;
      z-index: 999;
      background: #182132;
    }
    ::v-deep .bk-navigation-title {
      flex: 0 0 240px;
      padding: 0 0 0 16px;
      border-bottom: 0;
      .title-icon {
        flex: 0 0 32px;
        font-size: 32px;
      }
      .title-desc {
        margin-left: 12px;
        color: var(--text-reverse);
        font-size: 16px;
        font-weight: 700;
        line-height: 24px;
      }
    }
    .logo {
      display: block;
      width: 32px;
      height: 32px;
    }
  }
</style>
