"""v0.8.3 signal policy with v0.8.4 chronological portfolio accounting.

Research-only. No sockets, credentials, order APIs, or live broker connections.
Uses v0.1 KDE/ATR/level algorithms unchanged. No future outcome informs decisions.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
from typing import Mapping

import pandas as pd
import numpy as np

from .core import Config, Level, _choose_event, discover_levels, true_range_and_atr
from .cross_signals_v082 import CrossSignalResearch
from . import data_quality_v083
from .data_quality_v083 import _days
from .actions_v084 import Action, schedule


@dataclass(frozen=True)
class StrategyPolicy:
    """Fixed before examining outcomes; not selected by maximizing hindsight P&L."""
    version: str = 'v083-research-v1'
    permitted_symbols: tuple[str, ...] = ('SPY', 'QQQ')
    side: str = 'long_only'
    allocation_fraction: float = 0.10
    max_positions: int = 2
    forward_bars: int = 3
    entry_rule: str = 'next_session_open'
    exit_rule: str = 'signal_plus_3_close'

    def __post_init__(self):
        if self.version != 'v083-research-v1' or self.permitted_symbols != ('SPY','QQQ'):
            raise ValueError('Unknown research strategy schema or symbol universe')
        if self.side != 'long_only' or not 0 < self.allocation_fraction <= 0.5:
            raise ValueError('Only fixed long-only cash allocation supported')
        if self.max_positions not in (1,2) or self.forward_bars != 3:
            raise ValueError('Unsupported portfolio controls/horizon')
        if self.entry_rule != 'next_session_open' or self.exit_rule != 'signal_plus_3_close':
            raise ValueError('Unsupported entry/exit convention')


@dataclass(frozen=True)
class CostAssumptions:
    """Explicit cost sensitivity, not observed bid/ask or a fill guarantee."""
    full_spread_bps: float = 2.0
    slippage_per_side_bps: float = 2.0
    commission_bps_per_side: float = 0.0
    min_order_notional: float = 1.0
    allow_fractional_shares: bool = True

    def __post_init__(self):
        for v in (self.full_spread_bps,self.slippage_per_side_bps,self.commission_bps_per_side):
            if not math.isfinite(v) or not 0 <= v <= 100:
                raise ValueError('Costs must be finite, in [0,100] basis points')
        if not math.isfinite(self.min_order_notional) or self.min_order_notional < 0:
            raise ValueError('Invalid minimum order notional')
        if not isinstance(self.allow_fractional_shares,bool):
            raise ValueError('Invalid fractional-share flag')


def _hash(value: dict) -> str:
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _next_session(day: str, calendar=None) -> str:
    cal=calendar if calendar is not None else data_quality_v083._xnys()
    return cal.next_session(pd.Timestamp(day)).strftime('%Y-%m-%d')


def _target_dates(frames, calendar):
    days = _days(frames['SPY'])
    if days.empty or not days.equals(_days(frames['QQQ'])):
        raise ValueError('Targets must have identical complete session dates; no fill-forward')
    expected = calendar.sessions_in_range(days[0], days[-1]).tz_localize(None)
    if not days.equals(expected):
        raise ValueError('Missing or unexpected exchange session in replay')
    for sym, frame in frames.items():
        prices = frame[['open', 'close']].to_numpy(dtype=float)
        if not np.isfinite(prices).all() or (prices <= 0).any():
            raise ValueError(f'{sym}: missing or invalid open/close mark')
    return days.strftime('%Y-%m-%d').tolist()


LEVEL_SOURCES = {'kde_long_only':'clustered', 'prior_day':'prior_day_extremes',
                 'trailing_20':'trailing_20_extremes'}


def _level_events(bars: pd.DataFrame, symbol: str, config: Config, mode: str) -> dict[str,dict]:
    """End-of-session event scanner, including the final completed day.

    Reuses KDE primitives and source cooldown. It does not read t+1/t+3 bars.
    """
    if symbol not in ('SPY','QQQ'):
        raise ValueError('Unsupported KDE target')
    dates=_days(bars)
    if len(bars) <= config.lookback:
        raise ValueError('Not enough history for KDE')
    result={}; last=-10**9
    for t in range(config.lookback,len(bars)):
        history=bars.iloc[:t]
        atr=true_range_and_atr(history.iloc[-config.lookback:],config.atr_period)
        if atr <= 0 or t-last <= config.cooldown_bars:
            continue
        if mode == 'kde_long_only':
            zones=discover_levels(history,config)
        else:
            window=history.tail(1 if mode=='prior_day' else 20)
            asof=dates[t-1].strftime('%Y-%m-%d')
            zones=[Level(float(price),config.zone_atr*atr,1,1.,asof,asof)
                   for price in (window.low.min(),window.high.max())]
        if not zones:continue
        chosen=_choose_event(zones,float(history.iloc[-1]['close']),bars.iloc[t],atr,symbol,LEVEL_SOURCES[mode],t)
        if chosen:
            key=dates[t].strftime('%Y-%m-%d')
            result[key]={k:chosen[k] for k in ('symbol','source','signal_index','signal_date','level_asof_date',
                        'level_price','zone_radius','level_pivots','level_strength','setup','direction','atr')}
            last=t
    return result


def kde_candidates(bars: pd.DataFrame, symbol: str, config: Config = Config()) -> dict[str,dict]:
    return _level_events(bars,symbol,config,'kde_long_only')


def decisions_for_target(bars: pd.DataFrame, symbol: str,
                         context: CrossSignalResearch | None, policy: StrategyPolicy,
                         kde_config: Config = Config(), *, calendar=None) -> dict[str,list[dict]]:
    """With peers compare confirmation. Without peers vary only the daily levels."""
    dates=_days(bars)
    modes=('kde_long_only','kde_cross_confirmed') if context is not None else tuple(LEVEL_SOURCES)
    events={m:_level_events(bars,symbol,kde_config,m) for m in modes if m!='kde_cross_confirmed'}
    all_decisions={m:[] for m in modes}
    policy_id=_hash({'policy':asdict(policy),'kde':asdict(kde_config)})
    for i in range(kde_config.lookback,len(bars)):
        day=dates[i].strftime('%Y-%m-%d')
        eligible=_next_session(day,calendar)
        for mode in all_decisions:
            confirmed=mode=='kde_cross_confirmed'
            e=events['kde_long_only' if confirmed else mode].get(day)
            factor=context.snapshot(asof=day,target=symbol,direction=e['direction']) if confirmed and e else None
            if e is None:
                reason='no_kde_event' if mode.startswith('kde_') else 'no_level_event'
            elif e['direction'] != 1:
                reason='short_side_not_supported'
            elif mode=='kde_cross_confirmed' and factor['state']!='confirmed':
                reason='cross_asset_'+factor['state']
            else:
                reason='eligible_long_candidate'
            action='BUY_CANDIDATE' if reason=='eligible_long_candidate' else 'NO_TRADE'
            evidence={'kde' if mode.startswith('kde_') else mode:e,'cross_asset':factor}
            data={'schema':'quantdesk.decision.v1','policy_id':policy_id,'variant':mode,
                  'symbol':symbol,'asof_completed_session':day,
                  'earliest_eligible_session':eligible,
                  'action':action,'reason':reason,'direction':e['direction'] if e else None,
                  'evidence_sha256':_hash(evidence),'research_only':True,'no_orders':True}
            data['decision_id']=_hash(data)
            all_decisions[mode].append(data)
    return all_decisions


def simulate_portfolio(daily: Mapping[str,pd.DataFrame], decisions: list[dict], *,
                       policy: StrategyPolicy=StrategyPolicy(),
                       costs: CostAssumptions=CostAssumptions(),
                       initial_cash:float=100.0, actions:tuple[Action, ...]=(),
                       price_basis:str='raw', calendar=None) -> dict:
    """Cash-backed, long-only end-of-day mark-to-market; no broker simulation claims.

    Buy at *next* session's open and sell at t+3 close, with an adverse assumed
    spread/market-impact/commission. No intraday stops and no missing-bar fills.
    """
    if not math.isfinite(initial_cash) or initial_cash < 1:
        raise ValueError('Initial cash must be finite and >=1')
    if price_basis != 'raw':
        raise ValueError('Use raw prices for fills and corporate actions')
    frames={sym:frame.reset_index(drop=True) for sym,frame in daily.items() if sym in policy.permitted_symbols}
    if set(frames)!=set(policy.permitted_symbols):
        raise ValueError('Need both SPY and QQQ raw daily series')
    if calendar is None:
        calendar = data_quality_v083._xnys()
    dates = _target_dates(frames,calendar)
    calendar_actions = schedule(actions,dates)
    index = {day: i for i, day in enumerate(dates)}
    unique_ids=set(); by_entry={}; skipped=[]; pending=[]; slots=set()
    if len({d.get('variant') for d in decisions}) > 1:
        raise ValueError('Replay one strategy variant at a time')
    expected_policy_id=_hash({'policy':asdict(policy),'kde':asdict(Config())})
    for d in decisions:
        if d['decision_id'] in unique_ids:
            raise ValueError('Duplicate decision ID')
        unique_ids.add(d['decision_id'])
        if (d.get('schema')!='quantdesk.decision.v1' or d.get('action') not in ('BUY_CANDIDATE','NO_TRADE')
                or d.get('variant') not in (*LEVEL_SOURCES, 'kde_cross_confirmed')
                or d.get('no_orders') is not True or d.get('research_only') is not True):
            raise ValueError('Unrecognized or nonresearch decision')
        signed={k:v for k,v in d.items() if k!='decision_id'}
        if d.get('policy_id') != expected_policy_id or d['decision_id'] != _hash(signed):
            raise ValueError('Decision does not match the frozen policy or digest')
        if d['action']=='BUY_CANDIDATE' and (d.get('direction')!=1 or d.get('reason')!='eligible_long_candidate'):
            raise ValueError('Trade candidate lacks a valid long-only rationale')
        sym=d['symbol'];day=d['asof_completed_session']
        if sym not in frames or day not in index or d['earliest_eligible_session']!=_next_session(day,calendar):
            raise ValueError('Signal chronology or symbol invalid')
        if (sym, day) in slots:
            raise ValueError('Conflicting decisions for one target/session')
        slots.add((sym, day))
        if d['action']!='BUY_CANDIDATE':continue
        next_day = d['earliest_eligible_session']
        if next_day > dates[-1]:
            pending.append({'decision_id': d['decision_id'], 'symbol': sym,
                            'signal_date': day, 'eligible_open': next_day})
            continue
        if dates[index[day]+1] != next_day:
            raise ValueError('Missing exchange session between signal and entry')
        # The exchange calendar fixes the exit date. No future price row is required.
        due = next_day
        for _ in range(1, policy.forward_bars):
            due = _next_session(due,calendar)
        by_entry.setdefault(next_day,[]).append((sym,d,due))
    impact=(costs.full_spread_bps/2+costs.slippage_per_side_bps)/10000
    fee=costs.commission_bps_per_side/10000
    cash=float(initial_cash); positions={}; trades=[]; equity=[]; fills=[]
    receivables={}; action_log=[]
    for i, today in enumerate(dates):
        # Only overnight holders are entitled. Ex-date purchases come later.
        for sym, event in sorted(calendar_actions.get(today, {}).items()):
            if sym not in positions:
                continue
            holding = positions[sym]
            record = {**asdict(event), 'decision_id':holding['decision_id'], 'shares_before':holding['qty']}
            if event.kind == 'split':
                holding['qty'] *= event.value
                if not costs.allow_fractional_shares and not float(holding['qty']).is_integer():
                    raise ValueError('Split needs an explicit cash-in-lieu policy')
                record['shares_after'] = holding['qty']
            else:
                amount = holding['qty'] * event.value
                holding['dividends'] += amount
                receivables[event.action_id] = {'amount':amount,'pay_date':event.pay_date}
                record['amount'] = amount
            action_log.append(record)
        # Real cash from yesterday; open purchases in stable symbol and ID order.
        for sym,d,due in sorted(by_entry.get(today,[]),key=lambda x:(x[0],x[1]['decision_id'])):
            if sym in positions or len(positions)>=policy.max_positions:
                skipped.append({'decision_id':d['decision_id'],'reason':'position_limit_or_overlap'})
                continue
            open_px=float(frames[sym].iloc[i]['open'])
            execution=open_px*(1+impact)
            budget=min(cash,initial_cash*policy.allocation_fraction)
            qty=math.floor((budget/(execution*(1+fee)))*1e6)/1e6 if costs.allow_fractional_shares else math.floor(budget/(execution*(1+fee)))
            cost=qty*execution*(1+fee)
            if qty<=0 or cost<costs.min_order_notional or cost>cash+1e-9:
                skipped.append({'decision_id':d['decision_id'],'reason':'insufficient_cash_or_min_notional'})
                continue
            cash-=cost
            fills.append({'session': today, 'side': 'buy_open', 'symbol': sym,
                          'decision_id': d['decision_id'], 'quantity': qty, 'price': execution,
                          'cash_change': -cost})
            positions[sym]={'qty':qty,'entry_qty':qty,'dividends':0.0,'entry_date':today,'entry_price':execution,
                            'entry_total':cost,'decision_id':d['decision_id'],
                            'due':due}
        # Exit at the known close; same-day proceeds are unavailable for morning buys.
        for sym,position in list(sorted(positions.items())):
            if position['due']!=today:continue
            close_px=float(frames[sym].iloc[i]['close'])
            execution=close_px*(1-impact)
            proceeds=position['qty']*execution*(1-fee)
            cash+=proceeds
            fills.append({'session': today, 'side': 'sell_close', 'symbol': sym,
                          'decision_id': position['decision_id'], 'quantity': position['qty'],
                          'price': execution, 'cash_change': proceeds})
            trades.append({'decision_id':position['decision_id'],'symbol':sym,
                           'entry_date':position['entry_date'],'exit_date':today,
                           'quantity':position['qty'],'entry_fill':position['entry_price'],
                           'entry_quantity':position['entry_qty'],'dividends':position['dividends'],
                           'exit_fill':execution,'cost_total':round(position['entry_total'],8),
                           'proceeds_total':round(proceeds,8),
                           'net_pnl':round(proceeds+position['dividends']-position['entry_total'],8)})
            del positions[sym]
        # Release cash at the first observed close on/after payment, even after sale.
        for key, claim in list(receivables.items()):
            if claim['pay_date'] <= today:
                cash += claim['amount']
                del receivables[key]
        accrued = sum(c['amount'] for c in receivables.values())
        marks = {s: float(frames[s].iloc[i]['close']) for s in sorted(positions)}
        invested = sum(positions[s]['qty'] * mark for s, mark in marks.items())
        nav = cash + invested + accrued
        equity.append({'session':today,'equity':round(nav,8),'cash':round(cash,8),
                       'open_positions':len(positions), 'market_value':round(invested,8),
                       'receivables':round(accrued,8),
                       **{s+'_shares':positions.get(s, {}).get('qty',0) for s in policy.permitted_symbols}})
        if cash < -1e-8 or not math.isfinite(nav):
            raise AssertionError('Cash/NAV invariant violated')
    values=[x['equity'] for x in equity]
    peak=float(initial_cash); drawdown=0.0
    for x in values:
        peak=max(peak,x);drawdown=min(drawdown,x/peak-1)
    final=values[-1]
    return {'schema':'quantdesk.portfolio_research.v2','starting_cash':initial_cash,
            'ending_equity':final,'net_return_pct':round(100*(final/initial_cash-1),8),
            'max_drawdown_pct':round(100*drawdown,8),'completed_trades':len(trades),
            'unclosed_positions':len(positions),'skipped':skipped,
            'pending_entries':sorted(pending, key=lambda d:d['symbol']), 'fills':fills,
            'outstanding_receivables':receivables, 'corporate_actions':action_log,
            'open_positions':{s: {**positions[s], 'mark':mark, 'asof':dates[-1], 'stale':False}
                              for s,mark in marks.items()},
            'trades':trades,'equity':equity,'costs':asdict(costs),'policy':asdict(policy),
            'research_only':True,'paper_or_live_orders':False,
            'warnings':['Hypothetical daily OHLC fills and assumed costs, not observed spread/impact.',
                        'Fractional fills may not be executable in all instruments/sessions.',
                        'Historical sample previously inspected: no untouched holdout or validated alpha.',
                        'Only supplied raw-price actions are applied. Coverage is unverified. No shorting, borrow or tax model.']}
