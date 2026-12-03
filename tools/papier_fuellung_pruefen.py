"""Wie viele Papier-Trades kamen nur durch blosses Beruehren des Limits zustande? (nur lesend)

Aufruf im fibot-Ordner:  .venv/bin/python3 tools/papier_fuellung_pruefen.py [artifacts/papier]

Fuer jeden geschlossenen Papier-Trade mit Maker-Fill (orders.json fill_ms):
  echt      Fill-Minute hat das Limit um >= 1 Tick durchstochen -> live ebenfalls gefuellt
  spaeter   Fill-Minute nur beruehrt, aber vor dem Ziel hat der Kurs das Limit noch durchstochen
            -> live wohl etwas spaeter zum selben Preis gefuellt (Ergebnis aehnlich)
  phantom   nur beruehrt und danach bis zum Ausstieg nie durchstochen -> live sehr wahrscheinlich KEIN Trade
Naeherung: die Order bleibt bis zum Ausstieg am selben Preis (live wird sie je Kerze nachgezogen).
Kerzen kommen oeffentlich von Bitget, es wird nichts veraendert.
"""
import json
import os
import sys

import ccxt

MIN = 60_000


def durchstochen(kauf, preis, low, high, tick):
    if tick:
        return low <= preis - 0.5 * tick if kauf else high >= preis + 0.5 * tick
    return low < preis if kauf else high > preis


def kerzen_1m(ex, symbol, von_ms, bis_ms):
    out, since = [], von_ms
    while since <= bis_ms:
        b = [c for c in ex.fetch_ohlcv(symbol, '1m', since, 200) if since <= c[0] <= bis_ms]
        if not b:
            break
        out += b
        since = b[-1][0] + MIN
    return out


def main():
    ordner = sys.argv[1] if len(sys.argv) > 1 else os.path.join('artifacts', 'papier')
    with open(os.path.join(ordner, 'konto.json'), encoding='utf-8') as f:
        konto = json.load(f)
    with open(os.path.join(ordner, 'orders.json'), encoding='utf-8') as f:
        orders = json.load(f).get('orders', [])
    ex = ccxt.bitget({'options': {'defaultType': 'swap'}, 'enableRateLimit': True})
    markets = ex.load_markets()

    fills = {(o['symbol'], int(o['fill_ms'])): o for o in orders if o.get('fill_ms') is not None}
    summe = {'echt': [0, 0.0], 'spaeter': [0, 0.0], 'phantom': [0, 0.0], 'taker': [0, 0.0], 'ohne Order': [0, 0.0]}
    print(f"{'Symbol':<16}{'Seite':<6}{'Grund':<5}{'PnL':>8}  Einstufung")
    for t in konto.get('closed', []):
        o = fills.get((t['symbol'], int(t['opened_ms'])))
        if o is None:
            art = 'ohne Order'
        elif o.get('taker'):
            art = 'taker'
        else:
            kauf = o['side'] == 'buy'
            preis, tp = float(o['price']), float(o['tp'])
            try:
                tick = float(markets[o['symbol']]['precision']['price'])
            except (KeyError, TypeError, ValueError):
                tick = None
            ks = kerzen_1m(ex, o['symbol'], int(o['fill_ms']), int(t['closed_ms']))
            if ks and durchstochen(kauf, preis, ks[0][3], ks[0][2], tick):
                art = 'echt'
            else:
                art = 'phantom'
                for c in ks[1:]:
                    if durchstochen(kauf, preis, c[3], c[2], tick):
                        art = 'spaeter'
                        break
                    if (c[2] >= tp) if kauf else (c[3] <= tp):
                        break
        summe[art][0] += 1
        summe[art][1] += float(t['pnl'])
        print(f"{t['symbol']:<16}{t['side']:<6}{t['grund']:<5}{t['pnl']:>8.2f}  {art}")

    gesamt = sum(v[1] for v in summe.values())
    print('\nEinstufung        Trades   PnL USDT')
    for k, (n, p) in summe.items():
        if n:
            print(f'{k:<17}{n:>6}{p:>11.2f}')
    print(f"{'gesamt':<17}{sum(v[0] for v in summe.values()):>6}{gesamt:>11.2f}")
    print(f"ohne Phantom-Trades: {gesamt - summe['phantom'][1]:.2f} USDT "
          f"(Start {konto.get('start')}, Cash {konto.get('cash'):.2f})")


if __name__ == '__main__':
    main()
