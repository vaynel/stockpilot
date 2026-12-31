"""Replays a strategy version over stored minute bars.

The strategy module decides the entries, the stop distances and the size. vectorbt fills the orders and runs the
stops. QuantStats measures the result. This module joins the three and applies the limits of the simulated account,
which vectorbt has no setting for: the positions held at once and one budget for every stock.

A day trade is closed the day it opens, so its candidate is one column of one day: 391 minutes. A swing trade
(hold_days above 0) is a column of its entry day and the trading days after it, laid end to end.
"""
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Callable

import httpx
import numpy as np
import pandas as pd
import quantstats as qs
import vectorbt as vbt
from numba import njit

from ..config import settings
from ..market import bars
from ..market.bars import SLOTS, clock_of, slot_of
from ..strategy import common as sb


@dataclass(frozen=True)
class Account:
    budget_krw: float = 1_000_000
    max_order_krw: float = 300_000
    max_positions: int = 3
    # Each side: broker fee and the gap between the quoted price and the price really traded.
    fee_pct: float = 0.015
    slippage_pct: float = 0.05
    # Tax on a sale.
    tax_pct: float = 0.20


@dataclass
class Trade:
    day: date
    symbol: str
    signal_at: str
    entry_at: str
    exit_at: str
    # The day of the sale. A day trade is sold on its own day.
    exit_day: date
    entry_price: float
    exit_price: float
    qty: int
    stop_pct: float
    trail_pct: float
    exit_reason: str
    net_pnl_krw: float
    return_pct: float


