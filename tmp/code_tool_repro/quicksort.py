"""快速排序（Quicksort）的两种实现。

原理
----
快速排序采用分治（divide and conquer）思想：从序列中挑一个基准元素
（pivot），把其余元素按与基准的比较结果分成"小于 / 等于 / 大于"三部分，
再对"小于"和"大于"两部分递归（或迭代）执行同样的过程，最后依次拼接
"小于 + 等于 + 大于"，整体即为有序序列。本模块取中间位置的元素作基准。

两种实现
--------
* ``quick_sort``：函数式实现。不修改入参，返回新列表；采用 less /
  equal / greater 三段分区 + 递归拼接。
* ``quick_sort_inplace``：原地实现。Lomuto 分区 + 显式栈迭代（不用递归），
  默认先 ``random.shuffle`` 打乱，降低已排序 / 逆序输入退化的风险。

复杂度
------
* 平均时间复杂度：O(n log n)。
* 最坏时间复杂度：O(n^2)（每轮分区都极不均衡，例如基准总落在最边上）。
* 空间复杂度：``quick_sort`` 每层分区都新建列表，额外空间 O(n)，递归栈
  平均 O(log n)、最坏 O(n)；``quick_sort_inplace`` 需要 O(n) 的 KeyWrapper
  辅助列表，显式栈 O(log n)（最坏 O(n)），不需要额外的分区列表。

稳定性结论
----------
* ``quick_sort`` 在 ``reverse=False`` 时稳定：相等键的元素保持输入中的相对
  顺序。``reverse=True`` 是"先升序排好再整体反转"，相等键的相对顺序会被
  反转，因此降序时与 ``sorted(..., reverse=True)`` 的结果不同。
* ``quick_sort_inplace`` 使用 Lomuto 分区，不稳定；需要稳定性请用
  ``quick_sort``。
"""

from __future__ import annotations

import doctest
import random
import sys
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence, TypeVar

__all__ = [
    "KeyWrapper",
    "AttrComparator",
    "Person",
    "quick_sort",
    "quick_sort_inplace",
]

T = TypeVar("T")


class KeyWrapper:
    """把元素与它的排序键绑定在一起，比较时只看 ``sort_key``。

    key 参数只在包装阶段计算一次，之后的分区与比较全部作用在
    ``sort_key`` 上，最后用 ``value`` 还原原始元素。

        >>> KeyWrapper("bbb", 3) < KeyWrapper("a", 1)
        False
        >>> KeyWrapper("a", 1) == KeyWrapper("z", 1)
        True
    """

    __slots__ = ("value", "sort_key")

    def __init__(self, value: Any, sort_key: Any) -> None:
        self.value = value
        self.sort_key = sort_key

    def __lt__(self, other: KeyWrapper) -> bool:
        return self.sort_key < other.sort_key

    def __le__(self, other: KeyWrapper) -> bool:
        return self.sort_key <= other.sort_key

    def __gt__(self, other: KeyWrapper) -> bool:
        return self.sort_key > other.sort_key

    def __ge__(self, other: KeyWrapper) -> bool:
        return self.sort_key >= other.sort_key

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, KeyWrapper):
            return NotImplemented
        return self.sort_key == other.sort_key

    def __ne__(self, other: object) -> bool:
        equal = self.__eq__(other)
        if equal is NotImplemented:
            return equal
        return not equal

    def __repr__(self) -> str:
        return f"KeyWrapper(value={self.value!r}, sort_key={self.sort_key!r})"


class AttrComparator:
    """按属性名取键的可调用对象，可直接作为 ``key`` 参数使用。

    属性不存在时 ``getattr`` 会自然抛出 ``AttributeError``。

        >>> AttrComparator("age")(Person("Alice", 30))
        30
        >>> AttrComparator("age")
        AttrComparator('age')
    """

    __slots__ = ("attr",)

    def __init__(self, attr: str) -> None:
        self.attr = attr

    def __call__(self, obj: Any) -> Any:
        return getattr(obj, self.attr)

    def __repr__(self) -> str:
        return f"AttrComparator({self.attr!r})"


