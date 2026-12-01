"""快速排序练习。

- quick_sort         : 三路分区递归版，返回新列表、不修改入参；相等键保持原顺序。
- quick_sort_inplace : Lomuto 分区 + 显式栈，原地排序并返回同一列表；不稳定。

两者都支持 keyword-only 的 key / reverse，语义与内置 sorted 一致。
平均时间 O(n log n)，最坏 O(n^2)；三路分区在大量重复值下不会退化。
"""

from __future__ import annotations

import doctest
import random
from typing import Any, Callable, MutableSequence, Sequence, TypeVar

T = TypeVar("T")


class _Keyed:
    """绑定元素、它的排序键与原始下标；比较只看键，相等键按原始顺序。"""

    __slots__ = ("value", "key", "index", "reverse")

    def __init__(self, value: Any, key: Any, index: int, reverse: bool) -> None:
        self.value = value
        self.key = key
        self.index = index
        self.reverse = reverse

    def __lt__(self, other: "_Keyed") -> bool:
        if self.key == other.key:
            return self.index < other.index
        return self.key > other.key if self.reverse else self.key < other.key


def _three_way(items: list[_Keyed]) -> list[_Keyed]:
    """三路分区递归：小于 / 等于 / 大于基准值三段。"""
    if len(items) < 2:
        return items
    pivot = items[len(items) // 2]
    less: list[_Keyed] = []
    equal: list[_Keyed] = []
    greater: list[_Keyed] = []
    for item in items:
        if item < pivot:
            less.append(item)
        elif pivot < item:
            greater.append(item)
        else:
            equal.append(item)
    return _three_way(less) + equal + _three_way(greater)


def quick_sort(
    seq: Sequence[T],
    *,
    key: Callable[[T], Any] | None = None,
    reverse: bool = False,
) -> list[T]:
    """三路分区快速排序，返回新列表。

    >>> quick_sort([3, 1, 2])
    [1, 2, 3]
    >>> quick_sort(["bb", "a", "ccc"], key=len)
    ['a', 'bb', 'ccc']
    >>> quick_sort([1, 3, 2], reverse=True)
    [3, 2, 1]
    """
    key_fn = key or (lambda value: value)
    items = [_Keyed(value, key_fn(value), i, reverse) for i, value in enumerate(seq)]
    return [item.value for item in _three_way(items)]


def _lomuto(items: list[_Keyed], lo: int, hi: int) -> int:
    """以 items[hi] 为基准分区，返回基准的最终位置。"""
    pivot = items[hi]
    i = lo
    for j in range(lo, hi):
        if items[j] < pivot:
            items[i], items[j] = items[j], items[i]
            i += 1
    items[i], items[hi] = items[hi], items[i]
    return i


def quick_sort_inplace(
    seq: MutableSequence[T],
    *,
    key: Callable[[T], Any] | None = None,
    reverse: bool = False,
    shuffle: bool = True,
) -> MutableSequence[T]:
    """Lomuto 分区的原地快速排序，返回同一序列对象。

    默认随机打乱以降低有序输入的最坏情况风险，传 shuffle=False 可关闭。

    >>> data = [3, 1, 2]
    >>> quick_sort_inplace(data)
    [1, 2, 3]
    >>> data
    [1, 2, 3]
    """
    key_fn = key or (lambda value: value)
    items = [_Keyed(value, key_fn(value), i, reverse) for i, value in enumerate(seq)]
    if shuffle:
        random.shuffle(items)

    stack = [(0, len(items) - 1)]
    while stack:
        lo, hi = stack.pop()
        while lo < hi:
            mid = _lomuto(items, lo, hi)
            # 先压入较长区间，保证栈深度为 O(log n)
            if mid - lo < hi - mid:
                stack.append((mid + 1, hi))
                hi = mid - 1
            else:
                stack.append((lo, mid - 1))
                lo = mid + 1

    for slot, item in enumerate(items):
        seq[slot] = item.value
    return seq


def _demo() -> None:
    data = [5, 2, 9, 1, 5, 6]
    print("原始:", data)
    print("quick_sort        :", quick_sort(data))
    print("quick_sort_inplace:", quick_sort_inplace(list(data)))


def _self_test() -> None:
    doctest.testmod()

    assert quick_sort([]) == []
    assert quick_sort([1]) == [1]
    assert quick_sort([2, 2, 1, 1, 3]) == [1, 1, 2, 2, 3]
    assert quick_sort([1, 2, 3, 4, 5]) == [1, 2, 3, 4, 5]
    assert quick_sort([1, 3, 2], reverse=True) == [3, 2, 1]

    # 稳定性：相等键保持原有相对顺序，与 sorted 一致
    pairs = [(1, "a"), (0, "b"), (1, "c"), (0, "d")]
    assert quick_sort(pairs, key=lambda p: p[0]) == sorted(pairs, key=lambda p: p[0])
    assert quick_sort(pairs, key=lambda p: p[0], reverse=True) == sorted(
        pairs, key=lambda p: p[0], reverse=True
    )

    # 原地版返回同一对象
    buf = [3, 1, 2]
    assert quick_sort_inplace(buf) is buf
    assert buf == [1, 2, 3]

    rng = random.Random(0)
    for _ in range(300):
        data = [rng.randint(-50, 50) for _ in range(rng.randint(0, 40))]
        assert quick_sort(data) == sorted(data)
        for reverse in (False, True):
            assert quick_sort(data, reverse=reverse) == sorted(data, reverse=reverse)
            assert quick_sort_inplace(list(data), reverse=reverse) == sorted(
                data, reverse=reverse
            )
        assert quick_sort_inplace(list(data), shuffle=False) == sorted(data)

    print("all tests passed")


if __name__ == "__main__":
    _demo()
    _self_test()
