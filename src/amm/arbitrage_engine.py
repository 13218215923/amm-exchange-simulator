from __future__ import annotations

from dataclasses import dataclass

from src.analytics.slippage import calculate_slippage_pct
from src.domain.exceptions import InsufficientBalanceError
from src.domain.pool import Pool


@dataclass(frozen=True)
class ArbitrageResult:
    """套利交易结果。"""

    direction: str
    amount_in: float
    amount_out: float
    fee: float
    profit: float
    execution_price: float
    market_price: float
    slippage_pct: float | None
    reserve_x_before: float
    reserve_y_before: float
    reserve_x_after: float
    reserve_y_after: float
    spot_price_before: float
    spot_price_after: float
    arbitrage_executed: bool


class ArbitrageEngine:
    """套利引擎：检测价格偏离并执行套利交易。

    套利原理：当 AMM 池内价格与外部市场价格存在差异时，套利者：
    1. 如果池内价格 < 市场价格（X 被低估）：从池内买入 X，在市场卖出 X
    2. 如果池内价格 > 市场价格（X 被高估）：从市场买入 X，在池内卖出 X

    触发条件：价格偏离必须覆盖手续费成本才有套利空间。
    """

    def __init__(self, pool: Pool) -> None:
        """绑定资金池实例。"""
        self.pool = pool

    def check_arbitrage_opportunity(self, market_price: float) -> tuple[bool, str, float]:
        """检查是否存在套利机会。

        Args:
            market_price: 外部市场价格（Y per X）

        Returns:
            (has_opportunity, direction, expected_profit)
            direction: 'x_to_y' 表示池内X高估，需要卖出X；'y_to_x' 表示池内X低估，需要买入X
        """
        if self.pool.reserve_x <= 0 or self.pool.reserve_y <= 0:
            return (False, "", 0.0)

        pool_price = self.pool.spot_price  # Y per X

        if market_price <= 0 or pool_price <= 0:
            return (False, "", 0.0)

        price_diff = abs(pool_price - market_price)
        min_profit_threshold = self.pool.fee_rate * market_price

        if price_diff < min_profit_threshold:
            return (False, "", 0.0)

        if pool_price > market_price:
            return (True, "x_to_y", price_diff - min_profit_threshold)
        else:
            return (True, "y_to_x", price_diff - min_profit_threshold)

    def calculate_arbitrage_amount(self, market_price: float) -> tuple[str, float, float]:
        """计算最优套利交易量。

        Args:
            market_price: 外部市场价格（Y per X）

        Returns:
            (direction, optimal_amount, expected_profit)
        """
        has_opportunity, direction, _ = self.check_arbitrage_opportunity(market_price)
        if not has_opportunity:
            return ("", 0.0, 0.0)

        pool_price = self.pool.spot_price
        k = self.pool.invariant
        fee_rate = self.pool.fee_rate

        if direction == "x_to_y":
            optimal_amount = self._calculate_sell_amount(pool_price, market_price, k, fee_rate)
        else:
            optimal_amount = self._calculate_buy_amount(pool_price, market_price, k, fee_rate)

        expected_profit = self._calculate_expected_profit(direction, optimal_amount, market_price)
        return (direction, optimal_amount, expected_profit)

    def _calculate_sell_amount(self, pool_price: float, market_price: float, k: float, fee_rate: float) -> float:
        """计算卖出X的最优套利量（池内X高估时）。"""
        r = market_price / pool_price
        if r >= 1:
            return 0.0

        a = 1 - fee_rate
        b = self.pool.reserve_x * (1 - r)
        c = -self.pool.reserve_x * self.pool.reserve_y * (1 - r) / pool_price

        discriminant = b**2 - 4 * a * c
        if discriminant < 0:
            return 0.0

        sqrt_disc = discriminant**0.5
        amount_x = (-b + sqrt_disc) / (2 * a)
        return max(0.0, amount_x)

    def _calculate_buy_amount(self, pool_price: float, market_price: float, k: float, fee_rate: float) -> float:
        """计算买入X的最优套利量（池内X低估时）。"""
        r = pool_price / market_price
        if r >= 1:
            return 0.0

        a = 1 - fee_rate
        b = self.pool.reserve_y * (1 - r)
        c = -self.pool.reserve_x * self.pool.reserve_y * (1 - r) * pool_price

        discriminant = b**2 - 4 * a * c
        if discriminant < 0:
            return 0.0

        sqrt_disc = discriminant**0.5
        amount_y = (-b + sqrt_disc) / (2 * a)
        return max(0.0, amount_y)

    def _calculate_expected_profit(self, direction: str, amount_in: float, market_price: float) -> float:
        """计算预期套利利润。"""
        if amount_in <= 0:
            return 0.0

        k = self.pool.invariant
        fee_rate = self.pool.fee_rate
        effective_in = amount_in * (1 - fee_rate)

        if direction == "x_to_y":
            new_reserve_x = self.pool.reserve_x + effective_in
            amount_out = self.pool.reserve_y - k / new_reserve_x
            profit = amount_out - amount_in * market_price
        else:
            new_reserve_y = self.pool.reserve_y + effective_in
            amount_out = self.pool.reserve_x - k / new_reserve_y
            profit = amount_out * market_price - amount_in

        return max(0.0, profit)

    def execute_arbitrage(self, market_price: float, max_amount: float | None = None) -> ArbitrageResult:
        """执行套利交易。

        Args:
            market_price: 外部市场价格（Y per X）
            max_amount: 最大套利金额限制（可选）

        Returns:
            ArbitrageResult 包含套利结果详情
        """
        has_opportunity, direction, _ = self.check_arbitrage_opportunity(market_price)
        if not has_opportunity:
            return ArbitrageResult(
                direction="",
                amount_in=0.0,
                amount_out=0.0,
                fee=0.0,
                profit=0.0,
                execution_price=0.0,
                market_price=market_price,
                slippage_pct=None,
                reserve_x_before=self.pool.reserve_x,
                reserve_y_before=self.pool.reserve_y,
                reserve_x_after=self.pool.reserve_x,
                reserve_y_after=self.pool.reserve_y,
                spot_price_before=self.pool.spot_price,
                spot_price_after=self.pool.spot_price,
                arbitrage_executed=False,
            )

        _, optimal_amount, expected_profit = self.calculate_arbitrage_amount(market_price)
        if max_amount is not None:
            amount_in = min(optimal_amount, max_amount)
        else:
            amount_in = optimal_amount

        if amount_in <= 0:
            return ArbitrageResult(
                direction="",
                amount_in=0.0,
                amount_out=0.0,
                fee=0.0,
                profit=0.0,
                execution_price=0.0,
                market_price=market_price,
                slippage_pct=None,
                reserve_x_before=self.pool.reserve_x,
                reserve_y_before=self.pool.reserve_y,
                reserve_x_after=self.pool.reserve_x,
                reserve_y_after=self.pool.reserve_y,
                spot_price_before=self.pool.spot_price,
                spot_price_after=self.pool.spot_price,
                arbitrage_executed=False,
            )

        reserve_x_before = self.pool.reserve_x
        reserve_y_before = self.pool.reserve_y
        spot_price_before = self.pool.spot_price
        fee = amount_in * self.pool.fee_rate
        effective_in = amount_in - fee
        k = self.pool.invariant

        if direction == "x_to_y":
            new_reserve_x = self.pool.reserve_x + effective_in
            amount_out = self.pool.reserve_y - k / new_reserve_x
            self.pool.reserve_x += amount_in
            self.pool.reserve_y -= amount_out
            theoretical_price = spot_price_before
        else:
            new_reserve_y = self.pool.reserve_y + effective_in
            amount_out = self.pool.reserve_x - k / new_reserve_y
            self.pool.reserve_y += amount_in
            self.pool.reserve_x -= amount_out
            theoretical_price = 1 / spot_price_before if spot_price_before not in (0, float("inf")) else float("inf")

        execution_price = amount_out / amount_in
        slippage_pct = calculate_slippage_pct(theoretical_price, execution_price)
        spot_price_after = self.pool.spot_price
        profit = self._calculate_expected_profit(direction, amount_in, market_price)

        return ArbitrageResult(
            direction=direction,
            amount_in=amount_in,
            amount_out=amount_out,
            fee=fee,
            profit=profit,
            execution_price=execution_price,
            market_price=market_price,
            slippage_pct=slippage_pct,
            reserve_x_before=reserve_x_before,
            reserve_y_before=reserve_y_before,
            reserve_x_after=self.pool.reserve_x,
            reserve_y_after=self.pool.reserve_y,
            spot_price_before=spot_price_before,
            spot_price_after=spot_price_after,
            arbitrage_executed=True,
        )