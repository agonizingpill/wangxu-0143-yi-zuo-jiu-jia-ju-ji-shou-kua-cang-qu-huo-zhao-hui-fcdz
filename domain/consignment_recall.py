"""Recall furniture across depots and reserve one currently fulfilable pickup."""
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import re

from domain import agreements, calendar_slots, depots, lots, pickups
from domain import loading_dispatch as loading_module
from domain.contract import require_int, require_text
from runtime.errors import BusinessError


@dataclass(frozen=True)
class Candidate:
    lot: dict
    agreement: dict
    depot: dict
    slot: dict
    checkout: dict


def eligibility(conn, ref, day):
    station = pickups.read_live(conn,ref)
    if station is None or not station['in_door']:
        return None
    lot = lots.read_live(conn,station['lots_ref'])
    contract = agreements.read_live(conn,lot['agreements_ref'])
    depot = depots.read_live(conn,contract['depots_ref'])
    slot = calendar_slots.read_live(conn,station['calendar_slots_ref'])
    if slot['depots_ref'] != depot['ref'] or slot['weekday'] != day.isoweekday() or not contract['sale_allowed']:
        return None
    if conn.execute('SELECT 1 FROM blocked_furniture WHERE lot=?',(lot['ref'],)).fetchone():
        return None
    return Candidate(lot,contract,depot,slot,station)


def active_reservation(conn, lot):
    return conn.execute('SELECT * FROM collection_permits WHERE lot=? AND canceled=0',(lot,)).fetchone()


def weights(options, tag, width, radius):
    profile = []
    capacity = []
    for item in options:
        terms = set(re.findall('[a-z0-9]+',item.lot['label'].casefold()))
        hit = len(terms & tag)
        size = item.lot['transfer_width']
        if hit:
            profile.append((hit,item.lot['ref']))
        if size <= width:
            capacity.append((size,item.lot['ref']))
    total = {}
    for route, matches in [('category',profile),('fit',capacity)]:
        for rank, (_, identity) in enumerate(sorted(matches,key=lambda row:(-row[0],row[1])),start=1):
            score, evidence = total.get(identity,(0,[]))
            total[identity] = (score+1/(15+rank),evidence+[route])
    return total


def query(conn, body, role):
    term = require_text(body,'query').casefold()
    tokens = set(re.findall('[a-z0-9]+',term))
    width = require_int(body,'vehicle_width_cm',1,800)
    radius = require_int(body,'radius_km',1,2000,default=30)
    raw_day = require_text(body,'day',limit=10)
    try:
        day = date.fromisoformat(raw_day)
    except ValueError:
        return {'status':'needs_review','reason':'invalid_collection_day','lots':[]}
    matches = {}
    for row in conn.execute('SELECT ref FROM pickups_current ORDER BY ref'):
        item = eligibility(conn,row['ref'],day)
        if item is None or item.depot['street_km']>radius or item.lot['transfer_width']>width:
            continue
        if active_reservation(conn,item.lot['ref']):
            continue
        matches.setdefault(item.lot['ref'],item)
    scores = weights(matches.values(),tokens,width,radius)
    order = sorted(scores,key=lambda key:(-scores[key][0],matches[key].depot['street_km'],key))
    return {'status':'available' if order else 'empty','lots':[
        {'lot': key,'handoff': matches[key].checkout['ref'],'depot':matches[key].depot['depot_name'],
         'required_width':matches[key].lot['transfer_width'],'routes':scores[key][1],
         'revisions':[matches[key].agreement['revision'],matches[key].lot['revision'],matches[key].slot['revision']]}
        for key in order[:20]]}


def reserve(conn,body,role):
    checkout = require_text(body,'handoff',limit=80)
    buyer = require_text(body,'buyer',limit=80)
    seen = require_int(body,'lot_revision',1,1_000_000_000)
    width = require_int(body,'vehicle_width_cm',1,800)
    try:
        day = date.fromisoformat(require_text(body,'day',limit=10))
    except ValueError:
        raise BusinessError('Enter a collection calendar day',400,code='invalid_collect_day') from None
    found = eligibility(conn,checkout,day)
    if found is None or found.lot['revision'] != seen or found.lot['transfer_width'] > width:
        raise BusinessError('Recall view no longer satisfies pickup requirements',code='stale_fulfillment')
    lot = found.lot['ref']
    prior = active_reservation(conn,lot)
    if prior:
        if (prior['holder'],prior['day'],prior['handoff'],prior['lot_revision']) != (buyer,day.isoformat(),checkout,seen):
            raise BusinessError('Another buyer has reserved this pickup',code='reserved')
        return {'status':'reserved','permit':prior['permit'],'lot':lot}
    count = conn.execute('SELECT count(*) FROM collection_permits WHERE day=? AND calendar=? AND canceled=0',
                         (day.isoformat(),found.slot['ref'])).fetchone()[0]
    if count >= found.slot['slots']:
        raise BusinessError('No staffed collection slot remains',code='pickup_capacity')
    begin = sha256(f'{checkout}\0{buyer}\0{seen}\0{day}'.encode()).hexdigest()[:24]
    conn.execute('INSERT INTO collection_permits VALUES(?,?,?,?,?,?,?,0)',
                 (begin,lot,buyer,day.isoformat(),checkout,seen,found.slot['ref']))
    return {'status':'reserved','permit':begin,'lot':lot}


def block(conn,body,role):
    lot = require_text(body,'lot',limit=80)
    notice = require_text(body,'notice',limit=80)
    if lots.read_live(conn,lot) is None:
        raise BusinessError('No current lot for blocked notice',code='unknown_lot')
    conn.execute('INSERT OR IGNORE INTO blocked_furniture VALUES(?,?)',(lot,notice))
    canceled = conn.execute('UPDATE collection_permits SET canceled=1 WHERE lot=? AND canceled=0',(lot,)).rowcount
    return {'status':'sale_blocked','lot':lot,'revoked_permits':canceled}


def verify(conn,body,role):
    ref = require_text(body,'permit',limit=24)
    prior = conn.execute('SELECT * FROM collection_permits WHERE permit=?',(ref,)).fetchone()
    if prior is None or prior['canceled']:
        return {'status':'invalid','reason':'permit_missing_or_revoked'}
    item = eligibility(conn,prior['handoff'],date.fromisoformat(prior['day']))
    if item is None or item.lot['revision'] != prior['lot_revision']:
        return {'status':'invalid','reason':'source_revised'}
    verdict = {'status':'collectable','depot':item.depot['depot_name'],'day':prior['day'],'door_width':item.checkout['safe_cm']}
    try:
        staffing = loading_module.staffing_view(conn, {'ref': prior['handoff']}, role)
        verdict.update({
            'workstation': prior['handoff'],
            'required_workers': staffing['required_workers'],
            'staffing_count': staffing['staffing_count'],
            'assigned_workers': staffing['assigned_workers'],
            'sufficient_staffing': staffing['sufficient'],
            'gate_status': staffing.get('gate_status'),
        })
    except BusinessError:
        # 旧数据没有装车派工表/任务时，仍按原有取货证规则返回可提状态。
        pass
    return verdict