@dataclass
class Candidate:
    """One signal: the day's bars of a stock, the minute it is bought, and its stop distances."""

    day: sb.DayBars
    symbol: str
    signal: int
    entry: int
    # The price the signal crossed. An entry too far above it is not taken.
    line: float
    stop: float
    trail: float
    # The trading days after the entry day that a swing trade may be kept through. Empty for a day trade.
    later: list = field(default_factory=list)
    # Optional intraday exit slot on the last day of `later` when a strategy leaves early (e.g. market recovers or trend breaks).
    early_exit_slot: int | None = None
    # Higher score wins when multiple candidates signal at the same minute (e.g. momentum ETF rotation).
    score: float = 0.0
    # Optional exact fill price inside `entry` minute (e.g. WebSocket trigger fill at max(open, line)).
    entry_price_override: float | None = None
    # Volatility-targeted position scale in (0, 1], used by auction_overnight strategies.
    vol_scale: float = 1.0
    # True for KRX closing/opening call-auction overnight strategies (0bp spread, 15:30 -> next 09:00).
    auction_mode: bool = False
    # The minute of the sale at the closing time, counted from the open of the entry day, set when the days are laid out.
    close_slot: int = -1

    def laid(self, name: str, length: int) -> np.ndarray:
        """One series of the entry day and the days after it, end to end, padded to `length` with minutes nothing traded in."""
        joined = np.concatenate([getattr(d, name) for d in (self.day, *self.later)])
        return np.concatenate((joined, np.full(length - len(joined), 0.0 if name == "volume" else np.nan)))

    def moment(self, index: int) -> tuple[date, int]:
        """The day and the minute of an index into the laid-out days."""
        return (self.day, *self.later)[index // SLOTS].day, index % SLOTS


@dataclass
class Result:
    trades: list[Trade] = field(default_factory=list)
    # Signals that became no trade, by reason: chase (opened above the limit), positions, cash, size (not one share), data (no later bar), held (the stock is still held),
    # price_break (a split or a change of price basis lies in the days the rules read or the position would be kept).
    skipped: dict[str, int] = field(default_factory=dict)
    symbols: int = 0
    days: int = 0
    first_day: date | None = None
    last_day: date | None = None

    def metrics(self, account: Account) -> dict:
        """Measured by QuantStats from two series: the profit of each trade, and the return of each day on the budget."""
        if not self.trades:
            return {"trades": 0, "days": self.days, "symbols": self.symbols}
        per_trade = pd.Series([t.net_pnl_krw for t in self.trades])
        # A trade counts on the day it was sold: that is the day its profit or loss became real.
        by_day = pd.Series([t.net_pnl_krw for t in self.trades], index=pd.to_datetime([t.exit_day for t in self.trades])).groupby(level=0).sum()
        # Days without a trade return nothing. They count, or a quiet strategy would look steadier than it is.
        daily = by_day.reindex(pd.bdate_range(self.first_day, self.last_day), fill_value=0.0) / account.budget_krw
        # With no losing trade the factor has no value. The verdict then looks at the profit alone.
        factor = float(qs.stats.profit_factor(per_trade)) if (per_trade < 0).any() else None
        drawdown = abs(float(qs.stats.max_drawdown(daily))) * 100
        ratio = lambda value: None if value is None or not np.isfinite(value) else round(float(value), 2)  # noqa: E731
        # Without a winning or a losing trade there is no average of them.
        money = lambda value: round(float(value)) if np.isfinite(value) else 0  # noqa: E731
        return {
            "trades": len(per_trade), "days": self.days, "trading_days": len(by_day), "symbols": self.symbols,
            "net_pnl_krw": round(float(per_trade.sum())), "return_pct": round(float(per_trade.sum()) / account.budget_krw * 100, 2),
            "win_rate_pct": round(float(qs.stats.win_rate(per_trade)) * 100, 1), "avg_return_pct": round(float(np.mean([t.return_pct for t in self.trades])), 3),
            "avg_win_krw": money(qs.stats.avg_win(per_trade)), "avg_loss_krw": money(qs.stats.avg_loss(per_trade)),
            "profit_factor": ratio(factor), "max_drawdown_krw": round(drawdown / 100 * account.budget_krw), "max_drawdown_pct": round(drawdown, 2),
            "sharpe": ratio(qs.stats.sharpe(daily)), "sortino": ratio(qs.stats.sortino(daily)),
            "exit_reasons": {r: sum(t.exit_reason == r for t in self.trades) for r in ("stop", "trail", "time")}, "skipped": self.skipped,
        }


def find_candidates(strategy, symbols: list[str], start: date, end: date, params, allowed, progress, earliest: int = 0, flows=None, skipped: dict | None = None, flows_mkrw=None) -> tuple[list[Candidate], set[date]]:
    """Every entry signal of the period, one per stock and day at most. `strategy` is a strategy module.

    A strategy with `eligible` trades a stock only on days its earlier days allow, for instance after foreigners bought.
    `flows(symbol)` gives what `eligible` reads, by day. Only days before the traded day are handed over.
    """
    # History before the first day feeds the ATR and whatever else the rules read. Calendar days, to be safe over holidays.
    warmup = start - timedelta(days=strategy.history_days(params) * 2 + 14)
    found: list[Candidate] = []
    days_seen: set[date] = set()
    with httpx.Client(base_url=settings().elasticsearch_url, timeout=60) as client:
        # A strategy with `market_ok` enters only on days the market allows. The market is read once, from its days before each day.
        rising: dict[date, bool] | None = None
        if hasattr(strategy, "market_ok") and strategy.market_days(params):
            market = bars.load(strategy.MARKET_SYMBOL, warmup, end, client)
            rising = {day.day: strategy.market_ok(market[:i], params) for i, day in enumerate(market)}
        flow_n = strategy.flow_days(params) if hasattr(strategy, "eligible") else 0
        mkrw_n = strategy.flow_mkrw_days(params) if hasattr(strategy, "eligible_mkrw") else 0
        for n, symbol in enumerate(symbols, 1):
            history = bars.load(symbol, warmup, end, client)
            known = flows(symbol) if flows and flow_n > 0 else None
            known_mkrw = flows_mkrw(symbol) if flows_mkrw and mkrw_n > 0 else None
            broken = bars.breaks(history)
            back = strategy.history_days(params)
            for i, day in enumerate(history):
                if day.day < start:
                    continue
                days_seen.add(day.day)
                if allowed and not allowed(day.day, symbol):
                    continue
                if rising is not None and not rising.get(day.day, False):
                    continue
                before = history[:i]
                if flow_n > 0 and not (known is not None and strategy.eligible([known.get(d.day) for d in before[-flow_n:]], params)):
                    continue
                mkrw_win = [known_mkrw.get(d.day) for d in before[-mkrw_n:]] if (mkrw_n > 0 and known_mkrw is not None) else None
                if mkrw_n > 0 and not (mkrw_win is not None and strategy.eligible_mkrw(mkrw_win, before, params)):
                    continue
                atr = sb.atr_pct(before, params.atr_days)
                signal = strategy.find_entry(day, before, params, earliest) if atr is not None else None
                exec_mode = getattr(strategy, "EXECUTION_MODE", "")
                ws_mode = exec_mode == "ws_daytrade"
                auction_mode = exec_mode == "auction_overnight"
                if signal and ws_mode and params.hold_days > 0 and i + params.hold_days >= len(history):
                    # Kept overnight, but the stored days end before the day it is sold: no sale price is known.
                    entry = None
                    entry_override = None
                elif signal and ws_mode:
                    entry = signal[0]
                    entry_override = max(float(day.open[entry]), float(signal[1])) if np.isfinite(day.open[entry]) else float(signal[1])
                elif signal and auction_mode:
                    # KRX closing call auction: signal decided at 15:19, filled at 15:30 closing auction print, exited next 09:00 opening auction.
                    traded_slots = np.flatnonzero(day.traded())
                    if len(traded_slots) and i + 1 < len(history):
                        entry = int(traded_slots[-1])
                        entry_override = float(day.close[entry])
                    else:
                        entry = None
                        entry_override = None
                else:
                    entry = sb.next_traded(day, signal[0]) if signal else None
                    entry_override = None
                if entry is not None and any(broken[max(i - back + 1, 1): i + 1 + params.hold_days]):
                    # The prices the rules read, or the days the position would be kept, hold a split or a change of price basis.
                    # A fall or a rise across it is not real, so the signal is not one.
                    if skipped is not None:
                        skipped["price_break"] = skipped.get("price_break", 0) + 1
                elif entry is not None:
                    later = history[i + 1: i + 1 + params.hold_days]
                    early_slot = 0 if auction_mode else None
                    if not auction_mode and rising is not None and getattr(strategy, "EXIT_ON_MARKET_OFF", False):
                        for k, later_day in enumerate(later):
                            if not rising.get(later_day.day, False):
                                later = later[:k + 1]
                                early_slot = slot_of(params.entry_from)
                                break
                    if early_slot is None and hasattr(strategy, "exit_early"):
                        for k, later_day in enumerate(later):
                            if strategy.exit_early(history[: i + 1 + k], params):
                                later = later[:k + 1]
                                early_slot = slot_of(params.entry_from)
                                break
                    score = 0.0
                    if hasattr(strategy, "entry_score"):
                        score = float(strategy.entry_score(day, before, params) or 0.0)
                    elif hasattr(strategy, "flow_score") and mkrw_win is not None:
                        score = float(strategy.flow_score(mkrw_win, before, params) or 0.0)
                    elif hasattr(strategy, "rank_score"):
                        score = float(strategy.rank_score(before, params) or 0.0)
                    vscale = float(strategy.vol_scale(before, params)) if hasattr(strategy, "vol_scale") else 1.0
                    found.append(Candidate(day, symbol, signal[0], entry, signal[1], sb.stop_pct(atr, params), sb.trail_pct(atr, params), later, early_slot, score, entry_override, vscale, auction_mode))
            if progress:
                progress(n, len(symbols))
    return found, days_seen


@njit(cache=True)
def _profit_stop_slot(open_: np.ndarray, high: np.ndarray, low: np.ndarray, close: np.ndarray, entry_idx: int,
                      raw_ep: float, slip_ratio: float, stop_pct: float, trail_pct: float,
                      be_act: float, be_buf: float, s2_act: float, s2_trail: float, same_bar_stop: bool) -> tuple[int, float]:
    """First traded minute that touches the active fixed stop, breakeven floor, base trail or step-2 trail."""
    if np.isnan(raw_ep) or raw_ep <= 0.0:
        return -1, np.nan
    ep = raw_ep * (1.0 + slip_ratio)
    fixed_stop = ep * (1.0 - stop_pct / 100.0)
    # Conservative check for WS intrabar fill: if the entry minute itself drops to the stop, exit at the next traded minute's open or fixed_stop.
    if same_bar_stop and stop_pct > 0.0 and not np.isnan(low[entry_idx]) and low[entry_idx] <= fixed_stop:
        for nxt in range(entry_idx + 1, len(close)):
            if not np.isnan(close[nxt]):
                return nxt, fixed_stop
    be_trigger = ep * (1.0 + be_act / 100.0) if be_act > 0.0 else 0.0
    be_floor = ep * (1.0 + be_buf / 100.0)
    s2_trigger = ep * (1.0 + s2_act / 100.0) if s2_act > 0.0 and s2_trail > 0.0 else 0.0
    highest = ep if same_bar_stop else (high[entry_idx] if not np.isnan(high[entry_idx]) else raw_ep)
    if highest < ep:
        highest = ep
    for t in range(entry_idx + 1, len(close)):
        if np.isnan(close[t]):
            continue
        level = fixed_stop
        if be_act > 0.0 and highest >= be_trigger and be_floor > level:
            level = be_floor
        if trail_pct > 0.0:
            tr_lvl = highest * (1.0 - trail_pct / 100.0)
            if tr_lvl > level:
                level = tr_lvl
        if s2_trigger > 0.0 and highest >= s2_trigger:
            s2_lvl = highest * (1.0 - s2_trail / 100.0)
            if s2_lvl > level:
                level = s2_lvl
        if low[t] <= level:
            return t, open_[t] if open_[t] <= level else level
        if high[t] > highest:
            highest = high[t]
    return -1, np.nan


def simulate(candidates: list[Candidate], params, account: Account) -> pd.DataFrame:
    """vectorbt buys one share of every candidate at the open of its entry minute (or its WebSocket trigger price)
    and sells it by the trailing stop, the fixed stop, profit-protection stops (breakeven and step-2 trail) or the
    closing time. Returns one row per candidate with the minutes and prices per share.
    """
    length = SLOTS * (params.hold_days + 1)
    index = pd.RangeIndex(length)
    frame = lambda rows, kind=float: pd.DataFrame(np.array(rows, dtype=kind).T, index=index)  # noqa: E731
    be_act = float(getattr(params, "be_activate_pct", 0.0) or 0.0)
    s2_act = float(getattr(params, "step2_activate_pct", 0.0) or 0.0)
    s2_trail = float(getattr(params, "step2_trail_pct", 0.0) or 0.0)
    all_auction = bool(candidates) and all(c.auction_mode for c in candidates)
    custom_exit = all_auction or be_act > 0.0 or (s2_act > 0.0 and s2_trail > 0.0) or any(c.trail <= 0.0 or c.entry_price_override is not None for c in candidates)
    entries, exits, price, trail = [], [], [], []
    series = {name: [c.laid(name, length) for c in candidates] for name in ("open", "high", "low", "close")}
    for n, c in enumerate(candidates):
        open_, high, low, close = series["open"][n], series["high"][n], series["low"][n], series["close"][n]
        traded = ~np.isnan(close)
        buy = np.zeros(length, bool)
        buy[c.entry] = True
        sell = np.zeros(length, bool)
        at = open_.copy()
        if c.entry_price_override is not None:
            at[c.entry] = c.entry_price_override
        if c.auction_mode:
            # Market is closed between 15:30 closing auction and next-day 09:00 opening auction; exit strictly at opening auction below.
            pass
        elif custom_exit:
            raw_ep = float(at[c.entry])
            hit_slot, hit_price = _profit_stop_slot(open_, high, low, close, c.entry, raw_ep, account.slippage_pct / 100.0,
                                                    c.stop, c.trail, be_act, sb.BE_BUFFER_PCT, s2_act, s2_trail, c.entry_price_override is not None)
            if hit_slot > c.entry:
                sell[hit_slot], at[hit_slot] = True, hit_price
        else:
            # The fixed stop: the first later minute whose low reaches it. A gap below it, as over a night, sells at the open.
            level = open_[c.entry] * (1 - c.stop / 100)
            hit = np.flatnonzero(low[c.entry + 1:] <= level)
            if len(hit):
                first = c.entry + 1 + int(hit[0])
                sell[first], at[first] = True, min(level, open_[first])
        # The closing time of the last day the position may be kept: the first traded minute at or after it, at its
        # open. It wins over a stop in the same minute. Near the end of the stored days the last day comes sooner.
        day_close_slot = c.early_exit_slot if c.early_exit_slot is not None else slot_of(params.exit_time)
        closing = SLOTS * len(c.later) + day_close_slot
        late = np.flatnonzero(traded[max(closing, c.entry + 1):])
        if len(late):
            first = max(closing, c.entry + 1) + int(late[0])
            sell[first], at[first], c.close_slot = True, open_[first], first
        else:
            # The stored days end before the closing time. The last price known stands for the sale.
            final = int(np.flatnonzero(traded)[-1])
            if final > c.entry:
                sell[final], at[final], c.close_slot = True, close[final], final
        entries.append(buy), exits.append(sell), price.append(at), trail.append(np.full(length, c.trail / 100))
    kwargs = {"sl_stop": np.nan, "sl_trail": False} if custom_exit else {"sl_stop": frame(trail), "sl_trail": True, "stop_entry_price": "FillPrice", "stop_exit_price": "StopMarket"}
    # Single-price KRX closing/opening call auctions execute at uniform auction price with 0bp bid-ask spread slippage (only brokerage fee applies).
    eff_slippage = 0.0 if all_auction else account.slippage_pct / 100
    portfolio = vbt.Portfolio.from_signals(
        close=frame(series["close"]), open=frame(series["open"]), high=frame(series["high"]), low=frame(series["low"]),
        entries=frame(entries, bool), exits=frame(exits, bool), price=frame(price), size=1, size_type="amount", init_cash=1e12,
        fees=account.fee_pct / 100, slippage=eff_slippage, freq="1min", **kwargs)
    records = portfolio.trades.records
    return pd.DataFrame({"col": records["col"], "entry": records["entry_idx"], "exit": records["exit_idx"], "entry_price": records["entry_price"], "exit_price": records["exit_price"],
                         "pnl": records["pnl"]}).set_index("col")


def run(symbols: list[str], start: date, end: date, params, account: Account = Account(),
        allowed: Callable[[date, str], bool] | None = None, progress: Callable[[int, int], None] | None = None, *, strategy, allowed_from: str = "09:00",
        flows: Callable[[str], dict] | None = None, flows_mkrw: Callable[[str], dict] | None = None) -> Result:
    """`allowed` narrows the stocks of each day, for instance to those the institutions bought. None allows every stock.

    `allowed_from` is the time of day that narrowing is known. Signals before it are not used: a backtest that buys at
    09:10 because of a list made at 09:30 has seen the future.
    """
    result = Result(symbols=len(symbols), first_day=start, last_day=end)
    found, days_seen = find_candidates(strategy, symbols, start, end, params, allowed, progress, slot_of(allowed_from) if allowed else 0, flows, result.skipped, flows_mkrw)
    result.days = len(days_seen)
    skip = lambda reason: result.skipped.__setitem__(reason, result.skipped.get(reason, 0) + 1)  # noqa: E731
    within = []
    for c in found:
        check_px = c.entry_price_override if c.entry_price_override is not None else c.day.open[c.entry]
        if check_px > c.line * (1 + params.chase_pct / 100):
            skip("chase")
        else:
            within.append(c)
    if not within:
        return result
    fills = simulate(within, params, account)
    order = sorted(range(len(within)), key=lambda i: (within[i].day.day, within[i].entry, -within[i].score, within[i].symbol))
    held = []  # (day and minute of the sale, cost, symbol) of the positions still open at the entry being walked
    for i in order:
        c = within[i]
        if i not in fills.index:
            continue
        fill = fills.loc[i]
        if not np.isfinite(fill.pnl):
            # Bought in the last stored minute of the day: there is no later price to sell at.
            skip("data")
            continue
        held = [h for h in held if h[0] > (c.day.day, c.entry)]
        if any(symbol == c.symbol for _, _, symbol in held):
            # A swing position of this stock is still open. A second one would only double it.
            skip("held")
            continue
        if len(held) >= account.max_positions:
            skip("positions")
            continue
        cash = account.budget_krw - sum(cost for _, cost, _ in held)
        stop_price = fill.entry_price * (1 - c.stop / 100)
        if c.auction_mode:
            slot_cap = min(account.max_order_krw, account.budget_krw / max(1, account.max_positions)) * max(0.0, min(1.0, c.vol_scale))
            qty = int(min(slot_cap, cash) // fill.entry_price) if fill.entry_price > 0 else 0
        else:
            qty = sb.quantity(account.budget_krw, fill.entry_price, stop_price, account.max_order_krw, cash, params)
        if qty <= 0:
            skip("cash" if cash < fill.entry_price else "size")
            continue
        exit_slot = int(fill.exit)
        # vectorbt took the broker fee on both sides. The tax on the sale is taken here (0% for tax-exempt ETF rules).
        tax_pct = 0.0 if getattr(strategy, "TAX_EXEMPT", False) else account.tax_pct
        net = (fill.pnl - fill.exit_price * tax_pct / 100) * qty
        reason = "time" if exit_slot == c.close_slot else "stop" if fill.exit_price <= stop_price * 1.0001 else "trail"
        sold = c.moment(exit_slot)
        held.append((sold, fill.entry_price * qty, c.symbol))
        result.trades.append(Trade(day=c.day.day, symbol=c.symbol, signal_at=clock_of(c.signal), entry_at=clock_of(c.entry), exit_at=clock_of(sold[1]), exit_day=sold[0],
                                   entry_price=round(float(fill.entry_price), 2), exit_price=round(float(fill.exit_price), 2), qty=qty, stop_pct=round(c.stop, 3),
                                   trail_pct=round(c.trail, 3), exit_reason=reason, net_pnl_krw=round(float(net), 2), return_pct=round(float(net / (fill.entry_price * qty) * 100), 3)))
    return result


def trade_rows(result: Result) -> list[dict]:
    return [asdict(t) for t in result.trades]
