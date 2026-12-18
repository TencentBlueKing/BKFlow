<template>
  <div class="navigation-head-right">
    <!-- 语言 -->
    <div
      v-bk-tooltips="{
        ...basicTipsConfig,
        extCls: 'more-language-tips',
        content: '#more-language-html'
      }"
      class="language-icon">
      <i :class="`bk-icon icon-${curLanguage}`" />
    </div>
    <div id="more-language-html">
      <div
        class="operate-item"
        :class="{ 'active': curLanguage === 'chinese' }"
        data-test-id="navHeader_list_chinese"
        @click="toggleLanguage('chinese')">
        <i class="bk-icon icon-chinese" />
        {{ '中文' }}
      </div>
      <div
        class="operate-item"
        :class="{ 'active': curLanguage === 'english' }"
        data-test-id="navHeader_list_english"
        @click="toggleLanguage('english')">
        <i class="bk-icon icon-english" />
        {{ 'English' }}
      </div>
    </div>
    <!-- 更多操作 -->
    <div
      v-bk-tooltips="{
        ...basicTipsConfig,
        extCls: 'more-operation-tips',
        content: '#more-operation-html'
      }"
      :class="['help-icon', { active: isMoreOperateActive }]">
      <i class="common-icon-help" />
    </div>
    <div id="more-operation-html">
      <div
        class="operate-item"
        @click="goToHelpDoc">
        {{ $t('产品文档') }}
      </div>
      <div
        class="operate-item"
        @click="onOpenVersion">
        {{ $t('版本日志') }}
      </div>
    </div>
    <!-- 用户信息 -->
    <div class="user-info">
      <BkLoginUserinfo
        :userinfo="userinfo"
        :action-list="actionList" />
    </div>
    <!-- 日志组件 -->
    <version-log
      ref="versionLog"
      :log-list="logList"
      :log-detail="logDetail"
      :md-mode="true"
      :loading="logListLoading || logDetailLoading"
      @active-change="handleVersionChange" />
  </div>
</template>
<script>
  import { updatePlatformLanguage } from '@/utils/platformLanguage';
  import { mapActions, mapMutations, mapState } from 'vuex';
  import VersionLog from './VersionLog.vue';
  import { buildUserNavigationActions } from '@/utils/userNavigation';
  import BkLoginUserinfo from '@blueking/login-userinfo/vue2';
  import '@blueking/login-userinfo/vue2/vue2.css';
  import Cookies from 'js-cookie';
  import axios from 'axios';

  export default {
    name: 'NavigationHeadRight',
    components: {
      VersionLog,
      BkLoginUserinfo,
    },
    data() {
      return {
        bkDocUrl: window.BK_DOC_URL,
        logList: [],
        logDetail: '',
        isMoreOperateActive: false,
        logListLoading: false,
        logDetailLoading: false,
        curLanguage: 'chinese',
        basicTipsConfig: {
          placement: 'bottom-end',
          allowHtml: 'true',
          arrow: false,
          distance: 17,
          theme: 'light',
          hideOnClick: false,
        },
        userinfo: {
            name: window.DISPLAY_NAME || window.USERNAME || '',
            organization: window.ENABLE_MULTI_TENANT_MODE ? window.TENANT_ID : '',
            timezone: window.TIMEZONE,
        },
      };
    },
    computed: {
      ...mapState({
        username: state => state.username,
      }),
      actionList() {
        return buildUserNavigationActions({
          iamUrl: window.BK_IAM_SAAS_HOST,
          userUrl: window.BKPAAS_USER_URL,
          translate: text => this.$t(text),
          logout: this.handleLogout,
        });
      },
    },
    watch: {

    },
    created() {
      this.curLanguage = window.getCookie('blueking_language') === 'en' ? 'english' : 'chinese';
      // this.queryHasNewVersion()
    },
    methods: {
      ...mapActions([
        'logout',
        'queryNewVersion',
        'getVersionList',
        'getVersionDetail',

      ]),
      ...mapActions('project', [
        'loadUserProjectList',
      ]),
      ...mapMutations('project', [
        'setProjectId',
      ]),
      async toggleLanguage(language) {
        const local = language === 'chinese' ? 'zh-cn' : 'en';
        const domain = window.BK_DOMAIN || window.location.hostname.replace(/^[^.]+(.*)$/, '$1');
        try {
          await updatePlatformLanguage(axios, window, local);
        } catch (error) {
          console.warn(error);
          this.$bkMessage({ theme: 'error', message: this.$t('语言偏好保存失败') });
          return;
        }
        this.curLanguage = language;
        Cookies.set('blueking_language', local, {
          expires: 1,
          domain,
          path: '/',
        });
        window.location.reload();
      },
      goToHelpDoc() {
        window.open(this.bkDocUrl, '_blank');
      },
      // 查询用户是否读过最新的产品日志，如果自动弹出日志弹窗
      async queryHasNewVersion() {
        const res = await this.queryNewVersion();
        if (!res.data.has_read_latest) {
          this.onOpenVersion();
        }
      },
      /* 打开版本日志 */
      async onOpenVersion() {
        this.$refs.versionLog.show();
        try {
          this.logListLoading = true;
          const res = await this.getVersionList();
          this.logList = res.data;
        } catch (e) {
          console.log(e);
        } finally {
          this.logListLoading = false;
        }
      },
      async loadLogDetail(version) {
        try {
          this.logDetailLoading = true;
          const res = await this.getVersionDetail({ version });
          this.logDetail = res.data;
        } catch (e) {
          console.log(e);
        } finally {
          this.logDetailLoading = false;
        }
      },
      handleVersionChange(data) {
        const version = data[0];
        this.loadLogDetail(version);
      },
      async handleLogout() {
        try {
          await this.logout();
        } catch (error) {
          console.warn(error);
        } finally {
          let loginUrl = window.LOGIN_URL;
          loginUrl = /\/$/.test(loginUrl) ? loginUrl : `${loginUrl}/`;
          window.location.replace(`${loginUrl}?is_from_logout=1&c_url=${window.location.href}`);
        }
      },
    },
  };
