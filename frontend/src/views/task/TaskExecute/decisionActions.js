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
    operateDecision(force) {
      const { action, version, force_version: forceVersion } = this.decisionInfo;
      const redecide = action === 'redecide';
      const id = this.decisionNode;
      const confirmation = force ? {
        title: this.$t('确认强制失败？'),
        subTitle: this.$t('本轮将停止选路，已发出的模型请求可能仍会完成。'),
        confirmFnText: this.$t('强制失败'),
      } : {
        title: redecide ? this.$t('确认重新决策？') : this.$t('确认重试选路？'),
        subTitle: redecide ? this.$t('将使用相同输入再次调用 BKFlow 智能体，结果可能变化。')
          : this.$t('保留本次分析结果，仅重试选路，不会再次调用智能体。'),
        confirmFnText: redecide ? this.$t('重新决策') : this.$t('重试选路'),
      };
      this.$bkInfo({
        ...confirmation,
        confirmFn: async () => {
          if (force && (id !== this.decisionNode || forceVersion !== this.decisionInfo.force_version)) {
            this.$bkMessage({ theme: 'warning', message: this.$t('决策状态已变化，无法强制失败') });
            this.refreshDecision();
            return;
          }
          this.decisionBusy = true;
          try {
            const res = await this.instanceNodeOperate({
              node_id: id, instance_id: this.instanceId, operation: force ? 'forced_fail' : 'retry',
              businessErrorFormatter: force ? ({ data }) => {
                const reason = data?.message || data?.error;
                if (!['任务不可操作', '决策状态已变化，请刷新', '本轮决策已结束，无法强制失败'].includes(reason)) return undefined;
                const title = this.$t('决策状态已变化，无法强制失败');
                return { title, message: title, singleLine: true };
              } : undefined,
              data: force ? { decision_version: forceVersion } : { decision_action: action, decision_version: version },
            });
            if (res.result) {
              this.isNodeInfoPanelShow = false;
              this.$bkMessage({ theme: 'success', message: force ? this.$t('已强制失败') : this.$t('已开始重试') });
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
