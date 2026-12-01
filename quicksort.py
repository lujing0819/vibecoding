"""快速排序实现（原地排序 + 递归分治）。

原理：
1. 取一个基准元素 pivot；
2. 把小于基准的放到左边，大于等于基准的放到右边（分区）；
3. 对左右两个子区间递归排序。

平均时间复杂度 O(n log n)，最坏 O(n^2)（已排序且基准取端点时），
空间复杂度 O(log n)（递归栈）。
"""

import random
from typing import List, Optional


def quicksort(nums: List[int], left: int = 0, right: Optional[int] = None) -> List[int]:
    """对 nums 原地快速排序，返回同一个列表方便链式调用。"""
    if right is None:
        right = len(nums) - 1
    if left >= right:
        return nums

    # 选区间的中间元素作基准，避免有序输入退化为最坏情况
    mid = (left + right) // 2
    nums[left], nums[mid] = nums[mid], nums[left]
    pivot = nums[left]

    i, j = left, right
    while i < j:
        # 先从右往左找第一个小于基准的元素
        while i < j and nums[j] >= pivot:
            j -= 1
        # 再从左往右找第一个大于等于基准的元素
        while i < j and nums[i] <= pivot:
            i += 1
        if i < j:
            nums[i], nums[j] = nums[j], nums[i]

    # i == j 时，i 位置即为基准的最终位置
    nums[left], nums[i] = nums[i], nums[left]

    quicksort(nums, left, i - 1)
    quicksort(nums, i + 1, right)
    return nums


def quicksort_simple(nums: List[int]) -> List[int]:
    """便于理解的简洁版本（非原地，返回新列表）。"""
    if len(nums) <= 1:
        return nums
    pivot = nums[len(nums) // 2]
    less = [x for x in nums if x < pivot]
    equal = [x for x in nums if x == pivot]
    greater = [x for x in nums if x > pivot]
    return quicksort_simple(less) + equal + quicksort_simple(greater)


def _self_test() -> None:
    """自测：边界用例 + 与 sorted() 随机对拍。"""
    # 边界用例
    for case in ([], [1], [2, 1], [3, 3, 1, 3], [5, 4, 3, 2, 1], [7] * 5):
        got = quicksort(case.copy())
        assert got == sorted(case), f"原地快排失败: {case} -> {got}"
        got = quicksort_simple(case)
        assert got == sorted(case), f"简洁快排失败: {case} -> {got}"

    # 随机对拍
    rng = random.Random(0)
    for _ in range(3000):
        data = [rng.randint(-50, 50) for _ in range(rng.randint(0, 40))]
        got = quicksort(data.copy())
        assert got == sorted(data), f"原地快排失败: {data} -> {got}"
        got = quicksort_simple(data)
        assert got == sorted(data), f"简洁快排失败: {data} -> {got}"

    print("边界用例与随机对拍全部通过")


if __name__ == "__main__":
    data = [2, 3, 4, 8, 1, 2, 5]

    print("原始数组:", data)
    print("原地快排:", quicksort(data.copy()))
    print("简洁快排:", quicksort_simple(data))

    _self_test()