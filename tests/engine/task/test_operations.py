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

import pytest
from bamboo_engine.api import EngineAPIResult
from bamboo_engine.exceptions import InvalidOperationError

from bkflow.task.models import TaskInstance, TaskTreeInfo
from bkflow.task.operations import OperationResult, TaskOperation
from bkflow.utils.pipeline import build_default_pipeline_tree


class TestTaskOperationTrace:
    @pytest.mark.django_db(transaction=True)
    def test_start_method_passes_custom_span_attributes_to_execution_span(self, mocker, settings):
        """启动任务时会把 extra_info 中的自定义 Span 属性传给执行级 Span"""
        settings.ENABLE_OTEL_TRACE = True
        custom_span_attributes = {"request_id": "req-001", "source": "apigw"}
        task_instance = mocker.MagicMock()
        task_instance.id = 1
        task_instance.space_id = 100
        task_instance.instance_id = "pipeline-1"
        task_instance.execution_data = {"pipeline": "data"}
        task_instance.extra_info = {"custom_context": {"custom_span_attributes": custom_span_attributes}}

        update_queryset = mocker.MagicMock()
        update_queryset.update.return_value = 1
        mocker.patch("bkflow.task.operations.TaskInstance.objects.filter", return_value=update_queryset)
        mocker.patch("bkflow.task.operations.format_web_data_to_pipeline", return_value={"pipeline": "formatted"})
        mocker.patch("bkflow.task.operations.get_pipeline_context", return_value={})
        mock_client = mocker.patch("bkflow.task.operations.InterfaceModuleClient")
        mock_client.return_value.get_variable.return_value = {"result": True, "data": {}}
        mocker.patch(
            "bkflow.task.operations.bamboo_engine_api.run_pipeline",
            return_value=EngineAPIResult(result=True, message="success"),
        )
        mocker.patch("bkflow.task.operations.taskflow_started.send")
        mock_create_execution_span = mocker.patch(
            "bkflow.task.operations.create_execution_span", return_value=("a" * 32, "b" * 16)
        )

        TaskOperation(task_instance, queue="test_queue").start(operator="test_executor")

        mock_create_execution_span.assert_called_once_with(
            task_id=task_instance.id,
            space_id=task_instance.space_id,
            pipeline_instance_id=task_instance.instance_id,
            operator="test_executor",
            custom_span_attributes=custom_span_attributes,
        )


