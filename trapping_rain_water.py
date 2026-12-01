"""接雨水（Trapping Rain Water，LeetCode 42）。

题意：
给定 n 个非负整数表示每个宽度为 1 的柱子的高度图，
计算按此排列的柱子，下雨之后能接多少雨水。

核心观察：
位置 i 处能积的水量 = min(i 左侧最高柱, i 右侧最高柱) - height[i]，
若该值小于 0 则取 0（柱子上方存不住水）。

三种主流解法：
1. trapping_rain_water_two_pointers —— 双指针，O(n) 时间 / O(1) 空间（推荐）；
2. trapping_rain_water_dp        —— 预处理左右最大高度，O(n) 时间 / O(n) 空间；
3. trapping_rain_water_stack     —— 单调递减栈，按“层”横向累加，O(n) 时间 / O(n) 空间。

补充一个暴力版本 trapping_rain_water_brute 便于对照理解，O(n^2)。
"""

from typing import List


# ------------------------------------------------------------------ 双指针


def trapping_rain_water_two_pointers(height: List[int]) -> int:
    """双指针：O(n) 时间，O(1) 空间。

    维护 left(0) 与 right(n-1) 两个指针，以及已知的左右两侧历史最高柱
    left_max / right_max。

    关键点：当 height[left] < height[right] 时，left 位置的水位只由
    left_max 决定——因为右侧至少存在一个不低于 height[right] 的柱子，
    即 min(左右最高) 一定由左侧决定，可以安全结算 left。
    """
    if not height:
        return 0

    left, right = 0, len(height) - 1
    left_max = right_max = 0
    total = 0

    while left < right:
        # 较矮的一侧才是瓶颈，先结算它
        if height[left] < height[right]:
            left_max = max(left_max, height[left])
            total += left_max - height[left]
            left += 1
        else:
            right_max = max(right_max, height[right])
            total += right_max - height[right]
            right -= 1

    return total


# ------------------------------------------------- 预处理左右最大值（动态规划）


def trapping_rain_water_dp(height: List[int]) -> int:
    """预处理前缀/后缀最大值：O(n) 时间，O(n) 空间。"""
    n = len(height)
    if n < 3:
        return 0

    left_max = [0] * n
    left_max[0] = height[0]
    for i in range(1, n):
        left_max[i] = max(left_max[i - 1], height[i])

    right_max = [0] * n
    right_max[-1] = height[-1]
    for i in range(n - 2, -1, -1):
        right_max[i] = max(right_max[i + 1], height[i])

    total = 0
    for i in range(n):
        total += min(left_max[i], right_max[i]) - height[i]
    return total


# ------------------------------------------------------------------ 单调栈


def trapping_rain_water_stack(height: List[int]) -> int:
    """单调递减栈：O(n) 时间，O(n) 空间。

    栈中保存下标，对应高度自栈底到栈顶递减。
    遇到比栈顶高的柱子时，弹出栈顶作为“凹槽底部”，
    用新的栈顶作左边界、当前柱子作右边界，按横向宽度累加这一层的水。
    """
    total = 0
    stack: List[int] = []  # 存下标，高度递减

    for i, h in enumerate(height):
        while stack and height[stack[-1]] < h:
            bottom = stack.pop()  # 凹槽底部
            if not stack:
                break  # 左边没有挡水的柱子，接不到水
            left = stack[-1]
            width = i - left - 1
            water_height = min(height[left], h) - height[bottom]
            total += width * water_height
        stack.append(i)

    return total


# -------------------------------------------------------------------- 暴力


def trapping_rain_water_brute(height: List[int]) -> int:
    """暴力：每个位置都左右各扫一遍，O(n^2)。仅用于对照，不用于生产。"""
    n = len(height)
    total = 0
    for i in range(1, n - 1):
        left_max = max(height[: i + 1])
        right_max = max(height[i:])
        total += min(left_max, right_max) - height[i]
    return total


if __name__ == "__main__":
    # 经典用例
    cases = [
        ([0, 1, 0, 2, 1, 0, 1, 3, 2, 1, 2, 1], 6),
        ([4, 2, 0, 3, 2, 5], 9),
        ([], 0),
        ([1], 0),
        ([2, 1], 0),
        ([0, 0, 0], 0),
        ([5, 4, 3, 2, 1], 0),  # 单调递减，接不到水
        ([1, 2, 3, 4, 5], 0),  # 单调递增，接不到水
        ([3, 0, 3], 3),
    ]

    for data, expected in cases:
        got = trapping_rain_water_two_pointers(data)
        assert got == expected, f"双指针: {data} -> {got}, 期望 {expected}"
        assert trapping_rain_water_dp(data) == expected, f"DP: {data} -> 结果不符"
        assert trapping_rain_water_stack(data) == expected, f"栈: {data} -> 结果不符"
        assert trapping_rain_water_brute(data) == expected, f"暴力: {data} -> 结果不符"

    print("固定用例全部通过")

    # 随机对拍：三种 O(n) 解法与暴力解法互相验证
    import random

    random.seed(0)
    for _ in range(200):
        n = random.randint(0, 30)
        data = [random.randint(0, 10) for _ in range(n)]
        expected = trapping_rain_water_brute(data)
        assert trapping_rain_water_two_pointers(data) == expected, data
        assert trapping_rain_water_dp(data) == expected, data
        assert trapping_rain_water_stack(data) == expected, data

    print("随机对拍 200 组全部通过")

    demo = [0, 1, 0, 2, 1, 0, 1, 3, 2, 1, 2, 1]
    print("示例高度图:", demo)
    print("能接雨水量:", trapping_rain_water_two_pointers(demo))