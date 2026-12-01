"""快速排序的三种写法（练习用，零第三方依赖）。

原理
----
快速排序是典型的分治算法：先从序列中挑一个“基准”（pivot），再把其余元素按与
基准的大小关系分到两侧（本模块的函数式版本用 less / equal / greater 三路分区，
并取中间元素作基准），然后对两侧重复同样的过程，直到子序列长度不足两个元素。

复杂度
------
* 平均时间复杂度：O(n log n)（每轮分区大致把序列均分）；
* 最坏时间复杂度：O(n^2)（每轮分区都退化为一侧为空，例如对已排序数据取首元素
  作基准）；
* 空间复杂度：函数式三路分区版本需要 O(n) 的辅助列表存放三个桶，另有递归栈
  O(log n) 平均 / O(n) 最坏；原地版本只有显式栈带来的 O(log n) 平均辅助空间。

稳定性
------
* ``quick_sort``：按原顺序把元素放进 less / equal / greater 三个桶，因此在
  ``reverse=False`` 时是**稳定**的，相等键保持原有相对顺序；
* ``quick_sort_inplace``：Lomuto 分区靠原地交换实现，**不稳定**，相等键的相对
  顺序可能改变；
* ``quick_sort_simple``：仅用于教学演示，同样不稳定。

三个公开函数的用法见各自的 doctest。
"""

from __future__ import annotations

import doctest
import random
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

T = TypeVar("T")
K = TypeVar("K")

__all__ = ["quick_sort", "quick_sort_inplace", "quick_sort_simple"]


class _SortKey:
    """把元素与其比较键绑定在一起，保证 ``key`` 对每个元素只计算一次。

    ``key`` 为 ``None`` 时直接使用元素本身作为键；公开函数在无 ``key`` 时会完全
    绕过本包装类，改用元素自身的 ``<`` 比较，从而不改变原有语义。
    """

    __slots__ = ("obj", "value")

    def __init__(self, obj: Any, key: Callable[[Any], Any] | None) -> None:
        self.obj = obj
        self.value = obj if key is None else key(obj)

    def __lt__(self, other: _SortKey) -> bool:
        return self.value < other.value

    def __eq__(self, other: object) -> Any:
        if isinstance(other, _SortKey):
            return self.value == other.value
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self.value)

    def __repr__(self) -> str:
        return f"_SortKey(obj={self.obj!r}, value={self.value!r})"


def _make_less(reverse: bool) -> Callable[[Any, Any], bool]:
    """返回“严格小于”判定函数，``reverse=True`` 时把大小关系翻转。"""
    if reverse:
        def less(a: Any, b: Any) -> bool:
            return b < a
    else:
        def less(a: Any, b: Any) -> bool:
            return a < b
    return less