@dataclass
class Person:
    """示例数据类：先按年龄、年龄相同再按姓名比较。

        >>> Person("Bob", 30) < Person("Alice", 25)
        False
        >>> Person("Bob", 30) < Person("Alice", 30)
        False
        >>> Person("Bob", 30) < Person("Zoe", 40)
        True
        >>> Person("Alice", 30)
        Person(name='Alice', age=30)
    """

    name: str
    age: int

    def __lt__(self, other: Person) -> bool:
        if self.age != other.age:
            return self.age < other.age
        return self.name < other.name


def _sign(value: Any) -> int:
    """把比较器的返回值规范成 -1 / 0 / 1。"""
    return (value > 0) - (value < 0)


def _compare(
    a: KeyWrapper,
    b: KeyWrapper,
    cmp: Optional[Callable[[Any, Any], int]],
) -> int:
    """比较两个 KeyWrapper；给出 cmp 时用 cmp 比较它们的 sort_key。"""
    if cmp is None:
        if a.sort_key < b.sort_key:
            return -1
        if b.sort_key < a.sort_key:
            return 1
        return 0
    return _sign(cmp(a.sort_key, b.sort_key))


def _wrap(
    seq: Sequence[T], key: Optional[Callable[[T], Any]]
) -> list[KeyWrapper]:
    """包装成 KeyWrapper 列表，key 对每个元素只计算一次。"""
    if key is None:
        return [KeyWrapper(value, value) for value in seq]
    return [KeyWrapper(value, key(value)) for value in seq]