</script>
<style lang="scss" scoped>
  .navigation-head-right {
    display: flex;
    align-items: center;
    gap: 24px;
    height: 52px;
    padding: 10px 0 10px 10px;
    .language-icon,
    .help-icon {
      display: flex;
      justify-content: center;
      align-items: center;
      width: 20px;
      height: 20px;
      color: #96a2b9;
      cursor: pointer;
      transition: background .2s;
      i {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 20px;
        height: 20px;
        font-size: 20px;
        line-height: 20px;
      }
      &.tippy-active {
        i {
          color: var(--text-reverse);
        }
      }
    }
    .help-icon {
      width: 16px;
      height: 16px;
      i {
        width: 16px;
        height: 16px;
        font-size: 16px;
        line-height: 16px;
      }
    }
    .user-avatar {
      margin-left: 0;
      font-size: 12px;
      color: #96a2b9;
      cursor: pointer;
      .icon-down-shape {
        position: relative;
        top: -1px;
        color: #96a2b9;
      }
      &:hover {
        color: #d3d9e4;
        i {
          color: #d3d9e4;
        }
      }
    }
    ::v-deep .bk-select.is-disabled {
      background: none;
    }
    .user-info {
      display: flex;
      align-items: center;
      height: 28px;
      margin-top: 0;
      color: #96a2b9;
      ::v-deep .bk-login-userinfo {
        display: flex;
        align-items: center;
        gap: 8px;
        color: #96a2b9;
        font-size: 12px;
        line-height: 20px;
      }
      ::v-deep .bk-login-userinfo-name {
        color: #96a2b9;
        font-size: 12px;
        line-height: 20px;
      }
      ::v-deep .bk-login-userinfo-icon {
        font-size: 12px;
        color: #96a2b9;
      }
    }
  }
</style>
<style lang="scss">
  .tippy-popper.more-language-tips,
  .tippy-popper.logout-tips,
  .tippy-popper.more-operation-tips {
    .tippy-tooltip {
      padding: 4px 0;
      border: 1px solid #dcdee5;
      box-shadow: 0 2px 6px 0 rgba(0,0,0,0.10);
      border-radius: 2px;
      .tippy-content {
        padding: 0;
      }
    }
    #more-language-html,
    #logout-html,
    #more-operation-html {
      .operate-item {
        display: block;
        height: 32px;
        line-height: 33px;
        padding: 0 16px;
        color: #63656e;
        font-size: 12px;
        text-decoration: none;
        white-space: nowrap;
        cursor: pointer;
        &:hover {
          background-color: #eaf3ff;
          color: #3a84ff;
        }
      }
    }
    #more-language-html {
      .operate-item {
        padding: 0 14px;
        .bk-icon {
          font-size: 14px;
        }
        &.active {
          background-color: #eaf3ff;
          color: #3a84ff;
        }
      }
    }
  }
</style>