def _three_way_sort(data: list[Any], less: Callable[[Any, Any], bool]) -> None:
    """对 ``data`` 原地做三路快速排序（less / equal / greater，中间元素作基准）。"""
    if len(data) < 2:
        return
    pivot = data[len(data) // 2]
    lower: list[Any] = []
    equal: list[Any] = []
    upper: list[Any] = []
    for item in data:
        if less(item, pivot):
            lower.append(item)
        elif less(pivot, item):
            upper.append(item)
        else:
            equal.append(item)
    _three_way_sort(lower, less)
    _three_way_sort(upper, less)
    data[:] = lower + equal + upper


def _lomuto_sort(
    data: list[Any],
    less: Callable[[Any, Any], bool],
    shuffle: bool,
) -> None:
    """Lomuto 分区 + 显式栈的原地快速排序（不保证相等键的相对顺序）。"""
    if shuffle and len(data) > 1:
        random.shuffle(data)
    stack: list[tuple[int, int]] = [(0, len(data) - 1)]
    while stack:
        lo, hi = stack.pop()
        while lo < hi:
            pivot = data[hi]
            border = lo
            for j in range(lo, hi):
                if less(data[j], pivot):
                    data[border], data[j] = data[j], data[border]
                    border += 1
            data[border], data[hi] = data[hi], data[border]
            # 小区间继续走循环（等价于尾递归），大区间压栈，栈深保持 O(log n)。
            if border - lo < hi - border:
                stack.append((border + 1, hi))
                hi = border - 1
            else:
                stack.append((lo, border - 1))
                lo = border + 1


def quick_sort(
    items: Sequence[T],
    *,
    key: Callable[[T], Any] | None = None,
    reverse: bool = False,
) -> list[T]:
    """三路分区的函数式快速排序，返回新列表且不修改入参。

    ``key`` 语义同内置 ``sorted``，每个元素的比较键只计算一次；``reverse=False``
    时结果是稳定的（相等键保持原有相对顺序）。

    >>> quick_sort([3, 1, 2])
    [1, 2, 3]
    >>> quick_sort([])
    []
    >>> quick_sort(["ccc", "a", "bb"], key=len)
    ['a', 'bb', 'ccc']
    >>> quick_sort([1, 3, 2], reverse=True)
    [3, 2, 1]
    >>> data = [3, 1, 2]
    >>> quick_sort(data)
    [1, 2, 3]
    >>> data
    [3, 1, 2]
    """
    less = _make_less(reverse)
    if key is None:
        plain: list[T] = list(items)
        _three_way_sort(plain, less)
        return plain
    wrapped = [_SortKey(item, key) for item in items]
    _three_way_sort(wrapped, less)
    return [item.obj for item in wrapped]


def quick_sort_inplace(
    items: list[T],
    *,
    key: Callable[[T], Any] | None = None,
    reverse: bool = False,
    shuffle: bool = True,
) -> list[T]:
    """Lomuto 分区 + 显式栈的原地快速排序，返回同一个列表对象。

    使用显式栈而非递归，因此不会因为递归深度过深而抛出 ``RecursionError``。
    ``shuffle=True`` 时先用 ``random.shuffle`` 打乱输入，降低已排序 / 逆序输入
    退化成 O(n^2) 的风险；传 ``shuffle=False`` 可关闭打乱（便于复现）。

    该实现**不保证**相等键的相对顺序（不稳定）。

    >>> quick_sort_inplace([3, 1, 2], shuffle=False)
    [1, 2, 3]
    >>> quick_sort_inplace([("b", 2), ("a", 1)], key=lambda p: p[1], shuffle=False)
    [('a', 1), ('b', 2)]
    >>> nums = [2, 1, 3]
    >>> quick_sort_inplace(nums, shuffle=False) is nums
    True
    >>> nums
    [1, 2, 3]
    >>> quick_sort_inplace([1, 2, 3], reverse=True, shuffle=False)
    [3, 2, 1]
    """
    if not isinstance(items, list):
        raise TypeError("quick_sort_inplace 需要 list 才能原地修改")
    less = _make_less(reverse)
    if key is None:
        _lomuto_sort(items, less, shuffle)
        return items
    wrapped = [_SortKey(item, key) for item in items]
    _lomuto_sort(wrapped, less, shuffle)
    items[:] = [item.obj for item in wrapped]
    return items


def quick_sort_simple(items: Sequence[T]) -> list[T]:
    """教学用极简快速排序：取首元素为基准的列表推导式写法。

    .. warning::
        仅用于教学演示。每轮固定取首元素作基准，分区可能极不均衡；在**已排序**
        （或逆序）数据上会退化成 O(n^2) 时间复杂度，并可能因递归过深抛出
        ``RecursionError``。实际项目请使用 :func:`quick_sort` 或
        :func:`quick_sort_inplace`。

    >>> quick_sort_simple([3, 1, 2])
    [1, 2, 3]
    >>> quick_sort_simple([])
    []
    >>> quick_sort_simple([2, 1, 2, 1])
    [1, 1, 2, 2]
    """
    values = list(items)
    if len(values) <= 1:
        return values
    pivot = values[0]
    rest = values[1:]
    return (
        quick_sort_simple([x for x in rest if x < pivot])
        + [x for x in rest if x == pivot]
        + [pivot]
        + quick_sort_simple([x for x in rest if x > pivot])
    )


def _demo() -> None:
    """展示原地排序前后的对比，以及带 ``key`` 的函数式排序结果。"""
    before = [9, -3, 4, 0, 4, 27, 5]
    numbers = list(before)
    returned = quick_sort_inplace(numbers, shuffle=False)
    print("原地排序演示（quick_sort_inplace）")
    print(f"  排序前: {before}")
    print(f"  排序后: {numbers}")
    print(f"  返回的是同一个列表对象: {returned is numbers}")

    people = [("bob", 30), ("amy", 25), ("cid", 30)]
    print("函数式排序演示（quick_sort）")
    print(f"  原始数据: {people}")
    print(f"  按年龄排序: {quick_sort(people, key=lambda p: p[1])}")
    print(f"  按年龄降序: {quick_sort(people, key=lambda p: p[1], reverse=True)}")


def _self_test() -> None:
    """先跑 doctest，再校验固定用例，最后与内置 ``sorted`` 随机对拍。"""
    outcome = doctest.testmod(verbose=False)
    assert outcome.failed == 0, f"doctest 失败 {outcome.failed} 个"

    # 固定用例：空列表、单元素、重复元素、已排序、逆序、负数、字符串、key、reverse
    assert quick_sort([]) == []
    assert quick_sort([7]) == [7]
    assert quick_sort([3, 1, 3, 2, 1, 3]) == [1, 1, 2, 3, 3, 3]
    assert quick_sort([1, 2, 3, 4, 5]) == [1, 2, 3, 4, 5]
    assert quick_sort([5, 4, 3, 2, 1]) == [1, 2, 3, 4, 5]
    assert quick_sort([0, -5, 3, -1]) == [-5, -1, 0, 3]
    assert quick_sort(["pear", "apple", "fig"]) == ["apple", "fig", "pear"]

    people = [("bob", 30), ("amy", 25), ("cid", 30)]
    expected = [("amy", 25), ("bob", 30), ("cid", 30)]
    assert quick_sort(people, key=lambda p: p[1]) == expected  # 稳定：bob 在 cid 前
    assert quick_sort([1, 2, 3, 4], reverse=True) == [4, 3, 2, 1]

    fixed = [
        ([], []),
        ([7], [7]),
        ([3, 1, 3, 2, 1, 3], [1, 1, 2, 3, 3, 3]),
        ([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]),
        ([5, 4, 3, 2, 1], [1, 2, 3, 4, 5]),
        ([0, -5, 3, -1], [-5, -1, 0, 3]),
        (["pear", "apple", "fig"], ["apple", "fig", "pear"]),
    ]
    for data, want in fixed:
        snapshot = list(data)
        assert quick_sort_inplace(data, shuffle=False) == want, f"原地排序错误: {data}"
        assert quick_sort(data) == want
        assert data == snapshot, "quick_sort 不应修改入参"

    assert quick_sort_inplace([4, 1, 3], reverse=True, shuffle=False) == [4, 3, 1]
    assert quick_sort_inplace(list(people), key=lambda p: p[1], shuffle=False) == expected

    # 300 组随机列表与内置 sorted 对拍
    rng = random.Random(20240607)
    words = ["a", "bb", "ccc", "dd"]
    for _ in range(300):
        size = rng.randint(0, 40)
        data = [rng.randint(-20, 20) for _ in range(size)]
        snapshot = list(data)

        assert quick_sort(data) == sorted(data)
        assert quick_sort(data, reverse=True) == sorted(data, reverse=True)
        assert data == snapshot, "quick_sort 不应修改入参"

        texts = [rng.choice(words) for _ in range(size)]
        assert quick_sort(texts, key=len) == sorted(texts, key=len)
        assert quick_sort(texts, key=len, reverse=True) == sorted(texts, key=len, reverse=True)

        target = list(data)
        returned = quick_sort_inplace(target, reverse=True)
        assert returned is target, "quick_sort_inplace 应返回同一列表对象"
        assert target == sorted(data, reverse=True)
        assert data == snapshot, "quick_sort_inplace 不应修改传入的其他列表"

        texts_target = list(texts)
        assert quick_sort_inplace(texts_target, key=len) is texts_target
        assert texts_target == sorted(texts, key=len)

        sample = [rng.choice(words) for _ in range(size)]
        assert quick_sort_simple(sample) == sorted(sample)

    print("自测全部通过：doctest + 固定用例 + 300 组随机对拍")


if __name__ == "__main__":
    _demo()
    _self_test()