@pytest.mark.django_db(transaction=True)
class TestTaskOperation:
    def test_start_method_updates_task_instance_start_time_and_executor_before_running_pipeline(self, mocker):
        space_id = 1
        task_instance = TaskInstance.objects.create_instance(
            space_id=space_id, pipeline_tree=build_default_pipeline_tree()
        )
        queue = "test_queue"
        executor = "test_executor"
        task_operation = TaskOperation(task_instance, queue)
        mocker.patch("bamboo_engine.api.run_pipeline", return_value=EngineAPIResult(result=True, message="success"))
        mock_client = mocker.patch("bkflow.task.operations.InterfaceModuleClient")
        mock_client.return_value.get_variable.return_value = {"result": True, "data": {}}

        task_operation.start(operator=executor)

        task_instance.refresh_from_db()
        assert task_instance.is_started is True
        assert task_instance.start_time is not None
        assert task_instance.executor == executor

    def test_pause_method_updates_task_instance_pause_time_and_operator_before_pausing_pipeline(self, mocker):
        space_id = 1
        task_instance = TaskInstance.objects.create(name="test_task", space_id=space_id, is_started=True)
        operator = "test_operator"
        task_operation = TaskOperation(task_instance)
        mocker.patch("bamboo_engine.api.pause_pipeline", return_value=EngineAPIResult(result=True, message="success"))

        result = task_operation.pause(operator)
        assert isinstance(result, OperationResult)
        assert result.result is True

        task_instance.refresh_from_db()
        assert task_instance.is_started is True
        assert task_instance.is_finished is False

    def test_pause_rejects_archived_task_with_business_error_code(self, mocker):
        """已结束任务暂停返回稳定业务错误码，且不再下发暂停指令。"""
        from types import SimpleNamespace

        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(pk=task_instance.pk).update(is_started=True)
        runtime = mocker.patch("bkflow.task.operations.BambooDjangoRuntime").return_value
        runtime.has_state.return_value = True
        runtime.get_state.return_value = SimpleNamespace(name="FINISHED")
        mock_pause = mocker.patch("bamboo_engine.api.pause_pipeline")

        result = TaskOperation(task_instance).pause("test_operator")

        assert result.result is False
        assert result.error_code == "task_state_not_allowed"
        assert result.message == "fail"
        mock_pause.assert_not_called()

    def test_pause_rejects_unstarted_and_suspended_tasks(self, mocker):
        """未启动任务和已暂停任务重复暂停均在预检阶段拒绝。"""
        from types import SimpleNamespace

        unstarted = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        mock_pause = mocker.patch("bamboo_engine.api.pause_pipeline")
        result = TaskOperation(unstarted).pause("test_operator")
        assert result.result is False
        assert result.error_code == "task_state_not_allowed"

        suspended = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(pk=suspended.pk).update(is_started=True)
        runtime = mocker.patch("bkflow.task.operations.BambooDjangoRuntime").return_value
        runtime.has_state.return_value = True
        runtime.get_state.return_value = SimpleNamespace(name="SUSPENDED")
        result = TaskOperation(suspended).pause("test_operator")
        assert result.result is False
        assert result.error_code == "task_state_not_allowed"
        mock_pause.assert_not_called()

    def test_resume_and_revoke_reject_disallowed_states(self, mocker):
        """已结束任务恢复/撤销与未启动任务撤销返回业务状态错误。"""
        from types import SimpleNamespace

        finished = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(pk=finished.pk).update(is_started=True)
        runtime = mocker.patch("bkflow.task.operations.BambooDjangoRuntime").return_value
        runtime.has_state.return_value = True
        runtime.get_state.return_value = SimpleNamespace(name="FINISHED")
        mock_resume = mocker.patch("bamboo_engine.api.resume_pipeline")
        mock_revoke = mocker.patch("bamboo_engine.api.revoke_pipeline")

        resume_result = TaskOperation(finished).resume("test_operator")
        revoke_result = TaskOperation(finished).revoke("test_operator")
        assert resume_result.error_code == "task_state_not_allowed"
        assert revoke_result.error_code == "task_state_not_allowed"

        unstarted = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        result = TaskOperation(unstarted).revoke("test_operator")
        assert result.result is False
        assert result.error_code == "task_state_not_allowed"
        mock_resume.assert_not_called()
        mock_revoke.assert_not_called()

    def test_state_read_failure_is_not_classified_as_business_error(self, mocker):
        """状态读取异常保持未知错误，不得笼统归类为状态不允许。"""
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(pk=task_instance.pk).update(is_started=True)
        runtime = mocker.patch("bkflow.task.operations.BambooDjangoRuntime").return_value
        runtime.has_state.side_effect = RuntimeError("state backend unavailable")
        mock_pause = mocker.patch("bamboo_engine.api.pause_pipeline")

        result = TaskOperation(task_instance).pause("test_operator")

        assert result.result is False
        assert result.error_code is None
        mock_pause.assert_not_called()

    def test_stale_task_object_rechecks_database_terminal_flags(self, mocker):
        """内存对象为运行中时，操作前仍按数据库最新结束/撤销标记拒绝。"""
        from types import SimpleNamespace

        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(pk=task_instance.pk).update(is_started=True)
        stale_task = TaskInstance.objects.get(pk=task_instance.pk)
        runtime = mocker.patch("bkflow.task.operations.BambooDjangoRuntime").return_value
        runtime.has_state.return_value = True
        runtime.get_state.return_value = SimpleNamespace(name="RUNNING")
        mock_pause = mocker.patch("bamboo_engine.api.pause_pipeline")

        for flag_name in ("is_finished", "is_revoked"):
            TaskInstance.objects.filter(pk=task_instance.pk).update(
                is_started=True, is_finished=False, is_revoked=False
            )
            TaskInstance.objects.filter(pk=task_instance.pk).update(**{flag_name: True})
            result = TaskOperation(stale_task).pause("test_operator")
            assert result.result is False
            assert result.error_code == "task_state_not_allowed"
        mock_pause.assert_not_called()

    def test_pause_maps_invalid_operation_exception_to_state_business_error(self, mocker):
        """下游状态机拒绝时通过异常类型归类，不依赖异常文本猜测。"""
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(pk=task_instance.pk).update(is_started=True)
        runtime = mocker.patch("bkflow.task.operations.BambooDjangoRuntime").return_value
        runtime.has_state.return_value = False
        mocker.patch(
            "bamboo_engine.api.pause_pipeline",
            return_value=EngineAPIResult(result=False, message="fail", exc=InvalidOperationError("bad state")),
        )

        result = TaskOperation(task_instance).pause("test_operator")

        assert result.result is False
        assert result.error_code == "task_state_not_allowed"

    def test_pause_unknown_failure_keeps_generic_error(self, mocker):
        """未识别异常不得获得业务错误码，保持通用脱敏错误。"""
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(pk=task_instance.pk).update(is_started=True)
        runtime = mocker.patch("bkflow.task.operations.BambooDjangoRuntime").return_value
        runtime.has_state.return_value = False
        mocker.patch(
            "bamboo_engine.api.pause_pipeline",
            return_value=EngineAPIResult(result=False, message="fail", exc=RuntimeError("internal detail")),
        )

        result = TaskOperation(task_instance).pause("test_operator")

        assert result.result is False
        assert result.error_code is None

    def test_duplicate_start_does_not_calculate_or_create_tree_info(self, mocker):
        """重复启动失败后不得计算任务树或写入树记录。"""
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        TaskInstance.objects.filter(pk=task_instance.pk).update(is_started=True, tree_info_id=None)
        tree_count_before = TaskTreeInfo.objects.count()
        mock_run = mocker.patch("bamboo_engine.api.run_pipeline")

        result = TaskOperation(task_instance).start("test_user")

        assert result.result is False
        assert result.error_code == "task_state_not_allowed"
        task_instance.refresh_from_db()
        assert task_instance.tree_info_id is None
        assert TaskTreeInfo.objects.count() == tree_count_before
        mock_run.assert_not_called()

    def test_start_tree_calculation_failure_rolls_back_acquisition(self, mocker):
        """首次启动树计算异常时回滚启动标记和树记录，保留可重试状态。"""
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        tree_count_before = TaskTreeInfo.objects.count()

        def failing_calculate_tree_info(self):
            tree = TaskTreeInfo.objects.create(data={"node_id_set": []})
            self.tree_info_id = tree.id
            self.save(update_fields=["tree_info_id"])
            raise RuntimeError("tree calc failed")

        mocker.patch.object(TaskInstance, "calculate_tree_info", failing_calculate_tree_info)
        mock_run = mocker.patch("bamboo_engine.api.run_pipeline")

        result = TaskOperation(task_instance).start("test_user")

        assert result.result is False
        assert result.error_code is None
        task_instance.refresh_from_db()
        assert task_instance.is_started is False
        assert task_instance.start_time is None
        assert task_instance.executor == ""
        assert task_instance.tree_info_id is None
        assert TaskTreeInfo.objects.count() == tree_count_before
        mock_run.assert_not_called()

    def test_start_retry_with_same_object_after_rollback_persists_tree(self, mocker):
        """旧 Python 对象在失败回滚后重试时重新读取关联并写入任务树。"""
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        tree_count_before = TaskTreeInfo.objects.count()
        original_calculate = TaskInstance.calculate_tree_info
        attempts = {"count": 0}

        def failing_once(self):
            attempts["count"] += 1
            if attempts["count"] == 1:
                tree = TaskTreeInfo.objects.create(data={"node_id_set": []})
                self.tree_info_id = tree.id
                self.save(update_fields=["tree_info_id"])
                raise RuntimeError("tree calc failed")
            return original_calculate(self)

        mocker.patch.object(TaskInstance, "calculate_tree_info", failing_once)
        mocker.patch("bamboo_engine.api.run_pipeline", return_value=EngineAPIResult(result=True, message="success"))
        mock_client = mocker.patch("bkflow.task.operations.InterfaceModuleClient")
        mock_client.return_value.get_variable.return_value = {"result": True, "data": {}}
        task_operation = TaskOperation(task_instance)

        first = task_operation.start("test_user")
        assert first.result is False
        assert task_instance.tree_info_id is not None
        second = task_operation.start("test_user")

        assert second.result is True
        task_instance.refresh_from_db()
        assert task_instance.tree_info_id is not None
        assert TaskTreeInfo.objects.filter(id=task_instance.tree_info_id).exists()
        assert TaskTreeInfo.objects.count() == tree_count_before + 1

    def test_start_with_stale_object_reuses_existing_tree_info(self, mocker):
        """旧对象在另一请求建树并释放启动权后重试时复用现有任务树。"""
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        stale_object = TaskInstance.objects.get(pk=task_instance.pk)
        existing_tree = TaskTreeInfo.objects.create(data={"node_id_set": []})
        TaskInstance.objects.filter(pk=task_instance.pk).update(tree_info_id=existing_tree.id)
        tree_count_before = TaskTreeInfo.objects.count()
        mocker.patch("bamboo_engine.api.run_pipeline", return_value=EngineAPIResult(result=True, message="success"))
        mock_client = mocker.patch("bkflow.task.operations.InterfaceModuleClient")
        mock_client.return_value.get_variable.return_value = {"result": True, "data": {}}

        result = TaskOperation(stale_object).start("test_user")

        assert result.result is True
        assert TaskTreeInfo.objects.count() == tree_count_before
        stale_object.refresh_from_db()
        assert stale_object.tree_info_id == existing_tree.id
        existing_tree.refresh_from_db()
        assert existing_tree.data.get("node_id_set")

    def test_start_method_raises_validation_error_if_task_already_started(self, mocker):
        space_id = 1
        task_instance = TaskInstance.objects.create(name="test_task", space_id=space_id, is_started=True)
        queue = "test_queue"
        executor = "test_executor"
        task_operation = TaskOperation(task_instance, queue)

        result = task_operation.start(executor)
        assert isinstance(result, OperationResult)
        assert result.result is False
        assert result.exc == "task already started"
        assert result.error_code == "task_state_not_allowed"

    def test_start_method_raises_exception_if_pipeline_execution_fails(self, mocker):
        space_id = 1
        task_instance = TaskInstance.objects.create(name="test_task", space_id=space_id)
        queue = "test_queue"
        executor = "test_executor"
        task_operation = TaskOperation(task_instance, queue)
        mocker.patch("bamboo_engine.api.run_pipeline", return_value=EngineAPIResult(result=False, message="failure"))

        result = task_operation.start(executor)
        assert isinstance(result, OperationResult)
        assert result.result is False

    def test_start_method_calls_calculate_tree_info(self, mocker):
        space_id = 1
        task_instance = TaskInstance.objects.create(name="test_task", space_id=space_id)
        queue = "test_queue"
        executor = "test_executor"
        task_operation = TaskOperation(task_instance, queue)
        mocker.patch("bamboo_engine.api.run_pipeline", return_value=EngineAPIResult(result=True, message="success"))
        mocker.patch.object(task_instance, "calculate_tree_info")

        task_operation.start(executor)

        task_instance.calculate_tree_info.assert_called_once()

    def test_start_skips_open_plugin_validate_for_plain_task(self, mocker):
        """不含开放插件的存量任务启动时不应请求 Interface 做预检。"""
        task_instance = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=build_default_pipeline_tree())
        mocker.patch("bamboo_engine.api.run_pipeline", return_value=EngineAPIResult(result=True, message="success"))
        mock_client = mocker.patch("bkflow.task.operations.InterfaceModuleClient")
        mock_client.return_value.get_variable.return_value = {"result": True, "data": {}}

        result = TaskOperation(task_instance).start(operator="test_executor")

        assert result.result is True
        mock_client.return_value.validate_open_plugins_for_start.assert_not_called()

    def test_start_validates_open_plugins_when_snapshot_exists(self, mocker):
        """含开放插件快照的任务启动时，Engine 用已有 extra_info 请求 Interface 预检。"""
        extra_info = {
            "plugin_reference_snapshot": [
                {
                    "node_id": "node1",
                    "plugin_id": "open_plugin_001",
                    "plugin_version": "1.2.0",
                    "source_key": "sops",
                }
            ]
        }
        task_instance = TaskInstance.objects.create_instance(
            space_id=1, pipeline_tree=build_default_pipeline_tree(), extra_info=extra_info
        )
        mocker.patch("bamboo_engine.api.run_pipeline", return_value=EngineAPIResult(result=True, message="success"))
        mock_client = mocker.patch("bkflow.task.operations.InterfaceModuleClient")
        mock_client.return_value.get_variable.return_value = {"result": True, "data": {}}
        mock_client.return_value.validate_open_plugins_for_start.return_value = {"result": True, "data": {}}

        result = TaskOperation(task_instance).start(operator="test_executor")

        assert result.result is True
        mock_client.return_value.validate_open_plugins_for_start.assert_called_once()
        payload = mock_client.return_value.validate_open_plugins_for_start.call_args.kwargs.get("data")
        if payload is None:
            payload = mock_client.return_value.validate_open_plugins_for_start.call_args.args[0]
        assert payload["space_id"] == 1
        assert payload["snapshot"][0]["plugin_id"] == "open_plugin_001"
        assert "pipeline_tree" not in payload

    def test_start_rejects_when_open_plugin_validate_fails(self, mocker):
        """Interface 预检失败时不应把任务标成已启动。"""
        extra_info = {
            "plugin_reference_snapshot": [
                {
                    "node_id": "node1",
                    "plugin_id": "open_plugin_001",
                    "plugin_version": "1.2.0",
                    "source_key": "sops",
                }
            ]
        }
        task_instance = TaskInstance.objects.create_instance(
            space_id=1, pipeline_tree=build_default_pipeline_tree(), extra_info=extra_info
        )
        mock_run = mocker.patch(
            "bamboo_engine.api.run_pipeline", return_value=EngineAPIResult(result=True, message="success")
        )
        mock_client = mocker.patch("bkflow.task.operations.InterfaceModuleClient")
        mock_client.return_value.validate_open_plugins_for_start.return_value = {
            "result": False,
            "message": "开放插件 [open_plugin_001] 在当前空间未开放",
        }

        result = TaskOperation(task_instance).start(operator="test_executor")

        assert result.result is False
        assert "在当前空间未开放" in result.message
        mock_run.assert_not_called()
        task_instance.refresh_from_db()
        assert task_instance.is_started is False
