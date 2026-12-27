"""Interface 内的流程引用归属校验，不依赖用户可修改的流程树租户字段。"""

from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import ValidationError


def _iter_references(pipeline_tree):
    if not isinstance(pipeline_tree, dict):
        return
    trees = [pipeline_tree]
    while trees:
        tree = trees.pop()
        for activity in tree.get("activities", {}).values():
            if activity.get("type") == "SubProcess":
                yield activity
            elif activity.get("component", {}).get("code") == "subprocess_plugin":
                yield activity["component"].get("data", {}).get("subprocess", {}).get("value")
            if isinstance(activity.get("pipeline"), dict):
                trees.append(activity["pipeline"])


def get_deleted_subprocess_ids(space_id, pipeline_tree):
    """仅返回本空间快照中引用的软删除模板 ID，不依赖可能缺失的引用索引。"""
    from bkflow.template.models import Template

    if not space_id:
        return []
    # 草稿可能包含尚未选择模板的节点，读取状态时跳过，保存时仍严格校验。
    template_ids = set()
    for reference in _iter_references(pipeline_tree):
        if isinstance(reference, dict):
            raw_id = str(reference.get("template_id"))
            if raw_id.isdecimal() and len(raw_id) <= 19 and 0 < int(raw_id) <= 2**63 - 1:
                template_ids.add(int(raw_id))
    return list(
        Template.objects.filter(id__in=template_ids, space_id=space_id, is_deleted=True)
        .order_by("id")
        .values_list("id", flat=True)
    )


def validate_template_references(space_id, pipeline_tree, *, allow_deleted=False):
    """校验嵌套子流程模板均属于当前空间，不支持跨空间引用子流程。"""
    from bkflow.template.models import Template

    template_ids = set()
    for reference in _iter_references(pipeline_tree):
        if not isinstance(reference, dict):
            raise ValidationError(_("子流程必须指定固定的模板引用"))
        template_id = reference.get("template_id")
        if isinstance(template_id, bool) or not str(template_id).isdigit() or int(template_id) <= 0:
            raise ValidationError(_("子流程模板 ID 无效"))
        template_ids.add(int(template_id))
    if not template_ids:
        return
    templates = Template.objects.filter(id__in=template_ids, space_id=space_id)
    if not allow_deleted:
        templates = templates.filter(is_deleted=False)
    if not space_id or templates.count() != len(template_ids):
        raise ValidationError(_("子流程模板不存在或不属于当前空间"))
