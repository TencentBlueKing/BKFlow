"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND,
either express or implied. See the License for the
specific language governing permissions and limitations under the License.

We undertake not to change the open source license (MIT license) applicable

to the current version of the project delivered to anyone in the future.
"""

import runpy
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.db.models import BinaryField, Value
from django.utils import timezone
from pipeline.core.constants import PE
from pipeline.eri.models import CallbackData, Data, LogEntry, Node, Process, State

from bkflow.contrib.expired_cleaner.tasks import clean_task
from bkflow.contrib.expired_cleaner.utils import (
    chunk_data,
    delete_expired_data,
    get_expired_data,
)
from bkflow.task.models import (
    AutoRetryNodeStrategy,
    TaskExecutionSnapshot,
    TaskInstance,
    TaskMockData,
    TaskOperationRecord,
    TaskSnapshot,
    TaskTreeInfo,
    TimeoutNodeConfig,
)
from bkflow.utils.pipeline import build_default_pipeline_tree


@pytest.mark.parametrize(
    "raw, enabled",
    [(None, False), ("false", False), ("0", False), ("", False), ("invalid", False), ("1", True), (" True ", True)],
)
def test_clean_switch_from_env(monkeypatch, settings, raw, enabled):
    """直接验证环境变量解析及定时任务入口，关闭时不得触发清理。"""
    if raw is None:
        monkeypatch.delenv("ENABLE_CLEAN_TASK", raising=False)
    else:
        monkeypatch.setenv("ENABLE_CLEAN_TASK", raw)
    monkeypatch.setenv("CLEAN_TASK_NODE_BATCH_NUM", "5000")
    settings.ENABLE_CLEAN_TASK = runpy.run_module("env")["ENABLE_CLEAN_TASK"]
    assert settings.ENABLE_CLEAN_TASK is enabled
    with patch("bkflow.contrib.expired_cleaner.tasks.delete_expired_data") as delete:
        clean_task()
        assert delete.call_count == int(enabled)


@pytest.mark.parametrize("raw, expected", [("", 5000), ("bad", 5000), ("0", 5000), ("-1", 5000), ("2", 2)])
def test_node_batch_size_from_env(monkeypatch, raw, expected):
    """非法批量数回退到默认值并告警，分块不能跳过任何节点。"""
    monkeypatch.setenv("CLEAN_TASK_NODE_BATCH_NUM", raw)
    with patch("logging.Logger.warning") as warn:
        size = runpy.run_module("env")["CLEAN_TASK_NODE_BATCH_NUM"]
    assert size == expected
    assert any("CLEAN_TASK_NODE_BATCH_NUM" in call.args for call in warn.call_args_list) == (expected == 5000)
    assert sum(chunk_data([1, 2, 3], size, len)) == 3


@pytest.mark.django_db(transaction=True)
class TestExpiredCleaner:
    """测试过期数据清理功能"""

    def test_chunk_data(self):
        """测试数据分块功能"""
        data = list(range(10))
        chunk_size = 3
        result = chunk_data(data, chunk_size, lambda x: x)
        assert len(result) == 4  # 10 / 3 = 4 块
        assert result[0] == [0, 1, 2]
        assert result[1] == [3, 4, 5]
        assert result[2] == [6, 7, 8]
        assert result[3] == [9]

    @patch("django.conf.settings.CLEAN_TASK_BATCH_NUM", 100)
    @patch("django.conf.settings.CLEAN_TASK_NODE_BATCH_NUM", 100)
    def test_get_expired_data(self):
        """测试获取过期数据"""
        # No expired tasks
        expired_time = timezone.now() - timedelta(days=30)
        expired_data, expired_batch_data = get_expired_data(expired_time)
        assert expired_data == {}

        # With expired tasks
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(id=task_instance.id).update(create_time=expired_time - timedelta(days=1))
        expired_data, expired_batch_data = get_expired_data(expired_time)
        assert "task_instance" in expired_data

    @patch("django.conf.settings.CLEAN_TASK_BATCH_NUM", 100)
    @patch("django.conf.settings.CLEAN_TASK_NODE_BATCH_NUM", 100)
    def test_delete_expired_data(self):
        """测试删除过期数据"""
        # 创建过期任务和相关数据
        expired_time = timezone.now() - timedelta(days=30)
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        # 使用 update 方法更新 create_time，避免直接赋值
        TaskInstance.objects.filter(id=task_instance.id).update(create_time=expired_time - timedelta(days=1))
        task_instance.refresh_from_db()

        task_mock_data = TaskMockData.objects.create(taskflow_id=task_instance.id, data={})
        task_operation_record = TaskOperationRecord.objects.create(
            instance_id=task_instance.id, operator="test", operate_type="start", operate_source="api"
        )

        # 验证数据存在
        assert TaskInstance.objects.filter(id=task_instance.id).exists()
        assert TaskMockData.objects.filter(id=task_mock_data.id).exists()
        assert TaskOperationRecord.objects.filter(id=task_operation_record.id).exists()

        # 删除过期数据
        delete_expired_data(expired_time)

        # 验证数据已被删除
        assert not TaskInstance.objects.filter(id=task_instance.id).exists()
        assert not TaskSnapshot.objects.filter(pk=task_instance.snapshot_id).exists()
        assert not TaskMockData.objects.filter(id=task_mock_data.id).exists()
        assert not TaskOperationRecord.objects.filter(id=task_operation_record.id).exists()

    @patch("bkflow.contrib.expired_cleaner.tasks.delete_expired_data")
    def test_clean_task(self, mock_delete_expired_data):
        """测试清理任务"""
        # Enabled
        with patch("django.conf.settings.ENABLE_CLEAN_TASK", True):
            clean_task()
            mock_delete_expired_data.assert_called_once()

        # Disabled
        mock_delete_expired_data.reset_mock()
        with patch("django.conf.settings.ENABLE_CLEAN_TASK", False):
            clean_task()
            mock_delete_expired_data.assert_not_called()

    @pytest.mark.parametrize("protect", [False, True])
    def test_clean_unfinished_tasks(self, settings, protect):
        """默认按创建时间清理，开启保护时未启动、运行中的任务不占清理名额。"""
        settings.CLEAN_TASK_SKIP_UNFINISHED = protect
        settings.CLEAN_TASK_BATCH_NUM = 2
        cutoff = timezone.now() - timedelta(days=180)
        finished, revoked, running, pending, recent = (
            TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
            for _ in range(5)
        )
        TaskInstance.objects.exclude(pk=recent.pk).update(create_time=cutoff - timedelta(days=1))
        TaskInstance.objects.filter(pk__in=[finished.pk, revoked.pk, running.pk]).update(is_started=True)
        TaskInstance.objects.set_finished(finished.instance_id)
        TaskInstance.objects.set_revoked(revoked.instance_id)
        process = Process.objects.create(root_pipeline_id=running.instance_id, current_node_id="active", priority=1)

        delete_expired_data(cutoff)

        kept = [running, pending] if protect else [finished, revoked]
        assert set(TaskInstance.objects.values_list("pk", flat=True)) == {task.pk for task in [recent, *kept]}
        assert Process.objects.filter(pk=process.pk).exists() == protect
        assert TaskExecutionSnapshot.objects.filter(pk=running.execution_snapshot_id).exists() == protect

    def test_clean_preserves_clone_snapshots(self):
        """清理原任务后，克隆任务仍可读取共享原始快照及自己的执行快照。"""
        task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        original = task.data
        clone = task.clone(creator="tester", name="copy")
        cutoff = timezone.now() - timedelta(days=180)
        TaskInstance.objects.filter(pk=task.pk).update(create_time=cutoff - timedelta(days=1), is_finished=True)

        delete_expired_data(cutoff)

        assert not TaskExecutionSnapshot.objects.filter(pk=task.execution_snapshot_id).exists()
        clone.refresh_from_db()
        assert clone.snapshot_id == task.snapshot_id
        assert clone.data == original
        assert clone.execution_data["id"] == clone.instance_id

        TaskInstance.objects.filter(pk=clone.pk).update(create_time=cutoff - timedelta(days=1), is_finished=True)
        delete_expired_data(cutoff)
        assert not TaskSnapshot.objects.filter(pk=task.snapshot_id).exists()

    @pytest.mark.parametrize("cached", [True, False])
    def test_clean_preserves_execution_snapshot_referenced_by_another_task(self, cached):
        """历史克隆任务误引用其他任务的执行快照时，不删除其快照和节点。"""
        recent = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        node_id = recent.execution_data[PE.start_event]["id"]
        Node.objects.create(node_id=node_id, detail="{}")
        old = TaskInstance.objects.create(
            space_id=1, instance_id="old", execution_snapshot_id=recent.execution_snapshot_id, is_finished=True
        )
        cutoff = timezone.now() - timedelta(days=180)
        if cached:
            old.calculate_tree_info()
        TaskInstance.objects.filter(pk=old.pk).update(create_time=cutoff - timedelta(days=1))

        delete_expired_data(cutoff)

        assert not TaskInstance.objects.filter(pk=old.pk).exists()
        assert recent.execution_data["id"] == recent.instance_id
        assert Node.objects.filter(node_id=node_id).exists()

    @pytest.mark.parametrize("source", ["snapshot", "cache_and_snapshot", "cache_and_runtime"])
    def test_clean_all_pipeline_nodes(self, settings, source):
        """使用预计算节点或递归执行树，跨批清理历史节点、子流程和根节点。"""
        settings.CLEAN_TASK_NODE_BATCH_NUM = 2
        task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        tree = task.execution_data
        tree[PE.activities]["sub"] = {PE.type: PE.SubProcess, "pipeline": build_default_pipeline_tree()}
        child_id = tree[PE.activities]["sub"]["pipeline"][PE.start_event]["id"]
        snapshot = task.execution_snapshot
        snapshot.data = tree
        snapshot.save()
        if source != "snapshot":
            task.calculate_tree_info()
        if source == "cache_and_runtime":
            snapshot.delete()
            # 快照丢失时，用运行记录确认历史节点和子流程的归属。
            for node_id in task.node_id_set:
                State.objects.create(node_id=node_id, root_id=task.instance_id, name="FINISHED", version="v")
        cutoff = timezone.now() - timedelta(days=180)
        TaskInstance.objects.filter(pk=task.pk).update(create_time=cutoff - timedelta(days=1), is_finished=True)
        current = tree[PE.end_event]["id"]
        Process.objects.create(root_pipeline_id=task.instance_id, current_node_id=current, priority=1)
        for node_id in (task.instance_id, tree[PE.start_event]["id"], current, "sub", child_id, "other"):
            Node.objects.create(node_id=node_id, detail="{}")
            Data.objects.create(node_id=node_id, inputs="{}", outputs="{}")
            LogEntry.objects.create(node_id=node_id, logger_name="test", level_name="INFO")
            CallbackData.objects.create(node_id=node_id, version="v", data="{}")
        State.objects.create(node_id="dynamic", root_id=task.instance_id, name="FINISHED", version="v")

        delete_expired_data(cutoff)

        for model in (Node, Data, LogEntry, CallbackData):
            assert list(model.objects.values_list("node_id", flat=True)) == ["other"]
        assert not State.objects.filter(root_id=task.instance_id).exists()
        assert not Process.objects.filter(root_pipeline_id=task.instance_id).exists()
        assert not TaskTreeInfo.objects.filter(pk=task.tree_info_id).exists()

    @pytest.mark.parametrize("broken", ["missing_field", "compressed", "invalid_cache"])
    def test_bad_tree_does_not_block_batch(self, broken):
        """损坏的树不能阻塞同批任务，解析失败时仅使用可靠的节点来源。"""
        good, bad, recent = (
            TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
            for _ in range(3)
        )
        cutoff = timezone.now() - timedelta(days=180)
        TaskInstance.objects.filter(pk__in=[good.pk, bad.pk]).update(
            create_time=cutoff - timedelta(days=1), is_finished=True
        )
        recent_node = recent.execution_data[PE.start_event]["id"]
        good_node = good.execution_data[PE.start_event]["id"]
        for node_id in (good_node, recent_node, "runtime", "current"):
            Node.objects.create(node_id=node_id, detail="{}")
        State.objects.create(node_id="runtime", root_id=bad.instance_id, name="FINISHED", version="v")
        Process.objects.create(root_pipeline_id=bad.instance_id, current_node_id="current", priority=1)
        snapshots = TaskExecutionSnapshot.objects.filter(pk=bad.execution_snapshot_id)
        if broken == "compressed":
            snapshots.update(data=Value(b"broken", output_field=BinaryField()))
        elif broken == "missing_field":
            snapshots.update(data={"id": bad.instance_id, PE.start_event: {"id": recent_node}})
        else:
            bad.calculate_tree_info()
            TaskTreeInfo.objects.filter(pk=bad.tree_info_id).update(data={"node_id_set": "bad"})
            Node.objects.create(node_id=bad.execution_data[PE.start_event]["id"], detail="{}")

        with patch("bkflow.contrib.expired_cleaner.utils.logger.warning") as warn:
            delete_expired_data(cutoff)

        warn.assert_called()
        assert list(TaskInstance.objects.values_list("pk", flat=True)) == [recent.pk]
        assert list(Node.objects.values_list("node_id", flat=True)) == [recent_node]
        assert list(TaskSnapshot.objects.values_list("pk", flat=True)) == [recent.snapshot_id]

    def test_clean_preserves_late_snapshot_reference(self):
        """选中候选后新增的克隆仍可读取原始快照，清理完成后不能再克隆已删任务。"""
        task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        cutoff = timezone.now() - timedelta(days=180)
        TaskInstance.objects.filter(pk=task.pk).update(create_time=cutoff - timedelta(days=1), is_finished=True)
        batch = get_expired_data(cutoff)
        clone = task.clone(creator="tester", name="late")
        with patch("bkflow.contrib.expired_cleaner.utils.get_expired_data", return_value=batch):
            delete_expired_data(cutoff)
        assert clone.data["id"] == task.instance_id
        with pytest.raises(TaskInstance.DoesNotExist):
            task.clone(creator="tester", name="stale")

    @pytest.mark.parametrize("owner", ["state", "process", "root"])
    def test_clean_excludes_foreign_nodes_from_cache(self, settings, owner):
        """过期任务的缓存混入其他任务的节点时，各类节点数据都要保留。"""
        settings.CLEAN_TASK_SKIP_UNFINISHED = True
        settings.CLEAN_TASK_NODE_BATCH_NUM = 1
        old, active = (
            TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
            for _ in range(2)
        )
        cutoff = timezone.now() - timedelta(days=180)
        old_node = old.execution_data[PE.start_event]["id"]
        active_node = active.instance_id if owner == "root" else active.execution_data[PE.start_event]["id"]
        # 即使缓存和执行树同时错指其他流程，明确的归属记录仍应优先。
        snapshot = old.execution_snapshot
        snapshot.data[PE.end_event]["id"] = active_node
        snapshot.save()
        cache = TaskTreeInfo.objects.create(data={"node_id_set": [old_node, active_node]})
        TaskInstance.objects.filter(pk=old.pk).update(
            create_time=cutoff - timedelta(days=1), is_finished=True, tree_info_id=cache.pk
        )
        TaskInstance.objects.filter(pk=active.pk).update(is_started=True)
        if owner == "state":
            State.objects.create(node_id=active_node, root_id=active.instance_id, name="RUNNING", version="v")
        elif owner == "process":
            Process.objects.create(root_pipeline_id=active.instance_id, current_node_id=active_node, priority=1)
        for node_id in (old_node, active_node):
            Node.objects.create(node_id=node_id, detail="{}")
            Data.objects.create(node_id=node_id, inputs="{}", outputs="{}")
            CallbackData.objects.create(node_id=node_id, version="v", data="{}")
            LogEntry.objects.create(node_id=node_id, logger_name="test", level_name="INFO")

        with patch("bkflow.contrib.expired_cleaner.utils.logger.warning") as warn:
            delete_expired_data(cutoff)

        assert not TaskInstance.objects.filter(pk=old.pk).exists()
        assert TaskInstance.objects.filter(pk=active.pk).exists()
        if owner == "state":
            assert State.objects.filter(node_id=active_node, name="RUNNING").exists()
        for model in (Node, Data, CallbackData, LogEntry):
            assert list(model.objects.values_list("node_id", flat=True)) == [active_node]
        warn.assert_called()

    @pytest.mark.parametrize("existing, referenced", [(False, False), (False, True), (True, True)])
    def test_clean_rechecks_execution_snapshot(self, existing, referenced):
        """选批后才出现的快照，或删除前被其他任务引用的快照，都不能删除。"""
        old = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        cutoff = timezone.now() - timedelta(days=180)
        snapshot_id = old.execution_snapshot_id
        if not existing:
            snapshot_id += 1
        TaskInstance.objects.filter(pk=old.pk).update(
            create_time=cutoff - timedelta(days=1), is_finished=True, execution_snapshot_id=snapshot_id
        )
        batch = get_expired_data(cutoff)
        if not existing:
            TaskExecutionSnapshot.objects.create(pk=snapshot_id, data={"id": "new"})
        if referenced:
            TaskInstance.objects.create(space_id=1, instance_id="new", execution_snapshot_id=snapshot_id)
        with patch("bkflow.contrib.expired_cleaner.utils.get_expired_data", return_value=batch):
            delete_expired_data(cutoff)

        assert not TaskInstance.objects.filter(pk=old.pk).exists()
        assert TaskExecutionSnapshot.objects.filter(pk=snapshot_id).exists()

    @pytest.mark.parametrize("missing_snapshot", [False, True])
    def test_clean_preserves_unstarted_foreign_nodes(self, settings, missing_snapshot):
        """缓存混入未启动任务的节点时，保留其数据和创建时生成的重试、超时配置。"""
        settings.CLEAN_TASK_SKIP_UNFINISHED = True
        tasks = []
        for _ in range(2):
            tree = build_default_pipeline_tree()
            activity = next(iter(tree[PE.activities].values()))
            activity["auto_retry"] = {"enable": True, "times": 2, "interval": 5}
            activity["timeout_config"] = {"enable": True, "action": "forced_fail", "seconds": 120}
            tasks.append(TaskInstance.objects.create_instance(space_id=1, pipeline_tree=tree))
        old, recent = tasks
        old_node, recent_node = (next(iter(task.execution_data[PE.activities])) for task in tasks)
        for model in (AutoRetryNodeStrategy, TimeoutNodeConfig):
            assert set(model.objects.values_list("node_id", flat=True)) == {old_node, recent_node}
        foreign_event = recent.execution_data[PE.end_event]["id"]
        cache = TaskTreeInfo.objects.create(data={"node_id_set": [old_node, recent_node, foreign_event]})
        cutoff = timezone.now() - timedelta(days=180)
        TaskInstance.objects.filter(pk=old.pk).update(
            create_time=cutoff - timedelta(days=1), is_finished=True, tree_info_id=cache.pk
        )
        if missing_snapshot:
            old.execution_snapshot.delete()
        else:
            # 错误的执行树也不能覆盖重试、超时配置中记录的真实归属。
            snapshot = old.execution_snapshot
            snapshot.data[PE.start_event]["id"] = recent_node
            snapshot.save()
        for node_id in (old_node, recent_node, foreign_event):
            Node.objects.create(node_id=node_id, detail="{}")
        assert not State.objects.filter(node_id__in=[recent_node, foreign_event]).exists()

        delete_expired_data(cutoff)

        for model in (AutoRetryNodeStrategy, TimeoutNodeConfig):
            assert list(model.objects.values_list("node_id", flat=True)) == [recent_node]
        assert set(Node.objects.values_list("node_id", flat=True)) == {recent_node, foreign_event}

    @pytest.mark.parametrize("late_reference", [False, True])
    def test_clean_shared_tree_info(self, late_reference):
        """保留其他任务引用的流程树缓存，最后一个引用被清理后才回收。"""
        old, recent = (
            TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
            for _ in range(2)
        )
        recent.calculate_tree_info()
        node_ids = recent.node_id_set
        cache_id = recent.tree_info_id
        cutoff = timezone.now() - timedelta(days=180)
        TaskInstance.objects.filter(pk=old.pk).update(
            create_time=cutoff - timedelta(days=1), is_finished=True, tree_info_id=cache_id
        )
        if late_reference:
            TaskInstance.objects.filter(pk=recent.pk).update(tree_info_id=None)
        batch = get_expired_data(cutoff)
        if late_reference:
            TaskInstance.objects.filter(pk=recent.pk).update(tree_info_id=cache_id)
        with patch("bkflow.contrib.expired_cleaner.utils.get_expired_data", return_value=batch):
            delete_expired_data(cutoff)

        recent.refresh_from_db()
        assert recent.node_id_set == node_ids
        TaskInstance.objects.filter(pk=recent.pk).update(create_time=cutoff - timedelta(days=1), is_finished=True)
        delete_expired_data(cutoff)
        assert not TaskTreeInfo.objects.filter(pk=cache_id).exists()
