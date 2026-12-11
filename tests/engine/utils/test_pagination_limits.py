from types import SimpleNamespace

from bkflow.utils.mixins import BKFLOWNoMaxLimitPagination


class _FakeQueryset:
    def __init__(self, size):
        self._size = size

    def __getitem__(self, item):
        return list(range(self._size))[item]

    def count(self):
        return self._size


def test_no_max_limit_pagination_caps_materialized_rows():
    """limit=-1 仍保留全量语义，但不能无限量实例化对象。"""
    paginator = BKFLOWNoMaxLimitPagination()
    request = SimpleNamespace(query_params={"limit": "-1"})

    data = paginator.paginate_queryset(_FakeQueryset(20000), request)

    assert len(data) == BKFLOWNoMaxLimitPagination.max_no_limit
    assert paginator.count == 20000
