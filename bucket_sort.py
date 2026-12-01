"""桶排序实现（分桶 + 桶内插入排序）。

原理：
1. 找出待排关键值的最小值 lo 和最大值 hi，把 [lo, hi] 均匀切成 k 个区间（桶）；
2. 按下标把每个元素放进对应桶里：idx = (x - lo) / (hi - lo) * k（越界夹到 k-1）；
3. 对每个桶内部单独排序（这里用插入排序，数据少时最快且稳定）；
4. 按桶的顺序把元素依次倒回，得到有序结果。

时间复杂度：平均 O(n + k + n log(n/k))，接近 O(n)；
最坏 O(n^2)（所有元素落进同一个桶，退化为桶内插入排序）。
空间复杂度：O(n + k)。

关键点：
- 用 min/max 归一化映射，因此负数、浮点数都能处理，不会像“只除以 max”那样把负数挤进 0 号桶；
- 所有关键值相等（hi == lo）时直接返回，否则会除零；
- 桶内用插入排序而非 sorted()，且同值元素一定落进同一个桶、按原顺序写入结果，
  因此算法整体是稳定的（相同关键值的元素保持原有相对顺序）。
"""

import random
from typing import Any, Callable, List, Optional, Sequence


def _insertion_sort(bucket: List[Any], key: Callable[[Any], float]) -> None:
    """按 key 对单个桶原地插入排序（元素少时比快排更快，且天然稳定）。"""
    for i in range(1, len(bucket)):
        current = bucket[i]
        current_key = key(current)
        j = i - 1
        while j >= 0 and key(bucket[j]) > current_key:
            bucket[j + 1] = bucket[j]
            j -= 1
        bucket[j + 1] = current


def bucket_sort(
    items: Sequence[Any],
    bucket_count: Optional[int] = None,
    key: Optional[Callable[[Any], float]] = None,
) -> List[Any]:
    """桶排序，返回新的有序列表（不修改入参）。

    items: 待排序序列；元素可以是数值，也可以是任意对象（配合 key 使用）。
    bucket_count: 桶的数量，默认取 len(items)，即平均每个桶 1 个元素。
    key: 取关键值的函数，默认元素本身；要求关键值为 int / float。
    """
    data = list(items)
    n = len(data)
    if n <= 1:
        return data

    if key is None:
        key = lambda x: x  # noqa: E731 —— 局部默认 key，保持签名简洁

    if bucket_count is None:
        bucket_count = n
    bucket_count = max(1, bucket_count)

    keys = [key(x) for x in data]
    lo, hi = min(keys), max(keys)
    if lo == hi:
        # 所有关键值相等，无需分桶，直接返回拷贝（天然稳定）
        return data

    buckets: List[List[Any]] = [[] for _ in range(bucket_count)]
    span = hi - lo
    for x, k in zip(data, keys):
        # 归一化到 [0, bucket_count)，浮点误差可能得到 bucket_count，故夹紧上界
        idx = int((k - lo) / span * bucket_count)
        if idx >= bucket_count:
            idx = bucket_count - 1
        buckets[idx].append(x)

    result: List[Any] = []
    for bucket in buckets:
        if bucket:
            _insertion_sort(bucket, key)
            result.extend(bucket)
    return result


def bucket_sort_unit(items: Sequence[float], bucket_count: Optional[int] = None) -> List[float]:
    """经典教材版：要求输入全部落在 [0, 1) 区间，桶下标直接取 int(x * k)。

    仅用于对照理解“值与桶下标一一对应”的原始思路，
    实际使用请优先选 bucket_sort（它对取值范围没有要求）。
    """
    data = list(items)
    n = len(data)
    if n <= 1:
        return data

    if bucket_count is None:
        bucket_count = n
    bucket_count = max(1, bucket_count)

    buckets: List[List[float]] = [[] for _ in range(bucket_count)]
    for x in data:
        if not 0 <= x < 1:
            raise ValueError(f"bucket_sort_unit 只接受 [0, 1) 区间的值，收到: {x!r}")
        idx = min(int(x * bucket_count), bucket_count - 1)
        buckets[idx].append(x)

    result: List[float] = []
    for bucket in buckets:
        if bucket:
            _insertion_sort(bucket, lambda v: v)
            result.extend(bucket)
    return result


def bucket_sort_inplace(
    items: List[Any],
    bucket_count: Optional[int] = None,
    key: Optional[Callable[[Any], float]] = None,
) -> List[Any]:
    """原地版本：把排序结果写回 items，并返回同一个列表方便链式调用。"""
    items[:] = bucket_sort(items, bucket_count=bucket_count, key=key)
    return items


def _self_test() -> None:
    """自测：边界用例 + 随机对拍（整数 / 浮点 / 负数）+ 稳定性验证。"""
    # 边界用例
    for case in ([], [1], [2, 1], [3, 3, 1, 3], [5, 4, 3, 2, 1], [7] * 5, [-5, -1, -3]):
        got = bucket_sort(case)
        assert got == sorted(case), f"桶排序失败: {case} -> {got}"
        got = bucket_sort(case, bucket_count=3)
        assert got == sorted(case), f"指定桶数失败: {case} -> {got}"
        clone = list(case)
        assert bucket_sort_inplace(clone) == sorted(case), f"原地版本失败: {case}"
        assert clone == sorted(case), f"原地版本未写回: {case}"

    # 随机整数对拍（含负数与大量重复）
    rng = random.Random(0)
    for _ in range(2000):
        data = [rng.randint(-50, 50) for _ in range(rng.randint(0, 60))]
        assert bucket_sort(data) == sorted(data), f"整数对拍失败: {data}"

    # 随机浮点对拍
    for _ in range(2000):
        data = [round(rng.uniform(-100, 100), 4) for _ in range(rng.randint(0, 60))]
        assert bucket_sort(data) == sorted(data), f"浮点对拍失败: {data}"

    # 桶数为 1（退化为单桶插入排序）
    data = [rng.randint(-20, 20) for _ in range(30)]
    assert bucket_sort(data, bucket_count=1) == sorted(data), "单桶用例失败"

    # [0, 1) 教材版本
    for _ in range(1000):
        data = [rng.random() for _ in range(rng.randint(0, 60))]
        assert bucket_sort_unit(data) == sorted(data), f"unit 版本对拍失败: {data}"

    # 稳定性：按 key 排序后，相同 key 的元素保持原有先后顺序
    pairs = [(2, "a"), (1, "b"), (2, "c"), (1, "d"), (2, "e")]
    got = bucket_sort(pairs, key=lambda p: p[0])
    assert [p[0] for p in got] == [1, 1, 2, 2, 2], f"key 排序结果错误: {got}"
    assert [p[1] for p in got] == ["b", "d", "a", "c", "e"], f"排序不稳定: {got}"

    print("边界用例、随机对拍与稳定性检查全部通过")


if __name__ == "__main__":
    data = [2, 3, 4, 8, 1, 2, 5]

    print("原始数组:", data)
    print("桶排序（默认桶数）:", bucket_sort(data))
    print("桶排序（3 个桶）  :", bucket_sort(data, bucket_count=3))
    print("浮点示例          :", bucket_sort([0.42, 0.32, 0.93, 0.11, 0.55]))
    print("负数示例          :", bucket_sort([-3, 0, -7, 12, -3]))
    print("原地版本          :", bucket_sort_inplace(data.copy()))

    _self_test()