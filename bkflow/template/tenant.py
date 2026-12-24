"""Interface 内的流程引用归属校验，不依赖用户可修改的流程树租户字段。"""

from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import ValidationError


def iter_template_references(pipeline_tree):
    """遍历内嵌流程树，统一识别普通子流程及转换后的子流程插件。"""
    if not isinstance(pipeline_tree, dict):
        return
    trees = [pipeline_tree]
    while trees:
        tree = trees.pop()
        activities = tree.get("activities", {})
        if not isinstance(activities, dict):
            raise ValidationError(_("流程节点格式无效"))
        for activity in activities.values():
            if not isinstance(activity, dict):
                raise ValidationError(_("流程节点格式无效"))
            component = activity.get("component")
            reference = None
            if activity.get("type") == "SubProcess":
                reference = activity
            elif isinstance(component, dict) and component.get("code") == "subprocess_plugin":
                data = component.get("data")
                field = data.get("subprocess") if isinstance(data, dict) else None
                reference = field.get("value") if isinstance(field, dict) else None
                if not isinstance(reference, dict):
                    raise ValidationError(_("子流程必须指定固定的模板引用"))
            if reference is not None:
                template_id = reference.get("template_id")
                if isinstance(template_id, bool) or not str(template_id).isdigit() or int(template_id) <= 0:
                    raise ValidationError(_("子流程模板 ID 无效"))
                yield int(template_id), reference
            if isinstance(activity.get("pipeline"), dict):
                trees.append(activity["pipeline"])


def validate_template_references(space_id, pipeline_tree):
    """校验嵌套子流程模板均属于当前空间，不支持跨空间引用子流程。"""
    from bkflow.template.models import Template

    template_ids = {template_id for template_id, _ref in iter_template_references(pipeline_tree)}
    if not template_ids:
        return
    if not space_id or Template.objects.filter(id__in=template_ids, space_id=space_id, is_deleted=False).count() != len(
        template_ids
    ):
        raise ValidationError(_("子流程模板不存在或不属于当前空间"))


def iter_referenced_pipeline_trees(space_id, pipeline_tree):
    """按执行时的版本规则读取同空间子流程，每个引用只展开一次。"""
    from bkflow.exceptions import ValidationError as TemplateValidationError
    from bkflow.template.models import Template

    # 当前路径用于识别循环，已完成的分支可被其他节点复用。
    active = set()
    completed = set()
    stack = [(None, iter_template_references(pipeline_tree))]
    while stack:
        parent, references = stack[-1]
        item = next(references, None)
        if item is None:
            stack.pop()
            if parent is not None:
                active.remove(parent)
                completed.add(parent)
            continue

        template_id, reference = item
        latest = reference.get("always_use_latest", False)
        version = reference.get("version")
        if not isinstance(latest, bool) or (version is not None and not isinstance(version, str)):
            raise ValidationError(_("子流程版本配置无效"))
        version = None if latest else version or None
        key = (template_id, version)
        if key in active:
            raise ValidationError(_("子流程模板存在循环引用"))
        if key in completed:
            continue
        try:
            template = Template.objects.get(id=template_id, space_id=space_id, is_deleted=False)
            child = template.get_pipeline_tree_by_version(version)
        except Template.DoesNotExist as exc:
            raise ValidationError(_("子流程模板不存在或不属于当前空间")) from exc
        except TemplateValidationError as exc:
            raise ValidationError(str(exc)) from exc
        if not child:
            raise ValidationError(_("子流程模板缺少快照数据"))
        yield child
        active.add(key)
        stack.append((key, iter_template_references(child)))