def _quick_sort_keyed(
    items: Sequence[KeyWrapper],
    cmp: Optional[Callable[[Any, Any], int]],
) -> list[KeyWrapper]:
    """取中间基准做三段分区递归排序，返回升序新列表。"""
    if len(items) <= 1:
        return list(items)
    pivot = items[len(items) // 2]
    less: list[KeyWrapper] = []
    equal: list[KeyWrapper] = []
    greater: list[KeyWrapper] = []
    for item in items:
        order = _compare(item, pivot, cmp)
        if order < 0:
            less.append(item)
        elif order > 0:
            greater.append(item)
        else:
            equal.append(item)
    return _quick_sort_keyed(less, cmp) + equal + _quick_sort_keyed(greater, cmp)


def quick_sort(
    seq: Sequence[T],
    *,
    key: Optional[Callable[[T], Any]] = None,
    cmp: Optional[Callable[[Any, Any], int]] = None,
    reverse: bool = False,
) -> list[T]:
    """函数式快速排序：返回新的有序列表，不修改入参。

    取中间元素为基准做 less / equal / greater 三段分区并递归拼接。
    ``key`` 语义同 ``sorted``，且每个元素只计算一次；``cmp(a, b)`` 是三路
    比较器（返回负数 / 0 / 正数），``key`` 与 ``cmp`` 同时给出时用 ``cmp``
    比较 ``sort_key``，只给 ``cmp`` 时直接比较元素。

    ``reverse=True`` 的实现是"先升序排好再整体反转"：这会让相等键的元素在
    降序结果中的相对顺序被整体反过来，所以降序时相等键的顺序与
    ``sorted(..., reverse=True)`` 不同；``reverse=False`` 时对相等键保持
    输入中的相对顺序（稳定）。

        >>> quick_sort([])
        []
        >>> quick_sort([42])
        [42]
        >>> quick_sort([4, 1, 3, 2])
        [1, 2, 3, 4]
        >>> quick_sort([5, 4, 3, 2, 1])
        [1, 2, 3, 4, 5]
        >>> quick_sort([3, 1, 2, 1, 3, 2])
        [1, 1, 2, 2, 3, 3]
        >>> quick_sort([7, 7, 7])
        [7, 7, 7]
        >>> quick_sort([-3, 0, -10, 5])
        [-10, -3, 0, 5]
        >>> quick_sort([2.5, -0.5, 3.0])
        [-0.5, 2.5, 3.0]
        >>> quick_sort(["pear", "apple", "fig"])
        ['apple', 'fig', 'pear']
        >>> quick_sort(["ccc", "a", "bb"], key=len)
        ['a', 'bb', 'ccc']
        >>> quick_sort(["Banana", "apple", "Cherry"], key=str.lower)
        ['apple', 'Banana', 'Cherry']
        >>> quick_sort([3, 1, 2], cmp=lambda a, b: (a > b) - (a < b))
        [1, 2, 3]
        >>> quick_sort([3, 1, 2], reverse=True)
        [3, 2, 1]
    """
    ordered = _quick_sort_keyed(_wrap(seq, key), cmp)
    values = [item.value for item in ordered]
    if reverse:
        values.reverse()
    return values


def _lomuto_partition(
    items: list[KeyWrapper],
    lo: int,
    hi: int,
    cmp: Optional[Callable[[Any, Any], int]],
) -> int:
    """Lomuto 分区：以 items[hi] 为基准，返回基准的最终下标。"""
    pivot = items[hi]
    i = lo
    for j in range(lo, hi):
        if _compare(items[j], pivot, cmp) < 0:
            items[i], items[j] = items[j], items[i]
            i += 1
    items[i], items[hi] = items[hi], items[i]
    return i


def quick_sort_inplace(
    seq: list[T],
    *,
    key: Optional[Callable[[T], Any]] = None,
    cmp: Optional[Callable[[Any, Any], int]] = None,
    reverse: bool = False,
    shuffle: bool = True,
) -> list[T]:
    """原地快速排序：修改并返回同一个列表对象。

    使用 Lomuto 分区 + 显式栈迭代。``shuffle=True``（默认）会先
    ``random.shuffle`` 打乱辅助列表，降低已排序 / 逆序输入退化的风险；
    ``shuffle=False`` 保持原序，结果确定。``key`` / ``cmp`` / ``reverse``
    语义同 ``quick_sort``：先把元素包装成 KeyWrapper 列表，排完再把原值写回
    原列表。

    Lomuto 分区不稳定，需要稳定结果请使用 ``quick_sort``。入参必须是可变的
    ``list``，传 tuple、str 等不可变序列会抛 ``TypeError``。

        >>> data = [3, 1, 2]
        >>> quick_sort_inplace(data, shuffle=False) is data
        True
        >>> data
        [1, 2, 3]
        >>> quick_sort_inplace([5, 4, 6])
        [4, 5, 6]
        >>> quick_sort_inplace([3, 1, 2], reverse=True, shuffle=False)
        [3, 2, 1]
        >>> quick_sort_inplace((1, 2))
        Traceback (most recent call last):
            ...
        TypeError: quick_sort_inplace 需要可变的 list 作为入参，收到不可变的 tuple；请改用 quick_sort(seq)，它返回新列表且不修改入参
    """
    if not isinstance(seq, list):
        raise TypeError(
            "quick_sort_inplace 需要可变的 list 作为入参，"
            f"收到不可变的 {type(seq).__name__}；"
            "请改用 quick_sort(seq)，它返回新列表且不修改入参"
        )

    items = _wrap(seq, key)
    if shuffle:
        random.shuffle(items)

    stack: list[tuple[int, int]] = [(0, len(items) - 1)] if items else []
    while stack:
        lo, hi = stack.pop()
        if lo >= hi:
            continue
        mid = _lomuto_partition(items, lo, hi, cmp)
        if mid - lo < hi - mid:
            stack.append((mid + 1, hi))
            stack.append((lo, mid - 1))
        else:
            stack.append((lo, mid - 1))
            stack.append((mid + 1, hi))

    values = [item.value for item in items]
    if reverse:
        values.reverse()
    for index, value in enumerate(values):
        seq[index] = value
    return seq


def _demo() -> None:
    """演示原地排序前后列表与函数式排序结果。"""
    data = [5, 3, 9, 1, 7, 3]
    print("原地排序前：", data)
    quick_sort_inplace(data, shuffle=False)
    print("原地排序后：", data)

    words = ["pear", "fig", "apple", "kiwi"]
    print("quick_sort(key=len)：", quick_sort(words, key=len))
    print("quick_sort(reverse=True)：", quick_sort([4, 1, 3, 2], reverse=True))
    print("函数式排序后原列表未变：", words)

    people = [Person("Bob", 30), Person("Alice", 25), Person("Cid", 30)]
    print("Person 按 age 排序：", quick_sort(people, key=AttrComparator("age")))


def _self_test() -> None:
    """先跑 doctest，再跑 16 组固定用例与 400 组随机对拍。"""
    result = doctest.testmod()
    if result.failed:
        print(f"doctest 失败：{result.failed} 个用例未通过")
        sys.exit(1)

    def sign_cmp(a: int, b: int) -> int:
        return (a > b) - (a < b)

    inplace_case = [5, 3, 9, 1]
    inplace_returned = quick_sort_inplace(inplace_case, shuffle=False)
    same_obj_case = [2, 1]
    same_obj_returned = quick_sort_inplace(same_obj_case, shuffle=False)

    cases: list[tuple[str, Any, Any]] = [
        ("空表", quick_sort([]), []),
        ("单元素", quick_sort([7]), [7]),
        ("两元素乱序", quick_sort([2, 1]), sorted([2, 1])),
        ("已排序", quick_sort([1, 2, 3, 4, 5]), [1, 2, 3, 4, 5]),
        ("逆序", quick_sort([9, 7, 5, 3, 1]), [1, 3, 5, 7, 9]),
        ("全相等", quick_sort([4, 4, 4, 4]), [4, 4, 4, 4]),
        ("大量重复", quick_sort([2, 1, 2, 1, 2, 1, 1, 2]), [1, 1, 1, 2, 2, 2, 2]),
        ("负数", quick_sort([-5, -1, -3, 0, 2]), sorted([-5, -1, -3, 0, 2])),
        ("浮点", quick_sort([2.5, -0.5, 1.5, 0.0]), [-0.5, 0.0, 1.5, 2.5]),
        (
            "字符串",
            quick_sort(["pear", "apple", "fig"]),
            sorted(["pear", "apple", "fig"]),
        ),
        (
            "key=len",
            quick_sort(["ccc", "a", "bb", "dddd"], key=len),
            ["a", "bb", "ccc", "dddd"],
        ),
        (
            "key=str.lower",
            quick_sort(["Banana", "apple", "Cherry"], key=str.lower),
            ["apple", "Banana", "Cherry"],
        ),
        ("cmp", quick_sort([3, 1, 2], cmp=sign_cmp), [1, 2, 3]),
        ("reverse=True", quick_sort([3, 1, 2, 5, 4], reverse=True), [5, 4, 3, 2, 1]),
        ("inplace shuffle=False", inplace_case, [1, 3, 5, 9]),
        (
            "inplace 返回同一对象",
            (inplace_returned is inplace_case, same_obj_returned is same_obj_case),
            (True, True),
        ),
    ]
    assert len(cases) == 16
    for label, actual, expected in cases:
        assert actual == expected, f"固定用例失败：{label}"

    rng = random.Random(20240607)
    for _ in range(400):
        length = rng.randint(0, 60)
        values = [rng.randint(-50, 50) for _ in range(length)]
        snapshot = list(values)

        assert quick_sort(values) == sorted(values), "quick_sort 结果错误"
        assert values == snapshot, "quick_sort 修改了入参"
        assert quick_sort(values, reverse=True) == sorted(
            values, reverse=True
        ), "quick_sort(reverse=True) 结果错误"
        assert values == snapshot, "quick_sort 修改了入参"

        plain = list(values)
        assert quick_sort_inplace(plain, shuffle=False) is plain
        assert plain == sorted(values), "quick_sort_inplace(shuffle=False) 结果错误"

        shuffled = list(values)
        assert quick_sort_inplace(shuffled) is shuffled
        assert shuffled == sorted(values), "quick_sort_inplace(shuffle=True) 结果错误"

        assert quick_sort(values, key=abs) == sorted(values, key=abs), "key=abs 错误"
        assert quick_sort(values, cmp=sign_cmp) == sorted(values), "cmp 错误"
        assert quick_sort(values, key=abs, cmp=sign_cmp) == sorted(
            values, key=abs
        ), "key + cmp 错误"

        words = [
            "".join(rng.choice("abcd") for _ in range(rng.randint(0, 5)))
            for _ in range(length % 9)
        ]
        assert quick_sort(words, key=len) == sorted(words, key=len), "key=len 错误"

    print("所有自测通过：doctest 25 个用例、固定用例 16 组、随机对拍 400 组")


if __name__ == "__main__":
    _demo()
    _self_test()