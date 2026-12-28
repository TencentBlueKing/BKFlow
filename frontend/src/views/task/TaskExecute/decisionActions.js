export default {
  methods: {
    decisionPhaseText(phase) {
      return ({
        paused: this.$t('已暂停'),
        revoked: this.$t('已撤销'),
        syncing: this.$t('正在同步决策结果'),
        analyzing: this.$t('分析中'),
        routing: this.$t('选路中'),
        routed: this.$t('选路成功'),
        analysis_failed: this.$t('分析失败'),
        route_failed: this.$t('选路失败'),
        inconsistent: this.$t('决策结果与分支不一致'),
      })[phase] || this.$t('未执行');
    },
    retryDecision() {
      const { action, version } = this.decisionInfo;
      const id = this.decisionNode;
      this.$bkInfo({
        title: action === 'redecide' ? this.$t('确认重新决策？') : this.$t('确认重试选路？'),
        subTitle: action === 'redecide' ? this.$t('将使用相同输入再次调用 BKFlow 智能体，结果可能变化。')
          : this.$t('保留本次分析结果，仅重试选路，不会再次调用智能体。'),
        confirmFnText: action === 'redecide' ? this.$t('重新决策') : this.$t('重试选路'),
        confirmFn: async () => {
          this.decisionBusy = true;
          try {
            const res = await this.instanceNodeOperate({
              node_id: id, instance_id: this.instanceId, operation: 'retry',
              data: { decision_action: action, decision_version: version },
            });
            if (res.result) {
              this.isNodeInfoPanelShow = false;
              this.$bkMessage({ theme: 'success', message: this.$t('已开始重试') });
            }
          } finally {
            // 失败提示由请求拦截器统一处理，状态过期或抽屉关闭后也需刷新画布。
            this.decisionBusy = false;
            this.refreshDecision();
          }
        },
      });
    },
  },
};
