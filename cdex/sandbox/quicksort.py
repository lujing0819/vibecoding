"""快速排序的两种实现：函数式三路分区与原地 Lomuto 分区。

问题引入
    给一个列表排序，最容易想到插入、选择、冒泡，平均 O(n^2)。
    快速排序改用"分治"：每轮选一个基准值（pivot），把序列分成
    "小于基准 / 等于基准 / 大于基准" 三段，再对两侧递归，平均 O(n log n)。

核心概念
    - pivot：分割序列的参照值，本文件取中间元素，避免有序输入立刻退化。
    - 三路分区：把相等元素单独成段，大量重复值时不会反复递归。
    - 原地分区（Lomuto）：只用一个游标把小于基准的元素往前挪，额外空间 O(1)。

复杂度与边界
    - 平均时间 O(n log n)，最坏 O(n^2)（基准始终取到极值）。
    - 函数式版额外空间 O(n)；原地版递归栈期望 O(log n)，最坏 O(n)。
    - 空列表、单元素、全部相等都能正确排序，不需要额外分支。

常见误区
    - 以为"原地"意味着更快：原地版省内存，但相等元素顺序会被打乱。
    - 用首元素当基准又不对输入打乱，遇到已排序数据会退化到 O(n^2)。
"""

from __future__ import annotations

import random
from typing import Any, Callable, Sequence, TypeVar

T = TypeVar("T")


def quick_sort(
    items: Sequence[T],
    *,
    key: Callable[[T], Any] | None = None,
    reverse: bool = False,
) -> list[T]:
    """函数式三路分区快速排序，返回新列表，不修改入参。

    参数：
        items: 任意序列，不会被修改。
        key: 排序依据，语义同内置 ``sorted``，每个元素只计算一次。
        reverse: 为 True 时降序。

    稳定性：相等元素保持原有相对顺序，降序时同样稳定。

    >>> quick_sort([3, 1, 2])
    [1, 2, 3]
    >>> quick_sort([3, 1, 2], reverse=True)
    [3, 2, 1]
    >>> quick_sort(["bb", "a", "ccc"], key=len)
    ['a', 'bb', 'ccc']
    >>> quick_sort([])
    []
    """
    key_func: Callable[[T], Any] = key or (lambda x: x)
    # 预先算好 key，保证每个元素只调用一次 key，也便于按 key 分区。
    keyed: list[tuple[Any, T]] = [(key_func(item), item) for item in items]
    return [item for _, item in _sort_keyed(keyed, reverse)]


def _sort_keyed(
    keyed: list[tuple[Any, T]], reverse: bool
) -> list[tuple[Any, T]]:
    """按 (key, 元素) 对做三路分区递归排序，返回新的对列表。"""
    if len(keyed) <= 1:
        return list(keyed)

    pivot = keyed[len(keyed) // 2][0]
    less: list[tuple[Any, T]] = []
    equal: list[tuple[Any, T]] = []
    greater: list[tuple[Any, T]] = []

    for pair in keyed:
        current = pair[0]
        if current == pivot:
            equal.append(pair)
        elif (current < pivot) != reverse:  # 降序时把"更小"的元素放到右侧
            less.append(pair)
        else:
            greater.append(pair)

    return _sort_keyed(less, reverse) + equal + _sort_keyed(greater, reverse)


def quick_sort_inplace(
    items: list[T],
    *,
    key: Callable[[T], Any] | None = None,
    reverse: bool = False,
    shuffle: bool = True,
) -> list[T]:
    """原地 Lomuto 分区快速排序，排序后返回同一个列表对象。

    参数：
        items: 待排序列表，会被直接修改。
        key: 排序依据，语义同内置 ``sorted``。
        reverse: 为 True 时降序。
        shuffle: 默认先随机打乱，降低已排序输入退化到 O(n^2) 的风险；
            需要可复现结果或刻意观察退化时传 False。

    稳定性：不保证相等元素的相对顺序。

    >>> data = [3, 1, 2]
    >>> quick_sort_inplace(data)
    [1, 2, 3]
    >>> data
    [1, 2, 3]
    """
    key_func: Callable[[T], Any] = key or (lambda x: x)

    if shuffle:
        random.shuffle(items)
    # key 与元素同步交换，避免 key 被重复计算或与元素错位。
    keys: list[Any] = [key_func(item) for item in items]

    def partition(low: int, high: int) -> int:
        """以 keys[high] 为基准分区，返回基准最终下标。"""
        pivot = keys[high]
        boundary = low
        for cursor in range(low, high):
            if (keys[cursor] < pivot) != reverse:
                items[boundary], items[cursor] = items[cursor], items[boundary]
                keys[boundary], keys[cursor] = keys[cursor], keys[boundary]
                boundary += 1
        items[boundary], items[high] = items[high], items[boundary]
        keys[boundary], keys[high] = keys[high], keys[boundary]
        return boundary

    # 显式栈代替递归，避免深递归触发 RecursionError。
    stack: list[tuple[int, int]] = [(0, len(items) - 1)]
    while stack:
        low, high = stack.pop()
        if low >= high:
            continue
        middle = partition(low, high)
        stack.append((low, middle - 1))
        stack.append((middle + 1, high))
    return items


def _demo() -> None:
    """打印一个可直接观察的排序示例。"""
    numbers = [5, 2, 9, 2, 7, 1]
    print("原始数据:", numbers)
    print("函数式升序:", quick_sort(numbers))
    print("函数式降序:", quick_sort(numbers, reverse=True))
    print("原列表未被修改:", numbers)

    words = ["pear", "fig", "banana", "kiwi"]
    print("按长度排序:", quick_sort(words, key=len))

    inplace = numbers[:]
    quick_sort_inplace(inplace, shuffle=False)
    print("原地排序:", inplace)


def _self_test() -> None:
    """doctest + 固定边界用例 + 随机对拍，全部与内置 sorted 对照。"""
    import doctest

    doctest.testmod()

    fixed_cases: list[list[int]] = [
        [],
        [1],
        [2, 1],
        [1, 2],
        [2, 2, 2],
        [3, 1, 3, 1, 2],
        list(range(20, 0, -1)),
        list(range(20)),
    ]
    for case in fixed_cases:
        assert quick_sort(case) == sorted(case), case
        assert quick_sort(case, reverse=True) == sorted(case, reverse=True), case

        copied = case[:]
        quick_sort_inplace(copied, shuffle=False)
        assert copied == sorted(case), case

        copied = case[:]
        quick_sort_inplace(copied, reverse=True)
        assert copied == sorted(case, reverse=True), case

    # key 排序：按字符串长度，相等长度保持原有顺序（稳定性）
    words = ["bb", "a", "ccc", "dd", "e"]
    assert quick_sort(words, key=len) == ["a", "e", "bb", "dd", "ccc"]
    assert quick_sort([{"v": 2}, {"v": 1}], key=lambda d: d["v"]) == [
        {"v": 1},
        {"v": 2},
    ]

    # 随机对拍：覆盖负数、重复值和不同长度
    rng = random.Random(20241203)
    for _ in range(300):
        size = rng.randint(0, 40)
        data = [rng.randint(-50, 50) for _ in range(size)]
        assert quick_sort(data) == sorted(data), data

        copied = data[:]
        quick_sort_inplace(copied)
        assert copied == sorted(data), data

    print("自测通过：doctest、固定用例与随机对拍均一致。")


if __name__ == "__main__":
    _demo()
    _self_test()