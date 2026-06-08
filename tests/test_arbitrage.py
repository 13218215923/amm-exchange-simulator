"""套利功能测试用例。"""

import pytest
from src.amm.arbitrage_engine import ArbitrageEngine
from src.domain.pool import Pool
from src.domain.user import User
from src.simulator.engine import SimulatorEngine
from src.simulator.event import Event, EventType


class TestArbitrageEngine:
    """测试套利引擎核心功能。"""

    def test_check_arbitrage_opportunity_no_opportunity(self):
        """测试当价格无偏离时不触发套利。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        arbitrage_engine = ArbitrageEngine(pool)
        
        has_opportunity, direction, profit = arbitrage_engine.check_arbitrage_opportunity(1.0)
        assert not has_opportunity
        assert direction == ""
        assert profit == 0.0

    def test_check_arbitrage_opportunity_x_overpriced(self):
        """测试当池内X被高估时的套利机会。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        arbitrage_engine = ArbitrageEngine(pool)
        
        has_opportunity, direction, profit = arbitrage_engine.check_arbitrage_opportunity(0.9)
        assert has_opportunity
        assert direction == "x_to_y"
        assert profit > 0

    def test_check_arbitrage_opportunity_x_underpriced(self):
        """测试当池内X被低估时的套利机会。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        arbitrage_engine = ArbitrageEngine(pool)
        
        has_opportunity, direction, profit = arbitrage_engine.check_arbitrage_opportunity(1.1)
        assert has_opportunity
        assert direction == "y_to_x"
        assert profit > 0

    def test_execute_arbitrage_no_opportunity(self):
        """测试无套利机会时不执行交易。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        arbitrage_engine = ArbitrageEngine(pool)
        
        result = arbitrage_engine.execute_arbitrage(1.0)
        assert not result.arbitrage_executed
        assert result.amount_in == 0.0
        assert result.amount_out == 0.0

    def test_execute_arbitrage_x_overpriced(self):
        """测试执行X高估时的套利交易。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        arbitrage_engine = ArbitrageEngine(pool)
        
        result = arbitrage_engine.execute_arbitrage(0.9)
        assert result.arbitrage_executed
        assert result.direction == "x_to_y"
        assert result.amount_in > 0
        assert result.amount_out > 0
        assert result.profit >= 0


class TestArbitrageSimulation:
    """测试套利事件在仿真引擎中的集成。"""

    def test_arbitrage_event_processing(self):
        """测试套利事件处理流程。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        users = {"arbitrageur": User(user_id="arbitrageur", balance_x=500, balance_y=500)}
        
        engine = SimulatorEngine(pool, users)
        
        arbitrage_event = Event(
            timestamp=1.0,
            event_id=1,
            event_type=EventType.ARBITRAGE,
            user_id="arbitrageur",
            payload={"market_price": 0.9}
        )
        
        engine.schedule(arbitrage_event)
        result = engine.run()
        
        assert len(result.records) == 1
        record = result.records[0]
        assert record.event_type == "arbitrage"
        assert record.direction == "x_to_y"
        assert record.amount_in > 0

    def test_arbitrage_executes_in_correct_direction(self):
        """测试套利事件按正确方向执行（当X被低估时买入X）。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        
        users = {"arbitrageur": User(user_id="arbitrageur", balance_x=0, balance_y=500)}
        engine = SimulatorEngine(pool, users)
        
        arbitrage_event = Event(
            timestamp=1.0,
            event_id=1,
            event_type=EventType.ARBITRAGE,
            user_id="arbitrageur",
            payload={"market_price": 1.2}
        )
        
        engine.schedule(arbitrage_event)
        result = engine.run()
        
        record = result.records[0]
        assert record.event_type == "arbitrage"
        assert record.direction == "y_to_x"
        assert result.users["arbitrageur"].balance_x > 0

    def test_arbitrage_insufficient_balance(self):
        """测试套利者余额不足时抛出异常。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        users = {"arbitrageur": User(user_id="arbitrageur", balance_x=0, balance_y=0)}
        
        engine = SimulatorEngine(pool, users)
        
        arbitrage_event = Event(
            timestamp=1.0,
            event_id=1,
            event_type=EventType.ARBITRAGE,
            user_id="arbitrageur",
            payload={"market_price": 0.5}
        )
        
        engine.schedule(arbitrage_event)
        
        from src.domain.exceptions import InsufficientBalanceError
        with pytest.raises(InsufficientBalanceError):
            engine.run()

    def test_arbitrage_with_max_amount(self):
        """测试设置最大套利金额限制。"""
        pool = Pool(reserve_x=1000, reserve_y=1000, fee_rate=0.003)
        users = {"arbitrageur": User(user_id="arbitrageur", balance_x=1000, balance_y=1000)}
        
        engine = SimulatorEngine(pool, users)
        
        arbitrage_event = Event(
            timestamp=1.0,
            event_id=1,
            event_type=EventType.ARBITRAGE,
            user_id="arbitrageur",
            payload={"market_price": 0.8, "max_amount": 100.0}
        )
        
        engine.schedule(arbitrage_event)
        result = engine.run()
        
        record = result.records[0]
        assert record.amount_in <= 100.0