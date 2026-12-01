"""八皇后问题（N 皇后）求解。

原理：
在 N x N 棋盘上放 N 个皇后，要求任意两个皇后不同行、不同列、不在同一斜线。
按行逐行放置（每行恰好一个皇后），因此只需记录：
- cols：已占用的列；
- diag1：已占用的主对角线，满足 (row - col) 相同；
- diag2：已占用的副对角线，满足 (row + col) 相同。

某一行可放的位置 = 全部列 & ~cols & ~diag1 & ~diag2。
用回溯（DFS）尝试每个可行位置，走到第 N 行即得到一个解。

复杂度：解的数量随 N 超指数增长（N=8 时为 92 个解），但回溯剪枝让 N=8~12 秒解。
"""

from typing import Iterator, List, Optional

Position = tuple  # (row, col)


# ---------------------------------------------------------------- 位运算回溯


def solve_n_queens(n: int) -> Iterator[List[int]]:
    """生成 N 皇后全部解。

    每个解是长度 n 的列表，第 row 个元素表示该行皇后所在列号。
    """
    if n <= 0:
        return
    full = (1 << n) - 1
    cols: List[int] = []

    def dfs(cols_mask: int, diag1_mask: int, diag2_mask: int) -> Iterator[List[int]]:
        row = len(cols)
        if row == n:
            yield cols.copy()
            return

        # 1 表示该列/斜线可放；每次算完整体右移，实现斜线随行号平移
        available = full & ~(cols_mask | diag1_mask | diag2_mask)
        while available:
            bit = available & -available  # 取最低位的 1
            available ^= bit
            col = bit.bit_length() - 1
            cols.append(col)
            yield from dfs(
                cols_mask | bit,
                ((diag1_mask | bit) << 1) & full,
                (diag2_mask | bit) >> 1,
            )
            cols.pop()

    yield from dfs(0, 0, 0)


def count_n_queens(n: int) -> int:
    """只统计解的个数，比完整生成快很多。"""
    if n <= 0:
        return 0
    full = (1 << n) - 1

    def dfs(row: int, cols: int, diag1: int, diag2: int) -> int:
        if row == n:
            return 1
        available = full & ~(cols | diag1 | diag2)
        total = 0
        while available:
            bit = available & -available
            available ^= bit
            total += dfs(row + 1, cols | bit, (diag1 | bit) << 1, (diag2 | bit) >> 1)
        return total

    return dfs(0, 0, 0, 0)


# ------------------------------------------------------------ 便于理解的版本


def solve_n_queens_simple(n: int) -> List[List[int]]:
    """逐个位置试放的直观版本（用集合判冲突），返回全部解。"""
    solutions: List[List[int]] = []
    queens: List[int] = []
    used_cols: set = set()
    used_diag1: set = set()
    used_diag2: set = set()

    def backtrack(row: int) -> None:
        if row == n:
            solutions.append(queens.copy())
            return
        for col in range(n):
            if col in used_cols or (row - col) in used_diag1 or (row + col) in used_diag2:
                continue
            queens.append(col)
            used_cols.add(col)
            used_diag1.add(row - col)
            used_diag2.add(row + col)
            backtrack(row + 1)
            queens.pop()
            used_cols.discard(col)
            used_diag1.discard(row - col)
            used_diag2.discard(row + col)

    if n > 0:
        backtrack(0)
    return solutions


def solve_first(n: int) -> Optional[List[int]]:
    """只求第一个解，找到即返回，适合大 N。"""
    return next(solve_n_queens(n), None)


# -------------------------------------------------------------------- 打印


def format_board(solution: List[int]) -> str:
    """把解渲染成棋盘，'Q' 为皇后，'.' 为空位。"""
    n = len(solution)
    lines = []
    for row in range(n):
        lines.append(" ".join("Q" if solution[row] == col else "." for col in range(n)))
    return "\n".join(lines)


def is_valid(solution: List[int]) -> bool:
    """校验一个解的合法性，用于测试/自检。"""
    n = len(solution)
    if n == 0 or len(set(solution)) != n:
        return False
    if any(not 0 <= c < n for c in solution):
        return False
    diag1 = [row - col for row, col in enumerate(solution)]
    diag2 = [row + col for row, col in enumerate(solution)]
    return len(set(diag1)) == n and len(set(diag2)) == n


if __name__ == "__main__":
    n = 8

    solutions = solve_n_queens(n)
    first = next(solutions, None)
    print(f"{n} 皇后共 {count_n_queens(n)} 个解，第一个解（每行皇后所在列）：{first}")
    print(format_board(first))
    print()

    # 自检：解的个数、合法性、两种实现一致性
    expected = {1: 1, 2: 0, 3: 0, 4: 2, 5: 10, 6: 4, 7: 40, 8: 92}
    for size, cnt in expected.items():
        assert count_n_queens(size) == cnt, (size, count_n_queens(size), cnt)
        full = solve_n_queens_simple(size)
        assert len(full) == cnt, (size, len(full), cnt)
        assert all(is_valid(s) for s in full), size
    assert sorted(solve_n_queens(6)) == sorted(solve_n_queens_simple(6))
    print("自检通过：N=1..8 的解个数、合法性、两种实现结果一致")